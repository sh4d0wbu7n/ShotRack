"""Temporary guest copies with private, persistent ownership records."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from .utils import project_path

OUTBOX = "ShotRack-Outbox"
LEDGER = "outbox.db"


def _identity(info):
    # The creation time is stable on Windows even while a file is being copied.
    return json.dumps([info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)])


def _stamp(info):
    return json.dumps([info.st_size, info.st_mtime_ns])


def _folder(share, alias):
    if (share.resolve(strict=True) != share or not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", alias)
            or PureWindowsPath(alias).is_reserved()):
        raise ValueError("Invalid outbox location")
    return project_path(share, f"{OUTBOX}/{alias}")


def _remove_owned(path, identity, stamp):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and _identity(info) == identity
            and (stamp is None or _stamp(info) == stamp)):
        path.unlink()


def cleanup(ledger: Path, *, recover=False, now=None) -> int:
    """Expire only recorded, unchanged files. Retry locked/offline paths later."""
    if not ledger.is_file():
        return 0
    waiting = 0
    with closing(sqlite3.connect(ledger, timeout=2, isolation_level=None)) as db:
        if recover:
            # Only startup may reclaim interrupted transfers. Keep locked ones
            # eligible for the regular timer without touching live transfers.
            db.execute("UPDATE deliveries SET expires=0 WHERE expires IS NULL")
        rows = db.execute(
            "SELECT name, share, alias, identity, stamp FROM deliveries WHERE expires <= ?",
            (time.time() if now is None else now,)).fetchall()
        for name, share, alias, identity, stamp in rows:
            if not re.fullmatch(r"take_[0-9]+_(media|workflow|frame)_[0-9a-f]{32}\.[a-z0-9]{2,5}", name):
                continue
            try:
                folder = _folder(Path(share), alias)
                if stamp is not None:
                    _remove_owned(folder / name, identity, stamp)
                _remove_owned(folder / (name + ".part"), identity, stamp)
            except (OSError, RuntimeError, ValueError):
                waiting += 1
                continue
            db.execute("DELETE FROM deliveries WHERE name=?", (name,))
    return waiting


@dataclass(frozen=True)
class Outbox:
    ledger: Path
    share: Path
    alias: str
    minutes: int

    @property
    def guest(self):
        return PureWindowsPath("S:/", OUTBOX, self.alias)

    def directory(self):
        folder = _folder(self.share, self.alias)
        folder.mkdir(parents=True, exist_ok=True)
        if folder.resolve(strict=True) != folder:
            raise ValueError("Invalid outbox directory")
        return folder

    def publish(self, source: Path, take_id: int, kind: str) -> dict:
        folder = self.directory()
        name = f"take_{take_id}_{kind}_{uuid4().hex}{source.suffix.lower()}"
        partial = folder / (name + ".part")
        target = folder / name
        digest = hashlib.sha256()
        with closing(sqlite3.connect(self.ledger, isolation_level=None)) as db:
            db.execute("CREATE TABLE IF NOT EXISTS deliveries (name TEXT PRIMARY KEY, "
                       "share TEXT, alias TEXT, identity TEXT, stamp TEXT, expires REAL)")
            identity = None
            try:
                with source.open("rb") as src, partial.open("xb") as dst:
                    identity = _identity(os.fstat(dst.fileno()))
                    db.execute("INSERT INTO deliveries VALUES(?,?,?,?,NULL,NULL)",
                               (name, str(self.share), self.alias, identity))
                    before = os.fstat(src.fileno())
                    while block := src.read(1024 * 1024):
                        dst.write(block)
                        digest.update(block)
                    if _stamp(os.fstat(src.fileno())) != _stamp(before):
                        raise ValueError("Source changed during delivery")
                if _folder(self.share, self.alias) != folder:
                    raise ValueError("Outbox location changed")
                info = partial.lstat()
                if (_identity(info) != identity or info.st_size != before.st_size
                        or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                    raise ValueError("Delivery changed during transfer")
                expires = time.time() + self.minutes * 60
                db.execute("UPDATE deliveries SET stamp=?, expires=? WHERE name=?",
                           (_stamp(info), expires, name))
                partial.rename(target)
            except BaseException:
                if identity is not None:
                    _remove_owned(_folder(self.share, self.alias) / partial.name, identity, None)
                    db.execute("DELETE FROM deliveries WHERE name=?", (name,))
                raise
        return {"take_id": take_id, "kind": kind, "guest_path": str(self.guest / name),
                "bytes": info.st_size, "sha256": digest.hexdigest(),
                "expires_at": datetime.fromtimestamp(expires, timezone.utc).isoformat(timespec="seconds")}
