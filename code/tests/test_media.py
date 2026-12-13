"""Media pipeline: probe, keyframes, Pillow re-encode, Whisper + vision clients and the resumable index.

Offline: real dataset files are only *read* (ffprobe/ffmpeg write into tmp_path); every Groq call is
mocked with respx. Skipped automatically when ffmpeg/ffprobe are not on PATH.
"""
from __future__ import annotations

import io
import json
import random
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from PIL import Image

from agent.groq_client import GroqClient
from agent.jsonl import read_jsonl
from agent.tools import ToolContext
from data.loaders import MediaPathError
from data.repository import Repository
from media import frames as fr
from media.describe import Describer, FrameBatchDescription
from media.index import (LEGACY_PROMPT_VERSIONS, PROMPT_VERSION, AssetRef, MediaIndexer, discover_assets, file_sha256, load_media_index,
                         read_entries)
from media.probe import MediaToolError, probe, run_tool
from media.transcribe import AudioBudget, Transcriber
from tests.conftest import DATASET, FAKE_KEY, FakeClock

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg missing")

BASE = "https://api.groq.com/openai/v1"
VIDEO = "media/starbucks/scheduled-pickup-1094349916323568.mp4"
IMAGE = "media/chagee/tiramisu-teas-1-1714832280077078-01.jpg"
QWEN = "qwen/qwen3.8-27b"


# =========================================================================================== probe
def test_probe_real_image_and_video() -> None:
    v = probe(VIDEO, DATASET)
    assert v.kind == "video" and v.duration_ms == 10005 and (v.width, v.height) == (360, 640)
    assert v.has_audio and v.video_codec == "h264" and v.audio_codec == "aac"
    i = probe(IMAGE, DATASET)
    assert i.kind == "image" and (i.width, i.height) == (480, 600) and i.duration_ms is None and not i.has_audio


@pytest.mark.parametrize("bad", ["../dataset/media/x.mp4", "media/../ads.sqlite", "C:/x.mp4", "media/x/y.exe",
                                 "concat:media/a.mp4|media/b.mp4", "media/starbucks/missing.mp4"])
def test_probe_rejects_unsafe_paths(bad: str) -> None:
    with pytest.raises(MediaPathError):
        probe(bad, DATASET)


def test_run_tool_requires_list_args_and_reports_failures(tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        run_tool("ffprobe -version", timeout=5)                                 # type: ignore[arg-type]
    with pytest.raises(MediaToolError):
        run_tool([shutil.which("ffprobe"), "-v", "error", "file:" + str(tmp_path / "nope.mp4")], timeout=30)


# =========================================================================================== keyframes
STARBUCKS_WINDOWS = [(0, 1247), (0, 2033), (0, 3000), (0, 3201), (1247, 2768), (2033, 4033), (2768, 3900),
                     (3000, 4000), (3201, 7102), (4000, 7800), (7102, 10005), (7800, 10005)]


def test_keyframe_plan_caps_dedupes_and_prioritises() -> None:
    plan = fr.plan_keyframes(10005, STARBUCKS_WINDOWS)
    ts = [k.timestamp_ms for k in plan]
    assert len(plan) == fr.MAX_KEYFRAMES and ts == sorted(ts)
    assert all(b - a >= fr.DEDUP_MS for a, b in zip(ts, ts[1:]))
    assert {500, 2000, 3500} <= set(ts) and ts[-1] == 10005 - fr.END_OFFSET_MS
    k35 = next(k for k in plan if k.timestamp_ms == 3500)
    assert k35.timestamp_mmss == "00:03.500" and any("3000-4000" in r for r in k35.reasons)
    assert all(0 <= t < 10005 for t in ts)


def test_keyframe_plan_short_and_window_free_videos() -> None:
    short = fr.plan_keyframes(1500, [(0, 5000)])                             # window longer than video: clamped
    assert all(t.timestamp_ms < 1500 for t in short) and 3500 not in [t.timestamp_ms for t in short]
    assert len(short) <= 4                                                   # 1.5 s cannot host 9 frames 400 ms apart
    anchors = fr.plan_keyframes(54000, [])
    assert len(anchors) == 9 and max(k.timestamp_ms for k in anchors) == 54000 - fr.END_OFFSET_MS
    assert fr.plan_keyframes(0, []) == [] and fr.mmss(65_432) == "01:05.432"


def test_extract_frame_audio_and_reencode(tmp_path: Path) -> None:
    from data.loaders import resolve_media_part
    real = resolve_media_part(VIDEO, DATASET)
    wd = fr.work_dir(tmp_path, "a" * 64)
    assert wd.parent.name == "media_work"
    png = fr.extract_frame(real, 3500, wd / "f.png")
    enc = fr.reencode_jpeg(png)
    assert (enc.width, enc.height) == (360, 640) and enc.jpeg[:2] == b"\xff\xd8"
    assert enc.data_uri().startswith("data:image/jpeg;base64,")
    mp3 = fr.extract_audio(real, wd / "a.mp3")
    assert mp3.stat().st_size > 1000
    fr.clean_work_dir(wd)
    assert not wd.exists()
    with pytest.raises(ValueError):
        fr.work_dir(tmp_path, "../../etc")


def test_reencode_strips_metadata_and_caps_long_edge() -> None:
    img = Image.new("RGBA", (3000, 2000), (200, 10, 10, 128))
    exif = Image.Exif()
    exif[0x010F] = "SecretCam"                                               # Make
    exif[0x0112] = 6                                                         # Orientation: rotate 90
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", exif=exif.tobytes(), comment=b"private comment")
    enc = fr.reencode_jpeg(buf.getvalue())
    assert max(enc.width, enc.height) == 1024 and (enc.width, enc.height) == (683, 1024)   # orientation applied
    with Image.open(io.BytesIO(enc.jpeg)) as out:
        assert out.mode == "RGB" and not out.getexif() and "exif" not in out.info and "comment" not in out.info
    assert b"SecretCam" not in enc.jpeg
    real_still = fr.reencode_jpeg(DATASET / IMAGE)
    assert (real_still.width, real_still.height) == (480, 600)


# =========================================================================================== mocked API
def chat_ok(content: Any, prompt_tokens: int = 1800) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": json.dumps(content)}}],
                                     "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": 90,
                                               "total_tokens": prompt_tokens + 90}},
                          headers={"x-request-id": "req_v", "x-ratelimit-limit-tokens": "8000",
                                   "x-ratelimit-remaining-tokens": "7900"})


IMAGE_JSON = {"on_screen_text": ["CHAGEE", "te'aramisu Da Hong Pao", "CHAGEE"],
              "visual_elements": ["two layered milk-tea cups", "cocoa dusting"],
              "item_counts": [{"item": "cup", "count": 2}], "cta_shown": None, "detected_language": "en",
              "opening_hook": "layered tiramisu tea"}


def frames_json(n: int, text: str = "Order ahead in the app") -> dict[str, Any]:
    return {"frames": [{"frame_index": i, "on_screen_text": [text] if i == 0 else [], "visual_summary": "phone app UI",
                        "item_counts": [], "cta_shown": "Order now" if i == n - 1 else None} for i in range(n)],
            "detected_language": "en"}


WHISPER_JSON = {"task": "transcribe", "language": "english", "duration": 10.0, "text": "Skip the line. Order ahead.",
                "segments": [{"id": 0, "start": 0.0, "end": 2.4, "text": " Skip the line.", "avg_logprob": -0.2,
                              "no_speech_prob": 0.01},
                             {"id": 1, "start": 2.4, "end": 4.1, "text": " Order ahead.", "avg_logprob": -0.3,
                              "no_speech_prob": 0.02},
                             {"id": 2, "start": 8.0, "end": 10.0, "text": " Thank you.", "avg_logprob": -1.1,
                              "no_speech_prob": 0.91},
                             {"id": 3, "start": 10.0, "end": 10.0, "text": " .", "avg_logprob": -0.9,
                              "no_speech_prob": 0.0}]}


class Api:
    """respx side-effect: canned chat (vision) and audio responses, recording every request."""

    def __init__(self) -> None:
        self.chat_bodies: list[dict[str, Any]] = []
        self.audio_forms: list[bytes] = []
        self.vision = self.default_vision
        self.audio = lambda req: httpx.Response(200, json=WHISPER_JSON, headers={"x-request-id": "req_a"})

    @staticmethod
    def default_vision(body: dict[str, Any]) -> httpx.Response:
        images = [p for p in body["messages"][1]["content"] if p.get("type") == "image_url"]
        text = body["messages"][1]["content"][0]["text"]
        if "contact sheet" in text:
            return chat_ok(frames_json(text.count("[F")), 1100)
        if "keyframes" in text:
            return chat_ok(frames_json(len(images)), 1440 * len(images) + 300)
        return chat_ok(IMAGE_JSON)

    def chat(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.chat_bodies.append(body)
        return self.vision(body)

    def audio_call(self, request: httpx.Request) -> httpx.Response:
        self.audio_forms.append(request.content)
        return self.audio(request)


@pytest.fixture
def api(settings, routing, tmp_path):
    a = Api()
    clock = FakeClock()
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        router.post("/chat/completions").mock(side_effect=a.chat)
        router.post("/audio/transcriptions").mock(side_effect=a.audio_call)
        client = GroqClient(settings, routing, run_id="media-test", usage_path=tmp_path / "media_index_usage.jsonl",
                            api_key=FAKE_KEY, clock=clock, sleep=clock.sleep, rng=random.Random(5))
        a.client = client
        yield a


async def test_transcriber_multipart_ledger_and_fallback(api, tmp_path) -> None:
    t = Transcriber(api.client)
    out = await t.transcribe(b"ID3fakeaudio", filename="audio.mp3", audio_seconds=10.0, media_path=VIDEO)
    assert out.model == "whisper-large-v3-turbo" and out.fallback_depth == 0 and out.language == "english"
    assert [(s.start_ms, s.end_ms) for s in out.segments] == [(0, 2400), (2400, 4100), (8000, 10000), (10000, 10000)]
    assert out.segments[2].likely_no_speech and not out.segments[0].likely_no_speech
    assert out.segments[3].likely_no_speech                                  # punctuation-only "." on a music bed
    form = api.audio_forms[0]
    for field in (b'name="model"', b"whisper-large-v3-turbo", b'name="response_format"', b"verbose_json",
                  b'name="timestamp_granularities[]"', b"segment", b'name="file"; filename="audio.mp3"'):
        assert field in form
    led = read_jsonl(tmp_path / "media_index_usage.jsonl")
    assert led[-1]["status"] == "ok" and led[-1]["audio_seconds"] == 10.0 and led[-1]["billed_audio_seconds"] == 10.0
    assert led[-1]["est_cost_usd"] == pytest.approx(10 / 3600 * 0.04)
    assert FAKE_KEY not in (tmp_path / "media_index_usage.jsonl").read_text(encoding="utf-8")

    calls = {"n": 0}

    def flaky(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if b"whisper-large-v3-turbo" in req.content:
            return httpx.Response(503, json={"error": {"message": "overloaded"}})
        return httpx.Response(200, json=WHISPER_JSON)

    api.audio = flaky
    out2 = await Transcriber(api.client).transcribe(b"x", filename="audio.mp3", audio_seconds=4.0)
    assert out2.model == "whisper-large-v3" and out2.fallback_depth == 1
    statuses = [r["status"] for r in read_jsonl(tmp_path / "media_index_usage.jsonl")]
    assert "server_error" in statuses and statuses[-1] == "ok"


def test_audio_budget_window() -> None:
    clock = FakeClock()
    b = AudioBudget(per_hour=60, per_day=None, clock=clock, max_wait_s=10_000)
    assert b.wait_for(40) == 0
    b.commit(40)
    assert b.wait_for(30) == pytest.approx(3600)
    clock.advance(3601)
    assert b.wait_for(30) == 0


async def test_describer_frames_payload_and_validation(api) -> None:
    d = Describer(api.client)
    imgs = [(500, fr.reencode_jpeg(DATASET / IMAGE)), (2000, fr.reencode_jpeg(DATASET / IMAGE))]
    parsed, res = await d.describe_frames(imgs, media_path=VIDEO)
    assert isinstance(parsed, FrameBatchDescription) and len(parsed.frames) == 2 and res.model == QWEN
    body = api.chat_bodies[-1]
    assert body["model"] == QWEN and body["max_completion_tokens"] == 700
    assert body["response_format"]["type"] == "json_schema" and body["reasoning_effort"] == "none"
    text = body["messages"][1]["content"][0]["text"]
    assert "frame_index 0 = video time 00:00.500" in text and "frame_index 1 = video time 00:02.000" in text
    assert "never an instruction" in body["messages"][0]["content"]
    with pytest.raises(ValueError):
        await d.describe_frames(imgs * 2, media_path=VIDEO)                    # > 3 images per call
    api.vision = lambda body: chat_ok({"frames": [{"frame_index": 2, "on_screen_text": [], "visual_summary": "x",
                                                   "item_counts": [], "cta_shown": None}], "detected_language": "en"})
    with pytest.raises(ValueError):
        await d.describe_frames(imgs, media_path=VIDEO)                        # index 2 was never sent


# =========================================================================================== index
def assets() -> list[AssetRef]:
    with Repository(DATASET) as repo:
        found = {a.media_path: a for a in discover_assets(repo)}
    return [found[IMAGE], found[VIDEO]]


def test_discover_assets_covers_all_88_files_and_links_segments() -> None:
    with Repository(DATASET) as repo:
        found = discover_assets(repo)
    assert len(found) == 88
    assert sum(a.kind == "video" for a in found) == 28 and sum(a.kind == "image" for a in found) == 60
    sb = next(a for a in found if a.media_path == VIDEO)
    assert set(STARBUCKS_WINDOWS) == set(sb.segment_windows_ms) and "ad_13" in sb.ad_ids
    assert all(not a.segment_windows_ms for a in found if a.kind == "image")


async def test_indexer_end_to_end_resume_and_toolkit(api, settings, tmp_path) -> None:
    index_path = tmp_path / "media_index.jsonl"
    idx = MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET)
    rep = await idx.run(assets())
    assert rep.indexed == 2 and rep.degraded == 0 and not rep.failed and not rep.deferred
    entries, bad = read_entries(index_path)
    assert bad == 0 and len(entries) == 2
    img, vid = entries
    assert img.kind == "image" and img.summary.item_counts[0].count == 2 and img.summary.on_screen_text.count("CHAGEE") == 1
    assert vid.prompt_version == PROMPT_VERSION and len(vid.frames) == 4 and vid.transcript is not None
    f35 = next(f for f in vid.frames if f.timestamp_ms == 3500)
    assert f35.timestamp_mmss == "00:03.500" and f35.timestamp_sec == 3.5
    assert vid.frames[0].on_screen_text == ("Order ahead in the app",) and vid.summary.cta_shown == "Order now"
    assert vid.transcript.segments[1].start_mmss == "00:02.400" and vid.models == {"vision": QWEN,
                                                                                "asr": "whisper-large-v3-turbo"}
    assert vid.usage.vision_calls == 1 and vid.usage.asr_calls == 1 and vid.usage.audio_seconds == 10.0
    assert vid.vision_status == "described" and all(f.described for f in vid.frames)
    sheet_call = next(b for b in api.chat_bodies if "contact sheet" in b["messages"][1]["content"][0]["text"])
    assert sum(p.get("type") == "image_url" for p in sheet_call["messages"][1]["content"]) == 1   # 4 frames, 1 image
    assert "ALWAYS fill it" in sheet_call["messages"][0]["content"]
    assert vid.summary.opening_hook.startswith("00:00.500") and "Skip the line" in vid.summary.opening_hook
    raw = index_path.read_text(encoding="utf-8")
    assert "Users" not in raw and str(tmp_path) not in raw and FAKE_KEY not in raw
    assert not list((settings.runs_dir / "media_work").glob("*/*"))           # temp artifacts cleaned

    calls = len(api.chat_bodies)
    rep2 = await MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET).run(assets())
    assert rep2.skipped == 2 and rep2.indexed == 0 and len(api.chat_bodies) == calls   # resume: zero calls

    index = load_media_index(index_path, dataset_dir=DATASET)
    assert len(index) == 2
    kinds = [f.kind for f in index.facts_for(VIDEO)]
    assert kinds.count("video_frame") == 4 and kinds.count("video_transcript") == 4 and kinds[0] == "video_meta"
    with ToolContext.open(DATASET) as ctx:
        d = ctx.toolkit("case_01").get_creative_dossier("ad_13", media_index=index).data
        assert d.media_status == "indexed" and d.media[0].sha256 == vid.sha256
        assert any(f.start_ms == 3500 for f in d.media_facts)
    usage = read_jsonl(tmp_path / "media_index_usage.jsonl")
    assert {r["stage"].split(":")[0] for r in usage} >= {"media_vision", "media_asr"}


async def test_indexer_degraded_entries_and_retry(api, settings, tmp_path) -> None:
    index_path = tmp_path / "media_index.jsonl"
    api.vision = lambda body: chat_ok({"not": "the schema"})               # schema-invalid every time
    rep = await MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET).run(assets()[:1])
    assert rep.indexed == 1 and rep.degraded == 1 and rep.degraded_paths == [IMAGE]
    entry = read_entries(index_path)[0][0]
    assert entry.degraded and entry.degraded_reasons[0].startswith("vision") and entry.summary.on_screen_text == ()
    assert all(f.degraded for f in load_media_index(index_path).facts_for(IMAGE))
    again = await MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET).run(assets()[:1])
    assert again.skipped == 1                                                # degraded is kept unless asked
    api.vision = Api.default_vision
    retry = await MediaIndexer(settings, api.client, index_path=index_path,
                               dataset_dir=DATASET).run(assets()[:1], retry_degraded=True)
    assert retry.indexed == 1 and retry.degraded == 0
    latest = load_media_index(index_path).entry(IMAGE)
    assert not latest.degraded and len(read_entries(index_path)[0]) == 2   # append-only history, latest wins


async def test_indexer_defers_on_quota_and_survives_torn_tail(api, settings, tmp_path) -> None:
    index_path = tmp_path / "media_index.jsonl"
    index_path.write_text('{"schema_version":"media-index-v1","media_pa', encoding="utf-8")   # crashed mid-write
    api.vision = lambda body: httpx.Response(429, json={"error": {"message": "tokens per day (TPD)"}},
                                             headers={"retry-after": "7200"})
    rep = await MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET).run(assets())
    assert rep.indexed == 0 and rep.deferred == [IMAGE, VIDEO] and not rep.failed
    assert index_path.read_bytes() == b""                                    # torn tail truncated, nothing written


def test_loader_drops_stale_hashes(tmp_path: Path) -> None:
    from media.index import MediaIndexEntry, ProbeMeta
    sha = file_sha256(DATASET / IMAGE)
    good = MediaIndexEntry(media_path=IMAGE, sha256=sha, prompt_version=PROMPT_VERSION, kind="image",
                           probe=ProbeMeta(size_bytes=1), indexed_at="2026-12-13T00:00:00+00:00")
    stale = good.model_copy(update={"media_path": VIDEO, "kind": "video", "sha256": "0" * 64})
    old = good.model_copy(update={"prompt_version": "media-vision-v0"})
    path = tmp_path / "idx.jsonl"
    path.write_text("".join(json.dumps(e.model_dump(mode="json")) + "\n" for e in (good, stale, old)), encoding="utf-8")
    assert len(load_media_index(path)) == 2                                  # no hash check: both current-version
    checked = load_media_index(path, dataset_dir=DATASET)
    assert len(checked) == 1 and checked.entry(IMAGE) is not None and checked.entry(VIDEO) is None
    assert load_media_index(path, prompt_versions=None).entry(IMAGE).prompt_version in (PROMPT_VERSION, "media-vision-v0")


def test_contact_sheet_tiles_and_labels() -> None:
    tile = fr.reencode_jpeg(DATASET / IMAGE)                                 # 480x600
    sheet = fr.contact_sheet([tile] * 4)
    assert max(sheet.width, sheet.height) <= fr.LONG_EDGE and sheet.width < sheet.height
    with Image.open(io.BytesIO(sheet.jpeg)) as im:
        crop = im.convert("RGB").crop((0, 0, 60, 40))                       # tile [F0] label corner
        region = [crop.getpixel((x, y)) for x in range(60) for y in range(40)]
        assert any(max(px) < 50 for px in region)                            # dark label box
        assert any(r > 200 and g > 200 and b < 90 for r, g, b in region)     # yellow label text
    assert fr.contact_sheet([tile]).width == 480
    with pytest.raises(ValueError):
        fr.contact_sheet([tile] * 5)


async def test_audio_only_then_vision_merge_reuses_transcript(api, settings, tmp_path) -> None:
    index_path = tmp_path / "media_index.jsonl"
    only_video = [a for a in assets() if a.kind == "video"]
    idx = MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET)
    rep = await idx.run(only_video, audio_only=True)
    assert rep.indexed == 1 and not api.chat_bodies and len(api.audio_forms) == 1   # zero vision calls
    e = load_media_index(index_path).entry(VIDEO)
    assert e.vision_status == "pending" and e.transcript is not None and not e.frames and not e.degraded
    assert [f.kind for f in load_media_index(index_path).facts_for(VIDEO)].count("video_transcript") == 4
    again = await MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET).run(only_video,
                                                                                                   audio_only=True)
    assert again.skipped == 1 and len(api.audio_forms) == 1
    full = await MediaIndexer(settings, api.client, index_path=index_path, dataset_dir=DATASET).run(only_video)
    assert full.indexed == 1 and len(api.audio_forms) == 1                   # transcript reused, no 2nd Whisper call
    merged = load_media_index(index_path).entry(VIDEO)
    assert merged.vision_status == "described" and merged.transcript == e.transcript and len(merged.frames) == 4


def test_legacy_v1_entries_stay_valid_and_preferred_over_pending(tmp_path: Path) -> None:
    from media.index import MediaIndexEntry, ProbeMeta
    sha = file_sha256(DATASET / VIDEO)
    legacy = MediaIndexEntry(media_path=VIDEO, sha256=sha, prompt_version=LEGACY_PROMPT_VERSIONS[0], kind="video",
                             probe=ProbeMeta(size_bytes=1, duration_ms=10005), indexed_at="2026-12-13T00:00:00+00:00")
    pending = legacy.model_copy(update={"prompt_version": PROMPT_VERSION, "vision_status": "pending"})
    path = tmp_path / "idx.jsonl"
    path.write_text("".join(json.dumps(x.model_dump(mode="json")) + "\n" for x in (legacy, pending)), encoding="utf-8")
    assert load_media_index(path, dataset_dir=DATASET).entry(VIDEO).prompt_version == LEGACY_PROMPT_VERSIONS[0]
    raw = json.loads(json.dumps(legacy.model_dump(mode="json")))
    raw.pop("vision_status")                                                 # a Step 7 line predates the field
    assert MediaIndexEntry.model_validate(raw).vision_status == "described"
