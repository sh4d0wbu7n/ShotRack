import asyncio
import hashlib
import importlib.util
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path

from test_regressions import TempTests
from shotrack.db import Database
from shotrack.service import Project, execute, registry

ROOT = Path(__file__).resolve().parents[1]
TOOL = str(ROOT / "shotrack_tool.py")
MCP = importlib.util.find_spec("mcp") is not None


class AccessTests(TempTests):
    def setUp(self):
        super().setUp()
        self.project = self.root / "example #12"
        self.project.mkdir()
        self.path = self.project / "project.db"
        with closing(Database(self.path)) as db:
            db.create_scene()
        self.target = Project(self.project, True, self.root)

    def cli(self, *args):
        return subprocess.run([sys.executable, "-B", TOOL, "--project", str(self.project), *args],
                              env={k: v for k, v in os.environ.items() if k != "PYTHONPATH"},
                              capture_output=True, text=True, cwd=self.root, timeout=15)

    def test_from_another_directory_and_real_read_only(self):
        def state():
            return (hashlib.sha256(self.path.read_bytes()).digest(), self.path.stat().st_mtime_ns,
                    list(self.project.iterdir()))
        before = state()
        self.assertEqual(json.loads(self.cli("list-scenes").stdout)[0]["number"], 1)
        self.assertEqual(json.loads(self.cli("diagnose").stdout)["integrity"], ["ok"])
        self.assertNotEqual(self.cli("create-shot", "--scene", "1", "--description", "Side").returncode, 0)
        with closing(Database(self.path, readonly=True)) as db:
            with self.assertRaises(sqlite3.OperationalError):
                db.conn.execute("UPDATE scenes SET number=9")
        self.assertEqual(state(), before)
        result = self.cli("--write", "create-shot", "--scene", "1", "--number", "5", "--description", "Side")
        self.assertEqual(json.loads(result.stdout)["number"], 5)

    def test_invalid_project_unchanged(self):
        directory = self.root / "other"
        directory.mkdir()
        db_file = directory / "project.db"
        with self.assertRaises(FileNotFoundError):
            execute(Project(directory, True), "create_shot", scene=1, description="test")
        self.assertFalse(db_file.exists())
        with closing(sqlite3.connect(db_file)) as other:
            other.execute("CREATE TABLE external_data(key TEXT)")
        before = db_file.read_bytes()
        with self.assertRaises(ValueError):
            execute(Project(directory, True), "create_shot", scene=1, description="test")
        self.assertEqual(db_file.read_bytes(), before)

    def test_batch_is_atomic_and_respects_scene(self):
        with self.assertRaises(ValueError):
            execute(self.target, "create_shot", scene=2, description="absent")
        self.assertEqual(len(execute(self.target, "list_scenes")), 1)
        with self.assertRaises(sqlite3.IntegrityError):
            execute(self.target, "create_shots", scene=1, shots=[
                {"description": "one"}, {"description": "conflict", "number": 10}])
        self.assertEqual(execute(self.target, "list_shots", scene=1), [])
        output = execute(self.target, "create_shots", scene=1, shots=[
            {"description": "last", "number": 9999}, {"description": "close", "number": 5}])
        self.assertEqual([x["number"] for x in output], [9999, 5])

    def test_concurrent_numbering(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [pool.submit(execute, self.target, "create_shot", scene=1, description=str(i))
                    for i in range(8)]
        self.assertEqual(sorted(job.result()["number"] for job in jobs), list(range(10, 81, 10)))

    def test_inbox_and_reviews(self):
        execute(self.target, "create_shot", scene=1, description="initial")
        with self.assertRaises(ValueError):
            execute(self.target, "import_take", scene=1, shot=10, media="../source.png")
        result = execute(self.target, "import_take", scene=1, shot=10, media=self.source().name,
                         model="Example", prompt="Wide shot")
        take_id = result["id"]
        self.assertEqual(execute(self.target, "get_prompt", take_id=take_id)["prompt"], "Wide shot")
        execute(self.target, "add_comment", take_id=take_id, body="Note")
        with closing(self.target.open()) as db:
            self.assertEqual(db.comments(take_id)[0]["body"], "Note")
        self.assertEqual(execute(self.target, "find_missing_media")["missing"], [])


@unittest.skipUnless(MCP, "Install requirements-mcp.txt for integration checks")
class McpTests(TempTests):
    def setUp(self):
        super().setUp()
        from shotrack.demo import prepare
        self.kit = self.root / "kit"
        prepare(self.kit)
        self.config = self.kit / "projects.json"

    def test_stdio_from_external_directory(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def run(writable):
            params = StdioServerParameters(
                command=sys.executable, cwd=str(self.root),
                env={k: os.environ[k] for k in ("TEMP", "TMP", "USERPROFILE", "APPDATA",
                                                 "LOCALAPPDATA", "HOME") if k in os.environ},
                args=["-B", TOOL, "mcp", "--config", str(self.config)] + (["--allow-write"] if writable else []))
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    available = (await session.list_tools()).tools
                    tools = {t.name for t in available}
                    reads = {t.name for t in available if t.annotations and t.annotations.readOnlyHint}
                    self.assertEqual(len(reads), 7)
                    self.assertNotIn("create_shot", reads)
                    self.assertEqual("create_shot" in tools, writable)
                    self.assertFalse(any("delete" in name for name in tools))
                    self.assertTrue((await session.call_tool("list_scenes", {"project": "unknown"})).isError)
                    if writable:
                        inserted = await session.call_tool("create_shots", {
                            "project": "demo", "scene": 1, "shots": [{"description": "Wide", "number": 25}]})
                        self.assertFalse(inserted.isError, inserted.content)
                        duplicate = await session.call_tool("create_shot", {
                            "project": "demo", "scene": 1, "description": "Wide", "number": 25})
                        self.assertTrue(duplicate.isError)
                    result = await session.call_tool("list_shots", {"project": "demo", "scene": 1})
                    self.assertEqual(len(result.content), 2 if writable else 1)
        for enabled in (False, True):
            asyncio.run(asyncio.wait_for(run(enabled), timeout=30))

    def test_explicit_project_permissions(self):
        cfg = json.loads(self.config.read_text())
        cfg["projects"]["other"] = {"root": "demo", "write": False}
        self.config.write_text(json.dumps(cfg))
        self.assertFalse(registry(self.config)["demo"].write)
        projects = registry(self.config, allow_write=True)
        self.assertTrue(projects["demo"].write)
        with self.assertRaises(PermissionError):
            execute(projects["other"], "create_shot", scene=1, description="No")

    def test_guest_address_check(self):
        from shotrack.server import build_server, protected_app
        token = (self.kit / "token.txt").read_text()
        server = build_server(registry(self.config), "192.168.250.1")
        app = protected_app(server, token, "192.168.250.42")
        replies = []

        async def send(reply):
            replies.append(reply)

        for address, headers in [
            ("192.168.250.99", [(b"authorization", ("Bearer " + token).encode())]),
            ("192.168.250.42", []),
        ]:
            replies.clear()
            asyncio.run(app({"type": "http", "client": (address, 12345),
                             "headers": headers}, None, send))
            self.assertEqual(replies[0]["status"], 401)

    def test_loopback_https_and_guest_script(self):
        import uvicorn
        from shotrack.server import build_server, protected_app
        from vm_client import Client
        host = "127.0.0.1"
        token = (self.kit / "token.txt").read_text()
        ca = self.kit / "guest" / "ca.pem"
        with socket.socket() as sock:
            sock.bind((host, 0))
            port = sock.getsockname()[1]
            mcp = build_server(registry(self.config), host, port)
            app = protected_app(mcp, token, host)
            server = uvicorn.Server(uvicorn.Config(
                app, host=host, port=port, ws="none", proxy_headers=False, access_log=False,
                log_level="error", ssl_certfile=str(self.kit / "server.pem"),
                ssl_keyfile=str(self.kit / "server.key")))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(.05)
                self.assertTrue(server.started)
                with self.assertRaisesRegex(ValueError, "401"):
                    Client("invalid", ca, host, port).check()
                output = io.StringIO()
                with redirect_stdout(output):
                    Client(token, ca, host, port).check()
                self.assertIn("Demo", output.getvalue())
                self.assertIn("integrity", output.getvalue())
                self.assertNotIn("create_shot", output.getvalue())
            finally:
                server.should_exit = True
                thread.join(10)
                self.assertFalse(thread.is_alive())
