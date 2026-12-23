"""Readable index of all reports in the library."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .schema import label
from .utils import escape_md_cell as _esc, write_text_atomic


def update_library_index(library_dir: str | Path) -> Path:
    """Regenerates library/index.md from the existing report.json files."""
    library = Path(library_dir)
    library.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for report_path in sorted(library.glob("*/report.json")):
        try:
            bundle = json.loads(report_path.read_text(encoding="utf-8"))
            video = bundle["video"]
            evaluation = bundle["evaluation"]
            usage = bundle.get("usage", {})
            generated_at = str(bundle.get("generated_at") or "")
            audit_path = report_path.parent / "audit.json"
            audit_summary = "—"
            if audit_path.exists():
                try:
                    audit_data = json.loads(audit_path.read_text(encoding="utf-8"))
                    audit_judgment = audit_data.get("judgment") if isinstance(audit_data, dict) else None
                    if not isinstance(audit_judgment, dict):
                        raise TypeError("audit.json without a valid judgment")
                    audit_summary = (
                        f"Completeness {str(audit_judgment.get('completeness', '—'))} · "
                        f"Fidelity {str(audit_judgment.get('fidelity', '—'))}"
                    )
                except (OSError, ValueError, TypeError):
                    audit_summary = "—"
            rows.append(
                {
                    "folder": report_path.parent.name,
                    "title": str(video.get("title") or report_path.parent.name),
                    "channel": str(video.get("channel") or "unknown"),
                    "duration": str(video.get("duration_fmt") or ""),
                    "ideas": len(evaluation.get("ideas") or []),
                    "value": label("profile_value", str(evaluation.get("value_for_profile") or "medium")),
                    "generated_at": generated_at,
                    "date": generated_at[:10] if generated_at else "",
                    "cost": float(usage.get("total_cost_usd") or 0.0),
                    "audit": audit_summary,
                }
            )
        except (OSError, ValueError, KeyError, TypeError):
            continue
    rows.sort(key=lambda row: (row["generated_at"], row["folder"]), reverse=True)

    lines = [
        "# autonomous_research_system - Report index",
        "",
        "Each folder in this library corresponds to a video. The folder name is "
        "`video-title__YouTubeID` and inside is `report.md`, which is the report to read.",
        "",
    ]
    if not rows:
        lines += ["No reports have been generated yet.", ""]
    else:
        lines += [
            "| Video (open report) | Folder | Channel | Duration | Ideas | Rating | Date | Cost | Audit |",
            "|---|---|---|---:|---:|---|---|---:|---|",
        ]
        for row in rows:
            link = f"{quote(row['folder'])}/report.md"
            lines.append(
                f"| [{_esc(row['title'])}]({link}) | `{row['folder']}` | {_esc(row['channel'])} | "
                f"{_esc(row['duration'])} | {row['ideas']} | {_esc(row['value'])} | "
                f"{_esc(row['date'])} | ${row['cost']:.4f} | {_esc(row['audit'])} |"
            )
        lines.append("")
    index_path = library / "index.md"
    write_text_atomic(index_path, "\n".join(lines))
    return index_path
