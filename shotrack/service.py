"""Headless project commands. No GUI startup or last-project state."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

from .db import Database
from .media import export_report, import_take
from .outbox import Outbox
from .storage import take_paths
from .utils import project_path

READ = ("list_scenes", "list_shots", "list_takes", "get_prompt",
        "find_missing_media", "diagnose")
WRITE = ("create_shot", "create_shots", "add_comment", "import_take", "export_approved")


@dataclass(frozen=True)
class Project:
    root: Path
    write: bool = False
    inbox: Path | None = None
    guest_inbox: str | None = None
    metadata: bool = True
    previews: bool = False
    outbox: Outbox | None = None
    allow_import: bool | None = None

    @property
    def can_import(self):
        # Older CLI and demo configurations opt in with a writable inbox.
        allowed = self.write if self.allow_import is None else self.allow_import
        return self.inbox is not None and allowed

    def open(self, write=False, *, importing=False):
        if write and not (self.can_import if importing else self.write):
            raise PermissionError("Operation not permitted for this project")
        path = project_path(self.root, "project.db")
        return Database(path, readonly=not write, existing=True)


def registry(config: Path, *, allow_write=False) -> dict[str, Project]:
    config = config.resolve(strict=True)
    data = json.loads(config.read_text(encoding="utf-8-sig"))
    entries = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(entries, dict) or not entries:
        raise ValueError("Expected projects object")
    result = {}
    for alias, item in entries.items():
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", alias) or not isinstance(item, dict):
            raise ValueError("Invalid project entry")
        root = (config.parent / item["root"]).resolve(strict=True)
        writable = allow_write and item.get("write") is True
        inbox = None
        if writable and item.get("inbox"):
            inbox = (config.parent / item["inbox"]).resolve(strict=True)
            if not inbox.is_dir() or root.is_relative_to(inbox):
                raise ValueError("Use a dedicated import inbox")
        project = Project(root, writable, inbox)
        with closing(project.open()):
            result[alias] = project
    return result


def _scene(db, number):
    row = db.conn.execute("SELECT id FROM scenes WHERE number=?", (number,)).fetchone()
    if not row:
        raise ValueError("Scene not found")
    return db.scene(row[0])


def _shot(db, scene, number):
    row = db.conn.execute("SELECT id FROM shots WHERE scene_id=? AND number=?",
                          (scene.id, number)).fetchone()
    if not row:
        raise ValueError("Shot not found")
    return db.shot(row[0])


def _check(db, root, full):
    missing, invalid = [], []
    for take in db.project_takes(True):
        try:
            for path in take_paths(root, take, required=False):
                if path and not path.is_file():
                    missing.append({"take_id": take.id, "path": path.relative_to(root).as_posix()})
        except (ValueError, OSError):
            invalid.append(take.id)
    result = {"missing": missing, "invalid_take_ids": invalid}
    if full:
        work = project_path(root, ".shotrack-work")
        result.update(
            integrity=[row[0] for row in db.conn.execute("PRAGMA integrity_check")],
            foreign_key_errors=[list(row) for row in db.conn.execute("PRAGMA foreign_key_check")],
            scene_digits=db.scene_digits,
            pending_changes=sorted(p.name for p in work.iterdir()) if work.exists() else [],
        )
    return result


def _read(db, root, action, args):
    if action == "list_scenes":
        return [asdict(scene) for scene in db.scenes()]
    if action in ("find_missing_media", "diagnose"):
        return _check(db, root, action == "diagnose")
    if action == "get_prompt":
        t = db.take(args["take_id"])
        return {"id": t.id, "model": t.model, "prompt": t.prompt}
    scene = _scene(db, args["scene"])
    if action == "list_shots":
        return [asdict(shot) for shot in db.shots_for_scene(scene.id)]
    shot = _shot(db, scene, args["shot"])
    return [asdict(take) for take in db.takes_for_shot(shot.id)]


def _create(db, scene_number, entries):
    if not isinstance(entries, list) or not 1 <= len(entries) <= 500:
        raise ValueError("Pass between 1 and 500 shots")
    created = []
    with db.atomic():
        scene = _scene(db, scene_number)
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) - {"description", "number"}:
                raise ValueError("Expected description and optional number")
            text = entry.get("description")
            if not isinstance(text, str) or not text.strip() or len(text) > 160:
                raise ValueError("Shot description must be 1–160 characters")
            shot = db.create_shot(scene.id, entry.get("number"), text)
            created.append({"scene": scene.number, **asdict(shot)})
    return created


def execute(project: Project, action: str, **args):
    if action not in READ + WRITE:
        raise ValueError("Unknown command")
    if action in READ and not project.metadata:
        raise PermissionError("Metadata not shared")
    with closing(project.open(action in WRITE, importing=action == "import_take")) as db:
        root = project.root
        if action in READ:
            db.conn.execute("BEGIN")
            return _read(db, root, action, args)
        if action in ("create_shot", "create_shots"):
            if action == "create_shots":
                return _create(db, args["scene"], args["shots"])
            return _create(db, args["scene"], [{"description": args["description"],
                                                "number": args.get("number")}])[0]
        if action == "add_comment":
            body = args["body"].strip()
            if not body or len(body) > 16000:
                raise ValueError("Invalid comment length")
            with db.atomic():
                take = db.take(args["take_id"])
                if take.is_binned:
                    raise ValueError("Take is in bin")
                db.add_comment(take.id, body)
            return {"take_id": take.id, "added": True}
        if action == "import_take":
            names = [args["media"]]
            if args.get("workflow"):
                names.append(args["workflow"])
            # The guest can replace directories in a writable share after startup.
            if project.inbox.resolve(strict=True) != project.inbox.absolute():
                raise ValueError("Import inbox changed. Check the host.")
            paths = [project_path(project.inbox, name) for name in names]
            if not all(p and p.is_file() for p in paths):
                raise ValueError("Inbox file not found")
            scene = _scene(db, args["scene"])
            shot = _shot(db, scene, args["shot"])
            take = import_take(db, root, shot, scene.number, paths,
                               args.get("model", ""), args.get("prompt", ""))
            return asdict(take) if project.metadata else {"id": take.id}
        if args.get("mode", "rename") not in {"rename", "skip"}:
            raise ValueError("Choose rename or skip")
        report = asdict(export_report(db, root, args.get("mode", "rename")))
        return report if project.metadata else {key: len(rows) for key, rows in report.items()}
