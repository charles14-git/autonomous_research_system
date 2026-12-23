"""Visual evidence: local frame extraction with ffmpeg and a vision model."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

from .config import Config, PROJECT_DIR
from .llm import BudgetExceeded
from .media import IngestError, Source, ensure_video
from .schema import fmt_ts, string_list, text
from .utils import notify, now_iso, write_json_atomic

PROMPTS_DIR = PROJECT_DIR / "prompts"
PROMPT_VERSION = "visual-frame-v1"
VISUAL_KINDS = ["slide", "code", "chart", "table", "demo", "face", "other"]
KIND_ALIASES = {
    "presentation": "slide",
    "slides": "slide",
    "graph": "chart",
    "graphs": "chart",
    "demonstration": "demo",
    "talking_head": "face",
    "person": "face",
}
VISUAL_CHAPTER_RE = re.compile(
    r"python|code|notebook|\bdemo\b|demonstration|software|backtest(?:ing)?\s+(?:the\s+)?model|chart|pattern",
    re.IGNORECASE,
)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    write_json_atomic(path, data)


def _pick_evenly(items: list[Any], count: int) -> list[Any]:
    if count <= 0 or not items:
        return []
    if count >= len(items):
        return list(items)
    if count == 1:
        return [items[len(items) // 2]]
    indices = sorted({round(i * (len(items) - 1) / (count - 1)) for i in range(count)})
    return [items[index] for index in indices]


def _chapters_for(source: Source) -> list[dict[str, Any]]:
    chapters = [
        chapter
        for chapter in (source.chapters or [])
        if isinstance(chapter, dict) and float(chapter.get("end", 0)) > float(chapter.get("start", 0))
    ]
    if not chapters:
        return [{"title": "Full video", "start": 0.0, "end": max(1.0, float(source.duration))}]
    chapters.sort(key=lambda chapter: float(chapter["start"]))
    return [
        {"title": str(chapter.get("title") or ""), "start": float(chapter["start"]), "end": float(chapter["end"])}
        for chapter in chapters
    ]


def _chapter_at(chapters: list[dict[str, Any]], when: float) -> dict[str, Any]:
    chosen = chapters[0]
    for chapter in chapters:
        if float(chapter["start"]) <= when < float(chapter["end"]):
            return chapter
        if float(chapter["start"]) <= when:
            chosen = chapter
    return chosen


def select_frame_times(
    duration: float,
    chapters: list[dict[str, Any]],
    *,
    max_frames: int = 40,
    interval: int = 20,
) -> list[float]:
    """Chooses timestamps for frames: chapters + sampling, denser in code/demo chapters."""
    duration = max(1.0, float(duration or 1.0))
    max_frames = max(1, int(max_frames))
    chapters = chapters or [{"title": "Full video", "start": 0.0, "end": duration}]
    safe_end = max(0.0, duration - 0.5)

    selected: list[float] = []
    chapter_points = []
    for chapter in chapters:
        start, end = float(chapter["start"]), float(chapter["end"])
        offset = min(1.5, max(0.0, (end - start) * 0.15))
        point = min(safe_end, max(0.0, start + offset))
        chapter_points.append(point)
    chapter_limit = max(1, int(max_frames * 0.4)) if len(chapter_points) > 1 else 1
    for point in _pick_evenly(chapter_points, min(chapter_limit, len(chapter_points))):
        if all(abs(point - existing) >= 3.0 for existing in selected):
            selected.append(point)

    periodic: list[float] = []
    for chapter in chapters:
        start, end = float(chapter["start"]), float(chapter["end"])
        step = max(6.0, float(interval) / 2.0) if VISUAL_CHAPTER_RE.search(str(chapter.get("title") or "")) else max(6.0, float(interval))
        cursor = start + step / 2.0
        while cursor < min(end, safe_end):
            if all(abs(cursor - existing) >= 3.0 for existing in selected):
                periodic.append(cursor)
            cursor += step

    remaining = max_frames - len(selected)
    if remaining > 0 and periodic:
        chosen = _pick_evenly(periodic, remaining)
        for point in chosen:
            if all(abs(point - existing) >= 3.0 for existing in selected):
                selected.append(point)

    remaining = max_frames - len(selected)
    if remaining > 0:
        uniform = [duration * (index + 0.5) / max_frames for index in range(max_frames)]
        for point in uniform:
            if len(selected) >= max_frames:
                break
            if all(abs(point - existing) >= 3.0 for existing in selected):
                selected.append(point)

    result = sorted(round(point, 2) for point in selected)[:max_frames]
    return result or [0.0]


def _selection_signature(source: Source, config: Config) -> str:
    payload = {
        "duration": round(float(source.duration), 2),
        "max_frames": int(config.visual_max_frames),
        "interval": int(config.visual_frame_interval_seconds),
        "width": int(config.visual_image_width),
        "chapters": [
            (chapter.get("title"), round(float(chapter.get("start", 0)), 1), round(float(chapter.get("end", 0)), 1))
            for chapter in _chapters_for(source)
        ],
    }
    return hashlib.sha1(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _notes_signature(model: str, frames_signature: str) -> str:
    raw = f"{PROMPT_VERSION}|{model}|{frames_signature}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _dhash(path: Path) -> int | None:
    try:
        from PIL import Image

        with Image.open(path) as image:
            gray = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = gray.tobytes()
        value = 0
        for row in range(8):
            for col in range(8):
                if pixels[row * 9 + col] > pixels[row * 9 + col + 1]:
                    value |= 1 << (row * 8 + col)
        return value
    except Exception:
        return None


def _safe_frame_name(index: int, when: float) -> str:
    stamp = fmt_ts(when).replace(":", "-")
    return f"frame_{index:03d}_{stamp}.jpg"


def _extract_frame(ffmpeg: str, video: Path, when: float, target: Path, width: int) -> bool:
    temp = target.with_name(target.stem + ".tmp" + target.suffix)
    command = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, when):.3f}",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-vf",
        f"scale={max(320, int(width))}:-2",
        "-q:v",
        "4",
        str(temp),
    ]
    try:
        result = subprocess.run(command, check=False, capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    if result.returncode != 0 or not temp.is_file() or temp.stat().st_size == 0:
        try:
            temp.unlink()
        except OSError:
            pass
        return False
    temp.replace(target)
    return True


def _cleanup_video(cache_folder: Path) -> None:
    for path in cache_folder.glob("video.*"):
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass


def _normalize_kind(value: Any) -> str:
    raw = unicodedata.normalize("NFKD", str(value or "").lower()).encode("ascii", "ignore").decode()
    key = re.sub(r"[^a-z]+", "_", raw).strip("_")
    if key in VISUAL_KINDS:
        return key
    if key in KIND_ALIASES:
        return KIND_ALIASES[key]
    return "other"


def _multiline_text(value: Any) -> str:
    raw = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.split("\n")]
    return "\n".join(line for line in lines if line)


def _normalize_note(payload: dict[str, Any]) -> dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    return {
        "kind": _normalize_kind(payload.get("kind")),
        "title": text(payload.get("title")),
        "visible_text": _multiline_text(payload.get("visible_text")),
        "description": text(payload.get("description")),
        "key_points": string_list(payload.get("key_points"), limit=12),
        "uncertain": string_list(payload.get("uncertain"), limit=8),
        "error": None,
    }


def _frame_error(first_error: Exception, second_error: Exception) -> dict[str, Any]:
    return {
        "kind": "other",
        "title": "",
        "visible_text": "",
        "description": "",
        "key_points": [],
        "uncertain": [],
        "error": f"{first_error} | retry: {second_error}",
    }


def _analyze_frame(
    client: Any,
    config: Config,
    source: Source,
    frame: dict[str, Any],
    system_prompt: str,
    image_path: Path,
) -> dict[str, Any]:
    """Analyzes a frame with a stricter retry if the JSON fails or is truncated."""
    try:
        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
    except OSError as exc:
        return {
            "kind": "other",
            "title": "",
            "visible_text": "",
            "description": "",
            "key_points": [],
            "uncertain": [],
            "error": f"Could not read the frame: {exc}",
        }
    image_part = {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}", "detail": "low"}}
    first_text = "Analyze this video frame and return the JSON card."
    try:
        payload = client.chat_json(
            task=f"visual analysis {source.video_id} {frame['time_fmt']}",
            model=config.visual_model,
            system=system_prompt,
            user=[{"type": "text", "text": first_text}, image_part],
            temperature=0.1,
            max_tokens=config.visual_max_tokens_per_frame,
            reasoning_effort="none",
        )
        return _normalize_note(payload)
    except BudgetExceeded:
        raise
    except Exception as first_error:
        try:
            payload = client.chat_json(
                task=f"visual analysis {source.video_id} {frame['time_fmt']} (retry)",
                model=config.visual_model,
                system=system_prompt,
                user=[
                    {
                        "type": "text",
                        "text": "Analyze the frame. Reply only with valid, concise JSON; shorten visible_text if needed so the JSON closes properly.",
                    },
                    image_part,
                ],
                temperature=0.0,
                max_tokens=max(int(config.visual_max_tokens_per_frame), 1400) + 600,
                reasoning_effort="none",
            )
            return _normalize_note(payload)
        except BudgetExceeded:
            raise
        except Exception as second_error:
            return _frame_error(first_error, second_error)


def _fallback_result(enabled: bool, model: str, warning: str = "") -> dict[str, Any]:
    return {
        "enabled": enabled,
        "available": False,
        "model": model,
        "frames": [],
        "warnings": [warning] if warning else [],
        "frame_count": 0,
        "analyzed_count": 0,
        "skipped_duplicates": 0,
        "generated_at": now_iso(),
    }


def extract_visual_evidence(
    source: Source,
    cache_root: str | Path,
    output_dir: str | Path,
    config: Config,
    client: Any,
    progress: Any = None,
) -> dict[str, Any]:
    """Tries to extract and analyze frames; never raises (returns a warning)."""
    try:
        return _extract_visual_evidence(source, cache_root, output_dir, config, client, progress)
    except Exception as exc:
        return _fallback_result(
            True,
            config.visual_model,
            f"Could not complete visual evidence ({type(exc).__name__}: {exc}); the report was generated from the transcript only.",
        )


def _extract_visual_evidence(
    source: Source,
    cache_root: str | Path,
    output_dir: str | Path,
    config: Config,
    client: Any,
    progress: Any = None,
) -> dict[str, Any]:
    out = Path(output_dir)
    frames_dir = out / "frames"
    manifest_path = out / "visual_frames.json"
    notes_path = out / "visual_notes.json"
    cache_folder = Path(cache_root) / source.video_id
    frames_signature = _selection_signature(source, config)
    notes_signature = _notes_signature(config.visual_model, frames_signature)
    chapters = _chapters_for(source)

    manifest = None if config.visual_max_frames <= 0 else _read_json(manifest_path)
    frames: list[dict[str, Any]] = []
    if manifest and manifest.get("signature") == frames_signature:
        raw_frames = manifest.get("frames") or []
        candidate = [
            frame
            for frame in raw_frames
            if isinstance(frame, dict)
            and frame.get("file")
            and (frames_dir / str(frame["file"])).is_file()
        ] if isinstance(raw_frames, list) else []
        if candidate:
            frames = candidate
            _cleanup_video(cache_folder)

    skipped_duplicates = int((manifest or {}).get("skipped_duplicates") or 0) if frames else 0

    if not frames:
        try:
            video = ensure_video(source.url, cache_folder, progress)
        except IngestError as exc:
            return _fallback_result(
                True,
                config.visual_model,
                f"Could not fetch the video for visual analysis ({exc}); the report was generated from the transcript only.",
            )
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return _fallback_result(
                True,
                config.visual_model,
                "ffmpeg is missing from PATH; frames could not be extracted. The report was generated from the transcript only.",
            )
        times = select_frame_times(
            float(source.duration or 0.0),
            chapters,
            max_frames=config.visual_max_frames,
            interval=config.visual_frame_interval_seconds,
        )
        frames_dir.mkdir(parents=True, exist_ok=True)
        for stale in frames_dir.glob("frame_*.jpg"):
            try:
                stale.unlink()
            except OSError:
                pass
        extracted: list[dict[str, Any]] = []
        previous_hash: int | None = None
        skipped_duplicates = 0
        for index, when in enumerate(times, start=1):
            notify(progress, "visual_frames", f"Extracting frames ({index}/{len(times)})…")
            filename = _safe_frame_name(index, when)
            target = frames_dir / filename
            if not _extract_frame(ffmpeg, video, when, target, config.visual_image_width):
                continue
            frame_hash = _dhash(target)
            if frame_hash is not None and previous_hash is not None and (frame_hash ^ previous_hash).bit_count() <= 4:
                skipped_duplicates += 1
                try:
                    target.unlink()
                except OSError:
                    pass
                continue
            if frame_hash is not None:
                previous_hash = frame_hash
            chapter = _chapter_at(chapters, when)
            extracted.append(
                {
                    "file": filename,
                    "time": round(float(when), 2),
                    "time_fmt": fmt_ts(when),
                    "chapter": str(chapter.get("title") or ""),
                    "chapter_start": round(float(chapter.get("start") or 0), 2),
                    "chapter_end": round(float(chapter.get("end") or 0), 2),
                }
            )
        if not extracted:
            return _fallback_result(
                True,
                config.visual_model,
                "Could not extract frames from the video; the report was generated from the transcript only.",
            )
        frames = extracted
        manifest = {
            "signature": frames_signature,
            "width": int(config.visual_image_width),
            "max_frames": int(config.visual_max_frames),
            "interval": int(config.visual_frame_interval_seconds),
            "skipped_duplicates": skipped_duplicates,
            "frames": frames,
            "generated_at": now_iso(),
        }
        _write_json(manifest_path, manifest)
        _cleanup_video(cache_folder)

    existing_notes = _read_json(notes_path) if config.visual_max_tokens_per_frame > 0 else None
    notes_by_file: dict[str, dict[str, Any]] = {}
    if existing_notes and existing_notes.get("signature") == notes_signature:
        for item in existing_notes.get("frames") or []:
            if isinstance(item, dict) and item.get("file") and not item.get("error"):
                notes_by_file[str(item["file"])] = item

    system_prompt = (PROMPTS_DIR / "visual_frame_system.md").read_text(encoding="utf-8")
    warnings: list[str] = []
    for index, frame in enumerate(frames, start=1):
        filename = str(frame["file"])
        if filename in notes_by_file:
            continue
        image_path = frames_dir / filename
        if not image_path.is_file():
            continue
        notify(progress, "visual_analyze", f"Analyzing frames with vision ({index}/{len(frames)})…")
        try:
            note = _analyze_frame(client, config, source, frame, system_prompt, image_path)
        except BudgetExceeded as exc:
            warnings.append(
                f"The budget ran out during visual analysis ({exc}); "
                "notes for frames already analyzed were kept."
            )
            break
        note.update(
            {
                "file": filename,
                "time": frame["time"],
                "time_fmt": frame["time_fmt"],
                "chapter": frame.get("chapter", ""),
            }
        )
        notes_by_file[filename] = note
        _write_json(
            notes_path,
            {
                "signature": notes_signature,
                "model": config.visual_model,
                "prompt_version": PROMPT_VERSION,
                "frames": [notes_by_file[f["file"]] for f in frames if f["file"] in notes_by_file],
                "generated_at": now_iso(),
            },
        )

    notes: list[dict[str, Any]] = []
    error_count = 0
    for frame in frames:
        note = notes_by_file.get(str(frame["file"]))
        if note is None:
            continue
        merged = dict(note)
        merged.update(
            {
                "file": frame["file"],
                "time": frame["time"],
                "time_fmt": frame["time_fmt"],
                "chapter": frame.get("chapter", ""),
            }
        )
        if merged.get("error"):
            error_count += 1
        notes.append(merged)

    usable_count = sum(1 for note in notes if not note.get("error"))
    if error_count:
        warnings.append(
            f"{error_count} frame(s) could not be analyzed with the vision model; "
            "those images remain in the gallery but without notes."
        )
    if not notes:
        warnings.append("No visual notes were obtained from the extracted frames.")

    result = {
        "enabled": True,
        "available": usable_count > 0,
        "model": config.visual_model,
        "prompt_version": PROMPT_VERSION,
        "frames_signature": frames_signature,
        "notes_signature": notes_signature,
        "frames": notes,
        "warnings": warnings,
        "frame_count": len(frames),
        "analyzed_count": len(notes),
        "skipped_duplicates": skipped_duplicates,
        "generated_at": now_iso(),
    }
    _write_json(
        notes_path,
        {
            "signature": notes_signature,
            "model": config.visual_model,
            "prompt_version": PROMPT_VERSION,
            "frames": notes,
            "warnings": warnings,
            "generated_at": now_iso(),
        },
    )
    notify(progress, "visual_done", f"Visual evidence ready: {len(notes)} frames analyzed.")
    return result
