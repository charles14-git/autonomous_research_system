"""Cross-video memory: local TF-IDF grouping and persistent triage decisions."""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .config import DEFAULT_PROFILE_ID, PROJECT_DIR
from .schema import label
from .utils import now_iso, write_json_atomic

STATE_DIR = PROJECT_DIR / "state"
DECISIONS_PATH = STATE_DIR / "decisions.json"
VALID_STATUSES = {"pending", "in_review", "adopted", "discarded"}
_DECISIONS_LOCK = threading.RLock()

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "are", "was", "were", "been",
    "being", "have", "has", "had", "will", "would", "could", "should", "can", "may", "might",
    "not", "but", "you", "your", "they", "their", "them", "our", "its", "his", "her", "she",
    "who", "what", "when", "where", "which", "while", "about", "above", "after", "before",
    "between", "through", "during", "without", "within", "using", "used", "use", "also", "than",
    "then", "there", "here", "more", "most", "less", "least", "such", "only", "just", "very",
    "much", "many", "some", "any", "each", "every", "other", "another", "same", "both", "all",
    "one", "two", "three", "first", "second", "third", "well", "still", "even", "because",
    "however", "therefore", "thus", "hence", "whether", "does", "did", "doing", "done", "make",
    "makes", "made", "take", "takes", "give", "gives", "get", "gets", "see", "sees", "need",
    "needs", "allow", "allows", "help", "helps", "avoid", "avoids", "require", "requires",
    "based", "example", "examples", "case", "cases", "part", "parts", "type", "types", "level",
    "levels", "good", "better", "best", "bad", "worse", "worst", "important", "possible",
    "likely", "unlikely", "different", "various", "several", "often", "usually", "always",
    "never", "sometimes", "really", "quite", "rather", "already", "yet", "still", "again",
}


def _stem(token: str) -> str:
    if len(token) > 4 and token.endswith("es") and not token.endswith("ses"):
        return token[:-2]
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFKD", str(value or "").lower())
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    words = re.findall(r"[a-z][a-z0-9]{2,}", normalized)
    return [_stem(word) for word in words if word not in _STOPWORDS and len(word) >= 3]


def _read_decisions_file() -> dict[str, dict[str, Any]]:
    if not DECISIONS_PATH.exists():
        return {}
    try:
        data = json.loads(DECISIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    decisions = data.get("decisions") if isinstance(data, dict) else None
    if not isinstance(decisions, dict):
        return {}
    clean: dict[str, dict[str, Any]] = {}
    for key, value in decisions.items():
        if not isinstance(value, dict):
            continue
        status = value.get("status")
        if status in VALID_STATUSES and status != "pending":
            clean[str(key)] = {
                "status": status,
                "folder": str(value.get("folder") or ""),
                "idea_id": str(value.get("idea_id") or ""),
                "title": str(value.get("title") or ""),
                "updated_at": str(value.get("updated_at") or ""),
            }
    return clean


def load_decisions() -> dict[str, dict[str, Any]]:
    with _DECISIONS_LOCK:
        return _read_decisions_file()


def decision_map() -> dict[str, str]:
    return {key: value["status"] for key, value in load_decisions().items()}


def _write_decisions(decisions: dict[str, dict[str, Any]]) -> None:
    write_json_atomic(DECISIONS_PATH, {"updated_at": now_iso(), "decisions": decisions})


def set_decision(folder: str, idea_id: str, status: str, title: str = "") -> dict[str, Any] | None:
    status = str(status or "pending").strip()
    if status not in VALID_STATUSES:
        raise ValueError("Invalid idea status.")
    key = f"{folder}::{idea_id}"
    with _DECISIONS_LOCK:
        decisions = _read_decisions_file()
        if status == "pending":
            decisions.pop(key, None)
            _write_decisions(decisions)
            return None
        entry = {
            "status": status,
            "folder": folder,
            "idea_id": idea_id,
            "title": title,
            "updated_at": now_iso(),
        }
        decisions[key] = entry
        _write_decisions(decisions)
        return entry


def _report_bundles(library_dir: Path, profile_id: str | None = None) -> list[tuple[Path, dict[str, Any]]]:
    rows: list[tuple[Path, dict[str, Any]]] = []
    if not library_dir.exists():
        return rows
    for report_path in sorted(library_dir.glob("*/report.json")):
        try:
            bundle = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(bundle, dict) or not isinstance(bundle.get("evaluation"), dict):
            continue
        if profile_id is not None:
            profile = bundle.get("profile") if isinstance(bundle.get("profile"), dict) else {}
            bundle_profile = str(profile.get("id") or DEFAULT_PROFILE_ID)
            if bundle_profile != profile_id:
                continue
        rows.append((report_path.parent, bundle))
    return rows


def _idea_text(idea: dict[str, Any]) -> str:
    evidence = idea.get("evidence") if isinstance(idea.get("evidence"), dict) else {}
    evaluation_fields = [
        idea.get("title") or "",
        idea.get("summary") or "",
        idea.get("mechanism") or "",
        idea.get("relevance") or "",
        label("type", idea.get("type") or ""),
        " ".join(evidence.get("video_claims") or []),
    ]
    return " ".join(str(part) for part in evaluation_fields)


def _nested_level(mapping: dict[str, Any], key: str) -> str | None:
    block = mapping.get(key)
    return block.get("level") if isinstance(block, dict) else None


def _build_documents(bundles: list[tuple[Path, dict[str, Any]]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for folder_path, bundle in bundles:
        video = bundle.get("video") if isinstance(bundle.get("video"), dict) else {}
        evaluation = bundle.get("evaluation") if isinstance(bundle.get("evaluation"), dict) else {}
        folder = folder_path.name
        for idea in evaluation.get("ideas") or []:
            if not isinstance(idea, dict) or not idea.get("id"):
                continue
            token_counts = Counter(_tokens(_idea_text(idea)))
            plausibility = idea.get("plausibility") if isinstance(idea.get("plausibility"), dict) else {}
            benefit = idea.get("benefit") if isinstance(idea.get("benefit"), dict) else {}
            docs.append(
                {
                    "key": f"{folder}::{idea['id']}",
                    "folder": folder,
                    "report_title": video.get("title") or folder,
                    "channel": video.get("channel") or "",
                    "idea_id": idea["id"],
                    "title": idea.get("title") or idea["id"],
                    "summary": idea.get("summary") or "",
                    "type": idea.get("type") or "other",
                    "action": idea.get("recommended_action") or "watch",
                    "plausibility": plausibility.get("level"),
                    "benefit": {
                        "short": _nested_level(benefit, "short"),
                        "medium": _nested_level(benefit, "medium"),
                        "long": _nested_level(benefit, "long"),
                    },
                    "tokens": token_counts,
                }
            )
    return docs


def _tfidf(docs: list[dict[str, Any]]) -> tuple[list[dict[str, float]], dict[str, float]]:
    n_docs = max(1, len(docs))
    df: Counter[str] = Counter()
    for doc in docs:
        for token in doc["tokens"]:
            df[token] += 1
    idf = {token: math.log((1 + n_docs) / (1 + count)) + 1.0 for token, count in df.items()}
    vectors: list[dict[str, float]] = []
    for doc in docs:
        if not doc["tokens"]:
            vectors.append({})
            continue
        total = sum(doc["tokens"].values())
        vector = {
            token: (count / total) * idf.get(token, 0.0)
            for token, count in doc["tokens"].items()
        }
        norm = math.sqrt(sum(value * value for value in vector.values()))
        if norm:
            vector = {token: value / norm for token, value in vector.items()}
        vectors.append(vector)
    return vectors, idf


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(value * b.get(token, 0.0) for token, value in a.items())


def _keywords(doc: dict[str, Any], vector: dict[str, float], count: int = 5) -> list[str]:
    title_tokens = set(_tokens(doc["title"])) | set(_tokens(doc["summary"]))
    scored = sorted(
        ((value * (1.6 if token in title_tokens else 1.0), token) for token, value in vector.items()),
        reverse=True,
    )
    return [token for _, token in scored[:count]]


def build_memory(
    library_dir: str | Path,
    *,
    threshold: float = 0.17,
    profile_id: str | None = None,
) -> dict[str, Any]:
    """Builds clusters of ideas shared across videos and per-idea relations."""
    base = Path(library_dir)
    bundles = _report_bundles(base, profile_id=profile_id)
    docs = _build_documents(bundles)
    decisions = load_decisions()
    vectors, _ = _tfidf(docs)

    adjacent: dict[int, list[tuple[int, float]]] = defaultdict(list)
    pair_scores: dict[tuple[int, int], float] = {}
    for i in range(len(docs)):
        for j in range(i + 1, len(docs)):
            if docs[i]["folder"] == docs[j]["folder"]:
                continue
            score = _cosine(vectors[i], vectors[j])
            if score >= threshold:
                shared = set(vectors[i]) & set(vectors[j])
                if len(shared) < 2:
                    continue
                adjacent[i].append((j, score))
                adjacent[j].append((i, score))
                pair_scores[(i, j)] = score
                pair_scores[(j, i)] = score

    parent = list(range(len(docs)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i, neighbours in adjacent.items():
        for j, _ in neighbours:
            union(i, j)

    components: dict[int, list[int]] = defaultdict(list)
    for index in range(len(docs)):
        components[find(index)].append(index)

    clusters: list[dict[str, Any]] = []
    relations: dict[str, list[dict[str, Any]]] = defaultdict(list)
    connected_keys: set[str] = set()
    for indexes in components.values():
        folders = {docs[index]["folder"] for index in indexes}
        if len(indexes) < 2 or len(folders) < 2:
            continue
        keys = sorted(docs[index]["key"] for index in indexes)
        cluster_id = "cluster_" + hashlib.sha1("|".join(keys).encode("utf-8")).hexdigest()[:10]
        def centrality(index: int) -> tuple[float, int]:
            score = sum(score for _, score in adjacent.get(index, []))
            return (score, -len(docs[index]["title"]))
        rep_index = max(indexes, key=centrality)
        idea_keywords = {index: _keywords(docs[index], vectors[index], 4) for index in indexes}
        cluster_keywords = Counter()
        for index in indexes:
            for token in idea_keywords[index]:
                cluster_keywords[token] += 1
        keywords = [token for token, _ in cluster_keywords.most_common(6)]
        statuses = Counter((decisions.get(docs[index]["key"]) or {}).get("status", "pending") for index in indexes)
        actions = Counter(docs[index]["action"] for index in indexes)
        ideas = []
        for index in sorted(indexes, key=lambda idx: -sum(score for _, score in adjacent.get(idx, []))):
            doc = docs[index]
            status = (decisions.get(doc["key"]) or {}).get("status", "pending")
            connected_keys.add(doc["key"])
            ideas.append(
                {
                    "key": doc["key"],
                    "folder": doc["folder"],
                    "report_title": doc["report_title"],
                    "channel": doc["channel"],
                    "idea_id": doc["idea_id"],
                    "title": doc["title"],
                    "summary": doc["summary"],
                    "type": doc["type"],
                    "action": doc["action"],
                    "plausibility": doc["plausibility"],
                    "benefit": doc["benefit"],
                    "status": status,
                    "keywords": idea_keywords[index],
                    "connections": [
                        {"key": docs[other]["key"], "score": round(score, 3)}
                        for other, score in sorted(adjacent.get(index, []), key=lambda pair: -pair[1])
                    ],
                }
            )
        clusters.append(
            {
                "id": cluster_id,
                "title": docs[rep_index]["title"],
                "representative_key": docs[rep_index]["key"],
                "keywords": keywords,
                "ideas": ideas,
                "idea_count": len(ideas),
                "video_count": len(folders),
                "folders": sorted(folders),
                "status_counts": dict(statuses),
                "action_counts": dict(actions),
                "max_score": round(max(pair_scores.get((i, j), 0.0) for i in indexes for j in indexes), 3) if len(indexes) > 1 else 0.0,
            }
        )
        for index in indexes:
            doc = docs[index]
            related = []
            for other in indexes:
                if other == index or docs[other]["folder"] == doc["folder"]:
                    continue
                score = pair_scores.get((index, other))
                if score is None:
                    score = max(0.0, min(1.0, clusters[-1]["max_score"] * 0.7))
                other_doc = docs[other]
                status = (decisions.get(other_doc["key"]) or {}).get("status", "pending")
                related.append(
                    {
                        "key": other_doc["key"],
                        "folder": other_doc["folder"],
                        "report_title": other_doc["report_title"],
                        "idea_id": other_doc["idea_id"],
                        "title": other_doc["title"],
                        "action": other_doc["action"],
                        "status": status,
                        "score": round(score, 3),
                        "cluster_id": cluster_id,
                    }
                )
            if related:
                relations[doc["key"]] = sorted(related, key=lambda item: -item["score"])[:8]

    clusters.sort(key=lambda cluster: (-cluster["video_count"], -cluster["idea_count"], cluster["title"].lower()))

    reports = []
    for path, bundle in bundles:
        video = bundle.get("video") if isinstance(bundle.get("video"), dict) else {}
        evaluation = bundle.get("evaluation") if isinstance(bundle.get("evaluation"), dict) else {}
        ideas = evaluation.get("ideas") or []
        reports.append(
            {
                "folder": path.name,
                "title": video.get("title") or path.name,
                "channel": video.get("channel") or "",
                "idea_count": len(ideas) if isinstance(ideas, list) else 0,
            }
        )
    report_pairs: dict[tuple[str, str], int] = defaultdict(int)
    for cluster in clusters:
        folders = cluster["folders"]
        for i in range(len(folders)):
            for j in range(i + 1, len(folders)):
                report_pairs[(folders[i], folders[j])] += 1
    connections = [
        {"a": a, "b": b, "shared_clusters": count}
        for (a, b), count in sorted(report_pairs.items(), key=lambda item: -item[1])
    ]

    decision_counts = Counter(value["status"] for value in decisions.values())
    return {
        "generated_at": now_iso(),
        "threshold": threshold,
        "reports": reports,
        "clusters": clusters,
        "relations": dict(relations),
        "connections": connections,
        "stats": {
            "total_ideas": len(docs),
            "connected_ideas": len(connected_keys),
            "unconnected_ideas": max(0, len(docs) - len(connected_keys)),
            "clusters": len(clusters),
            "cross_video_clusters": sum(1 for cluster in clusters if cluster["video_count"] >= 2),
            "reports": len(reports),
            "decisions": {
                "adopted": decision_counts.get("adopted", 0),
                "in_review": decision_counts.get("in_review", 0),
                "discarded": decision_counts.get("discarded", 0),
            },
        },
    }
