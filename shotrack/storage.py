"""Changes to managed files, with compensation if a move or SQL commit fails."""
from __future__ import annotations

import json
import os
import shutil
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .db import Database, Take
from .utils import project_path


def managed(root: Path, path: Path) -> Path:
    relative = path.absolute().relative_to(root.resolve())
    if not relative.parts or relative.parts[0] not in {
        "media", "thumbnails", "exports", "bin", ".shotrack-work"
    }:
        raise ValueError("Not a managed path")
    return project_path(root, relative.as_posix())


def take_paths(root: Path, take: Take, *, required: bool = True):
    result = []
    for name, folder in [(take.media_path, "media"), (take.sidecar_path, "media"),
                         (take.thumbnail_path, "thumbnails")]:
        if not name:
            if not result:
                raise ValueError("Missing media path")
            result.append(None)
            continue
        path = project_path(root, name)
        expected = "bin" if take.is_binned else folder
        if not path.is_relative_to(root.resolve() / expected):
            raise ValueError("Unexpected take location")
        if required and not path.is_file():
            raise FileNotFoundError(f"Missing file: {name}")
        result.append(path)
    return result


class Changes:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.stage = managed(root, self.root / ".shotrack-work" / uuid4().hex)
        self.stage.mkdir(parents=True)
        self.log = self.stage / "operations.jsonl"
        self.undo = []
        self.prune = set()

    def temporary(self, suffix=""):
        return self.stage / (uuid4().hex + suffix)

    def move(self, src: Path, dst: Path):
        src, dst = managed(self.root, src), managed(self.root, dst)
        if src == dst:
            return
        if not src.is_file():
            raise FileNotFoundError(src)
        if dst.exists():
            raise FileExistsError(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps([p.relative_to(self.root).as_posix() for p in (src, dst)]) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        src.rename(dst)
        self.undo.append((src, dst))
        self.prune.add(src.parent)

    def discard(self, path: Path):
        self.move(path, self.temporary(path.suffix))

    def copy(self, source: Path, destination: Path, *, overwrite=False):
        temp = self.temporary(destination.suffix)
        shutil.copy2(source, temp)
        if overwrite and destination.exists():
            self.discard(destination)
        self.move(temp, destination)

    def rollback(self):
        while self.undo:
            src, dst = self.undo[-1]
            if src.exists():
                raise FileExistsError(src)
            dst.rename(src)
            self.undo.pop()

    def clean(self):
        # Only files in this operation's private, freshly allocated directory.
        for path in self.stage.iterdir():
            if path != self.log:
                path.unlink()
        self.log.unlink(missing_ok=True)
        self.stage.rmdir()
        for folder in self.prune | {self.stage.parent}:
            while folder != self.root and folder.is_relative_to(self.root):
                if folder.parent == self.root and folder.name != ".shotrack-work":
                    break
                try:
                    folder.rmdir()
                except OSError:
                    break
                folder = folder.parent


@contextmanager
def file_change(db: Database, root: Path):
    if db.db_path.parent != root.resolve() or db.conn.in_transaction:
        raise ValueError("File changes need their own transaction in the selected project")
    change = None
    try:
        with db.atomic():
            change = Changes(root)
            try:
                yield change
            except BaseException:
                # Restore while the writer lock is still held.
                change.rollback()
                change.undo.clear()
                raise
    except BaseException:
        if change:
            if change.undo:
                # Commit failure. Keep the staging area if compensation failed.
                change.rollback()
            change.clean()
        raise
    else:
        try:
            change.clean()
        except OSError as exc:
            raise OSError("Database committed. Check .shotrack-work before retrying.") from exc
