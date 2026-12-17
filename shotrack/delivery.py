"""Read registered media from active takes without opening the project for writes."""
from __future__ import annotations

import io
import math
import shutil
import subprocess
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from .storage import take_paths
from .utils import media_kind

MAX_FRAMES = 6


def _asset(project, take_id, kind):
    with closing(project.open()) as db:
        take = db.take(take_id)
        if take.is_binned:
            raise ValueError("Take is in bin")
        media, workflow, thumbnail = take_paths(project.root, take, required=False)
    if kind == "thumbnail":
        path = thumbnail
        if not path or path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            raise ValueError("No thumbnail for this take")
    elif kind == "workflow":
        path = workflow
        if not path or path.suffix.lower() != ".png":
            raise ValueError("No workflow PNG for this take")
    else:
        path = media
        if take.media_type not in ("image", "video", "audio") or media_kind(path) != take.media_type:
            raise ValueError("Unsupported media")
        if kind == "frame" and take.media_type != "video":
            raise ValueError("Select a video take")
    if not path.is_file():
        raise ValueError("Requested file is missing")
    return path


def thumbnail(project, take_id):
    if not project.previews:
        raise PermissionError
    path = _asset(project, take_id, "thumbnail")
    with Image.open(path, formats=("JPEG", "PNG")) as image:
        if image.width * image.height > 4_000_000:
            raise ValueError("Invalid thumbnail dimensions")
        image.thumbnail((320, 180))
        data = io.BytesIO()
        image.convert("RGB").save(data, format="JPEG", quality=90)
        return data.getvalue()


def original(project, take_id, kind):
    if not project.outbox or kind not in ("media", "workflow"):
        raise PermissionError
    return project.outbox.publish(_asset(project, take_id, kind), take_id, kind)


def _extract(ffmpeg, source, position, dest, timeout):
    last = position == "last"
    seek = ["-sseof", "-1"] if last else ["-ss", str(0 if position == "first" else position)]
    output = []
    if dest.suffix == ".jpg":
        output += ["-vf", "scale=w='min(iw,640)':h='min(ih,360)':force_original_aspect_ratio=decrease",
                   "-q:v", "3"]
    # Replacing a single private scratch image until EOF gives the actual final
    # decoded frame, including clips with a variable frame rate.
    if not last:
        output += ["-frames:v", "1"]
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-y", *seek, "-threads", "2",
           "-protocol_whitelist", "file", "-f", "mov", "-i", str(source),
           "-map", "0:V:0", "-an", "-sn", "-dn", "-map_metadata", "-1",
           "-fps_mode", "passthrough", *output, "-f", "image2", "-update", "1", str(dest)]
    try:
        process = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError("Frame extraction timed out") from None
    if process.returncode or not dest.is_file() or not dest.stat().st_size:
        raise ValueError("Frame unavailable. Check the video and timestamp.")


def video_frames(project, take_id, positions, full_resolution=False):
    if not (project.outbox if full_resolution else project.previews):
        raise PermissionError
    if positions is None:
        positions = ["first", "last"]
    if not 1 <= len(positions) <= MAX_FRAMES:
        raise ValueError(f"Request 1–{MAX_FRAMES} frames")
    for pos in positions:
        if pos not in ("first", "last") and not (
                type(pos) in (int, float) and math.isfinite(pos) and 0 <= pos <= 86400):
            raise ValueError("Use first, last or seconds between 0 and 86400")
    source = _asset(project, take_id, "frame")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise ValueError("FFmpeg is missing on the host")
    deadline = time.monotonic() + 70
    scratch = Path(__file__).resolve().parents[1] / ".tmp"
    scratch.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=scratch) as work:
        paths = []
        for i, pos in enumerate(positions):
            dest = Path(work) / (str(i) + (".png" if full_resolution else ".jpg"))
            _extract(ffmpeg, source, pos, dest, max(.1, deadline - time.monotonic()))
            paths.append(dest)
        if full_resolution:
            return [dict(project.outbox.publish(path, take_id, "frame"), position=pos)
                    for path, pos in zip(paths, positions)]
        return [path.read_bytes() for path in paths]
