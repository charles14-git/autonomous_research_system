"""Orchestration: source → segments → extraction → evaluation → report."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config, PROJECT_DIR
from .llm import OpenRouterClient
from .media import Source, fetch_source, write_transcript
from .report import render_markdown
from .schema import fmt_ts, normalize_evaluation, normalize_raw_extraction
from .segmentation import Segment, build_segments, render_transcript_for_prompt
from .utils import notify, now_iso, write_json_atomic, write_text_atomic
from .visual import VISUAL_CHAPTER_RE, extract_visual_evidence

PROMPTS_DIR = PROJECT_DIR / "prompts"


class PipelineError(RuntimeError):
    """Orchestration error with a user-friendly message."""


@dataclass
class PipelineResult:
    video_id: str
    report_md: Path
    report_json: Path
    cost_usd: float
    warnings: list[str]


def load_prompt(name: str) -> str:
    path = PROMPTS_DIR / name
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise PipelineError(f"Could not read the prompt {path}: {exc}") from exc


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _profile_for_prompt(profile: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in profile.items() if not key.startswith("_")}


def _visual_notes_for_segment(visual_result: dict[str, Any] | None, segment: Segment) -> list[dict[str, Any]]:
    if not visual_result or not visual_result.get("available"):
        return []
    rows = []
    for frame in visual_result.get("frames") or []:
        if not isinstance(frame, dict):
            continue
        try:
            when = float(frame.get("time") or 0.0)
        except (TypeError, ValueError):
            continue
        if not (float(segment.start) - 1.0 <= when < float(segment.end) + 0.5):
            continue
        if frame.get("error"):
            continue
        rows.append(
            {
                "time": frame.get("time_fmt") or fmt_ts(when),
                "frame": frame.get("file"),
                "kind": frame.get("kind"),
                "title": frame.get("title") or "",
                "visible_text": frame.get("visible_text") or "",
                "description": frame.get("description") or "",
                "key_points": frame.get("key_points") or [],
                "uncertain": frame.get("uncertain") or [],
            }
        )
    return rows[:16]


def _extraction_user(source: Source, segment: Segment, visual_notes: list[dict[str, Any]] | None = None) -> str:
    transcript = render_transcript_for_prompt(segment.lines)
    chapters = "\n".join(f"- {title}" for title in segment.chapter_titles)
    visual_block = ""
    if visual_notes:
        visual_block = (
            "\n\nVisual evidence for this block (frames analyzed with a vision model; "
            "each one has its minute, kind, and notes). Use it as additional evidence when it adds "
            "something that is not in the transcript. If you extract an idea based on it, add "
            "`visual_evidence` with the minute, the frame file, and the specific observation. "
            "Do not invent details that are not in the notes:\n"
            f"{json.dumps(visual_notes, ensure_ascii=False, indent=2)}\n"
        )
    return (
        f"Video: {source.title}\n"
        f"Channel: {source.channel or 'unknown'}\n"
        f"Block {segment.id}: {segment.title}\n"
        f"Range: {fmt_ts(segment.start)} - {fmt_ts(segment.end)}\n"
        f"Chapters included:\n{chapters}\n\n"
        f"Transcript (the [mm:ss] marks are the minute of each row):\n"
        f"{transcript}\n\n"
        f"Extract the ideas from this block. Use \"{segment.id}\" as segment_id."
        f"{visual_block}"
    )


def _evaluation_user(
    source: Source,
    profile: dict[str, Any],
    raw_ideas: list[dict[str, Any]],
    segment_notes: list[dict[str, Any]],
    segments: list[Segment],
) -> str:
    compact_segments = [segment.to_dict() for segment in segments]
    return (
        "## User profile\n"
        f"{_json(_profile_for_prompt(profile))}\n\n"
        "## Video\n"
        f"- Title: {source.title}\n"
        f"- Channel: {source.channel or 'unknown'}\n"
        f"- URL: {source.url}\n"
        f"- Duration: {fmt_ts(source.duration)} ({source.duration:.0f} s)\n"
        f"- Declared audio language: {source.language or 'unknown'}\n"
        f"- Subtitles used: {source.caption_language} ({source.caption_kind})\n\n"
        "## Chapters and processed segments\n"
        f"{_json(compact_segments)}\n\n"
        "## Raw ideas extracted\n"
        f"{_json(raw_ideas)}\n\n"
        "## Extraction coverage notes\n"
        f"{_json(segment_notes)}\n\n"
        "Consolidate, evaluate, and write the synthesis according to the instructions. "
        "Do not drop any raw idea without justifying it in raw_accounting."
    )


def _visual_warnings(segments: list[Segment]) -> list[str]:
    flagged: list[str] = []
    for segment in segments:
        for chapter in segment.chapters:
            title = str(chapter.get("title") or "")
            duration = float(chapter.get("end", 0)) - float(chapter.get("start", 0))
            if duration >= 120 and VISUAL_CHAPTER_RE.search(title):
                flagged.append(f"{title} ({fmt_ts(float(chapter['start']))}–{fmt_ts(float(chapter['end']))})")
    flagged = list(dict.fromkeys(flagged))
    if not flagged:
        return []
    return [
        "Segments with possible visual dependence (code, slides, or demo): "
        + "; ".join(flagged)
        + ". The analysis uses only the transcript; details that appear only on screen may be missing."
    ]


def _coverage(
    segments: list[Segment],
    raw_ideas: list[dict[str, Any]],
    segment_notes: list[dict[str, Any]],
    evaluation: dict[str, Any],
) -> dict[str, Any]:
    raw_by_id = {idea["raw_id"]: idea for idea in raw_ideas}
    raw_by_segment: dict[str, list[str]] = {segment.id: [] for segment in segments}
    for idea in raw_ideas:
        for segment_id in idea.get("segment_ids") or []:
            raw_by_segment.setdefault(segment_id, []).append(idea["raw_id"])
    notes_by_segment = {note["segment_id"]: note for note in segment_notes}
    final_by_raw: dict[str, str] = {}
    for entry in evaluation.get("raw_accounting", []):
        if entry.get("final_idea_id"):
            final_by_raw[entry["raw_id"]] = entry["final_idea_id"]

    segment_rows: list[dict[str, Any]] = []
    for segment in segments:
        raw_ids = raw_by_segment.get(segment.id, [])
        final_ids = list(dict.fromkeys(final_by_raw[rid] for rid in raw_ids if rid in final_by_raw))
        note = notes_by_segment.get(segment.id, {})
        segment_dict = segment.to_dict()
        segment_rows.append(
            {
                "id": segment.id,
                "title": segment.title,
                "start": segment_dict["start"],
                "end": segment_dict["end"],
                "start_fmt": segment_dict["start_fmt"],
                "end_fmt": segment_dict["end_fmt"],
                "words": segment_dict["words"],
                "chapters": segment_dict["chapters"],
                "raw_ids": raw_ids,
                "final_idea_ids": final_ids,
                "extraction_note": note.get("summary", "") if isinstance(note, dict) else "",
            }
        )
    unassigned = [
        {
            "raw_id": entry["raw_id"],
            "title": raw_by_id.get(entry["raw_id"], {}).get("title", ""),
            "reason": entry.get("reason", ""),
        }
        for entry in evaluation.get("raw_accounting", [])
        if not entry.get("final_idea_id")
    ]
    return {
        "total_raw": len(raw_ideas),
        "total_final": len(evaluation.get("ideas", [])),
        "mapped_raw": sum(1 for entry in evaluation.get("raw_accounting", []) if entry.get("final_idea_id")),
        "unassigned": unassigned,
        "segments": segment_rows,
    }


def prepare_only(source: Source, config: Config, output_dir: str | Path) -> tuple[Path, int, int]:
    """Saves the transcript and segments without calling the model."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    segments = build_segments(
        source.lines,
        source.chapters,
        source.duration,
        max_words=config.segment_max_words,
        max_seconds=config.segment_max_seconds,
    )
    words = sum(len(line.text.split()) for line in source.lines)
    write_transcript(out / "transcript.txt", source.lines)
    write_json_atomic(out / "segments.json", [segment.to_dict() for segment in segments])
    write_json_atomic(
        out / "metadata.json",
        {
            "video_id": source.video_id,
            "title": source.title,
            "url": source.url,
            "channel": source.channel,
            "duration": source.duration,
            "language": source.language,
            "caption_language": source.caption_language,
            "caption_kind": source.caption_kind,
            "chapters": source.chapters,
            "lines": len(source.lines),
            "words": words,
            "fetched_at": source.fetched_at,
        },
    )
    return out / "transcript.txt", words, len(segments)


def research_video(
    source: Source,
    config: Config,
    profile: dict[str, Any],
    client: OpenRouterClient,
    output_dir: str | Path,
    progress: Any = None,
    visual_result: dict[str, Any] | None = None,
    usage_start: int = 0,
) -> PipelineResult:
    """Runs extraction and evaluation on an already downloaded source."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    segments = build_segments(
        source.lines,
        source.chapters,
        source.duration,
        max_words=config.segment_max_words,
        max_seconds=config.segment_max_seconds,
    )
    if not segments:
        raise PipelineError("The transcript did not produce analyzable segments.")
    write_transcript(out / "transcript.txt", source.lines)
    transcript_words = sum(len(line.text.split()) for line in source.lines)
    notify(
        progress,
        "segments",
        f"Transcript ready: {transcript_words} words, {len(segments)} segments.",
    )

    extract_system = load_prompt("extract_system.md")
    raw_ideas: list[dict[str, Any]] = []
    segment_notes: list[dict[str, Any]] = []
    for index, segment in enumerate(segments, start=1):
        notify(
            progress,
            "extract",
            f"Extracting ideas from {segment.id} ({index}/{len(segments)}): {segment.title}",
        )
        payload = client.chat_json(
            task=f"extraction {segment.id}",
            model=config.extract_model,
            system=extract_system,
            user=_extraction_user(source, segment, _visual_notes_for_segment(visual_result, segment)),
            temperature=config.extract_temperature,
            max_tokens=config.extract_max_tokens,
            reasoning_effort=config.extract_reasoning_effort,
        )
        normalized = normalize_raw_extraction(payload, segment.id, source.lines)
        raw_ideas.extend(normalized["ideas"])
        matching_note = next(
            (note for note in normalized["segment_notes"] if note.get("segment_id") == segment.id),
            None,
        )
        if matching_note is None:
            matching_note = {
                "segment_id": segment.id,
                "covered": bool(normalized["ideas"]),
                "summary": "",
            }
        segment_notes.append(matching_note)

    write_json_atomic(out / "raw_ideas.json", raw_ideas)
    if not raw_ideas:
        raise PipelineError(
            "The model did not extract any ideas. The transcript and raw_ideas.json were saved; "
            "check the extraction model or the prompt."
        )

    notify(
        progress,
        "evaluate",
        f"Evaluating, consolidating, and drafting the report from {len(raw_ideas)} ideas…",
    )
    evaluate_system = load_prompt("evaluate_system.md")
    eval_payload = client.chat_json(
        task="evaluation and synthesis",
        model=config.evaluate_model,
        system=evaluate_system,
        user=_evaluation_user(source, profile, raw_ideas, segment_notes, segments),
        temperature=config.evaluate_temperature,
        max_tokens=config.evaluate_max_tokens,
        reasoning_effort=config.evaluate_reasoning_effort,
    )
    evaluation = normalize_evaluation(eval_payload, raw_ideas, source.lines)
    if not evaluation["ideas"]:
        raise PipelineError(
            "The evaluation returned no final ideas. raw_ideas.json and the transcript were kept."
        )

    coverage = _coverage(segments, raw_ideas, segment_notes, evaluation)
    warnings: list[str] = []
    if source.caption_kind == "automatic":
        warnings.append(
            "The transcript is automatic and may contain recognition errors, "
            "especially in technical terms, variable names, or numbers."
        )
    elif str(source.caption_kind).startswith("whisper"):
        model_name = str(source.caption_kind).split("-", 1)[-1]
        warnings.append(
            f"The transcript was generated locally with Whisper (model {model_name}) from the audio "
            "because YouTube did not provide captions; it may contain errors in technical terms, names, or numbers."
        )
    visual_available = bool(visual_result and visual_result.get("available"))
    if not visual_available:
        warnings.extend(_visual_warnings(segments))
    if visual_result:
        warnings.extend(visual_result.get("warnings") or [])
    if coverage["unassigned"]:
        warnings.append(
            f"{len(coverage['unassigned'])} raw idea(s) were not assigned to a final idea; "
            "they appear in the report's traceability section."
        )
    usage_records = list(client.usage[usage_start:])
    execution_cost = round(
        sum(record.cost_usd or 0.0 for record in usage_records if not record.cached), 8
    )
    analysis_cost = round(
        sum(
            (record.original_cost_usd if record.cached and record.original_cost_usd is not None else record.cost_usd)
            or 0.0
            for record in usage_records
        ),
        8,
    )
    if execution_cost > config.max_cost_usd_per_video:
        warnings.append(
            f"The cost of this run (${execution_cost:.4f}) exceeded the configured budget "
            f"(${config.max_cost_usd_per_video:.2f})."
        )

    generated_at = now_iso()
    bundle = {
        "schema_version": "1.0",
        "generated_at": generated_at,
        "video": {
            "video_id": source.video_id,
            "title": source.title,
            "url": source.url,
            "channel": source.channel,
            "duration": source.duration,
            "duration_fmt": fmt_ts(source.duration),
            "language": source.language,
            "chapters": [
                {
                    "title": chapter["title"],
                    "start": round(float(chapter["start"]), 2),
                    "end": round(float(chapter["end"]), 2),
                    "start_fmt": fmt_ts(float(chapter["start"])),
                    "end_fmt": fmt_ts(float(chapter["end"])),
                }
                for chapter in source.chapters
            ],
            "caption_language": source.caption_language,
            "caption_kind": source.caption_kind,
            "fetched_at": source.fetched_at,
        },
        "transcript": {
            "lines": len(source.lines),
            "words": transcript_words,
            "extraction_segments": len(segments),
        },
        "profile": {
            "id": profile.get("id", ""),
            "name": profile.get("name") or profile.get("owner", ""),
            "version": profile.get("version", "unversioned"),
            "owner": profile.get("owner", ""),
            "path": profile.get("_path", ""),
            "snapshot": _profile_for_prompt(profile),
        },
        "models": {"extract": config.extract_model, "evaluate": config.evaluate_model},
        "config": {
            "segment_max_words": config.segment_max_words,
            "segment_max_seconds": config.segment_max_seconds,
            "max_cost_usd_per_video": config.max_cost_usd_per_video,
        },
        "segments": [segment.to_dict() for segment in segments],
        "visual": visual_result or {"enabled": False, "available": False, "frames": [], "warnings": []},
        "raw_ideas": raw_ideas,
        "segment_notes": segment_notes,
        "evaluation": evaluation,
        "coverage": coverage,
        "usage": {
            "records": [record.to_dict() for record in usage_records],
            "total_cost_usd": analysis_cost,
            "execution_cost_usd": execution_cost,
            "cached_calls": sum(1 for record in usage_records if record.cached),
            "billable_calls": sum(1 for record in usage_records if not record.cached),
        },
        "warnings": warnings,
    }

    report_json = out / "report.json"
    report_md = out / "report.md"
    write_json_atomic(report_json, bundle)
    write_text_atomic(report_md, render_markdown(bundle))
    write_json_atomic(out / "usage.json", bundle["usage"])
    write_json_atomic(out / "metadata.json", bundle["video"])
    notify(progress, "done", f"Report generated: {len(evaluation['ideas'])} final ideas.")
    return PipelineResult(
        video_id=source.video_id,
        report_md=report_md,
        report_json=report_json,
        cost_usd=execution_cost,
        warnings=warnings,
    )


def run_url(
    url: str,
    config: Config,
    profile: dict[str, Any],
    client: OpenRouterClient,
    *,
    cache_dir: str | Path,
    library_dir: str | Path,
    refresh_source: bool = False,
    progress: Any = None,
    visual_enabled: bool | None = None,
) -> PipelineResult:
    visual_on = config.visual_analysis_default if visual_enabled is None else bool(visual_enabled)
    usage_start = len(getattr(client, "usage", []) or [])
    notify(progress, "fetch", "Fetching metadata, chapters, and transcript…")
    cache_root = Path(cache_dir) / "videos"
    source = fetch_source(
        url,
        cache_root,
        refresh=refresh_source or not client.use_cache,
        progress=progress,
        need_video=visual_on,
    )
    out_dir = Path(library_dir) / source.folder_name
    visual_result: dict[str, Any] | None = None
    if visual_on:
        visual_result = extract_visual_evidence(
            source, cache_root, out_dir, config, client, progress=progress
        )
    return research_video(
        source,
        config,
        profile,
        client,
        out_dir,
        progress=progress,
        visual_result=visual_result,
        usage_start=usage_start,
    )
