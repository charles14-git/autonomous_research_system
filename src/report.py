"""Markdown report rendering from the JSON bundle."""

from __future__ import annotations

from typing import Any

from .schema import label
from .utils import escape_md_cell as _esc

ACTION_ORDER = ["quick_win", "bet", "study", "watch", "discard"]
HORIZON_NAMES = {
    "short": "Short term (0–4 weeks)",
    "medium": "Medium term (1–3 months)",
    "long": "Long term (3+ months)",
}


def _bullets(items: list[str], empty: str = "Not specified.") -> list[str]:
    if not items:
        return [f"- {empty}"]
    return [f"- {item}" for item in items]


def _level_line(block: dict[str, Any], dimension: str) -> str:
    level = label(dimension, str(block.get("level") or ""))
    rationale = str(block.get("rationale") or "").strip()
    return f"**{level}**" + (f" — {rationale}" if rationale else "")


def _quote_line(quote: dict[str, Any]) -> str:
    time = quote.get("time") or ""
    prefix = f"**[{time}]** " if time else ""
    check = quote.get("check")
    suffix = {
        "exact": " _(verified quote)_",
        "approximate": " _(approximate quote; listen to the original)_",
        "not_found": " _(not found verbatim in the transcript)_",
    }.get(str(check), "")
    return f"{prefix}“{quote.get('quote', '')}”{suffix}"


def render_markdown(bundle: dict[str, Any]) -> str:
    video = bundle["video"]
    evaluation = bundle["evaluation"]
    ideas = evaluation.get("ideas", [])
    coverage = bundle["coverage"]
    usage = bundle["usage"]
    lines: list[str] = []

    lines += [
        f"# autonomous_research_system - {video['title']}",
        "",
        f"**Video:** [{video['title']}]({video['url']}) · **Channel:** {video.get('channel') or 'unknown'} · "
        f"**Duration:** {video['duration_fmt']}",
        f"**Report generated:** {bundle.get('generated_at', '')} · **Profile:** v{bundle['profile'].get('version', '')} · "
        f"**Reported cost:** ${usage.get('total_cost_usd', 0.0):.4f}",
        "",
        "## Executive summary",
        "",
    ]
    if evaluation.get("executive_summary"):
        lines += [evaluation["executive_summary"], ""]
    if evaluation.get("video_thesis"):
        lines += [f"**Central thesis of the video:** {evaluation['video_thesis']}", ""]

    ideas_by_id = {idea["id"]: idea for idea in ideas}
    top_ideas = [
        ideas_by_id[idea_id]
        for idea_id in dict.fromkeys(evaluation.get("top_idea_ids") or [])
        if idea_id in ideas_by_id
    ]
    value = label("profile_value", evaluation.get("value_for_profile", "medium"))
    lines += [f"**Rating for your profile:** {value}", ""]
    if top_ideas:
        lines += ["**Highlighted ideas:**", ""]
        lines += [f"- **{idea['id']} — {idea['title']}**: {idea['summary']}" for idea in top_ideas]
        lines.append("")

    if bundle.get("warnings"):
        lines += ["> **Automatic analysis warnings**", ">"]
        lines += [f"> - {warning}" for warning in bundle["warnings"]]
        lines.append("")

    lines += [
        "## Idea matrix",
        "",
        "Each dimension is evaluated separately. Benefit is measured against the user's profile; "
        "effort and dependencies are not mixed into it.",
        "",
        "| ID | Idea | Type | Plausibility | Viability | Short | Medium | Long | Effort | Confidence | Action |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for idea in ideas:
        benefit = idea.get("benefit", {})
        lines.append(
            "| {id} | {title} | {type} | {plaus} | {via} | {short} | {medium} | {long} | {effort} | {conf} | {action} |".format(
                id=_esc(idea["id"]),
                title=_esc(idea["title"]),
                type=_esc(label("type", idea.get("type", "other"))),
                plaus=_esc(label("plausibility", idea.get("plausibility", {}).get("level", "insufficient"))),
                via=_esc(label("viability", idea.get("viability", {}).get("level", "uncertain"))),
                short=_esc(label("benefit", benefit.get("short", {}).get("level", "uncertain"))),
                medium=_esc(label("benefit", benefit.get("medium", {}).get("level", "uncertain"))),
                long=_esc(label("benefit", benefit.get("long", {}).get("level", "uncertain"))),
                effort=_esc(label("effort", idea.get("effort", {}).get("level", "uncertain"))),
                conf=_esc(label("confidence", idea.get("confidence", "low"))),
                action=_esc(label("action", idea.get("recommended_action", "watch"))),
            )
        )
    lines.append("")

    lines += ["## Action lanes", ""]
    for action in ACTION_ORDER:
        group = [idea for idea in ideas if idea.get("recommended_action") == action]
        if not group:
            continue
        lines += [f"### {label('action', action)}", ""]
        for idea in group:
            next_step = idea.get("next_step") or ""
            suffix = f" — {next_step}" if next_step else ""
            lines.append(f"- **{idea['id']} — {idea['title']}**: {idea['summary']}{suffix}")
        lines.append("")

    lines += ["## Detailed cards", ""]
    for idea in ideas:
        plaus = idea.get("plausibility", {})
        viability = idea.get("viability", {})
        effort = idea.get("effort", {})
        evidence = idea.get("evidence", {})
        lines += [
            f"### {idea['id']} — {idea['title']}",
            "",
            f"**Type:** {label('type', idea.get('type', 'other'))} · "
            f"**Plausibility:** {label('plausibility', plaus.get('level', 'insufficient'))} · "
            f"**Viability:** {label('viability', viability.get('level', 'uncertain'))} · "
            f"**Effort:** {label('effort', effort.get('level', 'uncertain'))} · "
            f"**Confidence:** {label('confidence', idea.get('confidence', 'low'))} · "
            f"**Action:** {label('action', idea.get('recommended_action', 'watch'))}",
            "",
        ]
        if idea.get("summary"):
            lines += [f"**What it is.** {idea['summary']}", ""]
        if idea.get("mechanism"):
            lines += [f"**Mechanism.** {idea['mechanism']}", ""]
        if idea.get("relevance"):
            lines += [f"**Relevance to your profile.** {idea['relevance']}", ""]
        lines += [f"**Plausibility.** {_level_line(plaus, 'plausibility')}", ""]

        lines += [f"**Evidence in the video.** {_level_line(evidence, 'evidence')}", ""]
        quotes = evidence.get("quotes") or []
        if quotes:
            lines.append("Quotes:")
            lines += [f"- {_quote_line(quote)}" for quote in quotes]
            lines.append("")
        visual_evidence = evidence.get("visual_evidence") or []
        if visual_evidence:
            lines.append("Visual evidence:")
            lines += [
                f"- **[{item.get('time', '—')}]** Frame `{item.get('frame', '—')}`: {item.get('observation', '')}"
                for item in visual_evidence
            ]
            lines.append("")
        if evidence.get("video_claims"):
            lines += [f"**Claims in the video:** {claim}" for claim in evidence["video_claims"]]
            lines.append("")
        if evidence.get("verification_needed"):
            lines.append("**To verify outside the video:**")
            lines += _bullets(evidence["verification_needed"])
            lines.append("")
        if not quotes and not evidence.get("video_claims") and not evidence.get("verification_needed"):
            lines += ["No verifiable quotes or claims were identified in the material.", ""]

        lines += [
            f"**Viability.** {_level_line(viability, 'viability')}",
            "",
            f"**Effort.** {_level_line(effort, 'effort')}",
            "",
            "**Dependencies:**",
            *_bullets(idea.get("dependencies") or []),
            "",
            "**Benefit by horizon:**",
            "",
            "| Horizon | Level | Reason |",
            "|---|---|---|",
        ]
        for key in ("short", "medium", "long"):
            block = (idea.get("benefit") or {}).get(key) or {}
            lines.append(
                f"| {HORIZON_NAMES[key]} | {label('benefit', block.get('level', 'uncertain'))} | "
                f"{_esc(block.get('rationale', '')) or '—'} |"
            )
        lines += [
            "",
            "**Risks and limits:**",
            *_bullets(idea.get("risks") or []),
            "",
            "**Missing information:**",
            *_bullets(idea.get("missing_info") or []),
            "",
            f"**Next step.** {idea.get('next_step') or 'Not defined.'}",
            "",
        ]

    lines += [
        "## Video coverage",
        "",
        "| Segment | Range | Topic / chapters | Raw ideas | Final ideas | Extraction note |",
        "|---|---|---|---|---|---|",
    ]
    for row in coverage.get("segments", []):
        chapters = "; ".join(chapter["title"] for chapter in row.get("chapters", []))
        note = row.get("extraction_note") or ("No note." if not row.get("raw_ids") else "")
        lines.append(
            f"| {_esc(row['id'])} | {row['start_fmt']}–{row['end_fmt']} | {_esc(chapters)} | "
            f"{len(row.get('raw_ids', []))} | {_esc(', '.join(row.get('final_idea_ids', [])) or '—')} | "
            f"{_esc(note) or '—'} |"
        )
    lines.append("")

    if evaluation.get("claims_to_verify"):
        lines += [
            "## Claims to verify",
            "",
            "These claims from the video should be checked before treating them as facts. "
            "From the Verification tab in the dashboard (or with OpenAlex) they can be checked against academic "
            "sources; the result is stored in verification.json and verification.md.",
            "",
        ]
        for claim in evaluation["claims_to_verify"]:
            related = ", ".join(claim.get("idea_ids") or [])
            suffix = f" (Ideas: {related})" if related else ""
            why = f" — {claim['why']}" if claim.get("why") else ""
            lines.append(f"- **{claim['claim']}**{why}{suffix}")
        lines.append("")

    lines += [
        "## Extraction traceability",
        "",
        f"- Raw ideas extracted from the segments: **{coverage.get('total_raw', 0)}**",
        f"- Final ideas after consolidation: **{coverage.get('total_final', 0)}**",
        f"- Raw ideas assigned to a final idea: **{coverage.get('mapped_raw', 0)}**",
        f"- Unassigned raw ideas: **{len(coverage.get('unassigned', []))}**",
        "",
    ]
    if coverage.get("unassigned"):
        lines += [
            "| Raw idea | Title | Reason |",
            "|---|---|---|",
        ]
        for row in coverage["unassigned"]:
            lines.append(f"| {_esc(row['raw_id'])} | {_esc(row['title'])} | {_esc(row['reason']) or '—'} |")
        lines.append("")
    else:
        lines += ["All raw ideas were assigned or justified.", ""]

    lines += ["## Methodology appendix", ""]
    lines += ["### Profile used", ""]
    profile = bundle["profile"]
    snapshot = profile.get("snapshot", {})
    lines.append(f"- **Profile version:** {profile.get('version', '')}")
    for priority in snapshot.get("priorities", []):
        lines.append(
            f"- **{priority.get('name', priority.get('id', ''))}** "
            f"(weight {priority.get('weight', 'not specified')}): {priority.get('description', '')}"
        )
    lines.append("")

    lines += ["### How it was generated", ""]
    lines += [
        f"- **Extraction model:** `{bundle['models']['extract']}`",
        f"- **Evaluation and synthesis model:** `{bundle['models']['evaluate']}`",
        f"- **Transcript:** {bundle['transcript']['lines']} lines, {bundle['transcript']['words']} words, "
        f"captions `{video.get('caption_language')}` ({video.get('caption_kind')}).",
        f"- **Segments analyzed:** {bundle['transcript']['extraction_segments']}.",
        "- **Evaluation:** benefit is judged against the profile; effort and dependencies are kept separate. "
        "Mechanism plausibility is separated from the video's performance claims.",
        "- **Verification:** quotes are checked automatically against the clean transcript. "
        "Flagged claims can be checked separately against OpenAlex; the result lives in "
        "verification.json and verification.md. Visual analysis uses frames extracted locally "
        "and analyzed by a vision model when enabled.",
        "",
    ]

    warnings = bundle.get("warnings") or []
    if warnings:
        lines += ["### Automatic limitations", ""]
        lines += _bullets(warnings)
        lines.append("")
    if evaluation.get("main_limitations"):
        lines += ["### Limitations noted by the evaluation", ""]
        lines += _bullets(evaluation["main_limitations"])
        lines.append("")

    checks = [
        quote.get("check")
        for idea in ideas
        for quote in (idea.get("evidence") or {}).get("quotes", [])
    ]
    exact = checks.count("exact")
    approx = checks.count("approximate")
    missing = checks.count("not_found")
    lines += [
        "### Quote verification",
        "",
        f"- Exact quotes in the transcript: **{exact}**",
        f"- Approximate quotes: **{approx}**",
        f"- Quotes not found: **{missing}**",
        "",
    ]

    lines += ["### Usage and cost", ""]
    if usage.get("records"):
        lines += [
            "| Task | Model | Cache | Input tokens | Output tokens | Cost (USD) |",
            "|---|---|---|---|---|---|",
        ]
        for record in usage["records"]:
            cost = record.get("cost_usd")
            cost_text = f"${cost:.6f}" if isinstance(cost, (int, float)) else "not reported"
            if record.get("cached"):
                original = record.get("original_cost_usd")
                cost_text = (
                    f"cached (original ${original:.6f})"
                    if isinstance(original, (int, float))
                    else "cached"
                )
            lines.append(
                f"| {_esc(record.get('task'))} | {_esc(record.get('model'))} | "
                f"{'yes' if record.get('cached') else 'no'} | "
                f"{record.get('prompt_tokens') if record.get('prompt_tokens') is not None else '—'} | "
                f"{record.get('completion_tokens') if record.get('completion_tokens') is not None else '—'} | "
                f"{cost_text} |"
            )
        lines += [
            "",
            f"**Analysis cost (original reported by OpenRouter):** "
            f"${usage.get('total_cost_usd', 0.0):.6f} "
            f"({usage.get('billable_calls', 0)} billable call(s), "
            f"{usage.get('cached_calls', 0)} from cache).",
            f"**Cost of this run:** ${usage.get('execution_cost_usd', 0.0):.6f}.",
            "",
        ]
    else:
        lines += ["No model calls were made.", ""]

    return "\n".join(lines).rstrip() + "\n"
