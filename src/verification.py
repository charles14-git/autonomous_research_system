"""Claim verification against OpenAlex sources."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import requests

from .config import Config
from .llm import BudgetExceeded
from .pipeline import load_prompt
from .schema import canon, string_list, text
from .utils import notify, now_iso, write_json_atomic, write_text_atomic

OPENALEX_URL = "https://api.openalex.org/works"
VERDICT_ALIASES = {
    "support": "supported",
    "supports": "supported",
    "partial": "partial",
    "mixed": "partial",
    "contradict": "contradicted",
    "contradicts": "contradicted",
    "contradictory": "contradicted",
    "refuted": "contradicted",
    "insufficient": "insufficient",
    "unknown": "insufficient",
}
STANCE_ALIASES = {
    "support": "supports",
    "supporting": "supports",
    "contradict": "contradicts",
    "contradicting": "contradicts",
    "context": "context",
    "contextual": "context",
}


class VerificationError(RuntimeError):
    """Verification error with a readable message."""


def claim_id(claim: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(claim or "").strip().lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    normalized = re.sub(r"\s+", " ", normalized)
    return "claim_" + hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:10]


def claims_from_bundle(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    evaluation = bundle.get("evaluation") if isinstance(bundle.get("evaluation"), dict) else {}
    ideas = evaluation.get("ideas") or []
    ideas = ideas if isinstance(ideas, list) else []
    titles = {idea.get("id"): idea.get("title") for idea in ideas if isinstance(idea, dict)}
    claims = []
    raw_claims = evaluation.get("claims_to_verify") or []
    if not isinstance(raw_claims, list):
        raw_claims = []
    for item in raw_claims:
        if not isinstance(item, dict):
            continue
        claim = text(item.get("claim"))
        if not claim:
            continue
        idea_ids = [str(iid) for iid in item.get("idea_ids") or [] if str(iid) in titles]
        claims.append(
            {
                "claim": claim,
                "why": text(item.get("why")),
                "idea_ids": idea_ids,
                "idea_context": [{"id": iid, "title": titles.get(iid, "")} for iid in idea_ids],
            }
        )
    return claims


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load_verification(folder: str | Path) -> dict[str, Any]:
    data = _load_json(Path(folder) / "verification.json")
    if not isinstance(data.get("claims"), dict):
        data["claims"] = {}
    return data


def _abstract_from_inverted(index: Any) -> str:
    if not isinstance(index, dict):
        return ""
    positions: list[tuple[int, str]] = []
    for word, places in index.items():
        if not isinstance(places, list):
            continue
        for position in places:
            if isinstance(position, int):
                positions.append((position, str(word)))
    positions.sort(key=lambda item: item[0])
    abstract = " ".join(word for _, word in positions)
    abstract = re.sub(r"\s+", " ", abstract).strip()
    if len(abstract) > 900:
        abstract = abstract[:897].rsplit(" ", 1)[0] + "…"
    return abstract


def _work_url(work: dict[str, Any]) -> str:
    location = work.get("primary_location") if isinstance(work.get("primary_location"), dict) else {}
    url = location.get("landing_page_url") or work.get("doi") or work.get("id") or ""
    url = str(url)
    if url.startswith("http://"):
        url = "https://" + url[7:]
    return url


def search_openalex(query: str, *, limit: int = 4, timeout: int = 25) -> list[dict[str, Any]]:
    """Searches works on OpenAlex and returns compact, citable sources."""
    params = {
        "search": query,
        "per-page": max(1, min(limit, 8)),
        "sort": "relevance_score:desc",
        "select": "id,doi,title,publication_year,authorships,primary_location,abstract_inverted_index,cited_by_count,type",
    }
    try:
        response = requests.get(
            OPENALEX_URL,
            params=params,
            headers={"User-Agent": "autonomous_research_system/0.1 (local research tool)"},
            timeout=timeout,
        )
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise VerificationError(f"Could not query OpenAlex: {exc}") from exc
    if not isinstance(data, dict):
        raise VerificationError("OpenAlex returned an unexpected response.")

    sources: list[dict[str, Any]] = []
    results = data.get("results") or []
    if not isinstance(results, list):
        results = []
    for work in results:
        if not isinstance(work, dict) or not work.get("title"):
            continue
        authors = []
        for authorship in (work.get("authorships") or [])[:4]:
            if not isinstance(authorship, dict):
                continue
            author = authorship.get("author") if isinstance(authorship.get("author"), dict) else {}
            name = text(author.get("display_name"))
            if name:
                authors.append(name)
        location = work.get("primary_location") if isinstance(work.get("primary_location"), dict) else {}
        source = location.get("source") if isinstance(location.get("source"), dict) else {}
        doi = str(work.get("doi") or "")
        sources.append(
            {
                "title": text(work.get("title")),
                "year": work.get("publication_year"),
                "authors": authors,
                "venue": text(source.get("display_name")),
                "url": _work_url(work),
                "doi": doi.replace("https://doi.org/", "") if doi else "",
                "cited_by": int(work.get("cited_by_count") or 0),
                "type": text(work.get("type")),
                "abstract": _abstract_from_inverted(work.get("abstract_inverted_index")),
                "openalex_id": text(work.get("id")),
            }
        )
    return sources


def _query_call(client: Any, config: Config, claim: str, why: str, cid: str) -> str:
    payload = client.chat_json(
        task=f"verification query {cid}",
        model=config.verify_query_model,
        system=(
            "You are an academic search assistant. Turn the claim into a short English query "
            "to search for papers on OpenAlex. Use 4 to 10 technical keywords, with no quotes, "
            "no operators, and no explanations. Return only JSON in the shape "
            "{\"query\": \"...\"}."
        ),
        user=json.dumps({"claim": claim, "why": why}, ensure_ascii=False),
        temperature=0.0,
        max_tokens=160,
        reasoning_effort="none",
    )
    query = text(payload.get("query"))
    if not query:
        raise VerificationError("The model did not generate a search query.")
    return query[:240]


def _judge_call(
    client: Any,
    config: Config,
    claim: str,
    why: str,
    idea_context: list[dict[str, Any]],
    query: str,
    sources: list[dict[str, Any]],
    cid: str,
) -> dict[str, Any]:
    compact_sources = [
        {
            "index": index,
            "title": source.get("title"),
            "year": source.get("year"),
            "authors": source.get("authors"),
            "venue": source.get("venue"),
            "cited_by": source.get("cited_by"),
            "abstract": source.get("abstract") or "(no abstract available)",
        }
        for index, source in enumerate(sources, start=1)
    ]
    payload = client.chat_json(
        task=f"verification judgment {cid}",
        model=config.verify_judge_model,
        system=load_prompt("verify_claim_system.md"),
        user=json.dumps(
            {
                "claim": claim,
                "why_it_matters": why,
                "related_ideas": idea_context,
                "search_query": query,
                "sources": compact_sources,
            },
            ensure_ascii=False,
            indent=2,
        ),
        temperature=0.1,
        max_tokens=config.verify_judge_max_tokens,
        reasoning_effort="none",
    )
    return payload


def _alias_key(value: Any) -> str:
    normalized = unicodedata.normalize("NFKD", str(value or "").lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]+", "_", normalized).strip("_")


def _normalize_verdict(value: Any) -> str:
    key = _alias_key(value)
    if key in {"supported", "partial", "contradicted", "insufficient"}:
        return key
    return VERDICT_ALIASES.get(key, "insufficient")


def _normalize_stance(value: Any) -> str:
    key = _alias_key(value)
    if key in {"supports", "contradicts", "context"}:
        return key
    return STANCE_ALIASES.get(key, "context")


def normalize_verification(
    payload: dict[str, Any], *, claim: str, why: str, idea_ids: list[str], query: str, sources: list[dict[str, Any]]
) -> dict[str, Any]:
    payload = payload if isinstance(payload, dict) else {}
    evidence: list[dict[str, Any]] = []
    for item in payload.get("evidence") or []:
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("source_index"))
        except (TypeError, ValueError):
            continue
        if not (1 <= index <= len(sources)):
            continue
        note_text = text(item.get("note"))
        if not note_text:
            continue
        evidence.append(
            {
                "source_index": index,
                "stance": _normalize_stance(item.get("stance")),
                "note": note_text,
            }
        )
    return {
        "claim_id": claim_id(claim),
        "claim": claim,
        "why": why,
        "idea_ids": list(idea_ids),
        "query": query,
        "verdict": _normalize_verdict(payload.get("verdict")),
        "confidence": canon("profile_value", payload.get("confidence"), "low"),
        "summary": text(payload.get("summary")),
        "evidence": evidence,
        "caveats": string_list(payload.get("caveats"), 8),
        "suggested_report_note": text(payload.get("suggested_report_note")),
        "sources": sources,
        "checked_at": now_iso(),
        "error": None,
    }


def _insufficient_record(
    cid: str,
    claim: str,
    why: str,
    idea_ids: list[str],
    *,
    query: str = "",
    summary: str = "",
    caveats: list[str] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    return {
        "claim_id": cid,
        "claim": claim,
        "why": why,
        "idea_ids": list(idea_ids),
        "query": query,
        "verdict": "insufficient",
        "confidence": "low",
        "summary": summary,
        "evidence": [],
        "caveats": list(caveats or []),
        "suggested_report_note": "",
        "sources": [],
        "checked_at": now_iso(),
        "error": error,
    }


def verify_one_claim(
    *,
    claim: str,
    why: str,
    idea_ids: list[str],
    idea_context: list[dict[str, Any]],
    config: Config,
    client: Any,
) -> dict[str, Any]:
    cid = claim_id(claim)
    query = _query_call(client, config, claim, why, cid)
    sources = search_openalex(query, limit=4, timeout=config.request_timeout_seconds)
    if not sources:
        return _insufficient_record(
            cid,
            claim,
            why,
            idea_ids,
            query=query,
            summary="The search returned no relevant OpenAlex sources to evaluate this claim.",
            caveats=["No sources retrieved; consider reformulating the query or checking manually."],
        )
    payload = _judge_call(client, config, claim, why, idea_context, query, sources, cid)
    return normalize_verification(
        payload, claim=claim, why=why, idea_ids=idea_ids, query=query, sources=sources
    )


def render_verification_markdown(folder: str | Path, verification: dict[str, Any]) -> str:
    lines = [
        "# Claim verification",
        "",
        f"Updated: {verification.get('updated_at', '')}",
        "",
    ]
    verdict_label = {
        "supported": "Supported",
        "partial": "Partial",
        "contradicted": "Contradicted",
        "insufficient": "Insufficient",
    }
    stance_label = {"supports": "Supports", "contradicts": "Contradicts", "context": "Context"}
    records = verification.get("claims") if isinstance(verification.get("claims"), dict) else {}
    for record in records.values():
        if not isinstance(record, dict):
            continue
        lines += [
            f"## {verdict_label.get(record.get('verdict'), 'Insufficient')} · {record.get('claim', '')}",
            "",
            f"**Confidence:** {record.get('confidence', '—')} · **Query:** `{record.get('query', '')}`",
            "",
            record.get("summary", ""),
            "",
        ]
        if record.get("suggested_report_note"):
            lines += [f"**Suggested note for the report:** {record['suggested_report_note']}", ""]
        if record.get("error"):
            lines += [f"**Error:** {record['error']}", ""]
        if record.get("sources"):
            lines.append("### Sources")
            lines.append("")
            evidence_by_index = {
                item.get("source_index"): item
                for item in record.get("evidence") or []
                if isinstance(item, dict)
            }
            for index, source in enumerate(record["sources"], start=1):
                authors = ", ".join(source.get("authors") or [])
                line = (
                    f"{index}. {source.get('title', '')} ({source.get('year', '—')}) — {authors}. "
                    f"{source.get('venue', '')}. {source.get('url', '')}"
                )
                evidence_item = evidence_by_index.get(index)
                if evidence_item:
                    stance = stance_label.get(evidence_item.get("stance"), evidence_item.get("stance") or "")
                    line += f" — *{stance}*: {evidence_item.get('note', '')}"
                lines.append(line)
            lines.append("")
        if record.get("caveats"):
            lines.append("### Caveats")
            lines += [f"- {item}" for item in record["caveats"]]
            lines.append("")
    path = Path(folder) / "verification.md"
    write_text_atomic(path, "\n".join(lines).rstrip() + "\n")
    return str(path)


def verify_claims(
    folder: str | Path,
    claims: list[dict[str, Any]],
    config: Config,
    client: Any,
    progress: Any = None,
) -> dict[str, Any]:
    """Verifies a list of claims and persists verification.json/.md in the folder."""
    report_folder = Path(folder)
    existing = load_verification(report_folder)
    records: dict[str, Any] = dict(existing.get("claims") or {})
    total = len(claims)
    handled = 0
    for index, claim in enumerate(claims, start=1):
        if not isinstance(claim, dict):
            continue
        claim_text = text(claim.get("claim"))
        if not claim_text:
            continue
        cid = claim_id(claim_text)
        notify(progress, "verify_claim", f"Verifying claim {index}/{total}: {claim_text[:90]}…")
        idea_ids = [str(item) for item in claim.get("idea_ids") or []]
        idea_context = claim.get("idea_context") or []
        try:
            record = verify_one_claim(
                claim=claim_text,
                why=text(claim.get("why")),
                idea_ids=idea_ids,
                idea_context=idea_context,
                config=config,
                client=client,
            )
        except BudgetExceeded as exc:
            records[cid] = _insufficient_record(
                cid,
                claim_text,
                text(claim.get("why")),
                idea_ids,
                error=str(exc),
            )
            handled += 1
            break
        except Exception as exc:  # keep the per-claim error; do not fail the whole batch
            record = _insufficient_record(
                cid,
                claim_text,
                text(claim.get("why")),
                idea_ids,
                error=str(exc),
            )
        records[cid] = record
        handled += 1

    verification = {
        "schema_version": "1.0",
        "updated_at": now_iso(),
        "query_model": config.verify_query_model,
        "judge_model": config.verify_judge_model,
        "source_provider": "OpenAlex",
        "claims": records,
    }
    write_json_atomic(report_folder / "verification.json", verification)
    render_verification_markdown(report_folder, verification)
    notify(progress, "done", f"Verification finished: {handled} of {total} claim(s) processed.")
    return verification
