"""Report quality audit: second extractor + independent judge."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .config import Config
from .media import Source, fetch_source
from .pipeline import load_prompt, _extraction_user, _visual_notes_for_segment
from .schema import canon, fmt_ts, normalize_raw_extraction, parse_timestamp, string_list, text
from .segmentation import build_segments, render_transcript_for_prompt
from .utils import escape_md_cell, notify, now_iso, write_json_atomic, write_text_atomic


class AuditError(RuntimeError):
    """Audit error with a user-friendly message."""


def resolve_report_dir(library_dir: str | Path, target: str) -> Path:
    """Accepts a report folder, its report.json, or a YouTube ID."""
    base = Path(library_dir)
    raw = str(target or "").strip()
    if not raw:
        raise AuditError("Provide the report folder or the video ID to audit.")
    candidate = Path(raw)
    if candidate.is_dir() and (candidate / "report.json").is_file():
        return candidate
    if candidate.is_file() and candidate.name == "report.json":
        return candidate.parent
    if Path(raw).name == raw and raw not in {".", ".."}:
        direct = base / raw
        if direct.is_dir() and (direct / "report.json").is_file():
            return direct
    matches = [
        child
        for child in sorted(base.iterdir())
        if child.is_dir() and (child / "report.json").is_file() and child.name.endswith(f"__{raw}")
    ] if base.exists() else []
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise AuditError(f"The ID {raw} matches multiple folders: {[m.name for m in matches]}")
    raise AuditError(
        f"No report was found for '{target}' in {base}. "
        "Use the video ID or the folder that contains report.json."
    )


def _resolve_idea_id(value: Any, valid_ids: set[str]) -> str | None:
    raw = text(value).upper().replace("-", "")
    by_upper = {idea_id.upper(): idea_id for idea_id in valid_ids}
    if raw in by_upper:
        return by_upper[raw]
    match = re.fullmatch(r"I(\d+)", raw)
    if match:
        padded = f"I{int(match.group(1)):02d}"
        if padded in valid_ids:
            return padded
    return None


def normalize_audit(payload: dict[str, Any], valid_ids: set[str]) -> dict[str, Any]:
    """Normalizes and validates the audit judge response."""
    payload = payload if isinstance(payload, dict) else {}

    omissions: list[dict[str, Any]] = []
    for item in payload.get("omissions") or []:
        if not isinstance(item, dict):
            continue
        title = text(item.get("title") or item.get("name"))
        if not title:
            continue
        timestamps: list[str] = []
        for raw_time in item.get("timestamps") or []:
            seconds = parse_timestamp(raw_time)
            if seconds is not None:
                formatted = fmt_ts(seconds)
                if formatted not in timestamps:
                    timestamps.append(formatted)
        related = [
            resolved
            for resolved in (_resolve_idea_id(value, valid_ids) for value in string_list(item.get("related_current_idea_ids"), 10))
            if resolved
        ]
        closest = _resolve_idea_id(
            item.get("closest_current_idea_id") or item.get("closest_idea_id"),
            valid_ids,
        )
        omissions.append(
            {
                "title": title,
                "summary": text(item.get("summary")),
                "why_it_matters": text(item.get("why_it_matters")),
                "importance": canon("profile_value", item.get("importance"), "medium"),
                "timestamps": timestamps,
                "evidence_quote": text(item.get("evidence_quote") or item.get("quote")),
                "closest_current_idea_id": closest,
                "why_not_covered": text(item.get("why_not_covered") or item.get("reason_not_covered")),
                "related_current_idea_ids": list(dict.fromkeys(related)),
            }
        )

    inventions: list[dict[str, Any]] = []
    for item in payload.get("possible_inventions") or []:
        if not isinstance(item, dict):
            continue
        idea_id = _resolve_idea_id(item.get("idea_id"), valid_ids)
        reason = text(item.get("reason"))
        if not idea_id or not reason:
            continue
        inventions.append(
            {
                "idea_id": idea_id,
                "reason": reason,
                "severity": canon("profile_value", item.get("severity"), "medium"),
                "transcript_quote": text(item.get("transcript_quote")),
            }
        )

    other_issues: list[dict[str, Any]] = []
    for item in payload.get("other_issues") or []:
        if not isinstance(item, dict):
            continue
        idea_id = _resolve_idea_id(item.get("idea_id"), valid_ids)
        issue = text(item.get("issue") or item.get("problem"))
        if not idea_id or not issue:
            continue
        other_issues.append(
            {
                "idea_id": idea_id,
                "issue": issue,
                "severity": canon("profile_value", item.get("severity"), "medium"),
            }
        )

    return {
        "verdict": text(payload.get("verdict")),
        "completeness": canon("profile_value", payload.get("completeness"), "medium"),
        "fidelity": canon("profile_value", payload.get("fidelity"), "medium"),
        "omissions": omissions,
        "possible_inventions": inventions,
        "other_issues": other_issues,
        "recommendation": text(payload.get("recommendation")),
    }


def _judge_user(bundle: dict[str, Any], source: Source, audit_raw_ideas: list[dict[str, Any]]) -> str:
    evaluation = bundle.get("evaluation") if isinstance(bundle.get("evaluation"), dict) else {}
    current_ideas = evaluation.get("ideas") or []
    if not isinstance(current_ideas, list):
        current_ideas = []
    transcript = render_transcript_for_prompt(source.lines, max_chars=280, max_seconds=20)
    profile = bundle.get("profile", {}).get("snapshot", {})
    visual = bundle.get("visual") if isinstance(bundle.get("visual"), dict) else {}
    raw_visual_frames = visual.get("frames") or []
    if not isinstance(raw_visual_frames, list):
        raw_visual_frames = []
    visual_frames = [
        {
            "time": frame.get("time_fmt"),
            "kind": frame.get("kind"),
            "title": frame.get("title"),
            "visible_text": frame.get("visible_text"),
            "description": frame.get("description"),
            "key_points": frame.get("key_points"),
            "uncertain": frame.get("uncertain") or [],
        }
        for frame in raw_visual_frames
        if isinstance(frame, dict) and not frame.get("error")
    ]
    visual_block = ""
    if visual_frames:
        visual_block = (
            "## Visual evidence from the video (frames analyzed with a vision model)\n"
            f"{json.dumps(visual_frames, ensure_ascii=False, indent=2)}\n\n"
        )
    return (
        "## Profile used by the report\n"
        f"{json.dumps(profile, ensure_ascii=False, indent=2)}\n\n"
        "## Final ideas in the current report\n"
        f"{json.dumps(current_ideas, ensure_ascii=False, indent=2)}\n\n"
        "## Ideas extracted by the second, independent extractor\n"
        f"{json.dumps(audit_raw_ideas, ensure_ascii=False, indent=2)}\n\n"
        "## Full transcript with timestamps\n"
        f"{transcript}\n\n"
        f"{visual_block}"
        "Audit the current report according to the instructions. Reply only with the JSON."
    )


def render_audit_markdown(audit: dict[str, Any], bundle: dict[str, Any]) -> str:
    judgment = audit["judgment"]
    video = bundle["video"]
    lines = [
        f"# Quality audit - {video['title']}",
        "",
        f"**Video:** [{video['title']}]({video['url']}) · **Channel:** {video.get('channel') or 'unknown'}",
        f"**Audited report:** {bundle.get('generated_at', '')} · **Audit generated:** {audit.get('generated_at', '')}",
        f"**Completeness:** {canon('profile_value', judgment['completeness']).capitalize()} · "
        f"**Fidelity:** {canon('profile_value', judgment['fidelity']).capitalize()} · "
        f"**Omitted ideas:** {len(judgment['omissions'])} · "
        f"**Possible inventions:** {len(judgment['possible_inventions'])} · "
        f"**Reported cost:** ${audit.get('usage', {}).get('total_cost_usd', 0.0):.4f}",
        "",
        "## Verdict",
        "",
        judgment.get("verdict") or "No verdict.",
        "",
    ]
    if judgment.get("recommendation"):
        lines += [f"**Recommendation:** {judgment['recommendation']}", ""]

    lines += ["## Detected omissions", ""]
    if judgment.get("omissions"):
        lines += [
            "| Importance | Omitted idea | What it is | Why it matters | Timestamps | Quote | Closest idea | Why it is not covered |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for item in judgment["omissions"]:
            lines.append(
                f"| {canon('profile_value', item.get('importance')).capitalize()} | {escape_md_cell(item.get('title'))} | "
                f"{escape_md_cell(item.get('summary'))} | {escape_md_cell(item.get('why_it_matters'))} | "
                f"{escape_md_cell(', '.join(item.get('timestamps') or []) or '—')} | {escape_md_cell(item.get('evidence_quote')) or '—'} | "
                f"{escape_md_cell(item.get('closest_current_idea_id')) or '—'} | {escape_md_cell(item.get('why_not_covered')) or '—'} |"
            )
        lines.append("")
    else:
        lines += ["No substantive omissions were detected.", ""]

    lines += ["## Possible inventions or misattributions", ""]
    if judgment.get("possible_inventions"):
        lines += ["| Idea | Severity | Reason | Transcript excerpt |", "|---|---|---|---|"]
        for item in judgment["possible_inventions"]:
            lines.append(
                f"| {escape_md_cell(item.get('idea_id'))} | {canon('profile_value', item.get('severity')).capitalize()} | "
                f"{escape_md_cell(item.get('reason'))} | {escape_md_cell(item.get('transcript_quote')) or '—'} |"
            )
        lines.append("")
    else:
        lines += ["No relevant inventions or misattributions were detected.", ""]

    if judgment.get("other_issues"):
        lines += ["## Other issues", "", "| Idea | Severity | Issue |", "|---|---|---|"]
        for item in judgment["other_issues"]:
            lines.append(
                f"| {escape_md_cell(item.get('idea_id'))} | {canon('profile_value', item.get('severity')).capitalize()} | "
                f"{escape_md_cell(item.get('issue'))} |"
            )
        lines.append("")

    usage = audit.get("usage", {})
    lines += [
        "## Methodology",
        "",
        f"- **Independent extractor:** `{audit['models']['extract']}`",
        f"- **Audit judge:** `{audit['models']['judge']}`",
        "- The second extractor read the same segmented transcript with the same extraction prompt. "
        "The judge compared its ideas with the report's final ideas and with the full transcript.",
        f"- **Independent ideas extracted:** {audit.get('counts', {}).get('audit_raw_ideas', 0)}.",
        f"- **Cost of this run:** ${usage.get('execution_cost_usd', 0.0):.6f} "
        f"({usage.get('billable_calls', 0)} billable call(s), {usage.get('cached_calls', 0)} from cache).",
        "- The audit is a model-assisted judgment; omissions and objections should be checked against the video before correcting the report.",
        "",
    ]
    return "\n".join(lines).rstrip() + "\n"


def audit_report(
    report_dir: str | Path,
    config: Config,
    client: Any,
    cache_dir: str | Path,
    progress: Any = None,
) -> dict[str, Any]:
    """Audits an existing report.json and writes audit.json, audit_raw_ideas.json, and audit.md."""
    folder = Path(report_dir)
    report_path = folder / "report.json"
    if not report_path.exists():
        raise AuditError(f"{report_path} does not exist")
    try:
        bundle = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AuditError(f"Could not read {report_path}: {exc}") from exc
    if not isinstance(bundle, dict):
        raise AuditError(f"The report {report_path} does not contain a valid JSON object.")

    video = bundle.get("video") if isinstance(bundle.get("video"), dict) else {}
    url = video.get("url")
    if not url:
        raise AuditError("The report does not contain the video URL.")
    source = fetch_source(url, Path(cache_dir) / "videos")
    report_config = bundle.get("config") if isinstance(bundle.get("config"), dict) else {}
    segments = build_segments(
        source.lines,
        source.chapters,
        source.duration,
        max_words=int(report_config.get("segment_max_words", config.segment_max_words)),
        max_seconds=int(report_config.get("segment_max_seconds", config.segment_max_seconds)),
    )
    if not segments:
        raise AuditError("The transcript did not produce segments to audit.")

    extract_system = load_prompt("extract_system.md")
    audit_raw_ideas: list[dict[str, Any]] = []
    for index, segment in enumerate(segments, start=1):
        notify(
            progress,
            "audit_extract",
            f"Independent extractor: segment {segment.id} ({index}/{len(segments)})…",
        )
        payload = client.chat_json(
            task=f"audit extraction {segment.id}",
            model=config.audit_extract_model,
            system=extract_system,
            user=_extraction_user(source, segment, _visual_notes_for_segment(bundle.get("visual"), segment)),
            temperature=config.extract_temperature,
            max_tokens=config.audit_extract_max_tokens,
            reasoning_effort="none",
        )
        audit_raw_ideas.extend(normalize_raw_extraction(payload, segment.id, source.lines)["ideas"])
    write_json_atomic(folder / "audit_raw_ideas.json", audit_raw_ideas)
    if not audit_raw_ideas:
        raise AuditError("The audit extractor did not extract any ideas.")

    notify(progress, "audit_judge", "Independent judge comparing the report with the transcript…")
    judge_payload = client.chat_json(
        task="audit judgment",
        model=config.audit_judge_model,
        system=load_prompt("audit_judge_system.md"),
        user=_judge_user(bundle, source, audit_raw_ideas),
        temperature=config.evaluate_temperature,
        max_tokens=config.audit_judge_max_tokens,
        reasoning_effort=config.audit_judge_reasoning_effort,
    )
    evaluation = bundle.get("evaluation") if isinstance(bundle.get("evaluation"), dict) else {}
    raw_ideas = evaluation.get("ideas") or []
    if not isinstance(raw_ideas, list):
        raw_ideas = []
    current_ids = {
        idea["id"]
        for idea in raw_ideas
        if isinstance(idea, dict) and idea.get("id")
    }
    judgment = normalize_audit(judge_payload, current_ids)

    records = list(client.usage)
    execution_cost = round(sum(record.cost_usd or 0.0 for record in records if not record.cached), 8)
    analysis_cost = round(
        sum(
            (record.original_cost_usd if record.cached and record.original_cost_usd is not None else record.cost_usd)
            or 0.0
            for record in records
        ),
        8,
    )
    usage = {
        "records": [record.to_dict() for record in records],
        "total_cost_usd": analysis_cost,
        "execution_cost_usd": execution_cost,
        "cached_calls": sum(1 for record in records if record.cached),
        "billable_calls": sum(1 for record in records if not record.cached),
    }
    audit = {
        "schema_version": "1.0",
        "generated_at": now_iso(),
        "video": {"video_id": video.get("video_id"), "title": video.get("title"), "url": video.get("url")},
        "report_generated_at": bundle.get("generated_at"),
        "models": {"extract": config.audit_extract_model, "judge": config.audit_judge_model},
        "counts": {
            "audit_raw_ideas": len(audit_raw_ideas),
            "omissions": len(judgment["omissions"]),
            "omissions_high": sum(1 for item in judgment["omissions"] if item["importance"] == "high"),
            "possible_inventions": len(judgment["possible_inventions"]),
            "inventions_high": sum(1 for item in judgment["possible_inventions"] if item["severity"] == "high"),
            "other_issues": len(judgment["other_issues"]),
        },
        "judgment": judgment,
        "usage": usage,
        "warnings": list(bundle.get("warnings") or []),
    }
    write_json_atomic(folder / "audit.json", audit)
    write_text_atomic(folder / "audit.md", render_audit_markdown(audit, bundle))
    notify(progress, "done", f"Audit ready: completeness {judgment['completeness']}, fidelity {judgment['fidelity']}.")
    return audit


def audit_target(
    target: str,
    config: Config,
    client: Any,
    *,
    library_dir: str | Path,
    cache_dir: str | Path,
    progress: Any = None,
) -> tuple[Path, dict[str, Any]]:
    folder = resolve_report_dir(library_dir, target)
    audit = audit_report(folder, config, client, cache_dir, progress=progress)
    return folder, audit
