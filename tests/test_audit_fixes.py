from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from src import media as media_module
from src import visual as visual_module
from src.audit import AuditError, resolve_report_dir
from src.config import Config, ConfigError, load_config, save_config
from src.media import (
    IngestError,
    Source,
    TranscriptLine,
    choose_caption,
    normalize_video_id,
    parse_json3,
)
from src.schema import normalize_raw_extraction


def _write_dummy_report(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text("{}", encoding="utf-8")
    return folder


def test_resolve_report_dir_accepts_folder_id_and_paths(tmp_path):
    library = tmp_path / "library"
    folder = _write_dummy_report(library / "test-video__abcdefghijk")

    assert resolve_report_dir(library, folder.name) == folder
    assert resolve_report_dir(library, "abcdefghijk") == folder
    assert resolve_report_dir(library, str(folder)) == folder
    assert resolve_report_dir(library, str(folder / "report.json")) == folder
    with pytest.raises(AuditError):
        resolve_report_dir(library, "missing")
    with pytest.raises(AuditError):
        resolve_report_dir(library, "   ")


def test_normalize_raw_extraction_handles_invalid_payload_and_zero_time():
    assert normalize_raw_extraction(["not", "a", "dict"], "S01", []) == {
        "ideas": [],
        "segment_notes": [],
    }
    lines = [TranscriptLine(0, "Zero timestamp quote appears here.")]
    result = normalize_raw_extraction(
        {
            "ideas": [
                {
                    "title": "Zero",
                    "summary": "Test with a numeric zero minute.",
                    "evidence_quotes": [{"time": 0, "quote": "Zero timestamp quote appears here"}],
                    "visual_evidence": [
                        {"time": 0, "frame": "frame_001_00-00.jpg", "observation": "The start is visible."}
                    ],
                }
            ]
        },
        "S01",
        lines,
    )
    idea = result["ideas"][0]
    assert idea["evidence_quotes"][0]["seconds"] == 0.0
    assert idea["evidence_quotes"][0]["time"] == "00:00"
    assert idea["visual_evidence"][0]["seconds"] == 0.0
    assert idea["visual_evidence"][0]["time"] == "00:00"


def test_choose_caption_only_picks_supported_formats():
    info = {
        "language": "en",
        "automatic_captions": {
            "en": [
                {"ext": "ttml", "url": "https://example.com/a.ttml"},
                {"ext": "srv3", "url": "https://example.com/a.srv3"},
            ]
        },
    }
    assert choose_caption(info) is None

    info["automatic_captions"]["en"].append({"ext": "vtt", "url": "https://example.com/a.vtt"})
    chosen = choose_caption(info)
    assert chosen and chosen["ext"] == "vtt"
    assert chosen["kind"] == "automatic"


def test_normalize_video_id_rejects_spoofed_domains():
    video_id = "dzGEf3QWmXU"
    for url in (
        f"https://youtube.com.evil.example/watch?v={video_id}",
        f"https://evilyoutu.be/{video_id}",
        f"https://notyoutube.com/watch?v={video_id}",
    ):
        with pytest.raises(IngestError):
            normalize_video_id(url)
    assert normalize_video_id(f"https://music.youtube.com/watch?v={video_id}")[0] == video_id
    assert normalize_video_id(f"https://www.youtube.com/embed/{video_id}")[0] == video_id
    assert normalize_video_id(f"youtu.be/{video_id}")[0] == video_id
    assert normalize_video_id(f"www.youtube.com/watch?v={video_id}")[0] == video_id


def test_parse_json3_rejects_non_object_and_invalid_times():
    with pytest.raises(IngestError):
        parse_json3("[]")
    with pytest.raises(IngestError):
        parse_json3("not json")
    lines = parse_json3(
        json.dumps(
            {
                "events": [
                    {"tStartMs": "not-a-number", "segs": [{"utf8": "Valid text"}]},
                    {"tStartMs": None, "segs": "not-a-list"},
                ]
            }
        )
    )
    assert len(lines) == 1
    assert lines[0].start == 0.0
    assert lines[0].text == "Valid text"


def test_config_rejects_invalid_enums_and_empty_strings(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"youtube_transcription_mode": "made_up"}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)
    bad.write_text(json.dumps({"whisper_model": "giant"}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)
    bad.write_text(json.dumps({"extract_model": "   "}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)
    with pytest.raises(ConfigError):
        save_config({"max_cost_usd_per_video": float("nan")}, tmp_path / "config.json")


def test_save_config_preserves_existing_values_for_unspecified_fields(tmp_path):
    target = tmp_path / "config.json"
    target.write_text(json.dumps({"max_cost_usd_per_video": 0.2, "extract_model": "model/a"}), encoding="utf-8")
    saved = save_config({"extract_model": "model/b"}, target)
    assert saved.extract_model == "model/b"
    assert saved.max_cost_usd_per_video == 0.2
    assert load_config(target).extract_model == "model/b"


def _visual_source() -> Source:
    return Source(
        video_id="abcdefghijk",
        title="Visual video",
        url="https://www.youtube.com/watch?v=abcdefghijk",
        channel="Channel",
        duration=60.0,
        language="en",
        chapters=[{"start": 0.0, "end": 60.0, "title": "Demo"}],
        caption_language="en",
        caption_kind="manual",
        caption_ext="vtt",
        lines=[TranscriptLine(0.0, "Test content.")],
    )


def test_visual_all_failed_frames_are_not_available(tmp_path, monkeypatch):
    config = Config(visual_max_frames=2, visual_frame_interval_seconds=20)
    source = _visual_source()
    out = tmp_path / "out"
    frames_dir = out / "frames"
    frames_dir.mkdir(parents=True)
    (frames_dir / "frame_001_00-30.jpg").write_bytes(b"fake")
    signature = visual_module._selection_signature(source, config)
    manifest = {
        "signature": signature,
        "frames": [
            {
                "file": "frame_001_00-30.jpg",
                "time": 30.0,
                "time_fmt": "00:30",
                "chapter": "Demo",
                "chapter_start": 0.0,
                "chapter_end": 60.0,
            }
        ],
        "skipped_duplicates": 0,
    }
    visual_module._write_json(out / "visual_frames.json", manifest)
    monkeypatch.setattr(
        visual_module,
        "_analyze_frame",
        lambda *args, **kwargs: {
            "kind": "other",
            "title": "",
            "visible_text": "",
            "description": "",
            "key_points": [],
            "uncertain": [],
            "error": "simulated failure",
        },
    )

    result = visual_module.extract_visual_evidence(
        source, tmp_path / "cache", out, config, client=object()
    )
    assert result["available"] is False
    assert result["analyzed_count"] == 1
    assert any("could not be analyzed" in warning for warning in result["warnings"])


class _FakeClient:
    def __init__(self) -> None:
        self.usage = []
        self.use_cache = True

    def chat_json(self, *, task, model, system, user, temperature, max_tokens, reasoning_effort=None):
        segment_id = "S01"
        if task.startswith("extraction"):
            segment_id = task.rsplit(" ", 1)[-1]
            return {
                "ideas": [
                    {
                        "title": "Walk-forward",
                        "type": "validation",
                        "summary": "Tested on unseen data.",
                        "evidence_quotes": [{"time": "00:00", "quote": "tests a strategy on unseen data"}],
                    }
                ],
                "segment_notes": [{"segment_id": segment_id, "covered": True, "summary": "Validation."}],
            }
        return {
            "video_thesis": "Validate before trusting.",
            "executive_summary": "Test summary.",
            "value_for_profile": "high",
            "top_idea_ids": ["I01"],
            "ideas": [
                {
                    "id": "I01",
                    "title": "Walk-forward",
                    "type": "validation",
                    "summary": "Tested on unseen data.",
                    "plausibility": {"level": "high", "rationale": "Standard method."},
                    "evidence": {
                        "level": "supported",
                        "rationale": "Well established.",
                        "quotes": [{"time": "00:00", "quote": "tests a strategy on unseen data"}],
                    },
                    "viability": {"level": "small_job", "rationale": "Adapt."},
                    "effort": {"level": "medium", "rationale": "A few days."},
                    "benefit": {
                        "short": {"level": "high", "rationale": "Now."},
                        "medium": {"level": "medium", "rationale": "Later."},
                        "long": {"level": "high", "rationale": "Permanent."},
                    },
                    "confidence": "high",
                    "recommended_action": "quick_win",
                    "next_step": "Test.",
                    "raw_ids": [f"{segment_id}-01"],
                }
            ],
            "raw_accounting": [],
            "claims_to_verify": [],
            "main_limitations": [],
        }


def test_pipeline_visual_available_removes_transcription_only_warning(tmp_path):
    from src.config import load_profile
    from src.pipeline import research_video

    source = Source(
        video_id="abcdefghijk",
        title="Video with code",
        url="https://www.youtube.com/watch?v=abcdefghijk",
        channel="Channel",
        duration=300.0,
        language="en",
        chapters=[{"start": 0.0, "end": 300.0, "title": "Python code demo"}],
        caption_language="en",
        caption_kind="automatic",
        caption_ext="json3",
        lines=[
            TranscriptLine(0.0, "Walk forward analysis tests a strategy on unseen data."),
            TranscriptLine(5.0, "It helps detect overfitting."),
        ],
    )
    visual_ok = {"available": True, "frames": [], "warnings": []}
    result_with_visual = research_video(
        source, Config(), load_profile(), _FakeClient(), tmp_path / "with-visual", visual_result=visual_ok
    )
    assert not any("only the transcript" in warning for warning in result_with_visual.warnings)

    result_without_visual = research_video(
        source, Config(), load_profile(), _FakeClient(), tmp_path / "without-visual"
    )
    assert any("only the transcript" in warning for warning in result_without_visual.warnings)


def test_fetch_source_recovers_from_corrupt_cache_and_falls_back_to_whisper(tmp_path, monkeypatch):
    video_id = "qcUCBLRcGLA"
    cache_root = tmp_path / "videos"
    folder = cache_root / video_id
    folder.mkdir(parents=True)
    (folder / "metadata.json").write_text(
        json.dumps({"title": "Video", "caption_ext": "vtt", "duration": 10}),
        encoding="utf-8",
    )
    (folder / "caption.vtt").write_text("this is not a valid vtt", encoding="utf-8")

    monkeypatch.setattr(media_module, "_ytdlp_options", lambda: {})
    monkeypatch.setattr(media_module, "_transcription_mode", lambda: "auto")
    monkeypatch.setattr(media_module, "_read_rate_limit", lambda cache_root: None)
    monkeypatch.setattr(media_module, "_write_rate_limit", lambda *args, **kwargs: None)
    monkeypatch.setattr(media_module, "_clear_rate_limit", lambda *args, **kwargs: None)
    monkeypatch.setattr(media_module, "_caption_skip_active", lambda cache_root: False)
    monkeypatch.setattr(media_module, "_write_caption_skip", lambda *args, **kwargs: None)
    monkeypatch.setattr(media_module, "_clear_caption_skip", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        media_module,
        "_extract_metadata",
        lambda canonical, options: {
            "title": "Video",
            "duration": 10.0,
            "language": "en",
            "automatic_captions": {"en": [{"ext": "vtt", "url": "https://example.com/a.vtt"}]},
            "chapters": [],
        },
    )
    monkeypatch.setattr(
        media_module,
        "_download_caption",
        lambda caption, options: b"this is not a valid vtt either",
    )
    monkeypatch.setattr(
        media_module,
        "_transcribe_audio",
        lambda *args, **kwargs: {
            "raw": "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHello world\n",
            "ext": "vtt",
            "caption_language": "es",
            "caption_kind": "whisper-base",
        },
    )

    source = media_module.fetch_source(video_id, cache_root)
    assert source.caption_kind == "whisper-base"
    assert [line.text for line in source.lines] == ["Hello world"]
    assert (folder / "caption.vtt").exists()


def test_verify_claims_stops_on_budget_and_persists_error(tmp_path, monkeypatch):
    from src import verification as verification_module
    from src.llm import BudgetExceeded

    calls = []

    def fake_verify_one_claim(**kwargs):
        calls.append(kwargs["claim"])
        raise BudgetExceeded("budget exhausted")

    monkeypatch.setattr(verification_module, "verify_one_claim", fake_verify_one_claim)
    result = verification_module.verify_claims(
        tmp_path,
        [
            {"claim": "First claim", "why": "", "idea_ids": []},
            {"claim": "Second claim", "why": "", "idea_ids": []},
        ],
        Config(),
        client=object(),
    )
    assert calls == ["First claim"]
    assert len(result["claims"]) == 1
    record = next(iter(result["claims"].values()))
    assert record["verdict"] == "insufficient"
    assert "budget exhausted" in record["error"]
    assert (tmp_path / "verification.json").exists()
    assert (tmp_path / "verification.md").exists()


def test_server_report_summary_is_resilient(tmp_path):
    from src import server

    folder = tmp_path / "folder"
    folder.mkdir()
    assert server._report_summary(folder, {"video": None, "evaluation": {}}) is None
    assert server._report_summary(folder, {"video": {}, "evaluation": None}) is None

    bundle = {
        "video": {"video_id": "x", "title": "T", "url": "u", "duration": 10, "duration_fmt": "00:10"},
        "evaluation": {
            "ideas": [
                {
                    "id": "I01",
                    "title": "Idea",
                    "type": "risk",
                    "recommended_action": "watch",
                    "plausibility": {"level": "high"},
                    "benefit": {"short": {"level": "high"}},
                    "evidence": {"quotes": [{"check": "exact"}]},
                }
            ],
            "top_idea_ids": ["I01"],
            "claims_to_verify": [{"claim": "Claim"}],
        },
        "generated_at": "2026-01-01T00:00:00+00:00",
    }
    summary = server._report_summary(folder, bundle)
    assert summary and summary["idea_count"] == 1
    assert summary["quote_checks"]["exact"] == 1
    assert summary["claims"]["total"] == 1
    assert server._priority_id("Signal validation") == "signal_validation"


def test_job_manager_runs_and_reports_failures(tmp_path, monkeypatch):
    from src import server
    from src.media import IngestError
    from src.pipeline import PipelineResult

    library = tmp_path / "library"
    report_dir = library / "video__abcdefghijk"
    report_dir.mkdir(parents=True)
    report_path = report_dir / "report.json"
    report_path.write_text(
        json.dumps(
            {
                "video": {"title": "Video"},
                "evaluation": {"ideas": [{"id": "I01"}]},
                "usage": {"total_cost_usd": 0.0},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "LIBRARY_DIR", library)
    monkeypatch.setattr(server, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(server, "load_config", lambda: Config())
    monkeypatch.setattr(
        server,
        "load_profile",
        lambda: {
            "id": "test",
            "name": "Test profile",
            "priorities": [{"id": "p", "name": "Priority", "weight": "high", "description": ""}],
            "constraints": ["Test constraint"],
            "ecosystem": {"description": "Test ecosystem", "components": [], "evaluation_guidance": []},
            "benefit_horizons": {"short": "Short", "medium": "Medium", "long": "Long"},
            "evaluation_guidance": ["Test guidance"],
        },
    )
    monkeypatch.setattr(server, "load_openrouter_key", lambda: "fake-key")
    monkeypatch.setattr(server, "OpenRouterClient", lambda *args, **kwargs: type("C", (), {"usage": []})())

    manager = server.JobManager()
    try:
        with pytest.raises(ValueError):
            manager.create("unknown", [], {})
        assert manager.list() == []

        def fake_run_url(url, config, profile, client, **kwargs):
            return PipelineResult("abcdefghijk", report_path, report_path, 0.0, [])

        monkeypatch.setattr(server, "run_url", fake_run_url)
        job = manager.create("analyze", ["https://www.youtube.com/watch?v=abcdefghijk"], {})
        for _ in range(100):
            current = manager.get(job["id"])
            if current and current["status"] in {"done", "error"}:
                break
            time.sleep(0.02)
        assert current and current["status"] == "done"
        assert current["results"][0]["ok"] is True
        assert current["progress"]["percent"] == 100

        def failing_run_url(*args, **kwargs):
            raise IngestError("simulated failure")

        monkeypatch.setattr(server, "run_url", failing_run_url)
        failed = manager.create("analyze", ["https://www.youtube.com/watch?v=abcdefghijk"], {})
        for _ in range(100):
            failed_now = manager.get(failed["id"])
            if failed_now and failed_now["status"] in {"done", "error"}:
                break
            time.sleep(0.02)
        assert failed_now and failed_now["status"] == "error"
        assert "simulated failure" in failed_now["error"]
    finally:
        manager.shutdown()
