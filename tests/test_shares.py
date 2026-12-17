import base64
import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import time
from contextlib import closing
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

from test_regressions import TempTests
from PySide6.QtWidgets import QApplication, QMessageBox

from shotrack import manager
from shotrack.db import Database, sqlite_uri
from shotrack.service import execute
from shotrack.shares import Entry, INBOX, Settings


class UriTests(TempTests):
    def test_windows_network_names_do_not_become_uri_authorities(self):
        for path in (r"\\nas\Share\Film #3\Büro %3F\project.db",
                     r"\\nas\Share\Film & Foto\project.db"):
            uri = urlsplit(sqlite_uri(PureWindowsPath(path), "ro"))
            self.assertEqual(uri.netloc, "")
            self.assertEqual(unquote(uri.path), path)
            self.assertEqual(uri.query, "mode=ro")
        self.assertEqual(sqlite_uri(PureWindowsPath("Z:/A B/project.db"), "rw"),
                         "file:///Z:/A%20B/project.db?mode=rw")

    @skipUnless(os.name == "nt", "Win32 path handling")
    def test_native_sqlite_path_with_double_backslash_without_network(self):
        path = self.root / "Büro #1 %3f.db"
        extended = Path("\\\\?\\" + str(path))
        with self.assertRaises(sqlite3.OperationalError):
            sqlite3.connect(sqlite_uri(extended, "rw"), uri=True)
        self.assertFalse(path.exists())
        with closing(Database(path)) as db:
            db.create_scene()
        with closing(sqlite3.connect(sqlite_uri(extended, "ro"), uri=True)) as conn:
            self.assertEqual(conn.execute("SELECT number FROM scenes").fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("DELETE FROM scenes")


class ShareTests(TempTests):
    def setUp(self):
        super().setUp()
        self.share = self.root / "shared"
        self.share.mkdir()
        self.config = self.root / "private" / "shares.json"
        self.film = self.make_project("Film #1")
        self.entry = Entry("film", str(self.film))
        self.settings = Settings(share=str(self.share), entries=[self.entry])

    def make_project(self, name):
        folder = self.root / name
        folder.mkdir()
        with closing(Database(folder / "project.db")) as db:
            scene = db.create_scene()
            db.create_shot(scene.id, 10, "Sample")
        return folder

    def test_persistent_read_only_and_inactive_projects(self):
        self.settings.entries.append(Entry("offline", str(self.root / "offline"), enabled=False))
        db = self.film / "project.db"
        before = (db.read_bytes(), db.stat().st_mtime_ns)
        self.settings.save(self.config)
        loaded = Settings.load(self.config)
        self.assertEqual(loaded, self.settings)
        projects = loaded.projects()
        self.assertEqual(list(projects), ["film"])
        self.assertFalse(projects["film"].write)
        with self.assertRaises(PermissionError):
            execute(projects["film"], "create_shot", scene=1, description="Not allowed")
        self.assertEqual((db.read_bytes(), db.stat().st_mtime_ns), before)
        self.assertEqual(list(self.share.iterdir()), [])

    def test_disabled_missing_and_unrecognized_projects_fail_closed(self):
        item = replace(self.entry, edit=True, imports=True)
        with self.assertRaises(ValueError):
            Settings(entries=[replace(item, enabled=False)]).projects()
        missing = self.root / "missing"
        missing.mkdir()
        config = Settings(share=str(self.share), entries=[item, Entry("bad", str(missing))])
        with self.assertRaisesRegex(ValueError, "bad"):
            config.projects()
        self.assertFalse((missing / "project.db").exists())
        (missing / "project.db").write_bytes(b"foreign database")
        with self.assertRaisesRegex(ValueError, "bad"):
            config.projects()
        self.assertEqual((missing / "project.db").read_bytes(), b"foreign database")
        self.assertEqual(list(self.share.iterdir()), [])

    def test_aliases_and_save_failure_preserve_previous_settings(self):
        self.settings.save(self.config)
        for alias in ("../escape", "nul", "COM1", "FiLm", "a" * 61, ""):
            other = Entry(alias, str(self.root / "b"))
            with self.assertRaises(ValueError):
                replace(self.settings, entries=[self.entry, other]).save(self.config)
        with patch.object(Path, "replace", side_effect=OSError("busy")), self.assertRaises(OSError):
            replace(self.settings, entries=[]).save(self.config)
        self.assertEqual(Settings.load(self.config), self.settings)
        self.assertEqual(list(self.config.parent.iterdir()), [self.config])

    def test_import_needs_separate_existing_share_and_clean_project(self):
        item = replace(self.entry, edit=True, imports=True)
        for path in ("", str(self.root / "wrong"), str(self.root), str(self.film)):
            with self.assertRaises(ValueError):
                Settings(share=path, entries=[item]).projects()
        work = self.film / ".shotrack-work"
        work.mkdir()
        (work / "interrupted").mkdir()
        with self.assertRaisesRegex(ValueError, "diagnose"):
            Settings(share=str(self.share), entries=[item]).projects()
        self.assertIn("film", self.settings.projects())
        self.assertEqual(list(self.share.iterdir()), [])

    def test_separate_inboxes_and_traversal(self):
        self.settings.entries = [replace(self.entry, edit=True, imports=True),
                                 Entry("other", str(self.make_project("Other")), edit=True, imports=True)]
        projects = self.settings.projects()
        source = projects["other"].inbox / "image.png"
        shutil.copyfile(self.source(), source)
        for filename in ("image.png", "../other/image.png", str(source), r"S:\image.png"):
            with self.assertRaises(ValueError):
                execute(projects["film"], "import_take", scene=1, shot=10, media=filename)
        self.assertEqual(execute(projects["film"], "list_takes", scene=1, shot=10), [])
        self.assertEqual(execute(projects["other"], "import_take", scene=1, shot=10,
                                 media=source.name)["take_number"], 1)
        self.assertTrue(source.is_file())

    def test_import_preserves_legacy_scene_numbering(self):
        legacy = self.make_project("Old")
        with closing(sqlite3.connect(legacy / "project.db")) as db:
            db.execute("DROP TABLE project_settings")
        self.settings.entries = [Entry("old", str(legacy), edit=True, imports=True),
                                 replace(self.entry, edit=True, imports=True)]
        projects = self.settings.projects()
        for alias, scene_code in (("old", "SC001"), ("film", "SC0001")):
            project = projects[alias]
            shutil.copyfile(self.source(), project.inbox / "image.png")
            take = execute(project, "import_take", scene=1, shot=10, media="image.png")
            self.assertTrue(take["media_path"].startswith(f"media/{scene_code}/S0010/"))
            self.assertEqual(execute(project, "diagnose")["integrity"], ["ok"])

    def test_manager_blocks_wal_writes_without_changing_journal_mode(self):
        with closing(sqlite3.connect(self.film / "project.db")) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            self.settings.entries = [replace(self.entry, edit=True)]
            with self.assertRaisesRegex(ValueError, "WAL"):
                self.settings.projects()
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_manager_add_change_refuse_and_unshare(self):
        app = QApplication.instance() or QApplication([])
        window = manager.Manager(self.config.parent)
        self.addCleanup(window.close)
        self.assertIsNone(window.worker)
        self.assertFalse(window.toggle.isEnabled())
        with patch.object(manager.QFileDialog, "getOpenFileName", return_value=(str(self.film / "project.db"), "")), \
                patch.object(manager.QInputDialog, "getText", return_value=("film", True)):
            window.add_project()
        self.assertEqual(Settings.load(self.config).entries, [self.entry])
        window.checkbox(0, "edit").click()
        self.assertTrue(Settings.load(self.config).entries[0].writable)
        with patch.object(QMessageBox, "warning", return_value=QMessageBox.No):
            window.toggle_server()
        self.assertIsNone(window.worker)
        window.checkbox(0, "enabled").click()
        self.assertFalse(window.toggle.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            window.remove_project()
        app.processEvents()
        self.assertEqual(Settings.load(self.config).entries, [])
        self.assertTrue((self.film / "project.db").is_file())

    @skipUnless(importlib.util.find_spec("mcp"), "Optional HTTPS server")
    def test_manager_https_guest_import_stop_and_revoke(self):
        from shotrack.demo import prepare
        from shotrack.server import guest_address
        from vm_client import Client
        for ip in ("192.168.250.1", "192.168.249.2", "0.0.0.0", "192.168.250.255"):
            with self.assertRaises(ValueError):
                guest_address(ip)
        self.assertEqual(guest_address("192.168.250.2"), "192.168.250.2")
        kit = self.config.parent / "vm"
        prepare(kit)
        self.settings.entries += [Entry("work", str(self.make_project("New")), previews=True,
                                        originals=True, imports=True),
                                  Entry("text", str(self.make_project("Text")), metadata=False, edit=True)]
        self.settings.save(self.config)
        host = "127.0.0.1"
        with socket.socket() as sock:
            sock.bind((host, 0))
            port = sock.getsockname()[1]
        app = QApplication.instance() or QApplication([])
        window = manager.Manager(self.config.parent)
        self.addCleanup(window.close)
        client = Client((kit / "token.txt").read_text(), kit / "guest" / "ca.pem", host, port)

        def call(name, **args):
            response = client.send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                    "params": {"name": name, "arguments": args}})
            return response["result"]

        def wait_until(condition):
            deadline = time.monotonic() + 12
            while not condition() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.025)
            self.assertTrue(condition())

        with patch.object(manager, "HOST", host), patch.object(manager, "PORT", port), \
                patch("shotrack.server.guest_address", return_value=host), \
                patch.object(QMessageBox, "warning", return_value=QMessageBox.Yes):
            for importing in (True, False):
                window.toggle_server()
                try:
                    wait_until(lambda: window.worker is None or
                               bool(window.worker.server and window.worker.server.started))
                    self.assertIsNotNone(window.worker)
                    self.assertFalse(window.editor.isEnabled())
                    response = call("list_projects")
                    self.assertNotIn(str(self.root), str(response))
                    entries = [json.loads(c["text"]) for c in response["content"]]
                    self.assertEqual(entries[0], {"project": "film", "write": False, "import": False,
                                                  "metadata": True, "previews": False, "originals": False})
                    if not importing:
                        self.assertEqual(len(entries), 1)
                        self.assertTrue(call("list_scenes", project="work")["isError"])
                        continue
                    self.assertEqual(entries[1]["guest_inbox"], r"S:\ShotRack-Inbox\work")
                    self.assertEqual(entries[1]["guest_outbox"], r"S:\ShotRack-Outbox\work")
                    self.assertFalse(entries[1]["write"])
                    self.assertTrue(entries[1]["import"])
                    self.assertNotIn("guest_inbox", entries[2])
                    self.assertTrue(call("list_scenes", project="text")["isError"])
                    self.assertTrue(call("create_shot", project="work", scene=1, description="No")["isError"])
                    for tool in ("get_thumbnail", "get_media", "get_video_frames", "get_workflow"):
                        denied = call(tool, project="film", take_id=1)
                        self.assertTrue(denied["isError"])
                        self.assertIn("not permitted", denied["content"][0]["text"])
                    self.assertTrue(call("create_shot", project="film", scene=1, description="No")["isError"])
                    self.assertTrue(call("import_take", project="text", scene=1, shot=10,
                                         media="test.png")["isError"])
                    source = self.share / INBOX / "work" / "test.png"
                    shutil.copyfile(self.source(), source)
                    result = call("import_take", project="work", scene=1, shot=10, media=source.name)
                    self.assertFalse(result["isError"], result)
                    take = json.loads(result["content"][0]["text"])
                    self.assertEqual((self.root / "New" / take["media_path"]).read_bytes(), source.read_bytes())
                    self.assertEqual(len(call("list_takes", project="work", scene=1, shot=10)["content"]), 1)
                    image = call("get_thumbnail", project="work", take_id=take["id"])["content"][0]
                    self.assertEqual((image["type"], image["mimeType"]), ("image", "image/jpeg"))
                    self.assertTrue(base64.b64decode(image["data"]).startswith(b"\xff\xd8"))
                    delivery = call("get_media", project="work", take_id=take["id"])
                    copy = json.loads(delivery["content"][0]["text"])
                    target = self.share.joinpath(*PureWindowsPath(copy["guest_path"]).parts[1:])
                    self.assertEqual(target.read_bytes(), source.read_bytes())
                    if shutil.which("ffmpeg"):
                        from test_delivery import make_clip
                        clip = make_clip(source.parent)
                        created = call("import_take", project="work", scene=1, shot=10,
                                       media=clip.name, workflow=source.name)
                        video_id = json.loads(created["content"][0]["text"])["id"]
                        workflow = call("get_workflow", project="work", take_id=video_id)
                        path = json.loads(workflow["content"][0]["text"])["guest_path"]
                        self.assertEqual(self.share.joinpath(*PureWindowsPath(path).parts[1:]).read_bytes(),
                                         source.read_bytes())
                        images = call("get_video_frames", project="work", take_id=video_id)
                        self.assertEqual([x["type"] for x in images["content"]], ["image", "image"])
                        frames = call("get_video_frames", project="work", take_id=video_id,
                                      positions=[1.0, "last"], full_resolution=True)
                        self.assertEqual([json.loads(x["text"])["position"] for x in frames["content"]],
                                         [1.0, "last"])
                finally:
                    if window.worker:
                        window.toggle_server()
                        wait_until(lambda: window.worker is None)
                self.assertTrue(window.editor.isEnabled())
                for row in (1, 2):
                    window.checkbox(row, "enabled").click()
