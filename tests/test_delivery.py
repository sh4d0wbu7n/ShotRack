import hashlib
import io
import json
import shutil
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from unittest import skipUnless
from unittest.mock import patch

from test_regressions import TempTests
from PIL import Image
from PySide6.QtWidgets import QApplication

from shotrack import delivery, manager
from shotrack.media import import_take, move_take_to_bin
from shotrack.outbox import LEDGER, OUTBOX, cleanup
from shotrack.service import execute
from shotrack.shares import Entry, Settings


def make_clip(folder):
    """Single blue frame at the end of a synthetic two-second MP4."""
    video = folder / "test.mp4"
    colors = [(255, 0, 0)] * 5 + [(0, 255, 0)] * 4 + [(0, 0, 255)]
    subprocess.run([shutil.which("ffmpeg"), "-loglevel", "error", "-f", "rawvideo",
                    "-pix_fmt", "rgb24", "-s", "800x450", "-r", "5", "-i", "pipe:0",
                    "-c:v", "mpeg4", "-q:v", "2", str(video)], check=True, timeout=15,
                   input=b"".join(bytes(color) * (800 * 450) for color in colors))
    return video


class DeliveryTests(TempTests):
    def setUp(self):
        super().setUp()
        self.share = self.root / "shared"
        self.share.mkdir()
        self.local = self.root / "private"
        self.local.mkdir()
        self.ledger = self.local / LEDGER
        self.film = self.root / "project"
        self.db = self.database(self.film)
        self.scene = self.db.create_scene()
        self.shot = self.db.create_shot(self.scene.id, 10, "Sample")
        self.image = self.source()
        self.take = import_take(self.db, self.film, self.shot, 1, [self.image])
        self.entry = Entry("film", str(self.film), previews=True, originals=True)
        self.settings = Settings(share=str(self.share), entries=[self.entry], retention_minutes=1)
        self.project = self.settings.projects(self.ledger)["film"]
        self.folder = self.share / OUTBOX / "film"

    def guest_file(self, result):
        path = PureWindowsPath(result["guest_path"])
        self.assertEqual(path.parent, PureWindowsPath("S:/ShotRack-Outbox/film"))
        self.assertNotIn(str(self.root), json.dumps(result))
        return self.folder / path.name

    def send(self):
        return delivery.original(self.project, self.take.id, "media")

    def test_preview_and_copy_leave_db_and_source_intact(self):
        def state():
            return (self.db.db_path.read_bytes(), self.db.db_path.stat().st_mtime_ns,
                    (self.film / self.take.media_path).read_bytes())
        before = state()
        preview = delivery.thumbnail(self.project, self.take.id)
        with Image.open(io.BytesIO(preview)) as img:
            self.assertEqual((img.format, img.size), ("JPEG", (320, 180)))
        result = self.send()
        self.assertEqual(self.guest_file(result).read_bytes(), self.image.read_bytes())
        self.assertEqual(result["sha256"], hashlib.sha256(self.image.read_bytes()).hexdigest())
        self.assertEqual(result["bytes"], self.image.stat().st_size)
        self.assertIsNone(self.db.take(self.take.id).exported_at)
        self.assertEqual(state(), before)
        with self.assertRaises(ValueError):
            delivery.original(self.project, self.take.id, "workflow")
        with self.assertRaises(PermissionError):
            execute(self.project, "add_comment", take_id=self.take.id, body="denied")

    def test_all_permissions_are_independent(self):
        for right in ("metadata", "previews", "originals", "edit", "imports"):
            with self.subTest(right=right):
                item = Entry("film", str(self.film), **{"metadata": False, right: True})
                project = replace(self.settings, entries=[item]).projects(self.ledger)["film"]
                calls = {
                    "metadata": lambda: execute(project, "list_scenes"),
                    "previews": lambda: delivery.thumbnail(project, self.take.id),
                    "originals": lambda: delivery.original(project, self.take.id, "media"),
                    "edit": lambda: execute(project, "create_shot", scene=1, description="Shot"),
                    "imports": lambda: execute(project, "import_take", scene=1, shot=10, media="file.png"),
                }
                if project.inbox:
                    shutil.copyfile(self.image, project.inbox / "file.png")
                for name, run in calls.items():
                    if name == right:
                        self.assertTrue(run())
                    else:
                        with self.assertRaises(PermissionError):
                            run()

    def test_missing_binned_and_unsafe_paths(self):
        with self.assertRaises(ValueError):
            delivery.thumbnail(self.project, 999)
        with self.assertRaises(ValueError):
            delivery.video_frames(self.project, self.take.id, ["last"])
        self.db.conn.execute("UPDATE takes SET media_path='../source.png'")
        with self.assertRaises(ValueError):
            self.send()
        self.db.conn.execute("UPDATE takes SET media_path=?", (self.take.media_path,))
        move_take_to_bin(self.db, self.film, self.take)
        with self.assertRaisesRegex(ValueError, "bin"):
            self.send()
        with self.assertRaisesRegex(ValueError, "bin"):
            delivery.thumbnail(self.project, self.take.id)
        self.assertFalse(list(self.folder.iterdir()))

    def test_expiry_spares_untracked_changed_replaced_and_inbox(self):
        expiring, changed, replaced = [self.guest_file(self.send()) for _ in range(3)]
        other = self.folder / ("take_1_media_" + "b" * 32 + ".png")
        other.write_bytes(b"untracked")
        inbox = self.share / "ShotRack-Inbox" / "film"
        inbox.mkdir(parents=True)
        incoming = inbox / expiring.name
        incoming.write_bytes(b"input")
        changed.write_bytes(b"edited")
        replacement = self.root / "new.png"
        shutil.copy2(replaced, replacement)
        replacement.replace(replaced)
        now = time.time()
        self.assertEqual(cleanup(self.ledger, now=now), 0)
        self.assertTrue(expiring.exists())
        self.assertEqual(cleanup(self.ledger, now=now + 90), 0)
        self.assertFalse(expiring.exists())
        for path in (other, changed, replaced, incoming, self.film / self.take.media_path):
            self.assertTrue(path.is_file())
        self.assertEqual(cleanup(self.ledger, now=now + 200), 0)

    def test_locked_copies_are_retried_and_failed_copies_are_removed(self):
        target = self.guest_file(self.send())
        with patch.object(Path, "unlink", side_effect=PermissionError("busy")):
            self.assertEqual(cleanup(self.ledger, now=time.time() + 90), 1)
        self.assertTrue(target.is_file())
        self.assertEqual(cleanup(self.ledger, now=time.time() + 90), 0)
        self.assertFalse(target.exists())
        with patch.object(Path, "rename", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            self.send()
        self.assertFalse(list(self.folder.iterdir()))

    def test_simultaneous_requests_have_separate_copies(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            paths = [self.guest_file(result) for result in pool.map(lambda _: self.send(), range(6))]
        self.assertEqual(len(set(paths)), 6)
        self.assertTrue(all(path.read_bytes() == self.image.read_bytes() for path in paths))
        cleanup(self.ledger, now=time.time() + 120)
        self.assertFalse(list(self.folder.iterdir()))

    def test_interrupted_transfer_recovered_only_at_startup(self):
        complete = self.guest_file(self.send())
        partial = complete.with_name(complete.name + ".part")
        complete.rename(partial)
        with closing(sqlite3.connect(self.ledger, isolation_level=None)) as db:
            db.execute("UPDATE deliveries SET stamp=NULL, expires=NULL")
        cleanup(self.ledger, now=time.time() + 300)
        self.assertTrue(partial.is_file())
        with patch.object(Path, "unlink", side_effect=PermissionError("busy")):
            self.assertEqual(cleanup(self.ledger, recover=True), 1)
        self.assertTrue(partial.is_file())
        self.assertEqual(cleanup(self.ledger), 0)
        self.assertFalse(partial.exists())

    def test_previous_catalog_has_no_implicit_media_grants(self):
        path = self.local / "shares.json"
        for mode in ("off", "read", "write", "import"):
            path.write_text(json.dumps({"entries": [
                {"alias": "test", "mode": mode, "root": str(self.film)}]}))
            settings = Settings.load(path)
            item = settings.entries[0]
            self.assertFalse(item.originals or item.previews)
            self.assertEqual(item.active, mode != "off")
            self.assertEqual(item.edit, mode in ("write", "import"))
            self.assertEqual(item.imports, mode == "import")
            settings.save(path)
            self.assertEqual(Settings.load(path), settings)
        with self.assertRaises(ValueError):
            replace(self.settings, entries=[replace(self.entry, originals="false")]).validate()
        with self.assertRaises(ValueError):
            replace(self.settings, retention_minutes=0).validate()

    def test_manager_reclaims_copies_after_restart_and_persists_rights(self):
        app = QApplication.instance() or QApplication([])
        target = self.guest_file(self.send())
        with closing(sqlite3.connect(self.ledger, isolation_level=None)) as db:
            db.execute("UPDATE deliveries SET expires=0")
        config = self.local / "shares.json"
        self.settings.save(config)
        window = manager.Manager(self.local)
        self.addCleanup(window.close)
        self.assertTrue(window.cleaner.wait(4000))
        self.assertFalse(target.exists())
        self.assertIsNone(window.worker)
        window.retention.setCurrentIndex(window.retention.findData(60))
        window.checkbox(0, "previews").click()
        window.checkbox(0, "enabled").click()
        self.assertFalse(window.checkbox(0, "originals").isEnabled())
        self.assertFalse(window.toggle.isEnabled())
        window.checkbox(0, "enabled").click()
        app.processEvents()
        settings = Settings.load(config)
        self.assertEqual(settings.retention_minutes, 60)
        self.assertEqual(settings.entries[0], replace(self.entry, previews=False))

    @skipUnless(shutil.which("ffmpeg"), "Requires host FFmpeg")
    def test_video_audio_and_workflow(self):
        clip = make_clip(self.root)
        video = import_take(self.db, self.film, self.shot, 1, [clip, self.image])
        for kind, source in (("media", clip), ("workflow", self.image)):
            result = delivery.original(self.project, video.id, kind)
            self.assertEqual(self.guest_file(result).read_bytes(), source.read_bytes())
        audio = self.root / "test.wav"
        audio.write_bytes(b"RIFF" + b"\x00" * 40)
        take = import_take(self.db, self.film, self.shot, 1, [audio])
        result = delivery.original(self.project, take.id, "media")
        self.assertEqual(self.guest_file(result).read_bytes(), audio.read_bytes())
        for bad in ([], ["first"] * 7, [-1], [float("nan")], [30]):
            with self.assertRaises(ValueError):
                delivery.video_frames(self.project, video.id, bad)
        preview = replace(self.project, outbox=None)
        with self.assertRaises(PermissionError):
            delivery.video_frames(preview, video.id, ["last"], True)
        with self.assertRaises(PermissionError):
            delivery.video_frames(replace(self.project, previews=False), video.id, ["first"])
        frames = delivery.video_frames(preview, video.id, ["first", 1.0, "last"])
        self.assertEqual(len(frames), 3)
        for channel, frame in enumerate(frames):
            with Image.open(io.BytesIO(frame)) as image:
                self.assertEqual(image.size, (640, 360))
                self.assertGreater(image.getpixel((1, 1))[channel], 240)
        full = delivery.video_frames(self.project, video.id, ["last"], True)
        with Image.open(self.guest_file(full[0])) as image:
            self.assertEqual((image.format, image.size), ("PNG", (800, 450)))
            self.assertGreater(image.getpixel((1, 1))[2], 240)
