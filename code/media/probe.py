"""ffprobe metadata for one validated dataset media file (spec §5.2).

* The path is validated by ``data.loaders.resolve_media_part`` (inside ``dataset/media``, no traversal, no
  symlink, allowed extension, <= 50 MB) before any process starts.
* ``ffprobe`` runs with list arguments (never a shell), ``stdin`` closed, a 30 s timeout, the ``file``
  protocol only (``-protocol_whitelist file`` + an explicit ``file:`` input) so a crafted name can never be
  read as a URL or another protocol.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from data.loaders import resolve_media_part

FFPROBE_TIMEOUT_S = 30.0


class MediaToolError(RuntimeError):
    """ffmpeg/ffprobe missing, timed out or failed."""


def tool_path(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise MediaToolError(f"{name} not found on PATH")
    return found


def file_input(real: Path) -> str:
    """Explicit ``file:`` input so the argument is never parsed as a URL / other protocol."""
    return "file:" + str(real)


def run_tool(args: Sequence[str], *, timeout: float) -> subprocess.CompletedProcess[bytes]:
    if isinstance(args, (str, bytes)) or not all(isinstance(a, str) for a in args):
        raise TypeError("media tools take a list of string arguments (no shell)")
    try:
        proc = subprocess.run(list(args), capture_output=True, timeout=timeout, check=False, shell=False,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise MediaToolError(f"{Path(args[0]).name} timed out after {timeout:.0f}s") from None
    except OSError as exc:
        raise MediaToolError(f"{Path(args[0]).name} failed to start: {type(exc).__name__}") from None
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or ["no stderr"]
        raise MediaToolError(f"{Path(args[0]).name} exited {proc.returncode}: {tail[0][:200]}")
    return proc


@dataclass(frozen=True)
class ProbeResult:
    media_path: str
    kind: str                     # image | video
    size_bytes: int
    format_name: str | None
    duration_ms: int | None
    width: int | None
    height: int | None
    has_audio: bool
    video_codec: str | None
    audio_codec: str | None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def parse_ffprobe(media_path: str, kind: str, size: int, data: dict[str, Any]) -> ProbeResult:
    streams = data.get("streams") or []
    fmt = data.get("format") or {}
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = None
    if kind == "video":
        raw = fmt.get("duration") or (video or {}).get("duration")
        try:
            duration = int(round(float(raw) * 1000)) if raw not in (None, "N/A") else None
        except (TypeError, ValueError):
            duration = None
    return ProbeResult(media_path=media_path, kind=kind, size_bytes=size, format_name=fmt.get("format_name"),
                       duration_ms=duration, width=(video or {}).get("width"), height=(video or {}).get("height"),
                       has_audio=audio is not None, video_codec=(video or {}).get("codec_name"),
                       audio_codec=(audio or {}).get("codec_name"))


def probe(media_path: str, dataset_dir: Path, *, ffprobe: str | None = None,
          timeout: float = FFPROBE_TIMEOUT_S) -> ProbeResult:
    real = resolve_media_part(media_path, dataset_dir)
    kind = "video" if real.suffix.lower() == ".mp4" else "image"
    proc = run_tool([ffprobe or tool_path("ffprobe"), "-v", "error", "-protocol_whitelist", "file",
                     "-print_format", "json", "-show_format", "-show_streams", file_input(real)], timeout=timeout)
    try:
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        raise MediaToolError("ffprobe returned non-JSON output") from None
    return parse_ffprobe(media_path, kind, real.stat().st_size, data)
