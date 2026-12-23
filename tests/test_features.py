from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from src import adoption as adoption_module
from src import media as media_module
from src import visual as visual_module
from src import memory as memory_module
from src.adoption import (
    adoption_counts,
    delete_adoption,
    get_adoption,
    idea_title_from_report,
    list_adoptions,
    set_adoption,
)
from src.inbox import InboxStore
from src.media import YouTubeRateLimitError, parse_vtt
from src.memory import build_memory, decision_map, set_decision
from src.schema import normalize_raw_extraction, normalize_visual_evidence
from src.media import TranscriptLine
from src.verification import (
    claim_id,
    claims_from_bundle,
    normalize_verification,
)


def _write_report(library: Path, folder: str, title: str, idea_title: str, idea_summary: str, claims: list[dict]) -> None:
    path = library / folder
    path.mkdir(parents=True, exist_ok=True)
    bundle = {
        "video": {"video_id": folder.split("__")[-1], "title": title, "channel": "Channel"},
        "evaluation": {
            "ideas": [
                {
                    "id": "I01",
                    "title": idea_title,
                    "summary": idea_summary,
                    "mechanism": idea_summary,
                    "relevance": idea_summary,
                    "type": "validation",
                    "recommended_action": "bet",
                    "plausibility": {"level": "high"},
                    "benefit": {"short": {"level": "high"}, "medium": {"level": "high"}, "long": {"level": "high"}},
                }
            ],
            "claims_to_verify": claims,
        },
    }
    (path / "report.json").write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")


def test_memory_clusters_cross_video_ideas_and_saves_decisions(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_module, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(memory_module, "DECISIONS_PATH", tmp_path / "state" / "decisions.json")
    library = tmp_path / "library"
    summary = "Walk-forward validation with training and out-of-sample test windows reduces overfitting."
    _write_report(library, "video-one__aaaaaaaaaaa", "Video one", "Out-of-sample walk-forward", summary, [])
    _write_report(library, "video-two__bbbbbbbbbbb", "Video two", "Walk-forward time validation", summary, [])
    _write_report(library, "video-three__ccccccccccc", "Video three", "Something else", "Order flow microstructure and intraday liquidity.", [])

    result = build_memory(library)
    assert result["stats"]["total_ideas"] == 3
    assert result["stats"]["clusters"] == 1
    cluster = result["clusters"][0]
    assert cluster["video_count"] == 2
    assert cluster["idea_count"] == 2
    assert "video-one__aaaaaaaaaaa::I01" in result["relations"]
    assert result["stats"]["decisions"] == {"adopted": 0, "in_review": 0, "discarded": 0}

    set_decision("video-one__aaaaaaaaaaa", "I01", "adopted", "Out-of-sample walk-forward")
    assert decision_map() == {"video-one__aaaaaaaaaaa::I01": "adopted"}
    result = build_memory(library)
    assert result["stats"]["decisions"]["adopted"] == 1
    assert result["clusters"][0]["status_counts"]["adopted"] == 1


def test_claims_from_bundle_and_normalize_verification():
    bundle = {
        "evaluation": {
            "ideas": [{"id": "I01", "title": "Walk-forward"}],
            "claims_to_verify": [
                {"claim": "Walk-forward improves robustness.", "why": "It matters.", "idea_ids": ["I01", "I99"]}
            ],
        }
    }
    claims = claims_from_bundle(bundle)
    assert claims[0]["claim"] == "Walk-forward improves robustness."
    assert claims[0]["idea_ids"] == ["I01"]
    assert claims[0]["idea_context"] == [{"id": "I01", "title": "Walk-forward"}]

    sources = [{"title": "Paper A"}, {"title": "Paper B"}]
    result = normalize_verification(
        {
            "verdict": "Supported",
            "confidence": "High",
            "summary": "The sources support a limited version.",
            "evidence": [
                {"source_index": 1, "stance": "support", "note": "Supports."},
                {"source_index": 9, "stance": "contradict", "note": "Invalid index."},
            ],
            "caveats": ["Only in one market."],
            "suggested_report_note": "Qualify the scope.",
        },
        claim="Test claim",
        why="",
        idea_ids=["I01"],
        query="walk forward robustness",
        sources=sources,
    )
    assert result["verdict"] == "supported"
    assert result["confidence"] == "high"
    assert len(result["evidence"]) == 1
    assert result["evidence"][0]["stance"] == "supports"
    assert result["caveats"] == ["Only in one market."]
    assert result["claim_id"] == claim_id("  Test claim  ")


def test_adoption_registry_and_brief(tmp_path, monkeypatch):
    monkeypatch.setattr(adoption_module, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(adoption_module, "ADOPTIONS_PATH", tmp_path / "state" / "adoptions.json")
    monkeypatch.setattr(adoption_module, "BRIEFS_DIR", tmp_path / "state" / "adoption_briefs")
    library = tmp_path / "library"
    folder = "video-one__aaaaaaaaaaa"
    _write_report(library, folder, "Video one", "Out-of-sample walk-forward", "Summary of the idea.", [])

    assert idea_title_from_report(library, folder, "I01") == "Out-of-sample walk-forward"
    assert idea_title_from_report(library, folder, "I99") is None

    record = set_adoption(
        folder,
        "I01",
        {
            "status": "in_analysis",
            "summary": "Checking whether the engine already has walk-forward.",
            "brief_markdown": "# Adoption brief\n\nTest content.",
        },
        idea_title="Out-of-sample walk-forward",
    )
    assert record["status"] == "in_analysis"
    assert record["has_brief"] is True
    assert record["analyzed_at"]
    assert Path(record["brief_path"]).name == f"{folder}__I01.md"
    assert (tmp_path / "state" / "adoption_briefs" / f"{folder}__I01.md").exists()
    assert adoption_counts()["analyzed"] == 1

    listing = list_adoptions()
    assert "brief_markdown" not in listing["adoptions"][f"{folder}::I01"]
    detail = get_adoption(folder, "I01")
    assert "Test content." in detail["brief_markdown"]

    updated = set_adoption(
        folder,
        "I01",
        {
            "status": "viable",
            "files": ["src/pipeline.py"],
            "tests": ["python -m pytest tests -q"],
            "history_note": "The engine does not cover it yet.",
        },
        idea_title="Out-of-sample walk-forward",
    )
    assert updated["status"] == "viable"
    assert len(updated["history"]) == 2
    assert updated["history"][-1]["status"] == "viable"
    assert updated["analyzed_at"] == record["analyzed_at"]
    assert updated["has_brief"] is True

    try:
        set_adoption(folder, "I01", {"status": "made_up"})
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid status should raise ValueError")

    assert delete_adoption(folder, "I01") is True
    assert get_adoption(folder, "I01") is None


def test_visual_frame_selection_and_note_normalization():
    chapters = [
        {"title": "Intro", "start": 0.0, "end": 120.0},
        {"title": "Python code demo", "start": 120.0, "end": 420.0},
        {"title": "Conclusions", "start": 420.0, "end": 600.0},
    ]
    times = visual_module.select_frame_times(600.0, chapters, max_frames=12, interval=30)
    assert len(times) <= 12
    assert times == sorted(times)
    assert all(0 <= t < 600 for t in times)
    # Visual chapters should receive more samples than a regular chapter.
    code_points = [t for t in times if 120 <= t < 420]
    conclusion_points = [t for t in times if 420 <= t < 600]
    assert len(code_points) >= len(conclusion_points)

    note = visual_module._normalize_note(
        {
            "kind": "Code",
            "title": "Walk-forward in Python",
            "visible_text": "for train, test in splits:",
            "description": "Code snippet.",
            "key_points": ["Splits into windows"],
            "uncertain": [],
        }
    )
    assert note["kind"] == "code"
    assert note["key_points"] == ["Splits into windows"]

    visual_items = normalize_visual_evidence(
        [
            {"time": "02:10", "frame": "frame_003_02-10.jpg", "observation": "The formula is visible."},
            {"time": "02:10", "frame": "frame_003_02-10.jpg", "observation": "The formula is visible."},
            "invalid text",
        ]
    )
    assert visual_items == [
        {"time": "02:10", "seconds": 130.0, "frame": "frame_003_02-10.jpg", "observation": "The formula is visible."}
    ]


def test_visual_evidence_flows_from_extraction_into_raw_idea():
    lines = [TranscriptLine(0, "Here we see the optimization slide.")]
    payload = {
        "ideas": [
            {
                "title": "Optimization slide",
                "type": "validation",
                "summary": "The slide shows the degrees-of-freedom problem.",
                "evidence_quotes": [{"time": "00:00", "quote": "Here we see the optimization slide"}],
                "visual_evidence": [
                    {"time": "00:02", "frame": "frame_001_00-02.jpg", "observation": "Visible text: more degrees of freedom means more overfitting."}
                ],
            }
        ]
    }
    raw = normalize_raw_extraction(payload, "S01", lines)["ideas"][0]
    assert raw["visual_evidence"][0]["frame"] == "frame_001_00-02.jpg"
    assert raw["visual_evidence"][0]["time"] == "00:02"
    assert "overfitting" in raw["visual_evidence"][0]["observation"]


def test_whisper_segments_roundtrip_to_vtt():
    vtt = media_module._segments_to_vtt(
        [
            (0.25, 3.5, "Hello, this is a Whisper test."),
            (4.0, 7.125, "Second sentence with walk-forward."),
        ]
    )
    assert vtt.startswith("WEBVTT\n\n00:00:00.250 --> 00:00:03.500")
    lines = parse_vtt(vtt)
    assert [line.text for line in lines] == [
        "Hello, this is a Whisper test.",
        "Second sentence with walk-forward.",
    ]
    assert lines[0].start == pytest.approx(0.25)
    assert lines[1].start == pytest.approx(4.0)


def test_youtube_rate_limit_circuit_breaker(tmp_path, monkeypatch):
    cache_root = tmp_path / "videos"
    monkeypatch.setattr(media_module, "_route_signature", lambda: "route-test")
    assert media_module._is_rate_limit_error(Exception("HTTP Error 429: Too Many Requests"))
    assert not media_module._is_rate_limit_error(Exception("Video unavailable"))

    media_module._write_rate_limit(cache_root, "subtitles", 600)
    blocked = media_module._read_rate_limit(cache_root)
    assert blocked["scope"] == "subtitles"
    assert blocked["blocked_until"] > 0

    with pytest.raises(YouTubeRateLimitError) as exc_info:
        media_module.fetch_source("https://www.youtube.com/watch?v=qcUCBLRcGLA", cache_root)
    assert exc_info.value.scope == "subtitles"
    assert exc_info.value.retry_after >= 1
    assert "HTTP 429" in str(exc_info.value)

    media_module._clear_rate_limit(cache_root)
    assert media_module._read_rate_limit(cache_root) is None


def test_inbox_store_respects_retry_at(tmp_path):
    path = tmp_path / "inbox.json"
    store = InboxStore(path)
    item = store.add([{"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "video_id": "aaaaaaaaaaa"}])[0]
    future = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    store.update(item["id"], retry_at=future, error="YouTube rate-limited the requests.")
    assert store.next_pending() is None
    assert store.list()["items"][0]["retry_at"] == future

    past = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    store.update(item["id"], retry_at=past)
    due = store.next_pending()
    assert due and due["id"] == item["id"]
    assert store.mark_running(item["id"])["retry_at"] is None


def test_inbox_store_persists_and_recovers_running_items(tmp_path):
    path = tmp_path / "inbox.json"
    store = InboxStore(path)
    added = store.add(
        [
            {"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "video_id": "aaaaaaaaaaa"},
            {"url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "video_id": "aaaaaaaaaaa"},
        ]
    )
    assert len(added) == 1
    item_id = added[0]["id"]
    assert store.mark_running(item_id)["status"] == "running"
    assert store.remove(item_id) is False
    assert store.set_paused(True)["paused"] is True

    # A restart returns interrupted items to pending.
    reloaded = InboxStore(path)
    data = reloaded.list()
    assert data["paused"] is True
    assert data["items"][0]["status"] == "pending"
    assert reloaded.counts()["pending"] == 1
    assert reloaded.retry_errors() == 0
    assert reloaded.remove(item_id) is True
    assert reloaded.list()["total"] == 0
