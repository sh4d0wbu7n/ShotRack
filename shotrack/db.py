from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePath, PureWindowsPath
from typing import Iterable
from urllib.parse import quote


STATUSES = [
    "New",
    "In Progress",
    "Needs Fix",
    "Ready to Edit",
    "Approved",
    "Rejected",
    "Archived",
]


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass(frozen=True)
class Scene:
    id: int
    number: int
    description: str


@dataclass(frozen=True)
class Shot:
    id: int
    scene_id: int
    number: int
    description: str


@dataclass(frozen=True)
class Take:
    id: int
    shot_id: int
    take_number: int
    media_type: str
    original_name: str
    media_path: str
    sidecar_path: str | None
    thumbnail_path: str | None
    stars: int
    status: str
    is_binned: int
    exported_at: str | None
    created_at: str
    model: str
    prompt: str


@dataclass(frozen=True)
class CanvasPlacement:
    id: int
    take_id: int
    x: float
    y: float
    width: float
    height: float


def sqlite_uri(path: PurePath, mode: str) -> str:
    # A mapped drive may resolve to a UNC path. SQLite normally rejects
    # file://server/share, so encode the native path without a URI authority.
    if isinstance(path, PureWindowsPath) and path.drive.startswith("\\\\"):
        return "file:" + quote(str(path), safe="") + "?mode=" + mode
    return path.as_uri() + "?mode=" + mode


class Database:
    def __init__(self, db_path: Path, *, readonly: bool = False, existing: bool = False) -> None:
        self.db_path = db_path.resolve()
        self.readonly = readonly
        is_new = not self.db_path.exists()
        if (existing or readonly) and is_new:
            raise FileNotFoundError("No project.db in the selected folder")
        mode = "ro" if readonly else ("rwc" if is_new else "rw")
        self.conn = sqlite3.connect(sqlite_uri(self.db_path, mode), uri=True,
                                    isolation_level=None, timeout=3)
        self.conn.row_factory = sqlite3.Row
        try:
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.execute("PRAGMA trusted_schema = OFF")
            if readonly:
                self.conn.execute("PRAGMA query_only = ON")
            if not is_new:
                self.validate_schema()
            if not readonly:
                self.migrate()
            tables = self.tables()
            row = self.conn.execute(
                "SELECT value FROM project_settings WHERE key = 'scene_digits'"
            ).fetchone() if "project_settings" in tables else None
            self.scene_digits = int(row[0]) if row else (4 if is_new else 3)
            if self.scene_digits not in (3, 4):
                raise ValueError("Invalid scene format")
            if not readonly and not row:
                self.conn.execute(
                    "INSERT OR IGNORE INTO project_settings VALUES ('scene_digits', ?)",
                    (str(self.scene_digits),),
                )
        except BaseException:
            self.close()
            raise

    def tables(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def validate_schema(self) -> None:
        core = {
            "scenes": {"id", "number"},
            "shots": {"id", "scene_id", "number", "description"},
            "takes": set(Take.__annotations__) - {"model", "prompt"},
        }
        tables = self.tables()
        for name, required in core.items():
            columns = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({name})")}
            if name not in tables or not required <= columns:
                raise ValueError("Unrecognized ShotRack database")
        if self.readonly and not {"model", "prompt"} <= columns:
            raise ValueError("Legacy project needs a desktop upgrade before read-only access")

    @contextmanager
    def atomic(self):
        if self.readonly:
            raise PermissionError("Read-only project")
        if self.conn.in_transaction:
            yield
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    @property
    def data_version(self) -> int:
        return self.conn.execute("PRAGMA data_version").fetchone()[0]

    def close(self) -> None:
        self.conn.close()

    def migrate(self) -> None:
        schema = """
            CREATE TABLE IF NOT EXISTS project_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scenes (
                id INTEGER PRIMARY KEY,
                number INTEGER NOT NULL UNIQUE,
                description TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS shots (
                id INTEGER PRIMARY KEY,
                scene_id INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
                number INTEGER NOT NULL,
                description TEXT NOT NULL,
                UNIQUE(scene_id, number)
            );

            CREATE TABLE IF NOT EXISTS takes (
                id INTEGER PRIMARY KEY,
                shot_id INTEGER NOT NULL REFERENCES shots(id) ON DELETE CASCADE,
                take_number INTEGER NOT NULL,
                media_type TEXT NOT NULL,
                original_name TEXT NOT NULL,
                media_path TEXT NOT NULL,
                sidecar_path TEXT,
                thumbnail_path TEXT,
                stars INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'New',
                is_binned INTEGER NOT NULL DEFAULT 0,
                exported_at TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(shot_id, take_number)
            );

            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY,
                take_id INTEGER NOT NULL REFERENCES takes(id) ON DELETE CASCADE,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS canvas_items (
                id INTEGER PRIMARY KEY,
                take_id INTEGER NOT NULL REFERENCES takes(id) ON DELETE CASCADE,
                x REAL NOT NULL DEFAULT 0,
                y REAL NOT NULL DEFAULT 0,
                width REAL NOT NULL DEFAULT 240,
                height REAL NOT NULL DEFAULT 135,
                UNIQUE(take_id)
            );

            CREATE TABLE IF NOT EXISTS pureref_items (
                take_id INTEGER PRIMARY KEY REFERENCES takes(id) ON DELETE CASCADE,
                added_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS comments_by_take ON comments(take_id, created_at);
            """
        statements = [sql for sql in schema.split(";") if sql.strip()]
        required = {"project_settings", "scenes", "shots", "takes", "comments",
                    "canvas_items", "pureref_items", "comments_by_take"}
        present = {row[0] for row in self.conn.execute("SELECT name FROM sqlite_master")}
        if required <= present:
            return
        with self.atomic():
            for sql in statements:
                self.conn.execute(sql)
            self.ensure_column("scenes", "description", "TEXT NOT NULL DEFAULT ''")
            self.ensure_column("takes", "model", "TEXT NOT NULL DEFAULT ''")
            self.ensure_column("takes", "prompt", "TEXT NOT NULL DEFAULT ''")

    def ensure_column(self, table: str, column: str, definition: str) -> None:
        rows = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        if column not in {row["name"] for row in rows}:
            self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def scenes(self) -> list[Scene]:
        rows = self.conn.execute("SELECT * FROM scenes ORDER BY number").fetchall()
        return [Scene(**dict(row)) for row in rows]

    def scene_tree(self):
        shots = {}
        for row in self.conn.execute("SELECT * FROM shots ORDER BY scene_id, number"):
            shots.setdefault(row["scene_id"], []).append(Shot(**dict(row)))
        return [(scene, shots.get(scene.id, [])) for scene in self.scenes()]

    def shots_for_scene(self, scene_id: int) -> list[Shot]:
        rows = self.conn.execute(
            "SELECT * FROM shots WHERE scene_id = ? ORDER BY number", (scene_id,)
        ).fetchall()
        return [Shot(**dict(row)) for row in rows]

    def shot(self, shot_id: int) -> Shot:
        row = self.conn.execute("SELECT * FROM shots WHERE id = ?", (shot_id,)).fetchone()
        if not row:
            raise ValueError("Shot not found")
        return Shot(**dict(row))

    def scene(self, scene_id: int) -> Scene:
        row = self.conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
        if not row:
            raise ValueError("Scene not found")
        return Scene(**dict(row))

    def create_scene(self) -> Scene:
        with self.atomic():
            number = self.conn.execute("SELECT COALESCE(MAX(number), 0)+1 FROM scenes").fetchone()[0]
            if number > 9999:
                raise ValueError("Automatic scene numbering exceeds SC9999.")
            cur = self.conn.execute("INSERT INTO scenes(number) VALUES (?)", (number,))
            return Scene(cur.lastrowid, number, "")

    def create_shot(self, scene_id: int, number: int | None = None,
                    description: str = "untitled") -> Shot:
        with self.atomic():
            if not self.conn.execute("SELECT 1 FROM scenes WHERE id=?", (scene_id,)).fetchone():
                raise ValueError("Scene not found")
            if number is None:
                number = self.conn.execute(
                    "SELECT COALESCE(MAX(number), 0)+10 FROM shots WHERE scene_id=?", (scene_id,)
                ).fetchone()[0]
            if type(number) is not int or not 1 <= number <= 9999:
                raise ValueError("Shot number must be between 1 and 9999.")
            description = description.strip() or "untitled"
            cur = self.conn.execute(
                "INSERT INTO shots(scene_id, number, description) VALUES (?, ?, ?)",
                (scene_id, number, description),
            )
            return Shot(cur.lastrowid, scene_id, number, description)

    def update_scene_number(self, scene_id: int, number: int) -> None:
        self.conn.execute("UPDATE scenes SET number = ? WHERE id = ?", (number, scene_id))

    def update_scene(self, scene_id: int, number: int, description: str) -> None:
        self.conn.execute(
            "UPDATE scenes SET number = ?, description = ? WHERE id = ?",
            (number, description, scene_id),
        )

    def update_shot(self, shot_id: int, number: int, description: str) -> None:
        self.conn.execute(
            "UPDATE shots SET number = ?, description = ? WHERE id = ?",
            (number, description, shot_id),
        )

    def update_scene_and_shot(
        self, scene_id: int, number: int, description: str,
        shot_id: int | None, shot_number: int, shot_description: str,
    ) -> None:
        # A duplicate shot number must not partially commit a scene rename.
        if not 1 <= number <= 9999 or (shot_id is not None and not 1 <= shot_number <= 9999):
            raise ValueError("Invalid number")
        with self.atomic():
            self.conn.execute(
                "UPDATE scenes SET number = ?, description = ? WHERE id = ?",
                (number, description, scene_id),
            )
            if shot_id is not None:
                changed = self.conn.execute(
                    "UPDATE shots SET number = ?, description = ? WHERE id = ? AND scene_id = ?",
                    (shot_number, shot_description, shot_id, scene_id),
                )

                if not changed.rowcount:
                    raise ValueError("Shot no longer belongs to the scene")

    def next_take_number(self, shot_id: int) -> int:
        return (
            self.conn.execute(
                "SELECT COALESCE(MAX(take_number), 0) + 1 FROM takes WHERE shot_id = ?",
                (shot_id,),
            ).fetchone()[0]
        )

    def create_take(
        self,
        shot_id: int,
        take_number: int,
        media_type: str,
        original_name: str,
        media_path: str,
        sidecar_path: str | None,
        thumbnail_path: str | None,
        model: str = "",
        prompt: str = "",
    ) -> Take:
        cur = self.conn.execute(
            """
            INSERT INTO takes(
                shot_id, take_number, media_type, original_name, media_path,
                sidecar_path, thumbnail_path, created_at, model, prompt
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                shot_id,
                take_number,
                media_type,
                original_name,
                media_path,
                sidecar_path,
                thumbnail_path,
                now_iso(),
                model,
                prompt,
            ),
        )
        return self.take(cur.lastrowid)

    def takes_for_shot(self, shot_id: int, include_binned: bool = False) -> list[Take]:
        if include_binned:
            rows = self.conn.execute(
                "SELECT * FROM takes WHERE shot_id = ? ORDER BY take_number", (shot_id,)
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM takes WHERE shot_id = ? AND is_binned = 0 ORDER BY take_number",
                (shot_id,),
            ).fetchall()
        return [Take(**dict(row)) for row in rows]

    def binned_takes(self) -> list[Take]:
        rows = self.conn.execute(
            "SELECT * FROM takes WHERE is_binned = 1 ORDER BY created_at DESC"
        ).fetchall()
        return [Take(**dict(row)) for row in rows]

    def takes_for_scene(self, scene_id: int, include_binned: bool = False) -> list[Take]:
        binned_clause = "" if include_binned else "AND takes.is_binned = 0"
        rows = self.conn.execute(
            f"""
            SELECT takes.*
            FROM takes
            JOIN shots ON shots.id = takes.shot_id
            WHERE shots.scene_id = ? {binned_clause}
            ORDER BY shots.number, takes.take_number
            """,
            (scene_id,),
        ).fetchall()
        return [Take(**dict(row)) for row in rows]

    def project_takes(self, include_binned: bool = False) -> list[Take]:
        binned_clause = "" if include_binned else "WHERE takes.is_binned = 0"
        rows = self.conn.execute(
            f"""
            SELECT takes.*
            FROM takes
            JOIN shots ON shots.id = takes.shot_id
            JOIN scenes ON scenes.id = shots.scene_id
            {binned_clause}
            ORDER BY scenes.number, shots.number, takes.take_number
            """
        ).fetchall()
        return [Take(**dict(row)) for row in rows]

    def take(self, take_id: int) -> Take:
        row = self.conn.execute("SELECT * FROM takes WHERE id = ?", (take_id,)).fetchone()
        if not row:
            raise ValueError("Take not found")
        return Take(**dict(row))

    def change_review(self, take_id, field, value, expected):
        if field not in {"stars", "status"}:
            raise ValueError("Invalid review field")
        if (field == "stars" and value not in range(6)) or (field == "status" and value not in STATUSES):
            raise ValueError("Invalid review value")
        changed = self.conn.execute(
            f"UPDATE takes SET {field}=? WHERE id=? AND {field}=? AND is_binned=0",
            (value, take_id, expected),
        )
        if not changed.rowcount:
            raise ValueError("Review updated elsewhere. Refresh and retry.")

    def change_generation(self, expected, model, prompt=None):
        with self.atomic():
            take = self.take(expected.id)
            if take.model != expected.model or (prompt is not None and expected.prompt != take.prompt):
                raise ValueError("Generation info updated elsewhere. Refresh and retry.")
            self.update_take_generation(take.id, model, take.prompt if prompt is None else prompt)

    def update_take_review(self, take_id: int, stars: int, status: str) -> None:
        self.conn.execute(
            "UPDATE takes SET stars = ?, status = ? WHERE id = ?",
            (stars, status, take_id),
        )

    def update_take_generation(self, take_id: int, model: str, prompt: str) -> None:
        self.conn.execute(
            "UPDATE takes SET model = ?, prompt = ? WHERE id = ?",
            (model, prompt, take_id),
        )

    def update_take_paths(
        self,
        take_id: int,
        media_path: str,
        sidecar_path: str | None,
        thumbnail_path: str | None,
    ) -> None:
        self.conn.execute(
            """
            UPDATE takes
            SET media_path = ?, sidecar_path = ?, thumbnail_path = ?
            WHERE id = ?
            """,
            (media_path, sidecar_path, thumbnail_path, take_id),
        )

    def delete_take(self, take_id: int) -> None:
        self.conn.execute("DELETE FROM takes WHERE id = ?", (take_id,))

    def delete_shot(self, shot_id: int) -> None:
        self.conn.execute("DELETE FROM shots WHERE id = ?", (shot_id,))

    def delete_scene(self, scene_id: int) -> None:
        self.conn.execute("DELETE FROM scenes WHERE id = ?", (scene_id,))

    def set_binned(self, take_id: int, is_binned: bool) -> None:
        self.conn.execute(
            "UPDATE takes SET is_binned = ? WHERE id = ?", (1 if is_binned else 0, take_id)
        )

    def set_exported(self, take_ids: Iterable[int]) -> None:
        timestamp = now_iso()
        self.conn.executemany(
            "UPDATE takes SET exported_at = ? WHERE id = ?",
            [(timestamp, take_id) for take_id in take_ids],
        )

    def approved_takes(self) -> list[Take]:
        rows = self.conn.execute(
            "SELECT * FROM takes WHERE status = 'Approved' AND is_binned = 0 ORDER BY id"
        ).fetchall()
        return [Take(**dict(row)) for row in rows]

    def comments(self, take_id: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM comments WHERE take_id = ? ORDER BY created_at, id", (take_id,)
        ).fetchall()

    def shot_counts(self, shot_id: int) -> dict[int, int]:
        return dict(self.conn.execute(
            "SELECT c.take_id, count(*) FROM takes t JOIN comments c ON c.take_id=t.id "
            "WHERE t.shot_id=? AND t.is_binned=0 GROUP BY c.take_id", (shot_id,)
        ))

    def assets(self):
        return self.conn.execute(
            "SELECT t.id, t.take_number, t.thumbnail_path, t.media_type, "
            "s.number AS scene, sh.number AS shot FROM takes t "
            "JOIN shots sh ON sh.id=t.shot_id JOIN scenes s ON s.id=sh.scene_id "
            "WHERE t.is_binned=0 ORDER BY s.number, sh.number, t.take_number"
        )

    def comment_count(self, take_id: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM comments WHERE take_id = ?", (take_id,)
        ).fetchone()[0]

    def add_comment(self, take_id: int, body: str) -> None:
        self.conn.execute(
            "INSERT INTO comments(take_id, body, created_at) VALUES (?, ?, ?)",
            (take_id, body, now_iso()),
        )

    def pureref_item_ids(self) -> set[int]:
        rows = self.conn.execute("SELECT take_id FROM pureref_items").fetchall()
        return {int(row["take_id"]) for row in rows}

    def mark_pureref_items(self, take_ids: Iterable[int]) -> None:
        timestamp = now_iso()
        self.conn.executemany(
            "INSERT OR REPLACE INTO pureref_items(take_id, added_at) VALUES (?, ?)",
            [(take_id, timestamp) for take_id in take_ids],
        )

    def clear_pureref_items(self) -> None:
        self.conn.execute("DELETE FROM pureref_items")

    def canvas_items(self) -> list[CanvasPlacement]:
        rows = self.conn.execute("SELECT * FROM canvas_items ORDER BY id").fetchall()
        return [CanvasPlacement(**dict(row)) for row in rows]

    def canvas_item_for_take(self, take_id: int) -> CanvasPlacement | None:
        row = self.conn.execute(
            "SELECT * FROM canvas_items WHERE take_id = ?", (take_id,)
        ).fetchone()
        return CanvasPlacement(**dict(row)) if row else None

    def add_canvas_item(
        self,
        take_id: int,
        x: float,
        y: float,
        width: float = 240,
        height: float = 135,
    ) -> CanvasPlacement:
        cur = self.conn.execute(
            """
            INSERT INTO canvas_items(take_id, x, y, width, height)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(take_id) DO UPDATE SET
                x = excluded.x,
                y = excluded.y,
                width = excluded.width,
                height = excluded.height
            """,
            (take_id, x, y, width, height),
        )
        placement = self.canvas_item_for_take(take_id)
        if placement is None:
            return CanvasPlacement(cur.lastrowid, take_id, x, y, width, height)
        return placement

    def update_canvas_item(self, item_id: int, x: float, y: float, width: float, height: float) -> None:
        self.conn.execute(
            "UPDATE canvas_items SET x = ?, y = ?, width = ?, height = ? WHERE id = ?",
            (x, y, width, height, item_id),
        )

    def delete_canvas_item(self, item_id: int) -> None:
        self.conn.execute("DELETE FROM canvas_items WHERE id = ?", (item_id,))
