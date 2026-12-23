"""Persistent video queue stored in state/inbox.json."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DEFAULT_PROFILE_ID, PROJECT_DIR
from .utils import now_iso, write_json_atomic

STATE_DIR = PROJECT_DIR / "state"
INBOX_PATH = STATE_DIR / "inbox.json"
ACTIVE_STATUSES = {"pending", "running"}


def _retry_pending(retry_at: Any) -> bool:
    """True if the item has a scheduled wait that is still in the future."""
    if not retry_at:
        return False
    try:
        target = datetime.fromisoformat(str(retry_at))
    except (TypeError, ValueError):
        return False
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    return target > datetime.now(timezone.utc)


class InboxStore:
    """Small persistent store; the worker that consumes it lives in server.py."""

    def __init__(self, path: str | Path = INBOX_PATH) -> None:
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data: dict[str, Any] = {"paused": False, "items": []}
        self._load()

    def _load(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("items"), list):
                    items = [item for item in data["items"] if isinstance(item, dict)]
                    self._data = {"paused": bool(data.get("paused", False)), "items": items}
            except (OSError, ValueError):
                pass
        changed = False
        for item in self._data["items"]:
            if item.get("status") == "running":
                item["status"] = "pending"
                item["job_id"] = None
                item["started_at"] = None
                changed = True
        if changed:
            self._save()

    def _save(self) -> None:
        write_json_atomic(self.path, self._data)

    def is_paused(self) -> bool:
        with self._lock:
            return bool(self._data.get("paused", False))

    def set_paused(self, paused: bool) -> dict[str, Any]:
        with self._lock:
            self._data["paused"] = bool(paused)
            self._save()
            return self._snapshot()

    def _snapshot(self) -> dict[str, Any]:
        items = [dict(item) for item in self._data["items"]]
        counts = {"pending": 0, "running": 0, "done": 0, "error": 0}
        for item in items:
            status = item.get("status")
            if status in counts:
                counts[status] += 1
        return {
            "paused": bool(self._data.get("paused", False)),
            "items": items,
            "counts": counts,
            "total": len(items),
        }

    def list(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot()

    def counts(self) -> dict[str, int]:
        with self._lock:
            return self._snapshot()["counts"]

    def add(self, entries: list[dict[str, str]]) -> list[dict[str, Any]]:
        added: list[dict[str, Any]] = []
        with self._lock:
            active_video_ids = {
                item.get("video_id")
                for item in self._data["items"]
                if item.get("status") in ACTIVE_STATUSES
            }
            for entry in entries:
                url = str(entry.get("url") or "").strip()
                video_id = str(entry.get("video_id") or "")
                if not url or not video_id or video_id in active_video_ids:
                    continue
                item = {
                    "id": "inbox_" + uuid.uuid4().hex[:10],
                    "url": url,
                    "video_id": video_id,
                    "status": "pending",
                    "added_at": now_iso(),
                    "started_at": None,
                    "finished_at": None,
                    "job_id": None,
                    "folder": None,
                    "title": entry.get("title") or "",
                    "profile_id": entry.get("profile_id") or "",
                    "profile_name": entry.get("profile_name") or "",
                    "error": None,
                    "retry_at": None,
                }
                self._data["items"].append(item)
                active_video_ids.add(video_id)
                added.append(dict(item))
            if added:
                self._save()
        return added

    def update(self, item_id: str, **fields: Any) -> dict[str, Any] | None:
        with self._lock:
            for item in self._data["items"]:
                if item.get("id") == item_id:
                    item.update(fields)
                    self._save()
                    return dict(item)
        return None

    def remove(self, item_id: str) -> bool:
        with self._lock:
            for index, item in enumerate(self._data["items"]):
                if item.get("id") == item_id:
                    if item.get("status") == "running":
                        return False
                    self._data["items"].pop(index)
                    self._save()
                    return True
        return False

    def next_pending(self) -> dict[str, Any] | None:
        with self._lock:
            for item in self._data["items"]:
                if item.get("status") == "pending" and not _retry_pending(item.get("retry_at")):
                    return dict(item)
        return None

    def mark_running(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            for item in self._data["items"]:
                if item.get("id") == item_id and item.get("status") == "pending":
                    item.update(
                        {
                            "status": "running",
                            "started_at": now_iso(),
                            "error": None,
                            "job_id": None,
                            "retry_at": None,
                        }
                    )
                    self._save()
                    return dict(item)
        return None

    def retry_errors(self, profile_id: str | None = None) -> int:
        with self._lock:
            count = 0
            for item in self._data["items"]:
                if profile_id and str(item.get("profile_id") or DEFAULT_PROFILE_ID) != profile_id:
                    continue
                if item.get("status") == "error":
                    item.update(
                        {
                            "status": "pending",
                            "error": None,
                            "job_id": None,
                            "started_at": None,
                            "retry_at": None,
                        }
                    )
                    count += 1
            if count:
                self._save()
            return count

    def clear_finished(self, profile_id: str | None = None) -> int:
        with self._lock:
            before = len(self._data["items"])
            self._data["items"] = [
                item
                for item in self._data["items"]
                if item.get("status") in {"pending", "running", "error"}
                or (profile_id and str(item.get("profile_id") or DEFAULT_PROFILE_ID) != profile_id)
            ]
            removed = before - len(self._data["items"])
            if removed:
                self._save()
            return removed
