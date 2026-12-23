from __future__ import annotations

import json
from pathlib import Path

from src.config import Config, load_profile
from src.index import update_library_index
from src.media import Source, TranscriptLine
from src.pipeline import research_video


class FakeClient:
    """Offline client returning a fixed extraction and evaluation."""

    def __init__(self) -> None:
        self.usage = []
        self.use_cache = True
        self.calls: list[str] = []

    def chat_json(self, *, task, model, system, user, temperature, max_tokens, reasoning_effort=None):
        self.calls.append(task)
        if task.startswith("extraction"):
            segment_id = task.rsplit(" ", 1)[-1]
            return {
                "ideas": [
                    {
                        "title": "Walk-forward",
                        "type": "validation",
                        "summary": "Tested on unseen data.",
                        "mechanism": "Successive windows.",
                        "video_guidance": "Use windows.",
                        "video_claims": ["Improves robustness."],
                        "evidence_quotes": [{"time": "00:00", "quote": "tests a strategy on unseen data"}],
                        "preconditions": [],
                        "open_questions": [],
                        "segment_ids": [segment_id],
                    },
                    {
                        "title": "Unassigned idea",
                        "type": "warning",
                        "summary": "Secondary warning.",
                        "evidence_quotes": [{"time": "00:01", "quote": "unseen data"}],
                    },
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
                    "mechanism": "Successive windows.",
                    "relevance": "Reduce overfitting.",
                    "plausibility": {"level": "high", "rationale": "Standard method."},
                    "evidence": {
                        "level": "supported",
                        "rationale": "Well established.",
                        "quotes": [{"time": "00:00", "quote": "tests a strategy on unseen data"}],
                        "video_claims": ["Improves robustness."],
                        "verification_needed": [],
                    },
                    "viability": {"level": "small_job", "rationale": "Adapt code."},
                    "effort": {"level": "medium", "rationale": "A few days."},
                    "dependencies": ["Historical data"],
                    "benefit": {
                        "short": {"level": "high", "rationale": "Improves validation."},
                        "medium": {"level": "medium", "rationale": "Requires integration."},
                        "long": {"level": "high", "rationale": "Permanent capability."},
                    },
                    "risks": ["Poor window design"],
                    "confidence": "high",
                    "missing_info": [],
                    "recommended_action": "quick_win",
                    "next_step": "Test with an existing strategy.",
                    "raw_ids": ["S01-01"],
                }
            ],
            "raw_accounting": [
                {"raw_id": "S01-01", "final_idea_id": "I01", "reason": "Assigned to I01."}
            ],
            "claims_to_verify": [
                {"claim": "Improves robustness.", "why": "Empirical claim.", "idea_ids": ["I01"]}
            ],
            "main_limitations": ["Transcript only."],
        }


def _source() -> Source:
    return Source(
        video_id="abcdefghijk",
        title="Test video",
        url="https://www.youtube.com/watch?v=abcdefghijk",
        channel="Test channel",
        duration=40.0,
        language="en",
        chapters=[],
        caption_language="en",
        caption_kind="automatic",
        caption_ext="json3",
        lines=[
            TranscriptLine(0.0, "Walk forward analysis tests a strategy on unseen data."),
            TranscriptLine(5.0, "It helps detect overfitting."),
            TranscriptLine(15.0, "This is another section with a warning."),
            TranscriptLine(25.0, "Always check unseen data."),
        ],
    )


def test_research_video_end_to_end_creates_report(tmp_path: Path):
    source = _source()
    client = FakeClient()
    result = research_video(source, Config(), load_profile(), client, tmp_path)

    assert result.report_md.exists()
    assert result.report_json.exists()
    assert (tmp_path / "raw_ideas.json").exists()
    assert (tmp_path / "transcript.txt").exists()
    assert client.calls[0].startswith("extraction")
    assert client.calls[-1] == "evaluation and synthesis"

    bundle = json.loads(result.report_json.read_text(encoding="utf-8"))
    assert bundle["coverage"]["total_raw"] == 2
    assert bundle["coverage"]["total_final"] == 1
    assert bundle["coverage"]["mapped_raw"] == 1
    assert len(bundle["coverage"]["unassigned"]) == 1
    assert bundle["coverage"]["unassigned"][0]["raw_id"] == "S01-02"
    assert bundle["evaluation"]["ideas"][0]["recommended_action"] == "quick_win"

    markdown = result.report_md.read_text(encoding="utf-8")
    for heading in (
        "# autonomous_research_system - Test video",
        "## Executive summary",
        "## Idea matrix",
        "## Action lanes",
        "## Detailed cards",
        "## Video coverage",
        "## Extraction traceability",
        "## Methodology appendix",
    ):
        assert heading in markdown
    assert "I01 — Walk-forward" in markdown
    assert "S01-02" in markdown
    assert "Verification tab in the dashboard" in markdown
    assert "does not do web verification" not in markdown


def test_library_index_links_readable_report_folder(tmp_path: Path):
    library = tmp_path / "library"
    folder = library / "test-video__abcdefghijk"
    result = research_video(_source(), Config(), load_profile(), FakeClient(), folder)
    index_path = update_library_index(library)

    assert result.report_md.exists()
    index = index_path.read_text(encoding="utf-8")
    assert "test-video__abcdefghijk" in index
    assert "[Test video](test-video__abcdefghijk/report.md)" in index
    assert "| 1 |" in index
    assert "$0.0000" in index
