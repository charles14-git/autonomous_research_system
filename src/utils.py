"""Shared utilities: progress, ISO dates, safe JSON, and atomic writes."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def notify(progress: Any, stage: str, message: str) -> None:
    """Sends a progress update without letting a callback failure break the job."""
    if progress is None:
        return
    try:
        progress(stage, message)
    except Exception:
        pass


def write_text_atomic(path: str | Path, content: str, *, encoding: str = "utf-8") -> None:
    """Writes a file atomically to avoid half-written files after an interruption."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as handle:
            handle.write(content)
        os.replace(temp_name, target)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def write_json_atomic(path: str | Path, data: Any, *, indent: int = 2) -> None:
    write_text_atomic(path, json.dumps(data, ensure_ascii=False, indent=indent) + "\n")


def escape_md_cell(value: Any) -> str:
    """Escapes a value for use inside a Markdown table cell."""
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()
