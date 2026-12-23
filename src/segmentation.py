"""Chapter-based segmentation with short-chunk grouping and long-chunk splitting."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from typing import Any

from .media import TranscriptLine
from .schema import fmt_ts


@dataclass
class Segment:
    id: str
    title: str
    start: float
    end: float
    lines: list[TranscriptLine]
    chapters: list[dict[str, Any]]

    @property
    def words(self) -> int:
        return sum(len(line.text.split()) for line in self.lines)

    @property
    def chapter_titles(self) -> list[str]:
        return list(dict.fromkeys(chapter["title"] for chapter in self.chapters))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "start": round(self.start, 2),
            "end": round(self.end, 2),
            "start_fmt": fmt_ts(self.start),
            "end_fmt": fmt_ts(self.end),
            "words": self.words,
            "line_count": len(self.lines),
            "chapter_titles": self.chapter_titles,
            "chapters": [
                {
                    "title": chapter["title"],
                    "start": round(float(chapter["start"]), 2),
                    "end": round(float(chapter["end"]), 2),
                    "start_fmt": fmt_ts(float(chapter["start"])),
                    "end_fmt": fmt_ts(float(chapter["end"])),
                }
                for chapter in self.chapters
            ],
        }


def _normalized_chapters(
    chapters: list[dict[str, Any]], duration: float, lines: list[TranscriptLine]
) -> list[dict[str, Any]]:
    clean: list[dict[str, Any]] = []
    for chapter in sorted(chapters, key=lambda item: float(item.get("start", 0))):
        try:
            start = max(0.0, float(chapter["start"]))
            end = float(chapter["end"])
        except (KeyError, TypeError, ValueError):
            continue
        title = str(chapter.get("title") or "").strip()
        if title and end > start:
            if clean and start < clean[-1]["end"]:
                start = clean[-1]["end"]
            if end > start:
                clean.append({"start": start, "end": end, "title": title})
    if not clean:
        end = max(duration, lines[-1].start + 1 if lines else 1)
        return [{"start": 0.0, "end": end, "title": "Full video"}]
    if clean[0]["start"] > 0:
        clean[0]["start"] = 0.0
    last_end = max(duration, lines[-1].start + 1 if lines else 0)
    if clean[-1]["end"] < last_end:
        clean[-1]["end"] = last_end
    return clean


def _split_chapter(
    chapter: dict[str, Any],
    chapter_lines: list[TranscriptLine],
    max_words: int,
    max_seconds: int,
) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    current: list[TranscriptLine] = []
    current_words = 0

    def flush() -> None:
        nonlocal current, current_words
        if current:
            chunks.append({"lines": current, "words": current_words, "chapter": chapter})
        current = []
        current_words = 0

    for line in chapter_lines:
        words = len(line.text.split())
        if current and (
            current_words + words > max_words
            or (line.start - current[0].start) > max_seconds
        ):
            flush()
        current.append(line)
        current_words += words
    flush()

    if not chunks:
        return []
    total = len(chunks)
    for index, chunk in enumerate(chunks):
        start = chunk["lines"][0].start
        end = chunks[index + 1]["lines"][0].start if index + 1 < total else chapter["end"]
        if end <= start:
            end = start + 1.0
        chunk["start"] = start
        chunk["end"] = end
        chunk["title"] = (
            chapter["title"] if total == 1 else f"{chapter['title']} (part {index + 1}/{total})"
        )
    return chunks


def build_segments(
    lines: list[TranscriptLine],
    chapters: list[dict[str, Any]],
    duration: float,
    *,
    max_words: int = 1700,
    max_seconds: int = 480,
) -> list[Segment]:
    if not lines:
        return []
    normalized = _normalized_chapters(chapters, duration, lines)
    starts = [chapter["start"] for chapter in normalized]

    by_chapter: list[list[TranscriptLine]] = [[] for _ in normalized]
    for line in lines:
        index = bisect_right(starts, line.start) - 1
        if index < 0:
            index = 0
        by_chapter[index].append(line)

    chunks: list[dict[str, Any]] = []
    for chapter, chapter_lines in zip(normalized, by_chapter):
        if chapter_lines:
            chunks.extend(_split_chapter(chapter, chapter_lines, max_words, max_seconds))
    if not chunks:
        return []

    groups: list[list[dict[str, Any]]] = []
    current_group: list[dict[str, Any]] = []
    current_words = 0
    for chunk in chunks:
        combined_words = current_words + chunk["words"]
        combined_start = current_group[0]["start"] if current_group else chunk["start"]
        combined_duration = chunk["end"] - combined_start
        if current_group and (
            combined_words > max_words or combined_duration > max_seconds
        ):
            groups.append(current_group)
            current_group = []
            current_words = 0
        current_group.append(chunk)
        current_words += chunk["words"]
    if current_group:
        groups.append(current_group)

    segments: list[Segment] = []
    for index, group in enumerate(groups, start=1):
        group_lines = [line for chunk in group for line in chunk["lines"]]
        unique_chapters: list[dict[str, Any]] = []
        seen_titles: set[str] = set()
        for chunk in group:
            chapter = chunk["chapter"]
            if chapter["title"] not in seen_titles:
                seen_titles.add(chapter["title"])
                unique_chapters.append(chapter)
        if len(group) == 1:
            title = group[0]["title"]
        elif len(unique_chapters) == 1:
            title = unique_chapters[0]["title"]
        else:
            title = f"{unique_chapters[0]['title']} → {unique_chapters[-1]['title']}"
        segments.append(
            Segment(
                id=f"S{index:02d}",
                title=title,
                start=group[0]["start"],
                end=group[-1]["end"],
                lines=group_lines,
                chapters=unique_chapters,
            )
        )
    return segments


def render_transcript_for_prompt(
    lines: list[TranscriptLine], *, max_chars: int = 240, max_seconds: float = 15.0
) -> str:
    """Groups lines into readable rows with a timestamp at the start."""
    rows: list[str] = []
    buffer: list[str] = []
    row_start: float | None = None
    row_chars = 0

    def flush() -> None:
        nonlocal buffer, row_start, row_chars
        if buffer and row_start is not None:
            rows.append(f"[{fmt_ts(row_start)}] {' '.join(buffer)}")
        buffer = []
        row_start = None
        row_chars = 0

    for line in lines:
        if row_start is None:
            row_start = line.start
        elapsed = line.start - row_start
        if buffer and (elapsed > max_seconds or row_chars + len(line.text) > max_chars):
            flush()
            row_start = line.start
        buffer.append(line.text)
        row_chars += len(line.text) + 1
    flush()
    return "\n".join(rows)
