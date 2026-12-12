#!/usr/bin/env python3
"""Read-only forensic inspection of the Orchestrate December 2026 kickoff dataset.

Usage:
    python code/tools/inspect_dataset.py [--out docs/dataset_forensics.md]

Guarantees:
  * Never writes inside dataset/. SQLite files are opened with
    ``mode=ro&immutable=1`` so no journal/WAL/lock files are created.
  * A SHA-256 manifest of every file under dataset/ is taken before and after
    the run; the script aborts with a non-zero exit code if anything changed.
  * The only file written is the markdown report given by --out (default
    docs/dataset_forensics.md), which must resolve outside dataset/.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib
import json
import re
import shutil
import sqlite3
import statistics
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET = REPO_ROOT / "dataset"
DEFAULT_OUT = REPO_ROOT / "docs" / "dataset_forensics.md"

JSON_COLUMNS = [
    "allocations_json",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
]
EXPECTED_HEADER = [
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
]
ID_RE = re.compile(r"^([a-z][a-z0-9-]*?)_(\d+)$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ENUM_MAX_DISTINCT = 40
CSV_ENUM_COLUMNS = {"objective", "success_event", "secondary_metric", "secondary_operator",
                    "secondary_limit_pct", "campaign_id", "outcome_value_usd", "incentive_cost_usd"}


ANALYST_NOTES = """\    
## 0. Executive summary (analyst notes)

Hand-written on 2026-12-12 from this script's output; every claim below is backed by a generated
section further down (section numbers in brackets). Regenerate the sections, then re-check these notes,
if the dataset changes.

**Integrity and joins**
- All 9 foreign-key paths are clean (0 orphans). All 537 requests (500 scored + 37 sample, disjoint
  case_id sets) have 1–4 client scopes. Peer ads only ever run on the 45 NULL-case peer scopes. [3]
- Every request's `success_event` and `secondary_metric` appears verbatim among that case's own
  delivery reports, so names can be matched exactly with no fuzzy mapping. [3b]
- Every `evidence_refs_json.source_id` in the worked plans is a real record ID or a `case_id`. Citation
  namespaces: `case`, `scope`, `delivery`, `ad`, `ad-limit`, `outcome-report`, `secondary-report`,
  `ab-test`, `video-segment`. [5]

**Time traps (the `as_of` cutoff)**
- No delivery is dated after its request's `as_of`. But 54 outcome snapshots and 71 secondary snapshots
  tied to a case are *reported* after `as_of`, and 95/537 requests touch at least one such record. [3]
- `ad_limits`: 116 case-tied rows are reported after `as_of`, and 184 become effective after it. 68 rows
  are announced before they take effect (`effective_on > reported_on`). 194 (scope, ad) pairs have more
  than one limit row, so the effective-at-cutoff limit must be selected. [3, 3b]
- Pending rows (`count`/`numerator` NULL with `settles_on`): 62 outcome, 77 secondary. Every pending
  secondary row tied to a case settles after `as_of`, and 61 of those 77 still settle on or before the
  decision deadline. [3b]
- 167 (delivery, event) and 76 (delivery, metric) pairs have several snapshots (max 3), so pick the
  latest snapshot reported on or before `as_of`. [3]

**Budget and eligibility**
- 468/1194 client scopes are `eligible=0`. 548 client scopes have `max_spend_usd` NULL (no scope cap). 29
  have a cap of 0. `ad_limits` adds ad×scope caps (`max_spend_usd`, 21 zeros) and rare unit caps
  (`remaining_capacity`, 18 rows). [2, 3]
- In the worked plans, `unallocated_budget_usd = budget_usd − Σ allocation_usd` holds in 37/37, with no
  ineligible, foreign or over-cap scope funded. All amounts are whole dollars: `allocation_usd` is always
  an int and `unallocated` is an int literal, even when `budget_usd` reads `180.0`. Two plans fund
  nothing. `case_34` has `budget_usd = 0`. [5]
- 14 scored questions quote test prices (`$N of media per arm`, one-time setup fees) that differ from
  `budget_usd`. These feed `estimated_cost_usd`, `available_for_test_usd` and `fits_budget` in
  `comparisons_json`. [4]

**Output-contract deltas (samples vs `output_json.md`)**
- `decision_metrics_json` also carries `spend_usd` and `qualifying_outcomes` (36/37 plans), plus
  `secondary.numerator`/`denominator` (2 plans). None of these appear in the contract example.
- `creative_recommendations_json` adds `reason` and `source_id`.
- `comparisons_json` uses `estimated_cost_usd`, `available_for_test_usd` and `fits_budget` (2 plans).
  These are described in the contract prose only. `fits_deadline` never appears in the samples.
- Statuses seen: primary is always `confirmed`. Secondary is `confirmed` (206) or `pending` (64, always
  `value: null` and `meets_limit: null`). One measured `secondary.value` is `0.0` with `meets_limit: true`.
  `partial_window`, `projected` and `unavailable` never appear in the samples.
- `secondary_operator` is `>=` for 10 scored and 4 sample requests: success-rate floors such as 92%. [4, 5]

**Creative/media**
- Media: 88 files (60 `.jpg`, 28 `.mp4`, 23.4 MB) in 39 brand folders. All `.mp4` files have h264 video
  and AAC audio, 6–54 s long. Carousel ads store a **newline-separated list** of frame paths in
  `media_path` (3 groups). Some single-image ads reuse one carousel frame. [7]
- 8 text-only ads: the 7 Fanout ads plus Starbucks `ad_12`. 3 ads have NULL `ad_copy` and 18 have NULL
  `cta`. CTA labels and age bands are inconsistently cased or dashed (`Shop now`/`Shop Now`,
  `25–44`/`25-44`). [3b]
- `ab_tests` gives 98 two-arm comparisons. 14 arms pool 2 deliveries. `changed_element`, `held_fixed`
  and `assignment_method` are free-text sentences that differ per arm, so they must be parsed into
  `varied`/`held_fixed` lists. [3]

**Fanout (`campaign_13`)**
- Its brief matches the standard layout. What sets it apart: it is the only campaign with no
  `media/fanout/` folder, all 7 of its ads are text-only with newline-separated multi-line copy, and its
  40 scopes use `platform = 'Fanout'` with in-product channels (`workspace_prompt`,
  `composer_setup_prompt`, …), not a social network. [3b, 6]
"""


# --------------------------------------------------------------------------- helpers
class Report:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def h(self, level: int, text: str) -> None:
        self.lines += ["", "#" * level + " " + text, ""]

    def p(self, text: str = "") -> None:
        self.lines.append(text)

    def bullet(self, text: str) -> None:
        self.lines.append(f"- {text}")

    def code(self, text: str, lang: str = "") -> None:
        self.lines += [f"```{lang}", text.rstrip("\n"), "```"]

    def table(self, header: list[str], rows: Iterable[Iterable[Any]]) -> None:
        self.lines.append("| " + " | ".join(header) + " |")
        self.lines.append("| " + " | ".join("---" for _ in header) + " |")
        for row in rows:
            self.lines.append("| " + " | ".join(cell(v) for v in row) + " |")
        self.lines.append("")

    def text(self) -> str:
        return "\n".join(self.lines).lstrip("\n") + "\n"


def cell(v: Any) -> str:
    if v is None:
        return "NULL"
    s = str(v).replace("\r", "\\r").replace("\n", "\\n").replace("|", "\\|")
    return s if len(s) <= 160 else s[:157] + "..."


def sha_manifest(root: Path) -> dict[str, str]:
    out = {}
    for f in sorted(root.rglob("*")):
        if f.is_file():
            out[f.relative_to(root).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def ro_connect(path: Path) -> sqlite3.Connection:
    uri = f"file:{path.as_posix()}?mode=ro&immutable=1"
    return sqlite3.connect(uri, uri=True)


def id_summary(values: list[str]) -> str | None:
    """If every value looks like prefix_N, summarise prefixes and numeric range."""
    groups: dict[str, list[int]] = defaultdict(list)
    for v in values:
        m = ID_RE.match(v)
        if not m:
            return None
        groups[m.group(1)].append(int(m.group(2)))
    parts = []
    for prefix, nums in sorted(groups.items()):
        width = {len(m.group(2)) for v in values if (m := ID_RE.match(v)) and m.group(1) == prefix}
        parts.append(f"`{prefix}_N` ×{len(nums)} (N {min(nums)}..{max(nums)}, digits {sorted(width)})")
    return "; ".join(parts)


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]], bytes]:
    raw = path.read_bytes()
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        header = list(reader.fieldnames or [])
    return header, rows, raw


def byte_profile(raw: bytes) -> str:
    bom = raw.startswith(b"\xef\xbb\xbf")
    crlf = raw.count(b"\r\n")
    lf_only = raw.count(b"\n") - crlf
    try:
        raw.decode("utf-8")
        utf8 = "valid UTF-8"
    except UnicodeDecodeError as exc:  # pragma: no cover - diagnostic only
        utf8 = f"INVALID UTF-8 ({exc})"
    non_ascii = sum(1 for b in raw if b > 127)
    return (f"{len(raw):,} bytes, {utf8}, BOM={'yes' if bom else 'no'}, CRLF={crlf}, "
            f"bare LF={lf_only}, non-ASCII bytes={non_ascii}")


def media_parts(mp: str | None) -> list[str]:
    """ads.media_path holds one path, or a newline-separated list for carousels."""
    return [p.strip() for p in re.split(r"[\r\n;|]+", mp or "") if p.strip()]


def norm_label(v: str) -> str:
    return re.sub(r"\s+", " ", v.replace("–", "-").replace("—", "-")).strip().casefold()


def num(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- sections
def section_contract(r: Report) -> dict[str, set[str]]:
    path = DATASET / "output_json.md"
    text = path.read_text(encoding="utf-8")
    r.h(2, "1. Output contract — `dataset/output_json.md`")
    r.p(f"File profile: {byte_profile(path.read_bytes())}")
    r.p("")
    r.p("Full verbatim contract:")
    r.p("")
    r.lines += ["````markdown", text.replace("\r\n", "\n").rstrip("\n"), "````"]

    # Parse every fenced JSON example and inventory its key paths, per section.
    keys_by_section: dict[str, set[str]] = {}
    section = None
    for block_section, block in _fenced_json_blocks(text):
        section = block_section
        try:
            data = json.loads(block)
        except json.JSONDecodeError as exc:
            r.bullet(f"JSON example under `{section}` FAILED to parse: {exc}")
            continue
        paths: Counter = Counter()
        walk_paths(data, "", paths, Counter(), defaultdict(Counter))
        keys_by_section.setdefault(section, set()).update(paths)
    r.h(3, "Key paths used in the contract's JSON examples")
    for sec, paths in keys_by_section.items():
        r.bullet(f"**{sec}**: " + ", ".join(f"`{p}`" for p in sorted(paths)))
    # Prose-only fields mentioned in backticks but absent from examples.
    mentioned = set(re.findall(r"`([a-z_]+)`", text))
    in_examples = {p.split(".")[-1].replace("[]", "") for ps in keys_by_section.values() for p in ps}
    prose_only = sorted(m for m in mentioned - in_examples if not m.endswith("_json")
                        and m not in {"null", "true", "false", "primary", "secondary"})
    r.p("")
    r.bullet("Field names mentioned only in prose (no example): "
             + ", ".join(f"`{m}`" for m in prose_only))
    return keys_by_section


def _fenced_json_blocks(text: str):
    section = "preamble"
    lines = text.replace("\r\n", "\n").split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            section = line[3:].strip()
        if line.strip().startswith("```json"):
            j = i + 1
            buf = []
            while j < len(lines) and not lines[j].strip().startswith("```"):
                buf.append(lines[j])
                j += 1
            yield section, "\n".join(buf)
            i = j
        i += 1


def walk_paths(obj: Any, prefix: str, paths: Counter, types: Counter,
               values: dict[str, Counter]) -> None:
    if isinstance(obj, list):
        p = prefix + "[]"
        if not obj:
            types[(p, "empty_list")] += 1
        for item in obj:
            walk_paths(item, p, paths, types, values)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else k
            paths[p] += 1
            types[(p, type_name(v))] += 1
            if not isinstance(v, (dict, list)):
                values[p][json.dumps(v, ensure_ascii=False)] += 1
            walk_paths(v, p, paths, types, values)


def type_name(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "zero_int" if v == 0 else "int"
    if isinstance(v, float):
        return "zero_float" if v == 0 else "float"
    if isinstance(v, str):
        return "empty_str" if v == "" else "str"
    if isinstance(v, list):
        return "empty_list" if not v else "list"
    return "object"


def section_sqlite(r: Report) -> dict[str, dict[str, list[tuple]]]:
    r.h(2, "2. SQLite databases")
    tables: dict[str, dict[str, list[tuple]]] = {}
    files = sorted(DATASET.glob("*.sqlite"))
    r.p(f"{len(files)} database files found: " + ", ".join(f"`{f.name}`" for f in files))
    for f in files:
        con = ro_connect(f)
        r.h(3, f"`{f.name}`")
        objs = con.execute("SELECT type, name, sql FROM sqlite_master ORDER BY type, name").fetchall()
        r.p("Objects: " + ", ".join(f"{t} `{n}`" for t, n, _ in objs))
        for typ, name, sql in objs:
            if typ != "table":
                continue
            cols = con.execute(f'PRAGMA table_info("{name}")').fetchall()
            rows = con.execute(f'SELECT * FROM "{name}"').fetchall()
            colnames = [c[1] for c in cols]
            tables[name] = {"columns": colnames, "rows": rows}
            r.h(4, f"Table `{name}` — {len(rows):,} rows")
            r.code(sql, "sql")
            r.p("")
            prof = []
            for idx, (_, cname, ctype, notnull, _default, pk) in enumerate(cols):
                vals = [row[idx] for row in rows]
                nonnull = [v for v in vals if v is not None]
                nulls = len(vals) - len(nonnull)
                distinct = Counter(nonnull)
                detail = describe_column(cname, nonnull, distinct)
                prof.append([cname, ctype, "Y" if notnull else "", "Y" if pk else "",
                             nulls, f"{nulls / len(vals) * 100:.1f}%" if vals else "-",
                             len(distinct), detail])
            r.table(["column", "type", "NOT NULL", "PK", "nulls", "null %", "distinct", "profile"], prof)
            # Enumerations for categorical columns
            for idx, cname in enumerate(colnames):
                nonnull = [row[idx] for row in rows if row[idx] is not None]
                distinct = Counter(nonnull)
                if (distinct and all(isinstance(v, str) for v in distinct)
                        and len(distinct) <= ENUM_MAX_DISTINCT and id_summary(list(distinct)) is None
                        and not all(DATE_RE.match(v) for v in distinct)):
                    r.p(f"Distinct values of `{cname}`:")
                    r.p("")
                    r.table(["value", "rows"], sorted(distinct.items(), key=lambda kv: (-kv[1], kv[0])))
                elif (distinct and all(isinstance(v, int) for v in distinct)
                      and len(distinct) <= 12):
                    r.p(f"Distinct values of `{cname}`: "
                        + ", ".join(f"{k}→{v}" for k, v in sorted(distinct.items())))
                    r.p("")
        con.close()
    return tables


def describe_column(cname: str, nonnull: list[Any], distinct: Counter) -> str:
    if not nonnull:
        return "all NULL"
    if all(isinstance(v, str) for v in nonnull):
        if all(DATE_RE.match(v) for v in nonnull):
            return f"dates {min(nonnull)} → {max(nonnull)}"
        ids = id_summary(list(distinct))
        if ids:
            return ids
        lens = [len(v) for v in nonnull]
        if len(distinct) > ENUM_MAX_DISTINCT:
            ex = next(iter(distinct))
            return (f"free text, len {min(lens)}..{max(lens)} (median {statistics.median(lens):.0f}); "
                    f"e.g. {ex[:80]!r}")
        return f"categorical ({len(distinct)} values, listed below)"
    if all(isinstance(v, (int, float)) for v in nonnull):
        zeros = sum(1 for v in nonnull if v == 0)
        return (f"numeric {min(nonnull)} → {max(nonnull)}, mean {statistics.fmean(nonnull):.2f}, "
                f"zeros={zeros}")
    return "mixed types: " + ", ".join(sorted({type(v).__name__ for v in nonnull}))


def section_sqlite_relations(r: Report, t: dict, requests: list[dict], samples: list[dict]) -> None:
    r.h(2, "3. Cross-table relationships and data-quality checks")

    def col(table: str, name: str) -> list[Any]:
        i = t[table]["columns"].index(name)
        return [row[i] for row in t[table]["rows"]]

    def rows_as_dicts(table: str) -> list[dict]:
        cols = t[table]["columns"]
        return [dict(zip(cols, row)) for row in t[table]["rows"]]

    ads = {a["ad_id"]: a for a in rows_as_dicts("ads")}
    scopes = {s["scope_id"]: s for s in rows_as_dicts("case_scopes")}
    deliveries = {d["delivery_id"]: d for d in rows_as_dicts("delivery_report")}
    req_ids = {q["case_id"] for q in requests}
    sample_ids = {q["case_id"] for q in samples}

    checks = []

    def fk(label: str, values: Iterable[Any], target: set) -> None:
        vals = list(values)
        missing = sorted({v for v in vals if v is not None and v not in target})
        checks.append([label, len(vals), len(missing), ", ".join(missing[:8]) + (" …" if len(missing) > 8 else "")])

    fk("delivery_report.ad_id → ads.ad_id", col("delivery_report", "ad_id"), set(ads))
    fk("delivery_report.scope_id → case_scopes.scope_id", col("delivery_report", "scope_id"), set(scopes))
    for table in ("outcome_reports", "secondary_reports", "ab_tests", "video_segment_metrics"):
        fk(f"{table}.delivery_id → delivery_report", col(table, "delivery_id"), set(deliveries))
    fk("ad_limits.ad_id → ads", col("ad_limits", "ad_id"), set(ads))
    fk("ad_limits.scope_id → case_scopes", col("ad_limits", "scope_id"), set(scopes))
    fk("case_scopes.case_id → requests ∪ samples",
       [c for c in col("case_scopes", "case_id") if c is not None], req_ids | sample_ids)
    r.table(["foreign-key check", "rows", "orphans", "examples"], checks)

    # Case coverage
    scope_cases = Counter(c for c in col("case_scopes", "case_id") if c is not None)
    r.bullet(f"case_scopes rows with case_id NULL (peer/benchmark scopes): "
             f"{sum(1 for c in col('case_scopes', 'case_id') if c is None)}")
    r.bullet(f"Distinct case_ids in case_scopes: {len(scope_cases)}; "
             f"scored cases covered {len(req_ids & set(scope_cases))}/{len(req_ids)}; "
             f"sample cases covered {len(sample_ids & set(scope_cases))}/{len(sample_ids)}")
    no_scope = sorted((req_ids | sample_ids) - set(scope_cases), key=_id_key)
    r.bullet(f"Requests with NO case_scopes rows: {len(no_scope)} {no_scope[:15]}")
    sc = list(scope_cases.values())
    if sc:
        r.bullet(f"Scopes per case: min {min(sc)}, median {statistics.median(sc)}, max {max(sc)}")
    elig = Counter((s["eligible"]) for s in scopes.values() if s["case_id"] is not None)
    r.bullet(f"Client scope eligibility: {dict(elig)}; client scopes with max_spend_usd NULL: "
             f"{sum(1 for s in scopes.values() if s['case_id'] and s['max_spend_usd'] is None)}")
    overlap = req_ids & sample_ids
    r.bullet(f"case_id overlap between scored and sample requests: {len(overlap)} {sorted(overlap, key=_id_key)[:10]}")

    # Ads / brands / campaigns
    ad_src = Counter((a["ad_source"]) for a in ads.values())
    r.bullet(f"ads by ad_source: {dict(ad_src)}")
    camp_ads = defaultdict(Counter)
    for a in ads.values():
        camp_ads[a["campaign_id"]][a["ad_source"]] += 1
    r.bullet("campaigns in ads.sqlite: " + str(len(camp_ads)) + "; campaigns with 0 peer ads: "
             + str(sorted(c for c, v in camp_ads.items() if v.get("peer", 0) == 0)))
    brands_by_source = defaultdict(set)
    for a in ads.values():
        brands_by_source[a["ad_source"]].add(a["brand"])
    for src, b in sorted(brands_by_source.items()):
        r.bullet(f"brands with `{src}` ads ({len(b)}): {', '.join(sorted(b))}")
    multi_brand = {c: sorted({a['brand'] for a in ads.values() if a['campaign_id'] == c and a['ad_source'] == 'campaign'})
                   for c in camp_ads}
    odd = {c: b for c, b in multi_brand.items() if len(b) != 1}
    r.bullet(f"campaigns whose own (campaign-source) ads span ≠1 brand: {odd or 'none'}")
    empty_copy = sum(1 for a in ads.values() if not a["ad_copy"])
    empty_cta = sum(1 for a in ads.values() if not a["cta"])
    empty_media = sum(1 for a in ads.values() if not a["media_path"])
    r.bullet(f"ads with NULL/empty ad_copy: {empty_copy}; NULL/empty cta: {empty_cta}; empty media_path: {empty_media}")

    # Media path resolution
    missing_media, resolved, multi = [], 0, 0
    for a in ads.values():
        mp = a["media_path"]
        if not mp:
            continue
        parts = media_parts(mp)
        if len(parts) > 1:
            multi += 1
        for part in parts:
            cand = [DATASET / part, DATASET / "media" / part, REPO_ROOT / part]
            if any(c.exists() for c in cand):
                resolved += 1
            else:
                missing_media.append((a["ad_id"], part))
    r.bullet(f"ads.media_path entries resolving to a file/dir: {resolved}; multi-part paths: {multi}; "
             f"unresolved: {len(missing_media)} {missing_media[:6]}")
    examples = [a["media_path"] for a in ads.values() if a["media_path"]][:5]
    r.bullet(f"media_path examples: {examples}")

    # Deliveries per source
    dsrc = Counter(ads[d["ad_id"]]["ad_source"] for d in deliveries.values() if d["ad_id"] in ads)
    r.bullet(f"deliveries by ad_source: {dict(dsrc)}")
    peer_on_client_scope = sum(1 for d in deliveries.values()
                               if d["ad_id"] in ads and ads[d["ad_id"]]["ad_source"] == "peer"
                               and scopes.get(d["scope_id"], {}).get("case_id") is not None)
    client_on_peer_scope = sum(1 for d in deliveries.values()
                               if d["ad_id"] in ads and ads[d["ad_id"]]["ad_source"] == "campaign"
                               and d["scope_id"] in scopes and scopes[d["scope_id"]]["case_id"] is None)
    r.bullet(f"peer-ad deliveries on client (case) scopes: {peer_on_client_scope}; "
             f"campaign-ad deliveries on peer (NULL-case) scopes: {client_on_peer_scope}")
    # Delivery rows with clicks > impressions, zero spend, etc.
    bad_ctr = sum(1 for d in deliveries.values() if d["clicks"] > d["impressions"])
    zero_spend = sum(1 for d in deliveries.values() if d["spend_usd"] == 0)
    zero_impr = sum(1 for d in deliveries.values() if d["impressions"] == 0)
    r.bullet(f"deliveries with clicks > impressions: {bad_ctr}; spend 0: {zero_spend}; impressions 0: {zero_impr}")
    vs_null = sum(1 for d in deliveries.values() if d["video_starts"] is None)
    r.bullet(f"deliveries with video_starts NULL: {vs_null}; interactions NULL: "
             f"{sum(1 for d in deliveries.values() if d['interactions'] is None)}")
    # Video starts on non-video ads
    nonvideo_with_starts = sum(1 for d in deliveries.values() if d["video_starts"] is not None and d["ad_id"] in ads
                               and not ads[d["ad_id"]]["media_path"].lower().endswith(".mp4"))
    r.bullet(f"deliveries with video_starts NOT NULL whose ad media_path is not an .mp4: {nonvideo_with_starts}")
    # Delivery ad's campaign vs scope's case campaign
    req_campaign = {q["case_id"]: q["campaign_id"] for q in requests + samples}
    mism = 0
    for d in deliveries.values():
        s = scopes.get(d["scope_id"])
        a = ads.get(d["ad_id"])
        if s and a and s["case_id"] and req_campaign.get(s["case_id"]) and a["campaign_id"] != req_campaign[s["case_id"]]:
            mism += 1
    r.bullet(f"deliveries on a case scope whose ad.campaign_id ≠ the request's campaign_id: {mism}")

    # Outcome / secondary snapshot structure
    outs = rows_as_dicts("outcome_reports")
    secs = rows_as_dicts("secondary_reports")
    pend_o = sum(1 for o in outs if o["count"] is None)
    pend_o_settle = sum(1 for o in outs if o["count"] is None and o["settles_on"] is not None)
    r.bullet(f"outcome_reports with count NULL: {pend_o} (of which settles_on set → pending: {pend_o_settle}; "
             f"NULL count and NULL settles_on → unavailable: {pend_o - pend_o_settle}); count = 0: "
             f"{sum(1 for o in outs if o['count'] == 0)}")
    snaps = Counter((o["delivery_id"], o["event"]) for o in outs)
    r.bullet(f"(delivery, event) pairs in outcome_reports: {len(snaps)}; with >1 snapshot: "
             f"{sum(1 for v in snaps.values() if v > 1)}; max snapshots: {max(snaps.values())}")
    md_by_event = defaultdict(Counter)
    for o in outs:
        md_by_event[o["event"]][o["measurement_definition"]] += 1
    multi_def = {e: len(v) for e, v in md_by_event.items() if len(v) > 1}
    r.bullet(f"events with >1 distinct measurement_definition: {len(multi_def)} of {len(md_by_event)}")
    pend_s = sum(1 for s in secs if s["numerator"] is None)
    r.bullet(f"secondary_reports with numerator NULL: {pend_s} (settles_on set: "
             f"{sum(1 for s in secs if s['numerator'] is None and s['settles_on'])}); denominator 0: "
             f"{sum(1 for s in secs if s['denominator'] == 0)}; denominator NULL: "
             f"{sum(1 for s in secs if s['denominator'] is None)}; numerator 0: "
             f"{sum(1 for s in secs if s['numerator'] == 0)}")
    ssnaps = Counter((s["delivery_id"], s["metric"]) for s in secs)
    r.bullet(f"(delivery, metric) pairs in secondary_reports: {len(ssnaps)}; with >1 snapshot: "
             f"{sum(1 for v in ssnaps.values() if v > 1)}")
    deliveries_without_outcome = set(deliveries) - {o["delivery_id"] for o in outs}
    deliveries_without_secondary = set(deliveries) - {s["delivery_id"] for s in secs}
    r.bullet(f"deliveries with no outcome_reports: {len(deliveries_without_outcome)}; "
             f"with no secondary_reports: {len(deliveries_without_secondary)}")

    # Cutoff / as_of leakage potential
    all_req = requests + samples
    after_cutoff_o = after_cutoff_s = after_cutoff_d = total_o = total_s = total_d = 0
    scopes_by_case = defaultdict(set)
    for s in scopes.values():
        if s["case_id"]:
            scopes_by_case[s["case_id"]].add(s["scope_id"])
    dels_by_scope = defaultdict(list)
    for d in deliveries.values():
        dels_by_scope[d["scope_id"]].append(d)
    outs_by_del = defaultdict(list)
    for o in outs:
        outs_by_del[o["delivery_id"]].append(o)
    secs_by_del = defaultdict(list)
    for s in secs:
        secs_by_del[s["delivery_id"]].append(s)
    cases_with_future = 0
    for q in all_req:
        as_of = q["as_of"]
        fut = False
        for sid in scopes_by_case.get(q["case_id"], ()):
            for d in dels_by_scope.get(sid, ()):
                total_d += 1
                if d["delivery_date"] > as_of:
                    after_cutoff_d += 1
                    fut = True
                for o in outs_by_del[d["delivery_id"]]:
                    total_o += 1
                    if o["reported_on"] > as_of:
                        after_cutoff_o += 1
                        fut = True
                for s in secs_by_del[d["delivery_id"]]:
                    total_s += 1
                    if s["reported_on"] > as_of:
                        after_cutoff_s += 1
                        fut = True
        cases_with_future += fut
    r.bullet(f"**Cutoff exposure (case-scope deliveries, joined per request):** deliveries dated after as_of "
             f"{after_cutoff_d}/{total_d}; outcome snapshots reported after as_of {after_cutoff_o}/{total_o}; "
             f"secondary snapshots reported after as_of {after_cutoff_s}/{total_s}; requests touching any "
             f"post-cutoff record: {cases_with_future}/{len(all_req)}")

    # AB tests
    ab = rows_as_dicts("ab_tests")
    comps = defaultdict(lambda: defaultdict(list))
    for a in ab:
        comps[a["comparison_id"]][a["arm_id"]].append(a["delivery_id"])
    arms_per = Counter(len(v) for v in comps.values())
    dels_per_arm = Counter(len(d) for v in comps.values() for d in v.values())
    r.bullet(f"ab_tests: {len(comps)} comparisons; arms per comparison {dict(arms_per)}; "
             f"deliveries per arm {dict(sorted(dels_per_arm.items()))}")
    arm_reuse = Counter(a["arm_id"] for a in ab)
    shared_arm_ids = Counter()
    for cid, arms in comps.items():
        for arm in arms:
            shared_arm_ids[arm] += 1
    r.bullet(f"arm_id values reused across comparisons: {sum(1 for v in shared_arm_ids.values() if v > 1)} "
             f"(arm ids are {'local to each comparison' if any(v > 1 for v in shared_arm_ids.values()) else 'globally unique'})")
    del_multi = Counter(a["delivery_id"] for a in ab)
    r.bullet(f"deliveries assigned to >1 (comparison, arm): {sum(1 for v in del_multi.values() if v > 1)}")
    same_fixed = same_changed = 0
    for cid in comps:
        crow = [a for a in ab if a["comparison_id"] == cid]
        same_fixed += len({a["held_fixed"] for a in crow}) == 1
        same_changed += len({a["changed_element"] for a in crow}) == 1
    r.bullet(f"ab_tests text fields are per-arm narratives (free text, not lists): comparisons with identical "
             f"held_fixed text across all rows {same_fixed}/{len(comps)}; identical changed_element text "
             f"{same_changed}/{len(comps)} — the agent must parse these sentences into varied/held_fixed lists")
    ab_after = sum(1 for a in ab if a["reported_on"] > max(q["as_of"] for q in requests + samples))
    r.bullet(f"ab_tests rows reported after the latest request as_of: {ab_after}")
    cross_scope = cross_ad = 0
    for cid, arms in comps.items():
        sc_ = {deliveries[d]["scope_id"] for ds in arms.values() for d in ds if d in deliveries}
        ad_ = {deliveries[d]["ad_id"] for ds in arms.values() for d in ds if d in deliveries}
        cross_scope += len(sc_) > 1
        cross_ad += len(ad_) > 1
    r.bullet(f"comparisons spanning >1 scope: {cross_scope}; spanning >1 ad: {cross_ad}")
    ex = next(iter(comps.items()))
    r.bullet(f"example comparison `{ex[0]}`: " + json.dumps({k: v for k, v in ex[1].items()}))
    ab_rows = [a for a in ab if a["comparison_id"] == ex[0]]
    r.bullet(f"example rows: {ab_rows[:2]}")

    # Video segments
    vs = rows_as_dicts("video_segment_metrics")
    seg_by_del = defaultdict(list)
    for v in vs:
        seg_by_del[v["delivery_id"]].append(v)
    gaps = overlaps = 0
    for d, segs in seg_by_del.items():
        by_date = defaultdict(list)
        for s in segs:
            by_date[s["reported_on"]].append(s)
        for lst in by_date.values():
            lst.sort(key=lambda s: s["segment_start_ms"])
            for a_, b_ in zip(lst, lst[1:]):
                if b_["segment_start_ms"] > a_["segment_end_ms"]:
                    gaps += 1
                elif b_["segment_start_ms"] < a_["segment_end_ms"]:
                    overlaps += 1
    nonvideo = sum(1 for d in seg_by_del if d in deliveries and deliveries[d]["ad_id"] in ads
                   and not ads[deliveries[d]["ad_id"]]["media_path"].lower().endswith(".mp4"))
    r.bullet(f"video_segment_metrics: {len(seg_by_del)} deliveries, segments per delivery "
             f"{min(map(len, seg_by_del.values()))}..{max(map(len, seg_by_del.values()))}; "
             f"gaps between consecutive segments: {gaps}; overlaps: {overlaps}; "
             f"segment deliveries whose ad is not an .mp4: {nonvideo}")
    lengths = Counter(v["segment_end_ms"] - v["segment_start_ms"] for v in vs)
    r.bullet(f"segment lengths (ms → count): {dict(sorted(lengths.items())[:15])}")
    r.bullet(f"example segment rows: {vs[:3]}")

    # Ad limits
    al = rows_as_dicts("ad_limits")
    pair = Counter((a["scope_id"], a["ad_id"]) for a in al)
    r.bullet(f"ad_limits: {len(pair)} distinct (scope, ad) pairs; pairs with >1 limit row: "
             f"{sum(1 for v in pair.values() if v > 1)}; rows with both max_spend_usd and remaining_capacity: "
             f"{sum(1 for a in al if a['max_spend_usd'] is not None and a['remaining_capacity'] is not None)}; "
             f"effective_on > reported_on: {sum(1 for a in al if a['effective_on'] > a['reported_on'])}")
    r.bullet(f"example ad_limits rows: {al[:3]}")

    # Example scope rows
    r.bullet(f"example client scope rows: {[s for s in scopes.values() if s['case_id']][:2]}")
    r.bullet(f"example peer scope rows: {[s for s in scopes.values() if not s['case_id']][:2]}")
    r.bullet(f"example delivery rows: {list(deliveries.values())[:2]}")
    r.bullet(f"example outcome rows: {outs[:3]}")
    r.bullet(f"example secondary rows: {secs[:3]}")


def section_alignment(r: Report, t: dict, requests: list[dict], samples: list[dict]) -> None:
    """Request-field ↔ database alignment that the agent will depend on."""
    r.h(2, "3b. Request ↔ database alignment, cutoff exposure, label hygiene")

    def dicts(table: str) -> list[dict]:
        cols = t[table]["columns"]
        return [dict(zip(cols, row)) for row in t[table]["rows"]]

    scopes = dicts("case_scopes")
    dels = dicts("delivery_report")
    outs = dicts("outcome_reports")
    secs = dicts("secondary_reports")
    ads = {a["ad_id"]: a for a in dicts("ads")}
    scope_ids_by_case = defaultdict(set)
    for s in scopes:
        if s["case_id"]:
            scope_ids_by_case[s["case_id"]].add(s["scope_id"])
    dels_by_scope = defaultdict(list)
    for d in dels:
        dels_by_scope[d["scope_id"]].append(d)
    ev_by_del = defaultdict(set)
    for o in outs:
        ev_by_del[o["delivery_id"]].add(o["event"])
    met_by_del = defaultdict(set)
    for s in secs:
        met_by_del[s["delivery_id"]].add(s["metric"])
    all_events = {o["event"] for o in outs}
    all_metrics = {s["metric"] for s in secs}

    for label, reqs in (("scored", requests), ("sample", samples)):
        ev_hit = ev_glob = met_hit = met_glob = 0
        miss_ev, miss_met = Counter(), Counter()
        for q in reqs:
            case_dels = [d for sid in scope_ids_by_case[q["case_id"]] for d in dels_by_scope[sid]]
            evs = set().union(*(ev_by_del[d["delivery_id"]] for d in case_dels)) if case_dels else set()
            mets = set().union(*(met_by_del[d["delivery_id"]] for d in case_dels)) if case_dels else set()
            if q["success_event"] in evs:
                ev_hit += 1
            else:
                miss_ev[q["success_event"]] += 1
            ev_glob += q["success_event"] in all_events
            if q["secondary_metric"] in mets:
                met_hit += 1
            else:
                miss_met[q["secondary_metric"]] += 1
            met_glob += q["secondary_metric"] in all_metrics
        r.bullet(f"**{label}** requests: `success_event` found among the case's own outcome events "
                 f"{ev_hit}/{len(reqs)} (anywhere in outcome_reports {ev_glob}/{len(reqs)}); "
                 f"`secondary_metric` found among the case's own secondary metrics {met_hit}/{len(reqs)} "
                 f"(anywhere {met_glob}/{len(reqs)})")
        if miss_ev:
            r.bullet(f"{label} success_event names NOT present for the case: {dict(miss_ev.most_common(10))}")
        if miss_met:
            r.bullet(f"{label} secondary_metric names NOT present for the case: {dict(miss_met.most_common(12))}")

    # Example of the event/metric names present for a mismatching sample case
    for q in samples:
        case_dels = [d for sid in scope_ids_by_case[q["case_id"]] for d in dels_by_scope[sid]]
        mets = set().union(*(met_by_del[d["delivery_id"]] for d in case_dels)) if case_dels else set()
        if q["secondary_metric"] not in mets:
            r.bullet(f"example: `{q['case_id']}` asks for secondary_metric `{q['secondary_metric']}`; its deliveries "
                     f"report {sorted(mets)}")
            break

    stage_events = defaultdict(set)
    for o in outs:
        stage_events[o["stage"]].add(o["event"])
    r.bullet(f"distinct outcome events: {len(all_events)} (funnel {len(stage_events['funnel'])}, outcome "
             f"{len(stage_events['outcome'])}); events used as both stages: "
             f"{sorted(stage_events['funnel'] & stage_events['outcome']) or 'none'}")
    r.bullet(f"distinct secondary metrics: {len(all_metrics)}")

    # Cutoff exposure across every dated table, per request
    req_all = requests + samples
    case_of_scope = {s["scope_id"]: s["case_id"] for s in scopes}
    as_of = {q["case_id"]: q["as_of"] for q in req_all}
    deadline = {q["case_id"]: q["decision_deadline"] for q in req_all}
    del_case = {d["delivery_id"]: case_of_scope.get(d["scope_id"]) for d in dels}
    rows = []
    for table, date_col, key in (("ab_tests", "reported_on", "delivery"),
                                 ("video_segment_metrics", "reported_on", "delivery"),
                                 ("ad_limits", "reported_on", "scope"),
                                 ("ad_limits", "effective_on", "scope"),
                                 ("outcome_reports", "settles_on", "delivery"),
                                 ("secondary_reports", "settles_on", "delivery")):
        n = after = between = 0
        for row in dicts(table):
            case = del_case.get(row["delivery_id"]) if key == "delivery" else case_of_scope.get(row["scope_id"])
            if not case or row[date_col] is None:
                continue
            n += 1
            if row[date_col] > as_of[case]:
                after += 1
                if row[date_col] <= deadline[case]:
                    between += 1
        rows.append([f"{table}.{date_col}", n, after, between])
    r.p("")
    r.p("Records attached to a request's own scopes, dated after that request's `as_of` "
        "(`≤ deadline` = would settle before the decision deadline):")
    r.p("")
    r.table(["table.column", "rows tied to a case", "> as_of", "of which ≤ decision_deadline"], rows)

    # Label hygiene: values that collide after normalisation
    for table, colname in (("case_scopes", "age_band"), ("ads", "cta"), ("case_scopes", "region"),
                           ("case_scopes", "audience"), ("case_scopes", "language")):
        vals = Counter(row[colname] for row in dicts(table) if row[colname])
        groups = defaultdict(list)
        for v in vals:
            groups[norm_label(v)].append(v)
        coll = {k: v for k, v in groups.items() if len(v) > 1}
        r.bullet(f"`{table}.{colname}` raw values colliding after case/dash/space normalisation: "
                 + (", ".join(" = ".join(repr(x) for x in v) for v in coll.values()) if coll else "none"))
    lang_scopes = Counter(s["language"] for s in scopes if s["language"] and not s["language"].startswith("en"))
    r.bullet(f"non-English audience language scopes: {dict(lang_scopes)}")
    ages = Counter(s["age_band"] for s in scopes if s["age_band"])
    r.bullet(f"age_band uses en dash in {sum(v for k, v in ages.items() if '–' in k)} rows and hyphen in "
             f"{sum(v for k, v in ages.items() if '-' in k)} rows")

    # Ads with missing copy/cta
    no_copy = [f"{a['ad_id']}({a['brand']})" for a in ads.values() if not a["ad_copy"]]
    no_cta = [f"{a['ad_id']}({a['brand']})" for a in ads.values() if not a["cta"]]
    r.bullet(f"ads with NULL ad_copy: {no_copy}")
    r.bullet(f"ads with NULL cta: {no_cta}")

    # Fanout specifics
    fan = [a for a in ads.values() if a["brand"] == "Fanout"]
    fan_scopes = Counter((s["platform"], s["channel"]) for s in scopes if s["platform"] == "Fanout")
    r.bullet(f"Fanout ads ({len(fan)}): " + "; ".join(
        f"{a['ad_id']} media={'yes' if a['media_path'] else 'none'} cta={a['cta']!r}" for a in fan))
    r.bullet(f"case_scopes with platform 'Fanout' (in-product placements, not a social network): {dict(fan_scopes)}")
    r.bullet(f"Fanout ad copy example: {fan[0]['ad_copy']!r}" if fan else "no Fanout ads")


def _id_key(s: str) -> tuple:
    m = ID_RE.match(s)
    return (m.group(1), int(m.group(2))) if m else (s, 0)


def section_requests(r: Report, name: str) -> tuple[list[str], list[dict]]:
    path = DATASET / name
    header, rows, raw = read_csv(path)
    r.h(3, f"`{name}` — {len(rows)} rows")
    r.p(f"File profile: {byte_profile(raw)}")
    r.p("")
    r.p("Header: `" + ",".join(header) + "`")
    r.p("")
    prof = []
    for c in header:
        vals = [row[c] for row in rows]
        empty = sum(1 for v in vals if v == "")
        nonempty = [v for v in vals if v != ""]
        distinct = Counter(nonempty)
        if nonempty and all(DATE_RE.match(v) for v in nonempty):
            detail = f"dates {min(nonempty)} → {max(nonempty)}"
        elif nonempty and all(num(v) is not None for v in nonempty):
            ns = [num(v) for v in nonempty]
            detail = f"numeric {min(ns):g} → {max(ns):g} (mean {statistics.fmean(ns):.2f})"
        elif nonempty and (ids := id_summary(list(distinct))):
            detail = ids
        elif nonempty:
            lens = [len(v) for v in nonempty]
            detail = f"text len {min(lens)}..{max(lens)}"
        else:
            detail = "all empty"
        newline_cells = sum(1 for v in vals if "\n" in v or "\r" in v)
        prof.append([c, empty, len(distinct), detail, newline_cells])
    r.table(["column", "empty", "distinct", "profile", "cells w/ newline"], prof)
    for c in header:
        if c in CSV_ENUM_COLUMNS:
            distinct = Counter(row[c] for row in rows)
            if len(distinct) <= 60:
                r.p(f"Distinct `{c}` values:")
                r.p("")
                r.table(["value", "rows"], sorted(distinct.items(), key=lambda kv: (-kv[1], kv[0])))
    # Questions: dollar amounts, prices, "test" mentions
    q = [row["question"] for row in rows]
    pats = {
        "$ amount": r"\$\d",
        "'test'": r"\btest",
        "'fee'": r"\bfees?\b",
        "'per arm'/'each arm'": r"\b(per|each) arm",
        "'timestamp'": r"timestamp",
        "'brief'/'new creative'": r"\bbrief\b|new creative",
        "'pending'": r"\bpending\b",
        "'language'": r"\blanguage\b",
        "'peer'/'competitor'": r"\bpeer\b|competitor",
        "explicit ad_N mention": r"\bad_\d+\b",
        "explicit delivery/scope id": r"\b(delivery|scope)_\d+\b",
        "'at least N'": r"at least \d+",
        "a calendar date": r"\d{4}-\d{2}-\d{2}",
    }
    r.bullet("question phrase frequency: " + "; ".join(
        f"{label}: {sum(bool(re.search(p, x, re.I)) for x in q)}" for label, p in pats.items()))
    bud_in_q = sum(1 for row in rows if row["budget_usd"] and f"${row['budget_usd']}" not in row["question"])
    r.bullet(f"rows whose budget_usd does not literally appear as `$<budget>` in the question: {bud_in_q}")
    dl = sum(1 for row in rows if row["decision_deadline"] and row["as_of"] and row["decision_deadline"] < row["as_of"])
    r.bullet(f"rows with decision_deadline < as_of: {dl}")
    dup = [k for k, v in Counter(row["case_id"] for row in rows).items() if v > 1]
    r.bullet(f"duplicate case_ids: {dup}")
    r.bullet(f"campaigns referenced: {len({row['campaign_id'] for row in rows})}")
    r.p("")
    r.p("Representative rows (first 3):")
    r.p("")
    r.code(json.dumps(rows[:3], indent=2, ensure_ascii=False), "json")
    return header, rows


def section_sample_output(r: Report, samples: list[dict], tables: dict, contract_keys: dict) -> None:
    path = DATASET / "sample_output.csv"
    header, rows, raw = read_csv(path)
    r.h(2, f"5. `sample_output.csv` — {len(rows)} worked plans")
    r.p(f"File profile: {byte_profile(raw)}")
    r.p("")
    r.bullet(f"Header matches the published contract exactly: {header == EXPECTED_HEADER}")
    tmpl_header, _, tmpl_raw = read_csv(DATASET / "output.csv")
    r.bullet(f"`dataset/output.csv` template: header == contract: {tmpl_header == EXPECTED_HEADER}; "
             f"{byte_profile(tmpl_raw)}")
    sample_by_id = {s["case_id"]: s for s in samples}
    r.bullet(f"case_id coverage vs sample_marketing_requests: {len(set(sample_by_id) & {x['case_id'] for x in rows})}"
             f"/{len(sample_by_id)}; extra ids: {sorted({x['case_id'] for x in rows} - set(sample_by_id))}")

    # Compactness check
    noncompact = Counter()
    for row in rows:
        for c in JSON_COLUMNS:
            v = row[c]
            try:
                obj = json.loads(v)
            except json.JSONDecodeError:
                noncompact[(c, "unparseable")] += 1
                continue
            if json.dumps(obj, separators=(",", ":"), ensure_ascii=False) != v:
                noncompact[(c, "not byte-identical to compact re-serialisation")] += 1
            if "\n" in v:
                noncompact[(c, "contains newline")] += 1
            if not isinstance(obj, list) or not all(isinstance(e, dict) for e in obj):
                noncompact[(c, "not array-of-objects")] += 1
    r.bullet(f"JSON cell format issues: {dict(noncompact) or 'none — every cell is compact single-line array-of-objects JSON'}")
    rnl = sum(1 for row in rows if "\n" in row["rationale"])
    r.bullet(f"rationale cells containing newlines: {rnl}; rationale length "
             f"{min(len(x['rationale']) for x in rows)}..{max(len(x['rationale']) for x in rows)}")

    # [] frequency
    r.h(3, "Empty-array frequency per JSON column")
    rows_tbl = []
    for c in JSON_COLUMNS:
        lens = [len(json.loads(row[c])) for row in rows]
        rows_tbl.append([c, sum(1 for n in lens if n == 0), f"{min(lens)}..{max(lens)}",
                         f"{statistics.fmean(lens):.2f}"])
    r.table(["column", "rows with []", "entries/row range", "mean entries"], rows_tbl)

    # Key inventory
    r.h(3, "Complete JSON key inventory (all 37 rows)")
    r.p("`rows` = number of plans in which the path appears; `occurrences` = total objects carrying it. "
        "Type tallies separate numeric zero from non-zero and JSON null. `in contract example?` compares "
        "against the parsed examples in `output_json.md`.")
    contract_all = {p for ps in contract_keys.values() for p in ps}
    for c in JSON_COLUMNS:
        paths: Counter = Counter()
        types: Counter = Counter()
        values: dict[str, Counter] = defaultdict(Counter)
        rows_with: dict[str, set] = defaultdict(set)
        for row in rows:
            obj = json.loads(row[c])
            p_row: Counter = Counter()
            walk_paths(obj, "", p_row, types, values)
            for p, n in p_row.items():
                paths[p] += n
                rows_with[p].add(row["case_id"])
        r.h(4, f"`{c}`")
        tbl = []
        for p in sorted(paths, key=lambda s: (s.count("."), s)):
            tcounts = {t: n for (pp, t), n in types.items() if pp == p}
            in_contract = "yes" if p in contract_all else "**no**"
            tbl.append([f"`{p}`", len(rows_with[p]), paths[p],
                        ", ".join(f"{k}:{v}" for k, v in sorted(tcounts.items())), in_contract])
        r.table(["key path", "rows", "occurrences", "value types", "in contract example?"], tbl)
        # Enumerations of short scalar values
        for p in sorted(values):
            dist = values[p]
            if 1 < len(dist) <= 25 and all(len(k) <= 60 for k in dist) and not p.endswith(("_usd", "value", "limit")):
                r.p(f"Values of `{p}`: " + ", ".join(f"{k} ×{v}" for k, v in dist.most_common()))
                r.p("")
        # Null / zero summary per path
        nz = [[f"`{p}`", types.get((p, "null"), 0),
               types.get((p, "zero_int"), 0) + types.get((p, "zero_float"), 0)]
              for p in sorted(paths) if types.get((p, "null"), 0) or types.get((p, "zero_int"), 0)
              or types.get((p, "zero_float"), 0)]
        if nz:
            r.p("Paths carrying JSON `null` or numeric `0`:")
            r.p("")
            r.table(["key path", "null", "0"], nz)

    # Status ↔ value coupling in decision metrics
    r.h(3, "Metric status ↔ value coupling (decision_metrics_json)")
    coupling = Counter()
    for row in rows:
        for m in json.loads(row["decision_metrics_json"]):
            for side in ("primary", "secondary"):
                d = m.get(side)
                if not isinstance(d, dict):
                    coupling[(side, "absent/non-object", "", "")] += 1
                    continue
                v = d.get("value")
                vt = "null" if v is None else ("0" if v == 0 else "number")
                ml = d.get("meets_limit", "n/a") if side == "secondary" else "n/a"
                coupling[(side, d.get("status"), vt, json.dumps(ml))] += 1
    r.table(["side", "status", "value", "meets_limit", "count"],
            [list(k) + [v] for k, v in sorted(coupling.items(), key=str)])
    names = Counter()
    for row in rows:
        for m in json.loads(row["decision_metrics_json"]):
            for side in ("primary", "secondary"):
                if isinstance(m.get(side), dict):
                    names[(side, m[side].get("name"), m[side].get("unit"))] += 1
    r.p("Metric names/units:")
    r.p("")
    r.table(["side", "name", "unit", "count"], [list(k) + [v] for k, v in sorted(names.items(), key=str)])

    # Budget reconciliation
    r.h(3, "Budget reconciliation: `budget_usd − Σ allocation_usd = unallocated_budget_usd`")
    scopes = {row[0]: dict(zip(tables["case_scopes"]["columns"], row)) for row in tables["case_scopes"]["rows"]}
    ads = {row[0]: dict(zip(tables["ads"]["columns"], row)) for row in tables["ads"]["rows"]}
    recon = []
    issues = Counter()
    for row in rows:
        req = sample_by_id.get(row["case_id"], {})
        budget = num(req.get("budget_usd", ""))
        allocs = json.loads(row["allocations_json"])
        total = sum(a.get("allocation_usd") or 0 for a in allocs)
        un = num(row["unallocated_budget_usd"])
        ok = budget is not None and un is not None and abs(budget - total - un) < 0.005
        notes = []
        for a in allocs:
            sid = (a.get("scope") or {}).get("scope_id")
            s = scopes.get(sid)
            ad = ads.get(a.get("ad_variant_id"))
            if s is None:
                notes.append(f"{sid}: unknown scope")
                issues["unknown scope"] += 1
                continue
            if s["case_id"] != row["case_id"]:
                notes.append(f"{sid} belongs to {s['case_id']}")
                issues["scope from another case"] += 1
            if s["eligible"] != 1:
                notes.append(f"{sid} eligible={s['eligible']}")
                issues["ineligible scope funded"] += 1
            if s["max_spend_usd"] is not None and a["allocation_usd"] > s["max_spend_usd"] + 1e-9:
                notes.append(f"{sid} alloc {a['allocation_usd']} > cap {s['max_spend_usd']}")
                issues["over scope cap"] += 1
            if ad is None:
                notes.append(f"{a.get('ad_variant_id')}: unknown ad")
                issues["unknown ad"] += 1
            elif ad["campaign_id"] != req.get("campaign_id") or ad["ad_source"] != "campaign":
                notes.append(f"{ad['ad_id']} campaign={ad['campaign_id']} source={ad['ad_source']}")
                issues["ad not the client's own campaign ad"] += 1
        if not ok:
            issues["budget does not reconcile"] += 1
        if un == 0:
            issues["fully allocated (unallocated 0)"] += 1
        if not allocs:
            issues["no allocation (all unallocated)"] += 1
        recon.append([row["case_id"], req.get("budget_usd"), len(allocs), f"{total:g}",
                      row["unallocated_budget_usd"], "OK" if ok else "**MISMATCH**", "; ".join(notes)])
    r.table(["case_id", "budget_usd", "#allocs", "Σ allocation", "unallocated", "reconciles", "eligibility notes"], recon)
    r.bullet(f"Summary: {dict(issues)}")
    un_types = Counter(type_name(json.loads(x["unallocated_budget_usd"])) if x["unallocated_budget_usd"] else "empty"
                       for x in rows)
    lit = Counter("int-literal" if re.fullmatch(r"-?\d+", x["unallocated_budget_usd"]) else "decimal-literal"
                  for x in rows)
    r.bullet(f"`unallocated_budget_usd` literal forms: {dict(lit)}; JSON types {dict(un_types)}")
    blit = Counter("int-literal" if re.fullmatch(r"-?\d+", s["budget_usd"]) else "decimal-literal" for s in samples)
    r.bullet(f"sample request `budget_usd` literal forms: {dict(blit)} (e.g. '180.0' in, '15' out)")
    alloc_lit = Counter()
    for row in rows:
        for a in json.loads(row["allocations_json"]):
            alloc_lit["int" if isinstance(a["allocation_usd"], int) else type(a["allocation_usd"]).__name__] += 1
    r.bullet(f"allocation_usd literal types: {dict(alloc_lit)}")

    # Evidence source_id prefixes
    r.h(3, "Evidence/source ID namespaces used in worked plans")
    prefixes = Counter()
    for row in rows:
        for c in JSON_COLUMNS:
            for m in re.finditer(r'"(?:source_id|comparison_id)":"([^"]+)"', row[c]):
                pm = ID_RE.match(m.group(1))
                prefixes[(c, pm.group(1) if pm else m.group(1))] += 1
    r.table(["column", "id prefix", "count"], [[c, f"`{p}`", n] for (c, p), n in sorted(prefixes.items())])
    db_prefixes = Counter()
    for tname, t in tables.items():
        for ci, cname in enumerate(t["columns"]):
            if cname.endswith("_id"):
                for row in t["rows"]:
                    v = row[ci]
                    if isinstance(v, str) and (pm := ID_RE.match(v)):
                        db_prefixes[(tname, cname, pm.group(1))] += 1
    r.p("ID prefixes present in the databases (for mapping citations back to records):")
    r.p("")
    r.table(["table", "column", "prefix", "rows"], [[a, b, f"`{c}`", n] for (a, b, c), n in sorted(db_prefixes.items())])

    # Does each cited source_id exist?
    all_ids = set()
    for t in tables.values():
        for row in t["rows"]:
            for v in row:
                if isinstance(v, str) and ID_RE.match(v):
                    all_ids.add(v)
    all_ids |= set(sample_by_id)
    unresolved = Counter()
    for row in rows:
        for e in json.loads(row["evidence_refs_json"]):
            sid = e.get("source_id")
            if sid not in all_ids:
                unresolved[sid] += 1
    r.bullet(f"evidence source_ids not found verbatim in any database id/case_id: {len(unresolved)} distinct "
             f"{dict(list(unresolved.most_common(12)))}")

    r.h(3, "Two worked plans in full (pretty-printed)")
    for row in rows[:2]:
        pretty = {k: (json.loads(row[k]) if k in JSON_COLUMNS else row[k]) for k in header}
        r.code(json.dumps(pretty, indent=2, ensure_ascii=False), "json")


def section_briefs(r: Report, tables: dict, requests: list[dict], samples: list[dict]) -> None:
    d = DATASET / "campaign_briefs"
    files = sorted(d.glob("*"))
    r.h(2, f"6. Campaign briefs — {len(files)} files in `dataset/campaign_briefs/`")
    info = []
    heading_sets = Counter()
    label_sets = Counter()
    parsed = {}
    for f in files:
        raw = f.read_bytes()
        text = raw.decode("utf-8").replace("\r\n", "\n")
        title = next((ln for ln in text.split("\n") if ln.startswith("# ")), "")
        h2 = tuple(ln[3:].strip() for ln in text.split("\n") if ln.startswith("## "))
        labels = tuple(m.group(1).strip() for m in re.finditer(r"^\s*-\s*\*\*(.+?)\*\*", text, re.M))
        cid = re.search(r"`(campaign_\d+)`", text)
        budget = re.search(r"\*\*Total budget\*\*\s*USD\s*([\d,]+(?:\.\d+)?)", text)
        test = re.search(r"\*\*Testing allowance\*\*\s*(.+)", text)
        heading_sets[h2] += 1
        label_sets[labels] += 1
        parsed[f.name] = dict(title=title, h2=h2, labels=labels, cid=cid.group(1) if cid else None,
                              budget=budget.group(1) if budget else None,
                              test=test.group(1).strip() if test else None, size=len(raw),
                              words=len(text.split()), ext=f.suffix)
    modal_h2 = heading_sets.most_common(1)[0][0]
    modal_labels = label_sets.most_common(1)[0][0]
    r.p(f"Modal section layout ({heading_sets[modal_h2]}/{len(files)} files): " + " → ".join(f"`## {h}`" for h in modal_h2))
    r.p("")
    r.p(f"Modal bold-label layout ({label_sets[modal_labels]}/{len(files)} files): " + ", ".join(f"`{x}`" for x in modal_labels))
    r.p("")
    ads_camp = {row[1] for row in tables["ads"]["rows"]}
    req_camp = Counter(q["campaign_id"] for q in requests)
    sam_camp = Counter(q["campaign_id"] for q in samples)
    brand_of = defaultdict(set)
    for row in tables["ads"]["rows"]:
        a = dict(zip(tables["ads"]["columns"], row))
        if a["ad_source"] == "campaign":
            brand_of[a["campaign_id"]].add(a["brand"])
    for name, p in parsed.items():
        anomalies = []
        if p["ext"] != ".md":
            anomalies.append(f"extension {p['ext']}")
        if p["h2"] != modal_h2:
            anomalies.append(f"sections differ: {list(p['h2'])}")
        if p["labels"] != modal_labels:
            extra = [x for x in p["labels"] if x not in modal_labels]
            missing = [x for x in modal_labels if x not in p["labels"]]
            anomalies.append(f"labels +{extra} −{missing}")
        if not p["cid"]:
            anomalies.append("no campaign ID")
        elif p["cid"] not in ads_camp:
            anomalies.append(f"{p['cid']} has no ads")
        media_dir = DATASET / "media" / Path(name).stem
        if not media_dir.exists():
            anomalies.append("no media/<stem>/ folder")
        info.append([name, p["cid"], p["title"][2:], p["budget"], (p["test"] or "—"),
                     ", ".join(sorted(brand_of.get(p["cid"], []))) or "—",
                     req_camp.get(p["cid"], 0), sam_camp.get(p["cid"], 0), p["words"],
                     "; ".join(anomalies) or "—"])
    r.table(["file", "campaign_id", "title", "total budget", "testing allowance", "ads.brand",
             "#scored req", "#sample req", "words", "anomalies vs modal layout"], info)
    cids = Counter(p["cid"] for p in parsed.values())
    r.bullet(f"duplicate campaign IDs across briefs: {[c for c, n in cids.items() if n > 1] or 'none'}")
    all_req_camps = set(req_camp) | set(sam_camp)
    r.bullet(f"request campaign_ids with no brief: {sorted(all_req_camps - set(cids))}")
    r.bullet(f"ads.sqlite campaign_ids with no brief: {sorted(ads_camp - set(cids))}")
    for name in ("starbucks.md", "att.md"):
        r.h(3, f"Full example: `{name}`")
        r.lines += ["````markdown", (d / name).read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n"), "````"]
    for name, p in parsed.items():
        if p["h2"] != modal_h2 or p["labels"] != modal_labels:
            r.h(3, f"Anomalous brief in full: `{name}`")
            r.lines += ["````markdown", (d / name).read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n"), "````"]
    if "fanout.md" in parsed and parsed["fanout.md"]["h2"] == modal_h2:
        p = parsed["fanout.md"]
        r.h(3, "`fanout.md` (flagged by request)")
        r.bullet(f"Section/label layout matches the modal brief: sections={p['h2'] == modal_h2}, labels={p['labels'] == modal_labels}")
        r.bullet(f"campaign `{p['cid']}`; ads.brand for that campaign: {sorted(brand_of.get(p['cid'], []))}; "
                 f"media folder exists: {(DATASET / 'media' / 'fanout').exists()}")
        r.lines += ["````markdown", (d / "fanout.md").read_text(encoding="utf-8").replace("\r\n", "\n").rstrip("\n"), "````"]


def section_media(r: Report, tables: dict, env: dict) -> None:
    root = DATASET / "media"
    files = sorted(p for p in root.rglob("*") if p.is_file())
    r.h(2, "7. Media inventory — `dataset/media/`")
    ext = Counter(p.suffix.lower() for p in files)
    size_by_ext = Counter()
    for p in files:
        size_by_ext[p.suffix.lower()] += p.stat().st_size
    r.table(["extension", "files", "total size"],
            [[e, n, f"{size_by_ext[e] / 1e6:.2f} MB"] for e, n in sorted(ext.items())]
            + [["**all**", len(files), f"{sum(size_by_ext.values()) / 1e6:.2f} MB"]])
    dirs = sorted({p.parent.relative_to(root).as_posix() for p in files})
    nested = [d for d in dirs if "/" in d]
    r.bullet(f"brand folders: {len(dirs)}; nested deeper than one level: {nested or 'none'}")
    stray = [p.name for p in files if p.parent == root]
    r.bullet(f"files directly under media/ (no brand folder): {stray or 'none'}")

    ads = [dict(zip(tables["ads"]["columns"], row)) for row in tables["ads"]["rows"]]
    refs_by_file: dict[str, list[str]] = defaultdict(list)
    for a in ads:
        for part in media_parts(a["media_path"]):
            refs_by_file[part].append(a["ad_id"])
    frames_per_ad = Counter(len(media_parts(a["media_path"])) for a in ads)
    r.bullet(f"media files per ad (0 = text-only): {dict(sorted(frames_per_ad.items()))}; "
             f"carousel media_path values are newline-separated lists of frame paths")
    # Carousel detection: files sharing a base with -NN suffix
    car = defaultdict(list)
    for p in files:
        m = re.match(r"^(.*)-(\d{2})(\.\w+)$", p.name)
        if m:
            car[(p.parent.name, m.group(1))].append(p)
    r.h(3, f"Carousel groupings ({len(car)} groups, {sum(map(len, car.values()))} frames)")
    rows = []
    for (brand, base), members in sorted(car.items()):
        member_paths = {m.relative_to(DATASET).as_posix() for m in members}
        full, partial = [], []
        for a in ads:
            parts = set(media_parts(a["media_path"]))
            if parts and parts >= member_paths:
                full.append(a["ad_id"])
            elif parts & member_paths:
                partial.append(f"{a['ad_id']}({','.join(sorted(x[-6:-4] for x in parts & member_paths))})")
        rows.append([brand, base, len(members), ", ".join(full) or "—", ", ".join(partial) or "—"])
    r.table(["folder", "base name", "frames", "ads using ALL frames (carousel)",
             "ads using a single frame (frame no.)"], rows)

    # Per-file table with reference + probe
    r.h(3, "Per-file inventory")
    rows = []
    ffprobe = env.get("ffprobe_path")
    pil = env.get("PIL_ok")
    for p in files:
        rel_d = p.relative_to(DATASET).as_posix()
        rel_m = p.relative_to(root).as_posix()
        refs = sorted(set(refs_by_file.get(rel_d, [])), key=_id_key)
        meta = ""
        if p.suffix.lower() == ".mp4" and ffprobe:
            meta = probe(ffprobe, p)
        elif p.suffix.lower() in (".jpg", ".jpeg", ".png") and pil:
            try:
                from PIL import Image  # type: ignore
                with Image.open(p) as im:
                    meta = f"{im.width}×{im.height} {im.mode}"
            except Exception as exc:  # pragma: no cover
                meta = f"PIL error {exc}"
        rows.append([rel_m, f"{p.stat().st_size / 1024:.0f} KB", ", ".join(refs) or "**unreferenced**", meta])
    r.table(["file", "size", "ads (by media_path)", "probe"], rows)
    exist = {p.relative_to(DATASET).as_posix() for p in files}
    missing = sorted(set(refs_by_file) - exist)
    unref = [p.relative_to(DATASET).as_posix() for p in files if p.relative_to(DATASET).as_posix() not in refs_by_file]
    r.bullet(f"media paths in ads.sqlite with no file on disk: {missing or 'none'}")
    r.bullet(f"files on disk referenced by no ad: {unref or 'none'}")
    empty = [a["ad_id"] + "/" + a["brand"] for a in ads if not media_parts(a["media_path"])]
    r.bullet(f"ads with empty media_path (text-only creatives): {len(empty)} — {', '.join(empty)}")
    exts = Counter(Path(x).suffix.lower() for a in ads for x in media_parts(a["media_path"]))
    r.bullet(f"media path references in ads.sqlite by extension (frames counted individually): {dict(exts)}")
    vids = sum(1 for a in ads if any(x.endswith(".mp4") for x in media_parts(a["media_path"])))
    imgs = sum(1 for a in ads if media_parts(a["media_path"]) and not any(x.endswith(".mp4") for x in media_parts(a["media_path"])))
    r.bullet(f"ads by creative format: video {vids}, image/carousel {imgs}, text-only {len(empty)}")


def probe(ffprobe: str, p: Path) -> str:
    try:
        out = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                              "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate",
                              "-of", "json", str(p)], capture_output=True, text=True, timeout=30)
        data = json.loads(out.stdout or "{}")
        dur = float(data.get("format", {}).get("duration", 0))
        streams = data.get("streams", [])
        v = next((s for s in streams if s.get("codec_type") == "video"), {})
        a = next((s for s in streams if s.get("codec_type") == "audio"), None)
        return (f"{dur:.2f}s {v.get('codec_name', '?')} {v.get('width', '?')}×{v.get('height', '?')} "
                f"@{v.get('r_frame_rate', '?')} audio={'yes (' + a.get('codec_name', '') + ')' if a else 'no'}")
    except Exception as exc:  # pragma: no cover
        return f"ffprobe error {exc}"


def check_environment() -> dict:
    env: dict[str, Any] = {"python": sys.version.split()[0], "executable": sys.executable}
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        env[f"{tool}_path"] = path
        if path:
            try:
                out = subprocess.run([path, "-version"], capture_output=True, text=True, timeout=15)
                env[f"{tool}_version"] = (out.stdout.splitlines() or ["?"])[0]
            except Exception as exc:  # pragma: no cover
                env[f"{tool}_version"] = f"error {exc}"
    mods = {"cv2": "opencv-python", "PIL": "Pillow", "pydantic": "pydantic", "groq": "groq",
            "pytest": "pytest", "numpy": "numpy", "pandas": "pandas", "dotenv": "python-dotenv",
            "httpx": "httpx", "tenacity": "tenacity", "imageio_ffmpeg": "imageio-ffmpeg",
            "moviepy": "moviepy", "jsonschema": "jsonschema"}
    env["modules"] = {}
    for mod, dist in mods.items():
        try:
            m = importlib.import_module(mod)
            try:
                from importlib.metadata import version
                ver = version(dist)
            except Exception:
                ver = getattr(m, "__version__", None) or "?"
            env["modules"][mod] = f"installed {ver}"
        except Exception as exc:
            env["modules"][mod] = f"MISSING ({type(exc).__name__})"
    env["PIL_ok"] = env["modules"]["PIL"].startswith("installed")
    return env


def section_environment(r: Report, env: dict) -> None:
    r.h(2, "8. Local environment")
    r.bullet(f"Python {env['python']} at `{env['executable']}`")
    for tool in ("ffmpeg", "ffprobe"):
        r.bullet(f"`{tool}`: " + (f"`{env[tool + '_path']}` — {env.get(tool + '_version')}" if env[tool + "_path"]
                                  else "**not found on PATH**"))
    r.table(["module", "status"], sorted(env["modules"].items()))


# --------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    out = args.out.resolve()
    if DATASET.resolve() in out.parents or out == DATASET.resolve():
        print("refusing to write inside dataset/", file=sys.stderr)
        return 2

    before = sha_manifest(DATASET)
    env = check_environment()

    r = Report()
    r.p("# Dataset forensics — HackerRank Orchestrate December 2026")
    r.p("")
    r.p("Generated by `code/tools/inspect_dataset.py` (read-only; SQLite opened with "
        "`mode=ro&immutable=1`; dataset SHA-256 manifest verified unchanged after the run). "
        "Do not hand-edit; rerun the script instead.")
    r.p("")
    r.p(f"Dataset files hashed: {len(before)}")
    r.p("")
    r.lines += ANALYST_NOTES.rstrip("\n").split("\n")

    contract_keys = section_contract(r)
    tables = section_sqlite(r)
    _, requests = _load_requests_quiet("marketing_requests.csv")
    _, samples = _load_requests_quiet("sample_marketing_requests.csv")
    section_sqlite_relations(r, tables, requests, samples)
    section_alignment(r, tables, requests, samples)
    r.h(2, "4. Request CSVs")
    section_requests(r, "marketing_requests.csv")
    section_requests(r, "sample_marketing_requests.csv")
    sh, _ = _load_requests_quiet("sample_marketing_requests.csv")
    mh, _ = _load_requests_quiet("marketing_requests.csv")
    r.bullet(f"sample and scored request headers identical: {sh == mh}")
    section_sample_output(r, samples, tables, contract_keys)
    section_briefs(r, tables, requests, samples)
    section_media(r, tables, env)
    section_environment(r, env)

    after = sha_manifest(DATASET)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    r.h(2, "9. Integrity")
    r.bullet(f"dataset/ files before: {len(before)}, after: {len(after)}, changed/added/removed: {changed or 'none'}")

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(r.text().encode("utf-8"))  # UTF-8, LF only
    print(f"wrote {out} ({len(r.lines)} lines); dataset unchanged: {not changed}")
    return 1 if changed else 0


def _load_requests_quiet(name: str) -> tuple[list[str], list[dict]]:
    header, rows, _ = read_csv(DATASET / name)
    return header, rows


if __name__ == "__main__":
    sys.exit(main())
