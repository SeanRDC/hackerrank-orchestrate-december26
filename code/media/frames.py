"""Keyframe planning/extraction, audio extraction and Pillow re-encoding (spec §5.2; Step 7 budget policy).

Keyframes (Free-Tier budget: never 1 fps). Candidates in priority order:
  1. opening frames at 0.5 s, 2.0 s, 3.5 s (the hook),
  2. the end card (duration - 250 ms),
  3. the midpoint of every ``video_segment_metrics`` window linked to the file,
  4. the start / end of those windows,
  5. evenly spaced anchors across the whole video.
A candidate within ``DEDUP_MS`` (400 ms) of an already selected frame is merged into it (its reason is
kept); selection stops at ``MAX_KEYFRAMES`` (9). Timestamps are exact milliseconds from the start of the
original video and are assigned by Python, never by the vision model.

ffmpeg runs with list arguments, no shell, ``stdin`` closed, a 120 s timeout, the ``file`` protocol only,
and writes only into ``runs/media_work/<sha>/`` (git-ignored) with generated names.
"""
from __future__ import annotations

import base64
import io
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFont, ImageOps

from .probe import file_input, run_tool, tool_path

FFMPEG_TIMEOUT_S = 120.0
MAX_KEYFRAMES = 9
DEDUP_MS = 400
OPENING_MS = (500, 2000, 3500)
END_OFFSET_MS = 250
LONG_EDGE = 1024
JPEG_QUALITY = 85
KEYFRAME_POLICY = "keyframes-v2"        # v2: <= 4 keyframes per video, tiled into one 2x2 contact sheet
SHEET_FRAMES = 4
TILE_LABEL = "[F{i}]"


def mmss(ms: int) -> str:
    """``MM:SS.mmm`` from milliseconds (e.g. 3500 -> ``00:03.500``)."""
    m, rem = divmod(int(ms), 60_000)
    return f"{m:02d}:{rem // 1000:02d}.{rem % 1000:03d}"


@dataclass
class Keyframe:
    timestamp_ms: int
    reasons: list[str] = field(default_factory=list)

    @property
    def timestamp_mmss(self) -> str:
        return mmss(self.timestamp_ms)


def plan_keyframes(duration_ms: int, windows: Iterable[tuple[int, int]] = (), *, max_frames: int = MAX_KEYFRAMES,
                   dedup_ms: int = DEDUP_MS) -> list[Keyframe]:
    """Deterministic keyframe plan (see module docstring); returned sorted by timestamp."""
    if duration_ms <= 0:
        return []
    last = max(0, duration_ms - END_OFFSET_MS)

    def clamp(t: float) -> int:
        return int(min(max(0.0, t), last))

    wins = sorted({(int(s), int(e)) for s, e in windows if e > s and s < duration_ms})
    cands: list[tuple[int, str]] = []
    cands += [(clamp(t), f"opening {mmss(t)}") for t in OPENING_MS if t < duration_ms]
    cands.append((last, "end card"))
    cands += [(clamp((s + min(e, duration_ms)) / 2), f"segment {s}-{e} ms midpoint") for s, e in wins]
    for s, e in wins:
        cands.append((clamp(s), f"segment {s}-{e} ms start"))
        cands.append((clamp(min(e, duration_ms) - 1), f"segment {s}-{e} ms end"))
    cands += [(clamp(duration_ms * i / (max_frames + 1)), "anchor") for i in range(1, max_frames + 1)]

    chosen: list[Keyframe] = []
    for t, why in cands:
        near = next((k for k in chosen if abs(k.timestamp_ms - t) < dedup_ms), None)
        if near is not None:
            if why not in near.reasons and why != "anchor":
                near.reasons.append(why)
            continue
        if len(chosen) < max_frames:
            chosen.append(Keyframe(t, [why]))
    return sorted(chosen, key=lambda k: k.timestamp_ms)


# ------------------------------------------------------------------------------------------- work dirs
def work_dir(runs_dir: Path, sha256: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("work dirs are keyed by a sha256 hex digest")
    root = (Path(runs_dir) / "media_work").resolve()
    d = (root / sha256[:16]).resolve()
    if not d.is_relative_to(root):
        raise ValueError("work dir escapes runs/media_work")
    d.mkdir(parents=True, exist_ok=True)
    return d


def clean_work_dir(path: Path) -> None:
    if path.exists() and path.parent.name == "media_work":
        shutil.rmtree(path, ignore_errors=True)


# ------------------------------------------------------------------------------------------- ffmpeg
def _ffmpeg(ffmpeg: str | None) -> str:
    return ffmpeg or tool_path("ffmpeg")


def extract_frame(real: Path, timestamp_ms: int, out: Path, *, ffmpeg: str | None = None,
                  timeout: float = FFMPEG_TIMEOUT_S) -> Path:
    """One PNG frame at ``timestamp_ms`` (accurate input seek)."""
    run_tool([_ffmpeg(ffmpeg), "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-ss",
              f"{timestamp_ms / 1000:.3f}", "-i", file_input(real), "-frames:v", "1", "-an", "-y", str(out)],
             timeout=timeout)
    if not out.exists() or out.stat().st_size == 0:
        raise FileNotFoundError(f"no frame decoded at {timestamp_ms} ms")
    return out


def extract_audio(real: Path, out: Path, *, ffmpeg: str | None = None, timeout: float = FFMPEG_TIMEOUT_S) -> Path:
    """16 kHz mono 32 kb/s MP3 (small upload; Whisper resamples to 16 kHz anyway)."""
    run_tool([_ffmpeg(ffmpeg), "-nostdin", "-v", "error", "-protocol_whitelist", "file", "-i", file_input(real),
              "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k", "-y", str(out)], timeout=timeout)
    if not out.exists() or out.stat().st_size == 0:
        raise FileNotFoundError("no audio extracted")
    return out


# ------------------------------------------------------------------------------------------- pillow
@dataclass(frozen=True)
class EncodedImage:
    jpeg: bytes
    width: int
    height: int

    def data_uri(self) -> str:
        return "data:image/jpeg;base64," + base64.b64encode(self.jpeg).decode("ascii")

    @property
    def pixels(self) -> int:
        return self.width * self.height


def reencode_jpeg(src: Path | bytes, *, long_edge: int = LONG_EDGE, quality: int = JPEG_QUALITY) -> EncodedImage:
    """Apply EXIF orientation, drop every metadata block, RGB, cap the long edge, baseline JPEG."""
    with Image.open(io.BytesIO(src) if isinstance(src, bytes) else src) as im:
        im.load()
        im = ImageOps.exif_transpose(im)
        rgb = im.convert("RGB")
    if max(rgb.size) > long_edge:
        rgb.thumbnail((long_edge, long_edge), Image.Resampling.LANCZOS)
    clean = Image.new("RGB", rgb.size)
    clean.paste(rgb)                                 # fresh image: no info/exif/icc carried over
    buf = io.BytesIO()
    clean.save(buf, "JPEG", quality=quality, optimize=True)
    return EncodedImage(buf.getvalue(), clean.width, clean.height)


def contact_sheet(tiles: list[EncodedImage], *, cols: int = 2, long_edge: int = LONG_EDGE,
                  quality: int = JPEG_QUALITY) -> EncodedImage:
    """Tile up to ``SHEET_FRAMES`` frames into one labelled grid (``[F0]`` top-left, row-major).

    Groq admits each image at a fixed ~2,048 tokens, so 4 frames in one sheet cost ~1/4 of 4 separate images
    against ITPM/TPD. Labels are drawn on an opaque box in each tile's top-left corner.
    """
    if not 1 <= len(tiles) <= SHEET_FRAMES:
        raise ValueError(f"1..{SHEET_FRAMES} tiles per sheet")
    imgs = []
    for t in tiles:
        with Image.open(io.BytesIO(t.jpeg)) as im:
            imgs.append(im.convert("RGB"))
    w = max(i.width for i in imgs)
    h = max(i.height for i in imgs)
    rows = -(-len(imgs) // cols)
    ncols = min(cols, len(imgs))
    sheet = Image.new("RGB", (w * ncols, h * rows), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)
    size = max(14, w // 9)
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:  # pragma: no cover - Pillow < 10.1
        font = ImageFont.load_default()
    for i, im in enumerate(imgs):
        x, y = (i % cols) * w, (i // cols) * h
        sheet.paste(im, (x, y))
        label = TILE_LABEL.format(i=i)
        box = draw.textbbox((x + 4, y + 4), label, font=font)
        draw.rectangle((box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3), fill=(0, 0, 0))
        draw.text((x + 4, y + 4), label, fill=(255, 255, 0), font=font)
    if max(sheet.size) > long_edge:
        sheet.thumbnail((long_edge, long_edge), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    sheet.save(buf, "JPEG", quality=quality, optimize=True)
    return EncodedImage(buf.getvalue(), sheet.width, sheet.height)
