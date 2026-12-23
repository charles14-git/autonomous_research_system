from __future__ import annotations

import json

import pytest

from src import config as config_module
from src.audit import normalize_audit
from src.config import (
    ConfigError,
    load_config,
    load_openrouter_key,
    load_profile,
    save_config,
)
from src.llm import LLMError, parse_json_content
from src.media import (
    IngestError,
    TranscriptLine,
    normalize_video_id,
    parse_json3,
    parse_vtt,
    report_folder_name,
)
from src.schema import (
    canon,
    fmt_ts,
    normalize_evaluation,
    normalize_raw_extraction,
    parse_timestamp,
    verify_quote,
)
from src.segmentation import build_segments, render_transcript_for_prompt


def test_normalize_video_reference_variants():
    video_id = "dzGEf3QWmXU"
    for value in (
        video_id,
        f"https://www.youtube.com/watch?v={video_id}",
        f"https://youtu.be/{video_id}?t=12",
        f"https://www.youtube.com/shorts/{video_id}",
        f"https://www.youtube.com/embed/{video_id}",
    ):
        assert normalize_video_id(value) == (video_id, f"https://www.youtube.com/watch?v={video_id}")
    with pytest.raises(IngestError):
        normalize_video_id("https://example.com/not-a-video")


def test_report_folder_name_is_readable_and_unique():
    assert (
        report_folder_name(
            "How to Optimize and Validate Systematic Trading Strategies | Complete Pipeline",
            "qcUCBLRcGLA",
        )
        == "how-to-optimize-and-validate-systematic-trading-strategies-complete-pipeline__qcUCBLRcGLA"
    )
    assert report_folder_name("What is the market regime?", "dzGEf3QWmXU") == (
        "what-is-the-market-regime__dzGEf3QWmXU"
    )
    assert report_folder_name("!!!", "jh4OlQQUaMc") == "video__jh4OlQQUaMc"


def test_parse_json3_skips_empty_events():
    raw = json.dumps(
        {
            "events": [
                {"tStartMs": 0, "segs": [{"utf8": "\n"}]},
                {"tStartMs": 500, "segs": [{"utf8": "Hello "}, {"utf8": "world"}]},
                {"tStartMs": 1500, "segs": [{"utf8": "Hello world"}]},
                {"tStartMs": 2100, "segs": [{"utf8": "Second\tline"}]},
            ]
        }
    )
    lines = parse_json3(raw)
    assert [(line.start, line.text) for line in lines] == [(0.5, "Hello world"), (2.1, "Second line")]


def test_parse_vtt_dedupes_rolling_captions():
    raw = """WEBVTT
Kind: captions

00:00:00.000 --> 00:00:02.000
Every<00:00:00.400><c> strategy</c> has good periods

00:00:02.000 --> 00:00:02.500
Every strategy has good periods

00:00:02.500 --> 00:00:05.000
Every strategy has good periods
A trend follower makes money

00:00:05.000 --> 00:00:08.000
A trend follower makes money
when markets trend
"""
    lines = parse_vtt(raw)
    assert [line.text for line in lines] == [
        "Every strategy has good periods",
        "A trend follower makes money",
        "when markets trend",
    ]
    assert lines[0].start == 0
    assert lines[1].start == 2.5
    assert lines[2].start == 5.0


def test_timestamps_and_labels():
    assert parse_timestamp("01:02") == 62
    assert parse_timestamp("1:00:05") == 3605
    assert parse_timestamp("90") == 90
    assert fmt_ts(62) == "01:02"
    assert fmt_ts(3661, force_hours=True) == "1:01:01"
    assert canon("plausibility", "High") == "high"
    assert canon("action", "quick win") == "quick_win"
    assert canon("viability", "small job") == "small_job"
    assert canon("type", "something odd", "other") == "other"


def test_verify_quote_exact_approximate_and_missing():
    lines = [
        TranscriptLine(0, "Volatility is persistent and high volatility days tend to be followed by high volatility days."),
        TranscriptLine(10, "Direction is much harder to predict than volatility."),
    ]
    assert verify_quote("high volatility days tend to be followed", 0, lines) == "exact"
    assert (
        verify_quote(
            "Volatility is persistent and high volatility days tend to be followed by high volatility periods.",
            1,
            lines,
        )
        == "approximate"
    )
    assert verify_quote("The price always goes up after a divergence", 5, lines) == "not_found"


def test_segmentation_preserves_lines_and_splits_long_chapters():
    lines = [TranscriptLine(i * 10.0, f"word {i} " + " ".join(f"w{j}" for j in range(8))) for i in range(60)]
    chapters = [
        {"start": 0.0, "end": 200.0, "title": "Short A"},
        {"start": 200.0, "end": 400.0, "title": "Short B"},
        {"start": 400.0, "end": 600.0, "title": "Long"},
    ]
    segments = build_segments(lines, chapters, duration=600.0, max_words=90, max_seconds=200)
    assert len(segments) >= 2
    assert [segment.id for segment in segments] == [f"S{i:02d}" for i in range(1, len(segments) + 1)]
    flattened = [line for segment in segments for line in segment.lines]
    assert [line.start for line in flattened] == [line.start for line in lines]
    assert all(segment.words <= 90 or len(segment.lines) == 1 for segment in segments)
    assert any("part 1/" in segment.title for segment in segments)
    prompt = render_transcript_for_prompt(segments[0].lines, max_chars=100, max_seconds=20)
    assert prompt.startswith("[00:00] ")


def test_normalize_raw_extraction_assigns_ids_and_checks_quotes():
    lines = [
        TranscriptLine(0, "Walk forward analysis tests a strategy on unseen data."),
        TranscriptLine(20, "Permutation tests compare against random strategies."),
    ]
    payload = {
        "ideas": [
            {
                "title": "Walk-forward",
                "type": "validation",
                "summary": "Tested on unseen data.",
                "evidence_quotes": [
                    {"time": "00:00", "quote": "tests a strategy on unseen data"},
                    {"time": "00:30", "quote": "invented quote here"},
                ],
                "video_claims": "improves everything",
                "segment_id": "ignored",
            }
        ],
        "segment_notes": [{"segment_id": "S01", "covered": True, "summary": "Validation."}],
    }
    result = normalize_raw_extraction(payload, "S01", lines)
    idea = result["ideas"][0]
    assert idea["raw_id"] == "S01-01"
    assert idea["type"] == "validation"
    assert idea["segment_ids"] == ["S01"]
    assert [quote["check"] for quote in idea["evidence_quotes"]] == ["exact", "not_found"]
    assert idea["video_claims"] == ["improves everything"]


def _raw_idea(raw_id: str = "S01-01") -> dict:
    return {
        "raw_id": raw_id,
        "segment_ids": [raw_id.split("-")[0]],
        "title": "Walk-forward",
        "type": "validation",
        "summary": "Tested on unseen data.",
        "mechanism": "Entrena y prueba en ventanas sucesivas.",
        "video_guidance": "",
        "video_claims": ["Improves robustness."],
        "evidence_quotes": [
            {"time": "00:00", "quote": "tests a strategy on unseen data", "check": "exact"}
        ],
        "preconditions": [],
        "open_questions": [],
    }


def _eval_payload(raw_id: str = "S01-01") -> dict:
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
                "mechanism": "Ventanas sucesivas.",
                "relevance": "Reduce overfitting.",
                "plausibility": {"level": "high", "rationale": "Standard method."},
                "evidence": {
                    "level": "supported",
                    "rationale": "Well established.",
                    "quotes": [{"time": "00:00", "quote": "tests a strategy on unseen data"}],
                    "video_claims": ["Improves robustness."],
                    "verification_needed": [],
                },
                "viability": {"level": "small_job", "rationale": "Requires adapting the code."},
                "effort": {"level": "medium", "rationale": "A few days."},
                "dependencies": ["Historical data"],
                "benefit": {
                    "short": {"level": "high", "rationale": "Improves validation now."},
                    "medium": {"level": "medium", "rationale": "Requires integration."},
                    "long": {"level": "high", "rationale": "Permanent capability."},
                },
                "risks": ["Poor window design"],
                "confidence": "high",
                "missing_info": [],
                "recommended_action": "quick_win",
                "next_step": "Test with an existing strategy.",
                "raw_ids": [raw_id],
            }
        ],
        "raw_accounting": [],
        "claims_to_verify": [{"claim": "Improves robustness.", "why": "Empirical claim.", "idea_ids": ["I01"]}],
        "main_limitations": ["Transcript only."],
    }


def test_normalize_evaluation_accounts_for_every_raw_idea():
    lines = [TranscriptLine(0, "Walk forward analysis tests a strategy on unseen data.")]
    raw = [_raw_idea("S01-01"), _raw_idea("S02-01")]
    result = normalize_evaluation(_eval_payload("S01-01"), raw, lines)
    idea = result["ideas"][0]
    assert idea["plausibility"]["level"] == "high"
    assert idea["viability"]["level"] == "small_job"
    assert idea["effort"]["level"] == "medium"
    assert idea["benefit"]["short"]["level"] == "high"
    assert idea["recommended_action"] == "quick_win"
    assert idea["evidence"]["level"] == "supported"
    assert result["value_for_profile"] == "high"
    assert len(result["raw_accounting"]) == 2
    unmapped = [entry for entry in result["raw_accounting"] if entry["final_idea_id"] is None]
    assert [entry["raw_id"] for entry in unmapped] == ["S02-01"]


def test_parse_json_content_handles_fences_and_rejects_garbage():
    assert parse_json_content('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_content('text before {"a": {"b": 2}} text after') == {"a": {"b": 2}}
    with pytest.raises(LLMError):
        parse_json_content("this is not json")


def test_default_config_and_profile_load():
    config = load_config()
    profile = load_profile()
    assert config.max_cost_usd_per_video > 0
    assert config.extract_model
    assert profile["priorities"]
    assert profile["version"]


def test_normalize_audit_resolves_ids_and_levels():
    payload = {
        "verdict": "An idea was missing.",
        "completeness": "medium",
        "fidelity": "high",
        "omissions": [
            {
                "title": "Omitted idea",
                "summary": "Summary.",
                "why_it_matters": "It matters.",
                "importance": "high",
                "timestamps": ["01:02", "62"],
                "evidence_quote": "text",
                "related_current_idea_ids": ["I1", "I99"],
            }
        ],
        "possible_inventions": [
            {"idea_id": "I1", "reason": "It is not in the video.", "severity": "medium", "transcript_quote": ""},
            {"idea_id": "I99", "reason": "Invalid ID, discarded.", "severity": "high"},
        ],
        "other_issues": [{"idea_id": "I01", "issue": "Mixes two concepts.", "severity": "low"}],
        "recommendation": "Review.",
    }
    result = normalize_audit(payload, {"I01", "I02"})
    assert result["completeness"] == "medium"
    assert result["fidelity"] == "high"
    assert result["omissions"][0]["importance"] == "high"
    assert result["omissions"][0]["timestamps"] == ["01:02"]
    assert result["omissions"][0]["related_current_idea_ids"] == ["I01"]
    assert result["possible_inventions"][0]["idea_id"] == "I01"
    assert len(result["possible_inventions"]) == 1
    assert result["other_issues"][0]["severity"] == "low"


def test_save_config_validates_and_persists(tmp_path):
    target = tmp_path / "config.json"
    saved = save_config(
        {
            "max_cost_usd_per_video": 0.12,
            "extract_model": "model/test",
            "youtube_proxy": "",
            "youtube_cookies_from_browser": "",
            "visual_analysis_default": "false",
            "visual_max_frames": 24,
        },
        target,
    )
    assert saved.max_cost_usd_per_video == 0.12
    assert saved.youtube_proxy == ""
    assert saved.visual_analysis_default is False
    reloaded = load_config(target)
    assert reloaded.extract_model == "model/test"
    assert reloaded.visual_analysis_default is False
    assert reloaded.visual_max_frames == 24
    with pytest.raises(ConfigError):
        save_config({"max_cost_usd_per_video": -1}, target)
    with pytest.raises(ConfigError):
        save_config({"extract_model": "   "}, target)


def test_openrouter_key_comes_only_from_project_env(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(config_module, "PROJECT_DIR", tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / ".env").write_text("OPENROUTER_API_KEY=own-key\n", encoding="utf-8")
    (tmp_path / "data" / "other.env").write_text("OPENROUTER_API_KEY=foreign-key\n", encoding="utf-8")
    assert load_openrouter_key() == "own-key"

    (tmp_path / "data" / ".env").unlink()
    with pytest.raises(ConfigError):
        load_openrouter_key()

    monkeypatch.setenv("OPENROUTER_API_KEY", "env-key")
    assert load_openrouter_key() == "env-key"
