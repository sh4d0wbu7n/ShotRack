"""Host-only allowlist for a single Hyper-V guest. Loading never contacts project drives."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path, PureWindowsPath
from tempfile import NamedTemporaryFile

from .outbox import Outbox
from .service import Project
from .utils import project_path

INBOX = "ShotRack-Inbox"
RETENTION = {1: "1 Minute (Test)", 60: "1 Stunde", 1440: "24 Stunden", 10080: "7 Tage"}


@dataclass(frozen=True)
class Entry:
    alias: str
    root: str
    enabled: bool = True
    metadata: bool = True
    previews: bool = False
    originals: bool = False
    edit: bool = False
    imports: bool = False

    @classmethod
    def load(cls, data):
        # Preserve every existing grant without enabling new access to assets.
        if "mode" not in data:
            return cls(**data)
        mode = data.pop("mode")
        if mode not in ("off", "read", "write", "import"):
            raise ValueError("Unbekannte Berechtigung.")
        return cls(**data, enabled=mode != "off", edit=mode in ("write", "import"),
                   imports=mode == "import")

    @property
    def active(self):
        return self.enabled and any((self.metadata, self.previews, self.originals, self.edit, self.imports))

    @property
    def writable(self):
        return self.active and (self.edit or self.imports)

    @property
    def guest_inbox(self):
        if self.active and self.imports:
            return str(PureWindowsPath("S:/", INBOX, self.alias))
        return None


@dataclass
class Settings:
    guest_ip: str = "192.168.250.2"
    share: str = ""
    entries: list[Entry] = field(default_factory=list)
    retention_minutes: int = 1440

    def validate(self):
        if not isinstance(self.guest_ip, str) or not isinstance(self.share, str):
            raise ValueError("Ungültige Verbindungseinstellungen.")
        if type(self.retention_minutes) is not int or self.retention_minutes not in RETENTION:
            raise ValueError("Ungültige Aufbewahrungszeit.")
        aliases, roots = set(), set()
        for item in self.entries:
            if (not re.fullmatch(r"[a-zA-Z0-9_-]{1,60}", item.alias)
                    or PureWindowsPath(item.alias).is_reserved()):
                raise ValueError("Alias mit 1–60 Buchstaben (A–Z, a–z), Ziffern, - oder _ wählen. "
                                 "Reservierte Windows-Namen sind gesperrt.")
            if item.alias.lower() in aliases or Path(item.root) in roots:
                raise ValueError("Alias oder Projektordner bereits in der Liste.")
            flags = (item.enabled, item.metadata, item.previews, item.originals, item.edit, item.imports)
            if not all(type(flag) is bool for flag in flags) or not Path(item.root).is_absolute():
                raise ValueError("Ungültiger Projektpfad oder Zugriff.")
            aliases.add(item.alias.lower())
            roots.add(Path(item.root))

    @classmethod
    def load(cls, path: Path):
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        items = [Entry.load(item) for item in data.pop("entries")]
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

    def projects(self, ledger: Path | None = None) -> dict[str, Project]:
        self.validate()
        active = [item for item in self.entries if item.active]
        if not active:
            raise ValueError("Mindestens ein Projekt aktivieren.")
        share = None
        if any(item.imports or item.originals for item in active):
            folder = Path(self.share)
            if not folder.is_absolute() or not folder.is_dir() or folder.parent == folder:
                raise ValueError("Den bestehenden Hostordner für S: auswählen.")
            share = folder.resolve(strict=True)
            if ledger and (ledger.resolve().is_relative_to(share) or share.is_relative_to(ledger.parent.resolve())):
                raise ValueError("Private Serverdaten außerhalb der VM-Freigabe speichern.")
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
            if item.imports:
                inbox = project_path(share, f"{INBOX}/{item.alias}")
                inbox.mkdir(parents=True, exist_ok=True)
                if inbox.resolve(strict=True) != inbox:
                    raise ValueError("Umgeleiteter Importordner.")
            outbox = None
            if item.originals:
                if ledger is None:
                    raise ValueError("Privates Outbox-Protokoll fehlt.")
                outbox = Outbox(ledger, share, item.alias, self.retention_minutes)
                outbox.directory()
            result[item.alias] = Project(
                roots[item.alias], write=item.edit, inbox=inbox, guest_inbox=item.guest_inbox,
                metadata=item.metadata, previews=item.previews, outbox=outbox, allow_import=item.imports)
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
