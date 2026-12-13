"""CSV, campaign-brief and media loaders plus dataset integrity checks (spec §1.1, §5.1, §5.2).

Nothing here writes. Paths are canonicalized and must stay inside ``dataset/`` (briefs inside
``dataset/campaign_briefs``, media inside ``dataset/media``); every violation raises instead of being
silently skipped.
"""
from __future__ import annotations

import csv
import hashlib
import os
import re
import stat
from pathlib import Path, PurePosixPath
from typing import Mapping

from schemas.inputs import CampaignBrief, MarketingRequest

REQUEST_COLUMNS: tuple[str, ...] = (
    "case_id", "campaign_id", "question", "as_of", "decision_deadline", "budget_usd", "objective",
    "success_event", "outcome_value_usd", "incentive_cost_usd", "secondary_metric", "secondary_operator",
    "secondary_limit_pct",
)
MEDIA_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".mp4"})
MAX_MEDIA_BYTES = 50 * 1024 * 1024
_CAMPAIGN_HEADER = re.compile(r"^- \*\*Campaign ID\*\*\s+`(campaign_\d+)`\s*$", re.M)


class DataLoadError(ValueError):
    pass


class MediaPathError(DataLoadError):
    pass


class DatasetIntegrityError(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------ requests
def load_requests(path: Path) -> list[MarketingRequest]:
    """Validated requests in file order. Header must match exactly; duplicate case_ids are fatal."""
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != REQUEST_COLUMNS:
            raise DataLoadError(f"{path.name}: header {reader.fieldnames} != {REQUEST_COLUMNS}")
        rows = list(reader)
    out, seen = [], set()
    for i, row in enumerate(rows, start=2):
        if None in row or any(v is None for v in row.values()):
            raise DataLoadError(f"{path.name}:{i}: wrong field count")
        req = MarketingRequest.model_validate(row)
        if req.case_id in seen:
            raise DataLoadError(f"{path.name}:{i}: duplicate case_id {req.case_id}")
        seen.add(req.case_id)
        out.append(req)
    return out


# --------------------------------------------------------------------------------------------- briefs
def _field(text: str, label: str) -> str:
    m = re.search(rf"^- \*\*{re.escape(label)}\*\*\s+(.+?)\s*$", text, re.M)
    if not m:
        raise DataLoadError(f"brief field {label!r} missing")
    return m.group(1)


def _usd(text: str) -> str:
    m = re.search(r"USD\s*([\d,]+(?:\.\d+)?)", text)
    if not m:
        raise DataLoadError(f"no USD amount in {text!r}")
    return m.group(1).replace(",", "")


def load_briefs(briefs_dir: Path) -> dict[str, CampaignBrief]:
    """Index every brief by its header `campaign_NN` (never by file name)."""
    root = briefs_dir.resolve(strict=True)
    out: dict[str, CampaignBrief] = {}
    for entry in sorted(root.iterdir()):
        st = entry.lstat()
        if stat.S_ISLNK(st.st_mode):
            raise DataLoadError(f"symlink in briefs dir: {entry.name}")
        if not stat.S_ISREG(st.st_mode) or entry.suffix.lower() != ".md":
            raise DataLoadError(f"unexpected entry in briefs dir: {entry.name}")
        real = entry.resolve(strict=True)
        if not real.is_relative_to(root):
            raise DataLoadError(f"brief escapes briefs dir: {entry.name}")
        text = real.read_text(encoding="utf-8").replace("\r\n", "\n")
        ids = _CAMPAIGN_HEADER.findall(text)
        if len(ids) != 1:
            raise DataLoadError(f"{entry.name}: expected exactly one campaign header, found {ids}")
        cid = ids[0]
        if cid in out:
            raise DataLoadError(f"duplicate campaign header {cid} ({entry.name}, {out[cid].relative_path})")
        title = next((ln[2:].strip() for ln in text.split("\n") if ln.startswith("# ")), "")
        allowance = re.search(r"^- \*\*Testing allowance\*\*\s+(.+?)\s*$", text, re.M)
        out[cid] = CampaignBrief(
            campaign_id=cid, title=title, relative_path=f"campaign_briefs/{entry.name}",
            total_budget_usd=_usd(_field(text, "Total budget")),
            testing_allowance_usd=_usd(allowance.group(1)) if allowance else None,
            primary_metric=_field(text, "Primary metric"), qualifying_outcome=_field(text, "Qualifying outcome"),
            decision_deadline_text=_field(text, "Decision deadline"), body=text)
    return out


# ---------------------------------------------------------------------------------------------- media
def split_media_path(media_path: str | None) -> tuple[str, ...]:
    """One path, or a newline-separated (\\r?\\n) carousel list; blank parts dropped."""
    return tuple(p.strip() for p in re.split(r"\r?\n", media_path or "") if p.strip())


def resolve_media_part(part: str, dataset_dir: Path) -> Path:
    if "\x00" in part:
        raise MediaPathError("NUL byte in media path")
    if "\\" in part:
        raise MediaPathError(f"backslash in media path {part!r}")
    pure = PurePosixPath(part)
    if pure.is_absolute() or re.match(r"^[A-Za-z]:", part) or part.startswith("//"):
        raise MediaPathError(f"absolute media path {part!r}")
    if any(seg in ("..", ".", "") for seg in part.split("/")):
        raise MediaPathError(f"traversal or empty segment in {part!r}")
    if pure.parts[:1] != ("media",):
        raise MediaPathError(f"media path must start with media/: {part!r}")
    if pure.suffix.lower() not in MEDIA_EXTENSIONS:
        raise MediaPathError(f"disallowed extension in {part!r}")
    media_root = (dataset_dir / "media").resolve(strict=True)
    candidate = dataset_dir.joinpath(*pure.parts)
    probe = dataset_dir
    for seg in pure.parts:                       # no symlink anywhere along the path
        probe = probe / seg
        try:
            st = probe.lstat()
        except FileNotFoundError:
            raise MediaPathError(f"media file not found: {part!r}") from None
        if stat.S_ISLNK(st.st_mode):
            raise MediaPathError(f"symlink in media path {part!r}")
    real = candidate.resolve(strict=True)
    if not real.is_relative_to(media_root):
        raise MediaPathError(f"media path escapes dataset/media: {part!r}")
    st = real.stat()
    if not stat.S_ISREG(st.st_mode):
        raise MediaPathError(f"not a regular file: {part!r}")
    if st.st_size > MAX_MEDIA_BYTES:
        raise MediaPathError(f"media file larger than 50 MB: {part!r}")
    return real


def resolve_media_paths(media_path: str | None, dataset_dir: Path) -> tuple[Path, ...]:
    """Validated absolute paths for an ad's media; () for text-only ads."""
    return tuple(resolve_media_part(p, dataset_dir) for p in split_media_path(media_path))


# ------------------------------------------------------------------------------------------ integrity
def build_manifest(dataset_dir: Path) -> dict[str, str]:
    """SHA-256 of every regular file under dataset/, keyed by POSIX relative path."""
    root = dataset_dir.resolve(strict=True)
    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames.sort()
        for name in sorted(filenames):
            f = Path(dirpath) / name
            if f.is_symlink():
                raise DatasetIntegrityError(f"symlink inside dataset: {f.relative_to(root).as_posix()}")
            h = hashlib.sha256()
            with f.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            out[f.relative_to(root).as_posix()] = h.hexdigest()
    return out


def manifest_digest(manifest: Mapping[str, str]) -> str:
    h = hashlib.sha256()
    for k in sorted(manifest):
        h.update(f"{k}\0{manifest[k]}\n".encode())
    return h.hexdigest()


def verify_dataset_integrity(dataset_dir: Path, expected: Mapping[str, str]) -> str:
    """Fail closed if any file was added, removed or changed; returns the manifest digest."""
    actual = build_manifest(dataset_dir)
    added = sorted(set(actual) - set(expected))
    removed = sorted(set(expected) - set(actual))
    changed = sorted(k for k in set(actual) & set(expected) if actual[k] != expected[k])
    if added or removed or changed:
        raise DatasetIntegrityError(f"dataset changed: added={added[:5]} removed={removed[:5]} changed={changed[:5]}")
    return manifest_digest(actual)
