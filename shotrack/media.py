from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from dataclasses import dataclass, field

from .storage import file_change, managed, take_paths

from PIL import Image, ImageDraw

from .db import Database, Shot, Take
from .utils import (
    ensure_unique_path,
    is_png,
    is_video,
    media_kind,
    project_path,
    relative_to_project,
    scene_code,
    shot_code,
    snake_case,
    take_code,
)


THUMB_SIZE = (320, 180)


def ensure_project_dirs(root: Path) -> None:
    for name in ["media", "thumbnails", "exports/approved", "bin"]:
        project_path(root, name).mkdir(parents=True, exist_ok=True)


def shot_folder(root: Path, scene_number: int, shot_number: int, scene_digits: int = 3) -> Path:
    return root / "media" / scene_code(scene_number, scene_digits) / shot_code(shot_number)


def thumb_folder(root: Path, scene_number: int, shot_number: int, scene_digits: int = 3) -> Path:
    return root / "thumbnails" / scene_code(scene_number, scene_digits) / shot_code(shot_number)


def base_take_name(scene_number: int, shot_number: int, description: str, take_number: int, scene_digits: int = 3) -> str:
    return (
        f"{scene_code(scene_number, scene_digits)}_"
        f"{shot_code(shot_number)}_"
        f"{snake_case(description)}_"
        f"{take_code(take_number)}"
    )


def import_take(
    db: Database,
    root: Path,
    shot: Shot,
    scene_number: int,
    paths: list[Path],
    model: str = "",
    prompt: str = "",
) -> Take:
    return import_batch(db, root, shot, scene_number, [paths], model, prompt)[0]


def import_batch(db, root, shot, scene_number, groups, model="", prompt=""):
    if not groups:
        raise ValueError("No media selected")
    with file_change(db, root) as change:
        if db.shot(shot.id) != shot or db.scene(shot.scene_id).number != scene_number:
            raise ValueError("Shot changed. Refresh and retry.")
        ensure_project_dirs(root)
        return [_import(db, root, shot, scene_number, paths, model, prompt, change)
                for paths in groups]


def _import(db, root, shot, scene_number, paths, model, prompt, change):
    if not all(p.is_file() and media_kind(p) != "file" for p in paths):
        raise ValueError("Unsupported or missing media")
    videos = [p for p in paths if is_video(p)]
    pngs = [p for p in paths if is_png(p)]
    if len(paths) == 2 and len(videos) == len(pngs) == 1:
        source, sidecar = videos[0], pngs[0]
    elif len(paths) == 1:
        source, sidecar = paths[0], None
    else:
        raise ValueError("Select one media file or a video plus PNG")
    number = db.next_take_number(shot.id)
    base = base_take_name(scene_number, shot.number, shot.description, number, db.scene_digits)
    folder = managed(root, shot_folder(root, scene_number, shot.number, db.scene_digits))
    thumbs = managed(root, thumb_folder(root, scene_number, shot.number, db.scene_digits))
    target = ensure_unique_path(folder / (base + source.suffix.lower()))
    workflow = ensure_unique_path(folder / (base + "_workflow.png")) if sidecar else None
    thumb = ensure_unique_path(thumbs / (base + ".jpg"))
    change.copy(source, target)
    if sidecar:
        change.copy(sidecar, workflow)
    scratch = change.temporary(".jpg")
    create_thumbnail(target, scratch)
    change.move(scratch, thumb)
    return db.create_take(shot.id, number, media_kind(target), source.name,
                          relative_to_project(root, target), relative_to_project(root, workflow),
                          relative_to_project(root, thumb), model, prompt)


def create_thumbnail(media_path: Path, thumb_path: Path) -> None:
    kind = media_kind(media_path)
    try:
        if kind == "image":
            with Image.open(media_path) as image:
                image.thumbnail(THUMB_SIZE)
                canvas = Image.new("RGB", THUMB_SIZE, "#20242b")
                x = (THUMB_SIZE[0] - image.width) // 2
                y = (THUMB_SIZE[1] - image.height) // 2
                canvas.paste(image.convert("RGB"), (x, y))
                canvas.save(thumb_path, "JPEG", quality=88)
            return
        if kind == "video" and ffmpeg_thumbnail(media_path, thumb_path):
            return
        draw_placeholder(thumb_path, kind.upper(), media_path.suffix.lower())
    except Exception:
        draw_placeholder(thumb_path, kind.upper(), media_path.suffix.lower())


def ffmpeg_thumbnail(media_path: Path, thumb_path: Path) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    command = [
        ffmpeg,
        "-y",
        "-i",
        str(media_path),
        "-vf",
        "thumbnail,scale=320:180:force_original_aspect_ratio=decrease,pad=320:180:(ow-iw)/2:(oh-ih)/2",
        "-frames:v",
        "1",
        str(thumb_path),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    return result.returncode == 0 and thumb_path.exists()


def draw_placeholder(thumb_path: Path, label: str, suffix: str) -> None:
    image = Image.new("RGB", THUMB_SIZE, "#2b3038")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, THUMB_SIZE[0] - 1, THUMB_SIZE[1] - 1), outline="#5b6472")
    draw.text((18, 72), label, fill="#f1f3f5")
    draw.text((18, 98), suffix or "file", fill="#aab2bf")
    image.save(thumb_path, "JPEG", quality=88)


def _new_paths(root, db, take, shot, scene_number, paths):
    base = base_take_name(scene_number, shot.number, shot.description, take.take_number, db.scene_digits)
    media = shot_folder(root, scene_number, shot.number, db.scene_digits)
    thumbs = thumb_folder(root, scene_number, shot.number, db.scene_digits)
    return [media / (base + paths[0].suffix.lower()),
            media / (base + "_workflow.png") if paths[1] else None,
            thumbs / (base + ".jpg") if paths[2] else None]


def _move(db, root, change, take, old, new):
    for src, dst in zip(old, new):
        if src:
            change.move(src, dst)
    db.update_take_paths(take.id, *(relative_to_project(root, p) for p in new))


def _rebuild(db, root, shot, scene_number, change):
    for take in db.takes_for_shot(shot.id):
        old = take_paths(root, take)
        new = _new_paths(root, db, take, shot, scene_number, old)
        if old != new:
            _move(db, root, change, take, old, new)


def rebuild_take_paths(db: Database, root: Path, shot: Shot, scene_number: int) -> None:
    with file_change(db, root) as change:
        _rebuild(db, root, shot, scene_number, change)


def rename_selection(db, root, scene, shot, number, description, shot_number, shot_description):
    with file_change(db, root) as change:
        if db.scene(scene.id) != scene or (shot and db.shot(shot.id) != shot):
            raise ValueError("Selection changed externally. Reselect it and retry.")
        db.update_scene_and_shot(scene.id, number, description, shot.id if shot else None,
                                 shot_number, shot_description)
        if scene.number != number:
            for current in db.shots_for_scene(scene.id):
                _rebuild(db, root, current, number, change)
        elif shot and (shot.number, shot.description) != (shot_number, shot_description):
            _rebuild(db, root, db.shot(shot.id), number, change)


def _check_version(db, expected_version):
    if expected_version is not None and db.data_version != expected_version:
        raise ValueError("Project changed during confirmation. Review the current selection and retry.")


def _discard(root, takes, change):
    for take in takes:
        for path in take_paths(root, take, required=False):
            if path and path.exists():
                change.discard(path)


def delete_take_files_and_record(db: Database, root: Path, take: Take, *, expected_version=None) -> None:
    with file_change(db, root) as change:
        _check_version(db, expected_version)
        if db.take(take.id) != take:
            raise ValueError("Take changed externally")
        _discard(root, [take], change)
        db.delete_take(take.id)


def delete_shot_files_and_record(db: Database, root: Path, shot: Shot, scene_number: int,
                                 *, expected_version=None) -> None:
    with file_change(db, root) as change:
        _check_version(db, expected_version)
        if db.shot(shot.id) != shot or db.scene(shot.scene_id).number != scene_number:
            raise ValueError("Shot changed externally")
        _discard(root, db.takes_for_shot(shot.id, include_binned=True), change)
        db.delete_shot(shot.id)


def delete_scene_files_and_record(db: Database, root: Path, scene_id: int, expected=None,
                                  *, expected_version=None) -> None:
    with file_change(db, root) as change:
        _check_version(db, expected_version)
        if expected and db.scene(scene_id) != expected:
            raise ValueError("Scene changed externally")
        _discard(root, db.takes_for_scene(scene_id, include_binned=True), change)
        db.delete_scene(scene_id)


def _bin(db, root, take, binned):
    with file_change(db, root) as change:
        if db.take(take.id) != take or bool(take.is_binned) == binned:
            raise ValueError("Take changed externally")
        paths = take_paths(root, take)
        shot = db.shot(take.shot_id)
        scene = db.scene(shot.scene_id)
        if binned:
            folder = root / "bin" / scene_code(scene.number, db.scene_digits) / shot_code(shot.number)
            new = [folder / p.name if p else None for p in paths]
        else:
            new = _new_paths(root, db, take, shot, scene.number, paths)
        # A JPEG original and its thumbnail may share a basename in the bin.
        moved = []
        for src, dst in zip(paths, new):
            if src:
                dst = ensure_unique_path(managed(root, dst))
                change.move(src, dst)
            moved.append(relative_to_project(root, dst))
        db.update_take_paths(take.id, *moved)
        db.set_binned(take.id, binned)


def move_take_to_bin(db: Database, root: Path, take: Take) -> None:
    _bin(db, root, take, True)


def restore_take_from_bin(db: Database, root: Path, take: Take) -> None:
    _bin(db, root, take, False)


@dataclass
class ExportReport:
    exported: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def export_report(db, root, conflict_mode="rename"):
    if conflict_mode not in {"skip", "overwrite", "rename"}:
        raise ValueError("Invalid export mode")
    report = ExportReport()
    with file_change(db, root) as change:
        folder = managed(root, root / "exports" / "approved")
        for take in db.approved_takes():
            media, sidecar, _ = take_paths(root, take, required=False)
            sources = [media, sidecar] if sidecar else [media]
            missing = [relative_to_project(root, p) for p in sources if not p.is_file()]
            if missing:
                report.missing.extend(missing)
                continue
            counter = 1
            while True:
                suffix = "" if counter == 1 else f"_{counter}"
                targets = [folder / f"{media.stem}_Approved{suffix}{media.suffix.lower()}"]
                if sidecar:
                    targets.append(folder / f"{sidecar.stem}{suffix}{sidecar.suffix}")
                collision = any(managed(root, p).exists() for p in targets)
                if not collision or conflict_mode != "rename":
                    break
                counter += 1
            if collision and conflict_mode == "skip":
                report.skipped.append(take.id)
                continue
            for src, dst in zip(sources, targets):
                change.copy(src, dst, overwrite=conflict_mode == "overwrite")
            report.exported.append(take.id)
        db.set_exported(report.exported)
    return report


def export_approved(db: Database, root: Path, conflict_mode: str) -> int:
    return len(export_report(db, root, conflict_mode).exported)
