"""Idea adoption registry and Markdown briefs under state/."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from typing import Any

from .config import PROJECT_DIR
from .schema import string_list, text
from .utils import now_iso, write_json_atomic, write_text_atomic

STATE_DIR = PROJECT_DIR / "state"
ADOPTIONS_PATH = STATE_DIR / "adoptions.json"
BRIEFS_DIR = STATE_DIR / "adoption_briefs"

ADOPTION_STATUSES = [
    "not_analyzed",
    "in_analysis",
    "viable",
    "not_viable",
    "already_implemented",
    "partially_implemented",
    "in_progress",
    "implemented",
    "verified",
]

ANALYZED_STATUSES = {"in_analysis", "viable", "not_viable", "already_implemented", "partially_implemented", "in_progress", "implemented", "verified"}
IMPLEMENTED_STATUSES = {"implemented", "verified"}

_LOCK = threading.RLock()


def _empty_registry() -> dict[str, Any]:
    return {"updated_at": None, "adoptions": {}}


def _load() -> dict[str, Any]:
    if not ADOPTIONS_PATH.exists():
        return _empty_registry()
    try:
        data = json.loads(ADOPTIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _empty_registry()
    if not isinstance(data, dict) or not isinstance(data.get("adoptions"), dict):
        return _empty_registry()
    adoptions = {
        str(key): value
        for key, value in data["adoptions"].items()
        if isinstance(value, dict)
    }
    return {"updated_at": data.get("updated_at"), "adoptions": adoptions}


def _save(registry: dict[str, Any]) -> None:
    registry["updated_at"] = now_iso()
    write_json_atomic(ADOPTIONS_PATH, registry)


def _brief_path(folder: str, idea_id: str) -> Path:
    safe_folder = re.sub(r"[^A-Za-z0-9._-]+", "_", folder)
    safe_idea = re.sub(r"[^A-Za-z0-9._-]+", "_", idea_id)
    return BRIEFS_DIR / f"{safe_folder}__{safe_idea}.md"


def _public_record(record: dict[str, Any], *, include_brief: bool = False) -> dict[str, Any]:
    data = {key: value for key, value in record.items() if key != "brief_markdown"}
    if include_brief:
        path = _brief_path(str(record.get("folder") or ""), str(record.get("idea_id") or ""))
        brief = ""
        if path.is_file():
            try:
                brief = path.read_text(encoding="utf-8")
            except OSError:
                brief = ""
        data["brief_markdown"] = brief or str(data.get("brief_markdown") or "")
        data["has_brief"] = path.is_file()
    return data


def load_adoptions() -> dict[str, Any]:
    with _LOCK:
        return _load()


def _counts_from_registry(registry: dict[str, Any]) -> dict[str, int]:
    counts = {status: 0 for status in ADOPTION_STATUSES}
    for record in registry["adoptions"].values():
        status = record.get("status", "not_analyzed")
        counts[status] = counts.get(status, 0) + 1
    counts["total"] = len(registry["adoptions"])
    counts["analyzed"] = sum(counts.get(status, 0) for status in ANALYZED_STATUSES)
    counts["implemented"] = sum(counts.get(status, 0) for status in IMPLEMENTED_STATUSES)
    return counts


def adoption_counts() -> dict[str, int]:
    with _LOCK:
        return _counts_from_registry(_load())


def list_adoptions(*, include_brief: bool = False) -> dict[str, Any]:
    with _LOCK:
        registry = _load()
        adoptions = {
            key: _public_record(record, include_brief=include_brief)
            for key, record in registry["adoptions"].items()
        }
        return {
            "adoptions": adoptions,
            "counts": _counts_from_registry(registry),
            "updated_at": registry.get("updated_at"),
        }


def get_adoption(folder: str, idea_id: str, *, include_brief: bool = True) -> dict[str, Any] | None:
    with _LOCK:
        record = _load()["adoptions"].get(f"{folder}::{idea_id}")
        return _public_record(record, include_brief=include_brief) if record else None


def set_adoption(
    folder: str,
    idea_id: str,
    data: dict[str, Any],
    *,
    idea_title: str = "",
    idea_key: str | None = None,
) -> dict[str, Any]:
    """Creates or updates an idea's adoption record and its Markdown brief."""
    if not isinstance(data, dict):
        raise ValueError("Adoption data must be an object.")
    key = f"{folder}::{idea_id}"
    with _LOCK:
        registry = _load()
        existing = registry["adoptions"].get(key)
        record = dict(existing) if existing else {
            "key": key,
            "folder": folder,
            "idea_id": idea_id,
            "idea_title": idea_title or idea_id,
            "status": "not_analyzed",
            "summary": "",
            "decision": "",
            "next_step": "",
            "repo_areas": [],
            "files": [],
            "tests": [],
            "commits": [],
            "dependencies": [],
            "risks": [],
            "notes": "",
            "brief_path": "",
            "has_brief": False,
            "history": [],
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "analyzed_at": None,
            "implemented_at": None,
            "verified_at": None,
        }

        now = now_iso()
        status = data.get("status")
        if status is not None:
            status = text(status)
            if status not in ADOPTION_STATUSES:
                raise ValueError(f"Invalid adoption status: {status}")
        else:
            status = record.get("status", "not_analyzed")
        record["status"] = status

        for field in ("summary", "decision", "next_step", "notes"):
            if field in data:
                record[field] = text(data.get(field))
        for field in ("repo_areas", "files", "tests", "commits", "dependencies", "risks"):
            if field in data:
                record[field] = string_list(data.get(field), limit=40)
        if data.get("idea_title"):
            record["idea_title"] = text(data.get("idea_title"))
        elif not record.get("idea_title") or record.get("idea_title") == idea_id:
            record["idea_title"] = idea_title or idea_id

        brief_markdown = data.get("brief_markdown")
        if brief_markdown is not None:
            brief_text = str(brief_markdown).strip()
            brief_path = _brief_path(folder, idea_id)
            if brief_text:
                write_text_atomic(brief_path, brief_text.rstrip() + "\n")
                try:
                    brief_path_value = brief_path.relative_to(STATE_DIR.parent)
                except ValueError:
                    brief_path_value = brief_path
                record["brief_path"] = str(brief_path_value).replace("\\", "/")
                record["has_brief"] = True
            else:
                if brief_path.exists():
                    brief_path.unlink()
                record["brief_path"] = ""
                record["has_brief"] = False

        if status != "not_analyzed" and not record.get("analyzed_at"):
            record["analyzed_at"] = now
        if status in IMPLEMENTED_STATUSES and not record.get("implemented_at"):
            record["implemented_at"] = now
        if status == "verified" and not record.get("verified_at"):
            record["verified_at"] = now

        previous_status = (existing or {}).get("status")
        if existing is None or previous_status != status or data.get("history_note"):
            note = text(data.get("history_note") or data.get("summary") or record.get("summary"))
            history = list(record.get("history") or [])
            history.append({"at": now, "status": status, "note": note})
            record["history"] = history[-60:]

        record["updated_at"] = now
        registry["adoptions"][key] = record
        _save(registry)
        return _public_record(record, include_brief=True)


def delete_adoption(folder: str, idea_id: str) -> bool:
    key = f"{folder}::{idea_id}"
    with _LOCK:
        registry = _load()
        if key not in registry["adoptions"]:
            return False
        registry["adoptions"].pop(key, None)
        _save(registry)
        path = _brief_path(folder, idea_id)
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return True


def idea_title_from_report(library_dir: str | Path, folder: str, idea_id: str) -> str | None:
    """Returns the idea title if the report and idea exist; None otherwise."""
    report_path = Path(library_dir) / folder / "report.json"
    if not report_path.is_file():
        return None
    try:
        bundle = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(bundle, dict):
        return None
    evaluation = bundle.get("evaluation") if isinstance(bundle.get("evaluation"), dict) else {}
    ideas = evaluation.get("ideas") or []
    if not isinstance(ideas, list):
        return None
    for idea in ideas:
        if isinstance(idea, dict) and idea.get("id") == idea_id:
            return str(idea.get("title") or idea_id)
    return None
