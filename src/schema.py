"""Canonical vocabulary, tolerant normalization, and quote verification."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Iterable

LABELS: dict[str, list[str]] = {
    "type": [
        "strategy",
        "validation",
        "research",
        "feature",
        "model",
        "risk",
        "execution",
        "data",
        "infrastructure",
        "tool",
        "warning",
        "process",
        "other",
    ],
    "plausibility": ["high", "medium", "low", "disputed", "insufficient"],
    "evidence": [
        "supported",
        "plausible_unverified",
        "disputed",
        "unsupported",
        "contradictory",
        "insufficient",
    ],
    "viability": [
        "now",
        "small_job",
        "considerable_job",
        "not_viable_today",
        "uncertain",
    ],
    "effort": ["low", "medium", "high", "uncertain"],
    "benefit": ["high", "medium", "low", "uncertain"],
    "confidence": ["high", "medium", "low"],
    "action": ["quick_win", "bet", "study", "watch", "discard"],
    "profile_value": ["high", "medium", "low"],
}

DISPLAY: dict[str, dict[str, str]] = {
    "type": {
        "strategy": "Strategy",
        "validation": "Validation",
        "research": "Research",
        "feature": "Feature / signal",
        "model": "Model / ML",
        "risk": "Risk",
        "execution": "Execution",
        "data": "Data",
        "infrastructure": "Infrastructure",
        "tool": "Tool",
        "warning": "Warning",
        "process": "Process",
        "other": "Other",
    },
    "plausibility": {
        "high": "High",
        "medium": "Medium",
        "low": "Low",
        "disputed": "Disputed",
        "insufficient": "Insufficient",
    },
    "evidence": {
        "supported": "Supported",
        "plausible_unverified": "Plausible, unverified",
        "disputed": "Disputed",
        "unsupported": "Unsupported",
        "contradictory": "Contradictory",
        "insufficient": "Insufficient",
    },
    "viability": {
        "now": "Now",
        "small_job": "Small job",
        "considerable_job": "Considerable job",
        "not_viable_today": "Not viable today",
        "uncertain": "Uncertain",
    },
    "effort": {"low": "Low", "medium": "Medium", "high": "High", "uncertain": "Uncertain"},
    "benefit": {"high": "High", "medium": "Medium", "low": "Low", "uncertain": "Uncertain"},
    "confidence": {"high": "High", "medium": "Medium", "low": "Low"},
    "action": {
        "quick_win": "Quick win",
        "bet": "Bet on it",
        "study": "Study",
        "watch": "Watch",
        "discard": "Discard",
    },
    "profile_value": {"high": "High", "medium": "Medium", "low": "Low"},
}

# Common variants that may appear despite the prompt.
_ALIASES: dict[str, dict[str, str]] = {
    "type": {
        "statistics": "validation",
        "statistical": "validation",
        "methodology": "research",
        "method": "research",
        "signal": "feature",
        "features": "feature",
        "ml": "model",
        "machine_learning": "model",
        "risk_management": "risk",
        "tooling": "tool",
        "pitfall": "warning",
    },
    "plausibility": {
        "moderate": "medium",
        "contested": "disputed",
        "questionable": "disputed",
        "unknown": "insufficient",
    },
    "evidence": {
        "plausible_not_verified": "plausible_unverified",
        "unverified": "plausible_unverified",
        "contested": "disputed",
        "contradicted": "contradictory",
        "unknown": "insufficient",
    },
    "viability": {
        "small_work": "small_job",
        "little_work": "small_job",
        "considerable_work": "considerable_job",
        "significant_work": "considerable_job",
        "not_viable_now": "not_viable_today",
        "not_viable": "not_viable_today",
        "unknown": "uncertain",
    },
    "effort": {
        "moderate": "medium",
        "unknown": "uncertain",
    },
    "benefit": {
        "moderate": "medium",
        "unknown": "uncertain",
    },
    "confidence": {"moderate": "medium"},
    "action": {
        "quickwin": "quick_win",
        "strategic_bet": "bet",
        "bet_on": "bet",
        "learn": "study",
        "monitor": "watch",
        "reject": "discard",
    },
    "profile_value": {"moderate": "medium"},
}


def _key(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower().strip()
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text


def canon(dimension: str, value: Any, default: str | None = None) -> str:
    """Maps a model label to the canonical vocabulary."""
    allowed = LABELS[dimension]
    key = _key(value)
    if key in allowed:
        return key
    aliases = _ALIASES.get(dimension, {})
    if key in aliases and aliases[key] in allowed:
        return aliases[key]
    for option in allowed:
        if key.startswith(option) or (option.startswith(key) and len(key) >= 4):
            return option
    return default if default is not None else allowed[-1]


def label(dimension: str, value: str) -> str:
    return DISPLAY.get(dimension, {}).get(value, value)


def text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        cleaned = re.sub(r"\s+", " ", value).strip()
        return cleaned or default
    return str(value).strip() or default


def string_list(value: Any, limit: int = 12) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("text") or item.get("description") or item.get("claim") or ""
        cleaned = text(item)
        if cleaned and cleaned not in result:
            result.append(cleaned)
        if len(result) >= limit:
            break
    return result


def _first_value(mapping: dict[str, Any], keys: tuple[str, ...]) -> Any:
    """First present, non-null value; keeps 0 and empty strings as valid values."""
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def parse_timestamp(value: Any) -> float | None:
    """Accepts 'mm:ss', 'h:mm:ss', seconds, or milliseconds as text."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if not math.isfinite(number):
            return None
        return number / 1000.0 if number > 100000 else number
    raw = text(value)
    if not raw:
        return None
    raw = raw.replace(",", ".")
    try:
        parts = [float(part) for part in raw.split(":")]
    except ValueError:
        return None
    if any(not math.isfinite(part) or part < 0 for part in parts):
        return None
    if len(parts) == 1:
        return parts[0]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return None


def fmt_ts(seconds: float, force_hours: bool = False) -> str:
    seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours or force_hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z]+)?")


def _fold(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return " ".join(_WORD_RE.findall(normalized))


def _tokens(value: str) -> list[str]:
    return _fold(value).split()


@dataclass
class _PreparedTranscript:
    folded_lines: list[tuple[float, list[str]]]
    full_text: str


def _prepare_transcript(lines: Iterable[Any]) -> _PreparedTranscript:
    folded = [(float(line.start), _tokens(line.text)) for line in lines]
    full_text = " ".join(token for _, tokens in folded for token in tokens)
    return _PreparedTranscript(folded_lines=folded, full_text=full_text)


def _verify_quote_prepared(
    quote: str,
    quote_time: float | None,
    prepared: _PreparedTranscript,
    window_seconds: float = 90.0,
) -> str:
    q_tokens = _tokens(quote)
    if len(q_tokens) < 3:
        return "not_found"
    q_fold = " ".join(q_tokens)
    if q_fold and q_fold in prepared.full_text:
        return "exact"

    if quote_time is None:
        candidates = prepared.folded_lines
    else:
        candidates = [
            (start, tokens)
            for start, tokens in prepared.folded_lines
            if (start - window_seconds) <= quote_time <= (start + window_seconds)
        ]
    if not candidates or len(q_tokens) < 5:
        return "not_found"
    window_tokens = [token for _, tokens in candidates for token in tokens]
    if not window_tokens:
        return "not_found"

    matcher = SequenceMatcher(None, q_tokens, window_tokens, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return "approximate" if (matched / len(q_tokens)) >= 0.85 else "not_found"


def verify_quote(
    quote: str,
    quote_time: float | None,
    lines: Iterable[Any],
    window_seconds: float = 90.0,
) -> str:
    """Returns 'exact', 'approximate', or 'not_found'.

    'exact' requires the word sequence to exist in the transcript.
    'approximate' accepts a very close paraphrase near the given minute.
    """
    return _verify_quote_prepared(quote, quote_time, _prepare_transcript(lines), window_seconds)


def normalize_quote(item: Any) -> dict[str, Any] | None:
    if isinstance(item, str):
        quote, raw_time = text(item), None
    elif isinstance(item, dict):
        quote = text(item.get("quote") or item.get("text"))
        raw_time = _first_value(item, ("time", "timestamp"))
    else:
        return None
    if not quote:
        return None
    seconds = parse_timestamp(raw_time)
    return {"time": fmt_ts(seconds) if seconds is not None else "", "seconds": seconds, "quote": quote}


def normalize_visual_evidence(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        frame = text(item.get("frame") or item.get("file"))
        observation = text(item.get("observation") or item.get("note"))
        if not observation:
            continue
        raw_time = _first_value(item, ("time", "timestamp"))
        seconds = parse_timestamp(raw_time)
        time_fmt = fmt_ts(seconds) if seconds is not None else text(raw_time)
        key = (frame, observation)
        if key in seen:
            continue
        seen.add(key)
        result.append({"time": time_fmt, "seconds": seconds, "frame": frame, "observation": observation})
        if len(result) >= 8:
            break
    return result


def normalize_raw_extraction(payload: dict[str, Any], segment_id: str, lines: Iterable[Any]) -> dict[str, Any]:
    """Normalizes the output of a block; assigns stable raw IDs and verifies quotes."""
    payload = payload if isinstance(payload, dict) else {}
    raw_items = payload.get("ideas")
    if not isinstance(raw_items, list):
        raw_items = []
    ideas: list[dict[str, Any]] = []
    prepared = _prepare_transcript(lines)
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title = text(item.get("title") or item.get("name"))
        summary = text(item.get("summary"))
        if not title and not summary:
            continue
        quotes: list[dict[str, Any]] = []
        raw_quotes = item.get("evidence_quotes") or item.get("quotes") or []
        if not isinstance(raw_quotes, list):
            raw_quotes = []
        for quote_item in raw_quotes:
            quote = normalize_quote(quote_item)
            if not quote:
                continue
            quote["check"] = _verify_quote_prepared(quote["quote"], quote["seconds"], prepared)
            quotes.append(quote)
        raw_id = f"{segment_id}-{len(ideas) + 1:02d}"
        idea = {
            "raw_id": raw_id,
            "segment_ids": [segment_id],
            "title": title or summary[:90],
            "type": canon("type", item.get("type"), "other"),
            "summary": summary,
            "mechanism": text(item.get("mechanism")),
            "video_guidance": text(item.get("video_guidance") or item.get("guidance")),
            "video_claims": string_list(item.get("video_claims") or item.get("claims")),
            "evidence_quotes": quotes,
            "visual_evidence": normalize_visual_evidence(item.get("visual_evidence")),
            "preconditions": string_list(item.get("preconditions")),
            "open_questions": string_list(item.get("open_questions")),
        }
        ideas.append(idea)

    notes: list[dict[str, Any]] = []
    raw_notes = payload.get("segment_notes") or []
    if not isinstance(raw_notes, list):
        raw_notes = []
    for note in raw_notes:
        if isinstance(note, dict):
            note_segment = text(note.get("segment_id")) or segment_id
            notes.append(
                {
                    "segment_id": note_segment,
                    "covered": bool(note.get("covered", True)),
                    "summary": text(note.get("summary") or note.get("note")),
                }
            )
    return {"ideas": ideas, "segment_notes": notes}


def _dimension_block(value: Any, dimension: str, default_level: str) -> dict[str, str]:
    if isinstance(value, dict):
        level = canon(dimension, value.get("level"), default_level)
        rationale = text(value.get("rationale") or value.get("reason"))
    elif isinstance(value, str):
        level = canon(dimension, value, default_level)
        rationale = ""
    else:
        level, rationale = default_level, ""
    return {"level": level, "rationale": rationale}


def _level_from_any(value: Any, dimension: str, default_level: str) -> str:
    if isinstance(value, dict):
        return canon(dimension, value.get("level"), default_level)
    return canon(dimension, value, default_level)


def normalize_evaluation(
    payload: dict[str, Any],
    raw_ideas: list[dict[str, Any]],
    lines: Iterable[Any],
) -> dict[str, Any]:
    """Normalizes the final evaluation and checks that every raw idea is accounted for."""
    prepared = _prepare_transcript(lines)
    raw_by_id = {idea["raw_id"]: idea for idea in raw_ideas}
    payload = payload if isinstance(payload, dict) else {}
    raw_items = payload.get("ideas") or []
    if not isinstance(raw_items, list):
        raw_items = []

    clean_ideas: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    for index, item in enumerate(raw_items, start=1):
        if not isinstance(item, dict):
            continue
        title = text(item.get("title") or item.get("name"))
        summary = text(item.get("summary"))
        if not title and not summary:
            continue
        idea_id = text(item.get("id")) or f"I{index:02d}"
        if idea_id in used_ids:
            idea_id = f"I{index:02d}"
            suffix = 2
            while idea_id in used_ids:
                idea_id = f"I{index:02d}-{suffix}"
                suffix += 1
        used_ids.add(idea_id)

        raw_ids = [rid for rid in string_list(item.get("raw_ids"), limit=40) if rid in raw_by_id]

        evidence_raw = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}
        quotes_in = evidence_raw.get("quotes") or item.get("evidence_quotes") or []
        if not isinstance(quotes_in, list):
            quotes_in = []
        if not quotes_in:
            for rid in raw_ids:
                quotes_in.extend(raw_by_id[rid].get("evidence_quotes") or [])
        quotes: list[dict[str, Any]] = []
        seen_quotes: set[str] = set()
        for quote_item in quotes_in:
            quote = normalize_quote(quote_item)
            if not quote or quote["quote"] in seen_quotes:
                continue
            seen_quotes.add(quote["quote"])
            quote["check"] = _verify_quote_prepared(quote["quote"], quote["seconds"], prepared)
            quotes.append(quote)

        viability_raw = item.get("viability")
        viability = _dimension_block(viability_raw, "viability", "uncertain")
        effort_raw = item.get("effort")
        effort = _dimension_block(effort_raw, "effort", "uncertain")
        dependencies: list[str] = []
        if isinstance(viability_raw, dict):
            dependencies.extend(string_list(viability_raw.get("dependencies")))
        if isinstance(item.get("dependencies"), (list, str)):
            dependencies.extend(string_list(item.get("dependencies")))
        dependencies = list(dict.fromkeys(dependencies))

        benefit_raw = item.get("benefit") if isinstance(item.get("benefit"), dict) else {}
        benefit: dict[str, dict[str, str]] = {}
        for key, aliases in (
            ("short", ("short", "short_term")),
            ("medium", ("medium", "medium_term")),
            ("long", ("long", "long_term")),
        ):
            value = None
            for alias in aliases:
                if alias in benefit_raw:
                    value = benefit_raw[alias]
                    break
            benefit[key] = _dimension_block(value, "benefit", "uncertain")

        visual_evidence = normalize_visual_evidence(item.get("visual_evidence"))
        if not visual_evidence:
            seen_visual: set[tuple[str, str]] = set()
            for rid in raw_ids:
                for visual_item in raw_by_id[rid].get("visual_evidence") or []:
                    if not isinstance(visual_item, dict):
                        continue
                    key = (str(visual_item.get("frame") or ""), str(visual_item.get("observation") or ""))
                    if key in seen_visual:
                        continue
                    seen_visual.add(key)
                    visual_evidence.append(visual_item)
                    if len(visual_evidence) >= 8:
                        break
                if len(visual_evidence) >= 8:
                    break
        claims = string_list(
            evidence_raw.get("video_claims") or evidence_raw.get("claims") or item.get("video_claims")
        ) or list(
            dict.fromkeys(
                claim
                for rid in raw_ids
                for claim in raw_by_id[rid].get("video_claims", [])
            )
        )
        missing_info = string_list(item.get("missing_info"))
        risk_list = string_list(item.get("risks"))
        idea = {
            "id": idea_id,
            "title": title or summary[:100],
            "type": canon("type", item.get("type"), "other"),
            "summary": summary,
            "mechanism": text(item.get("mechanism")),
            "relevance": text(item.get("relevance")),
            "plausibility": _dimension_block(item.get("plausibility"), "plausibility", "insufficient"),
            "evidence": {
                "level": _level_from_any(evidence_raw.get("level"), "evidence", "insufficient"),
                "rationale": text(evidence_raw.get("rationale") or evidence_raw.get("reason")),
                "quotes": quotes,
                "visual_evidence": visual_evidence,
                "video_claims": claims,
                "verification_needed": string_list(
                    evidence_raw.get("verification_needed")
                    or evidence_raw.get("to_verify")
                ),
            },
            "viability": viability,
            "effort": effort,
            "dependencies": dependencies,
            "benefit": benefit,
            "risks": risk_list,
            "confidence": canon("confidence", item.get("confidence"), "low"),
            "missing_info": missing_info,
            "recommended_action": canon("action", item.get("recommended_action"), "watch"),
            "next_step": text(item.get("next_step")),
            "raw_ids": raw_ids,
        }
        clean_ideas.append(idea)

    accounting: dict[str, dict[str, Any]] = {}
    for entry in payload.get("raw_accounting") or []:
        if not isinstance(entry, dict):
            continue
        rid = text(entry.get("raw_id"))
        if rid not in raw_by_id:
            continue
        final_id = text(entry.get("final_idea_id")) or None
        if final_id not in used_ids:
            final_id = None
        accounting[rid] = {
            "raw_id": rid,
            "final_idea_id": final_id,
            "reason": text(entry.get("reason")),
        }
    for idea in clean_ideas:
        for rid in idea["raw_ids"]:
            existing = accounting.get(rid)
            if existing is None:
                accounting[rid] = {
                    "raw_id": rid,
                    "final_idea_id": idea["id"],
                    "reason": "Assigned via the final idea's raw_ids.",
                }
            elif existing["final_idea_id"] is None:
                existing["final_idea_id"] = idea["id"]
    for rid in raw_by_id:
        if rid not in accounting:
            accounting[rid] = {
                "raw_id": rid,
                "final_idea_id": None,
                "reason": "Not explicitly classified by the model.",
            }

    claims_to_verify: list[dict[str, Any]] = []
    seen_claims: set[str] = set()
    raw_claims = payload.get("claims_to_verify") or []
    if not isinstance(raw_claims, list):
        raw_claims = []
    for claim in raw_claims:
        if isinstance(claim, str):
            claim_text = text(claim)
            if claim_text and claim_text not in seen_claims:
                seen_claims.add(claim_text)
                claims_to_verify.append({"claim": claim_text, "why": "", "idea_ids": []})
        elif isinstance(claim, dict):
            claim_text = text(claim.get("claim"))
            if claim_text and claim_text not in seen_claims:
                seen_claims.add(claim_text)
                claims_to_verify.append(
                    {
                        "claim": claim_text,
                        "why": text(claim.get("why") or claim.get("reason")),
                        "idea_ids": [iid for iid in string_list(claim.get("idea_ids"), 10) if iid in used_ids],
                    }
                )

    top_ids = [iid for iid in string_list(payload.get("top_idea_ids"), 10) if iid in used_ids]
    return {
        "video_thesis": text(payload.get("video_thesis")),
        "executive_summary": text(payload.get("executive_summary")),
        "value_for_profile": canon("profile_value", payload.get("value_for_profile"), "medium"),
        "top_idea_ids": top_ids,
        "ideas": clean_ideas,
        "raw_accounting": [accounting[rid] for rid in raw_by_id],
        "claims_to_verify": claims_to_verify,
        "main_limitations": string_list(payload.get("main_limitations")),
    }
