"""Host-only allowlist for a single Hyper-V guest. Loading never contacts project drives."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from .service import Project
from .utils import project_path

MODES = {"off": "Aus", "read": "Nur lesen", "write": "Schreiben", "import": "Schreiben + Import"}
INBOX = "ShotRack-Inbox"


@dataclass(frozen=True)
class Entry:
    alias: str
    root: str
    mode: str = "read"

    @property
    def writable(self):
        return self.mode in ("write", "import")

    @property
    def guest_inbox(self):
        if self.mode == "import":
            return str(PureWindowsPath("S:/", INBOX, self.alias))
        return None


@dataclass
class Settings:
    guest_ip: str = "192.168.250.2"
    share: str = ""
    entries: list[Entry] = field(default_factory=list)

    def validate(self):
        if not isinstance(self.guest_ip, str) or not isinstance(self.share, str):
            raise ValueError("Ungültige Verbindungseinstellungen.")
        aliases, roots = set(), set()
        for item in self.entries:
            if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", item.alias)
                    or PureWindowsPath(item.alias).is_reserved()):
                raise ValueError("Alias mit 1–60 Buchstaben (A–Z, a–z), Ziffern, - oder _ wählen. "
                                 "Reservierte Windows-Namen sind gesperrt.")
            if item.alias.lower() in aliases or Path(item.root) in roots:
                raise ValueError("Alias oder Projektordner bereits in der Liste.")
            if item.mode not in MODES or not Path(item.root).is_absolute():
                raise ValueError("Ungültiger Projektpfad oder Zugriff.")
            aliases.add(item.alias.lower())
            roots.add(Path(item.root))

    @classmethod
    def load(cls, path: Path):
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        items = [Entry(**item) for item in data.pop("entries")]
        settings = cls(entries=items, **data)
        settings.validate()
        return settings

    def save(self, path: Path):
        self.validate()
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as stream:
            stream.write(json.dumps(asdict(self), ensure_ascii=False, indent=2).encode("utf-8"))
            stream.close()
            Path(stream.name).replace(path)

    def projects(self) -> dict[str, Project]:
        self.validate()
        active = [item for item in self.entries if item.mode != "off"]
        if not active:
            raise ValueError("Mindestens ein Projekt aktivieren.")
        share = None
        if any(item.mode == "import" for item in active):
            folder = Path(self.share)
            if not folder.is_absolute() or not folder.is_dir() or folder.parent == folder:
                raise ValueError("Den bestehenden Hostordner für S: auswählen.")
            share = folder.resolve(strict=True)
        roots = {}
        for item in active:
            try:
                root = check_project(Path(item.root), item.writable)
            except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
                raise ValueError(f"{item.alias} – Projekt prüfen oder auf „Aus“ stellen.\n{exc}") from exc
            if root != Path(item.root):
                raise ValueError(f"{item.alias} – Zielordner geändert. Den Eintrag erneut hinzufügen.")
            if share and (root.is_relative_to(share) or share.is_relative_to(root)):
                raise ValueError("Freigabe und Projektordner müssen getrennt sein.")
            roots[item.alias] = root

        result = {}
        for item in active:
            inbox = None
            if item.mode == "import":
                inbox = project_path(share, f"{INBOX}/{item.alias}")
                inbox.mkdir(parents=True, exist_ok=True)
                if inbox.resolve(strict=True) != inbox:
                    raise ValueError("Umgeleiteter Importordner.")
            result[item.alias] = Project(roots[item.alias], item.writable, inbox, item.guest_inbox)
        return result


def check_project(folder: Path, writable=False) -> Path:
    root = folder.resolve(strict=True)
    with closing(Project(root).open()) as db:
        if writable:
            if db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal":
                raise ValueError("Schreibzugriff im WAL-Modus ist für NAS-Projekte gesperrt.")
            work = project_path(root, ".shotrack-work")
            if work.exists() and any(work.iterdir()):
                raise ValueError("Offene Dateivorgänge zuerst über diagnose prüfen.")
    return root
