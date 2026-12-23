"""FastAPI backend for the local dashboard."""

from __future__ import annotations

import copy
import json
import re
import shutil
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import __version__
from .adoption import (
    adoption_counts,
    delete_adoption,
    get_adoption,
    idea_title_from_report,
    list_adoptions,
    set_adoption,
)
from .audit import AuditError, audit_target, resolve_report_dir
from .config import (
    DEFAULT_PROFILE_ID,
    PROJECT_DIR,
    ConfigError,
    config_to_dict,
    create_profile_file,
    delete_profile_file,
    get_active_profile_id,
    list_profiles,
    load_config,
    load_openrouter_key,
    load_profile,
    profile_issues,
    profile_slug,
    save_config,
    save_openrouter_key,
    set_active_profile,
    write_profile,
)
from .index import update_library_index
from .inbox import InboxStore
from .llm import (
    BudgetExceeded,
    LLMError,
    OpenRouterClient,
    list_openrouter_models,
)
from .media import IngestError, YouTubeRateLimitError, normalize_video_id
from .memory import VALID_STATUSES, build_memory, load_decisions, set_decision
from .pipeline import PipelineError, run_url
from .utils import now_iso, write_text_atomic
from .verification import (
    VerificationError,
    claim_id,
    claims_from_bundle,
    load_verification,
    verify_claims,
)

LIBRARY_DIR = PROJECT_DIR / "library"
CACHE_DIR = PROJECT_DIR / "cache"
STATIC_DIR = PROJECT_DIR / "web" / "static"


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _start_inbox_worker()
    try:
        yield
    finally:
        _stop_inbox_worker()
        jobs.shutdown()


app = FastAPI(
    title="Autonomous Research System",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)

def _read_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def _read_json_safe(path: Path, default: Any = None) -> Any:
    try:
        return _read_json(path)
    except (OSError, ValueError, TypeError):
        return default


@app.exception_handler(ConfigError)
async def _config_error_handler(_request: Any, exc: ConfigError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


def _clean_profile(profile: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in profile.items() if not key.startswith("_")}


def _key_configured() -> bool:
    try:
        return bool(load_openrouter_key())
    except ConfigError:
        return False


def _current_profile_id() -> str:
    try:
        return get_active_profile_id()
    except ConfigError:
        return ""


def _bundle_profile_id(bundle: dict[str, Any]) -> str:
    profile = bundle.get("profile") if isinstance(bundle.get("profile"), dict) else {}
    return str(profile.get("id") or DEFAULT_PROFILE_ID)


def _report_folder(folder: str, *, profile_id: str | None = None) -> Path:
    if not folder or Path(folder).name != folder or folder in {".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid report folder.")
    path = LIBRARY_DIR / folder
    if not path.is_dir() or not (path / "report.json").is_file():
        raise HTTPException(status_code=404, detail="Report not found.")
    expected = profile_id if profile_id is not None else _current_profile_id()
    bundle = _read_json_safe(path / "report.json", {})
    if not expected or not isinstance(bundle, dict) or _bundle_profile_id(bundle) != expected:
        raise HTTPException(status_code=404, detail="Report not found.")
    return path


def _read_report_bundle(path: Path) -> dict[str, Any]:
    try:
        bundle = _read_json(path / "report.json")
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=f"Could not read the report: {exc}") from exc
    if not isinstance(bundle, dict):
        raise HTTPException(status_code=500, detail="The report does not have a valid format.")
    return bundle


def _bundle_ideas(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    evaluation = bundle.get("evaluation") if isinstance(bundle.get("evaluation"), dict) else {}
    ideas = evaluation.get("ideas") or []
    return [idea for idea in ideas if isinstance(idea, dict)] if isinstance(ideas, list) else []


def _as_string_list(value: Any) -> list[str] | None:
    if value is None:
        return []
    if isinstance(value, str):
        return [line.strip() for line in value.splitlines() if line.strip()]
    if not isinstance(value, list):
        return None
    return [str(item).strip() for item in value if str(item).strip()]


def _priority_id(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", normalized.lower()).strip("_")
    return slug or "priority"


def _profile_state(profile: dict[str, Any] | None = None) -> dict[str, Any]:
    active_id = get_active_profile_id()
    if profile is None and active_id:
        try:
            profile = load_profile(profile_id=active_id)
        except ConfigError:
            profile = None
    clean = _clean_profile(profile) if isinstance(profile, dict) else None
    issues = profile_issues(clean) if clean else ["create or select a profile"]
    return {
        "profile": clean,
        "profiles": list_profiles(),
        "active_id": active_id,
        "active_profile_id": active_id,
        "is_active": bool(clean and str(clean.get("id") or "") == active_id),
        "issues": issues,
        "is_complete": bool(clean and not issues),
    }


def _validate_profile_payload(payload: Any, base: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid profile.")
    base = _clean_profile(base or {})
    incoming = {key: value for key, value in payload.items() if not key.startswith("_") and key != "id"}
    profile: dict[str, Any] = {**base, **incoming}
    priorities = profile.get("priorities")
    if not isinstance(priorities, list) or not priorities:
        raise HTTPException(status_code=400, detail="The profile needs at least one priority.")
    clean_priorities = []
    used_ids: set[str] = set()
    for item in priorities:
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            raise HTTPException(status_code=400, detail="Each priority needs a name.")
        name = str(item["name"]).strip()
        base_id = _priority_id(str(item.get("id") or "").strip() or name)
        priority_id = base_id
        suffix = 2
        while priority_id in used_ids:
            priority_id = f"{base_id}_{suffix}"
            suffix += 1
        used_ids.add(priority_id)
        clean_priorities.append(
            {
                "id": priority_id,
                "name": name,
                "weight": str(item.get("weight") or "medium").strip() or "medium",
                "description": str(item.get("description") or "").strip(),
            }
        )
    profile["priorities"] = clean_priorities
    profile["version"] = str(profile.get("version") or "1.0").strip()
    if not profile["version"]:
        raise HTTPException(status_code=400, detail="The profile version cannot be empty.")
    profile["name"] = str(profile.get("name") or "").strip()
    if not profile["name"]:
        raise HTTPException(status_code=400, detail="The profile name cannot be empty.")
    profile["owner"] = str(profile.get("owner") or "").strip()
    profile["summary"] = str(profile.get("summary") or "").strip()
    for key in ("constraints", "evaluation_guidance"):
        cleaned = _as_string_list(profile.get(key))
        if cleaned is None:
            raise HTTPException(status_code=400, detail=f"'{key}' must be a list.")
        profile[key] = cleaned
    horizons = profile.get("benefit_horizons")
    if not isinstance(horizons, dict):
        horizons = {}
    profile["benefit_horizons"] = {
        key: str(horizons.get(key) or "").strip() for key in ("short", "medium", "long")
    }
    ecosystem = profile.get("ecosystem")
    if not isinstance(ecosystem, dict):
        ecosystem = {}
    components = _as_string_list(ecosystem.get("components"))
    guidance = _as_string_list(ecosystem.get("evaluation_guidance"))
    if components is None or guidance is None:
        raise HTTPException(status_code=400, detail="Ecosystem fields must be lists.")
    profile["ecosystem"] = {
        "description": str(ecosystem.get("description") or "").strip(),
        "components": components,
        "evaluation_guidance": guidance,
    }
    return profile


def _unique_profile_id(name: str) -> str:
    existing = {row["id"] for row in list_profiles()}
    base = profile_slug(name)
    candidate = base
    suffix = 2
    while candidate in existing:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _load_audit(folder_path: Path) -> dict[str, Any] | None:
    path = folder_path / "audit.json"
    if not path.is_file():
        return None
    data = _read_json_safe(path)
    return data if isinstance(data, dict) else None


def _report_summary(folder_path: Path, bundle: dict[str, Any] | None = None) -> dict[str, Any] | None:
    if bundle is None:
        bundle = _read_json_safe(folder_path / "report.json")
    if not isinstance(bundle, dict):
        return None
    video = bundle.get("video")
    evaluation = bundle.get("evaluation")
    if not isinstance(video, dict) or not isinstance(evaluation, dict):
        return None
    raw_ideas = evaluation.get("ideas") or []
    ideas = [idea for idea in raw_ideas if isinstance(idea, dict)] if isinstance(raw_ideas, list) else []
    coverage = bundle.get("coverage") if isinstance(bundle.get("coverage"), dict) else {}
    usage = bundle.get("usage") if isinstance(bundle.get("usage"), dict) else {}
    audit = _load_audit(folder_path)
    actions: dict[str, int] = {}
    types: dict[str, int] = {}
    checks: dict[str, int] = {"exact": 0, "approximate": 0, "not_found": 0}
    for idea in ideas:
        action = idea.get("recommended_action", "watch")
        actions[action] = actions.get(action, 0) + 1
        idea_type = idea.get("type", "other")
        types[idea_type] = types.get(idea_type, 0) + 1
        evidence = idea.get("evidence") if isinstance(idea.get("evidence"), dict) else {}
        quotes = evidence.get("quotes") or []
        if not isinstance(quotes, list):
            quotes = []
        for quote in quotes:
            if not isinstance(quote, dict):
                continue
            check = quote.get("check")
            if check in checks:
                checks[check] += 1
    by_id = {idea.get("id"): idea for idea in ideas}
    raw_top_ids = evaluation.get("top_idea_ids") or []
    if not isinstance(raw_top_ids, list):
        raw_top_ids = []
    top_ids = [iid for iid in raw_top_ids if iid in by_id]
    if not top_ids:
        top_ids = [idea.get("id") for idea in ideas[:4]]
    top_ideas = []
    for iid in top_ids[:6]:
        idea = by_id.get(iid) or {}
        plausibility = idea.get("plausibility") if isinstance(idea.get("plausibility"), dict) else {}
        benefit = idea.get("benefit") if isinstance(idea.get("benefit"), dict) else {}
        top_ideas.append(
            {
                "id": idea.get("id"),
                "title": idea.get("title"),
                "type": idea.get("type"),
                "action": idea.get("recommended_action"),
                "summary": idea.get("summary"),
                "plausibility": plausibility.get("level"),
                "benefit": {
                    key: (benefit.get(key) if isinstance(benefit.get(key), dict) else {}).get("level")
                    for key in ("short", "medium", "long")
                },
            }
        )
    audit_summary = None
    if audit:
        judgment = audit.get("judgment") if isinstance(audit.get("judgment"), dict) else {}
        audit_usage = audit.get("usage") if isinstance(audit.get("usage"), dict) else {}
        audit_summary = {
            "completeness": judgment.get("completeness"),
            "fidelity": judgment.get("fidelity"),
            "omissions": len(judgment.get("omissions") or []),
            "inventions": len(judgment.get("possible_inventions") or []),
            "other_issues": len(judgment.get("other_issues") or []),
            "verdict": judgment.get("verdict"),
            "generated_at": audit.get("generated_at"),
            "cost_usd": _as_float(audit_usage.get("total_cost_usd")),
        }
    verification = load_verification(folder_path)
    verified_claims = verification.get("claims") or {}
    raw_claims = evaluation.get("claims_to_verify") or []
    report_claims = [claim for claim in raw_claims if isinstance(claim, dict)] if isinstance(raw_claims, list) else []
    claim_stats: dict[str, Any] = {"total": len(report_claims), "verified": 0, "verdicts": {}}
    for claim in report_claims:
        claim_text = str(claim.get("claim") or "")
        record = verified_claims.get(claim_id(claim_text)) if claim_text else None
        if record:
            claim_stats["verified"] += 1
            verdict = record.get("verdict") or "insufficient"
            claim_stats["verdicts"][verdict] = claim_stats["verdicts"].get(verdict, 0) + 1
    generated_at = str(bundle.get("generated_at") or "")
    profile_meta = bundle.get("profile") if isinstance(bundle.get("profile"), dict) else {}
    bundle_profile_id = str(profile_meta.get("id") or DEFAULT_PROFILE_ID)
    visual = bundle.get("visual") if isinstance(bundle.get("visual"), dict) else {}
    visual_frames = visual.get("frames") or []
    if not isinstance(visual_frames, list):
        visual_frames = []
    return {
        "folder": folder_path.name,
        "video_id": video.get("video_id"),
        "title": video.get("title") or folder_path.name,
        "url": video.get("url"),
        "channel": video.get("channel") or "unknown",
        "duration": video.get("duration"),
        "duration_fmt": video.get("duration_fmt"),
        "generated_at": generated_at,
        "date": generated_at[:10],
        "profile_id": bundle_profile_id,
        "profile_name": profile_meta.get("name") or profile_meta.get("owner") or "",
        "profile_version": profile_meta.get("version") or "",
        "idea_count": len(ideas),
        "raw_count": coverage.get("total_raw", 0),
        "value_for_profile": evaluation.get("value_for_profile"),
        "cost_usd": _as_float(usage.get("total_cost_usd")),
        "execution_cost_usd": _as_float(usage.get("execution_cost_usd")),
        "thesis": evaluation.get("video_thesis") or "",
        "executive_summary": evaluation.get("executive_summary") or "",
        "top_ideas": top_ideas,
        "action_counts": actions,
        "type_counts": types,
        "quote_checks": checks,
        "warnings_count": len(bundle.get("warnings") or []),
        "segments": bundle.get("transcript", {}).get("extraction_segments", 0),
        "words": bundle.get("transcript", {}).get("words", 0),
        "visual_frames": len(visual_frames),
        "visual_available": bool(visual.get("available")),
        "audit": audit_summary,
        "claims": claim_stats,
    }


def _report_folders_for_profile(profile_id: str) -> list[Path]:
    folders: list[Path] = []
    if not LIBRARY_DIR.exists():
        return folders
    for path in sorted(LIBRARY_DIR.glob("*/report.json")):
        bundle = _read_json_safe(path, {})
        if isinstance(bundle, dict) and _bundle_profile_id(bundle) == profile_id:
            folders.append(path.parent)
    return folders


def _all_summaries(profile_id: str | None = None) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not LIBRARY_DIR.exists():
        return rows
    for path in sorted(LIBRARY_DIR.glob("*/report.json")):
        summary = _report_summary(path.parent)
        if summary:
            if profile_id is not None and summary.get("profile_id") != profile_id:
                continue
            rows.append(summary)
    rows.sort(key=lambda row: (row.get("generated_at") or "", row["folder"]), reverse=True)
    return rows


def _catalog_rows() -> list[dict[str, Any]]:
    rows = list_openrouter_models()
    return [row for row in rows if ":batch" not in row["id"]]


def _option_text(options: dict[str, Any], key: str) -> str:
    value = options.get(key)
    return str(value).strip() if value is not None else ""


def _apply_budget_option(config: Any, options: dict[str, Any]) -> None:
    if options.get("budget") is None:
        return
    budget = float(options["budget"])
    if budget <= 0:
        raise ConfigError("The budget must be greater than zero.")
    config.max_cost_usd_per_video = budget


def _refresh_library_index() -> None:
    try:
        update_library_index(LIBRARY_DIR)
    except OSError:
        pass


_STAGE_PERCENT = {
    "fetch": 8,
    "segments": 20,
    "extract": 25,
    "evaluate": 84,
    "done": 100,
    "audit_extract": 25,
    "audit_judge": 84,
    "verify_claim": 15,
    "audio": 9,
    "transcribe": 10,
    "visual_video": 9,
    "visual_frames": 11,
    "visual_analyze": 13,
    "visual_done": 18,
}


class JobManager:
    """Sequential background queue for analyses and audits."""

    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ars-job")

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _target_percent(self, stage: str, message: str) -> float:
        base = _STAGE_PERCENT.get(stage, 5)
        if stage in {"extract", "audit_extract"}:
            match = re.search(r"\((\d+)/(\d+)\)", message)
            if match:
                current, total = int(match.group(1)), max(1, int(match.group(2)))
                return 25 + 55 * (current / total)
        if stage == "verify_claim":
            match = re.search(r"(\d+)/(\d+)", message)
            if match:
                current, total = int(match.group(1)), max(1, int(match.group(2)))
                return 10 + 84 * (current / total)
            return 15.0
        if stage == "transcribe":
            match = re.search(r"(\d+)%", message)
            if match:
                return 10 + 8 * (min(100, int(match.group(1))) / 100.0)
        if stage in {"visual_frames", "visual_analyze"}:
            match = re.search(r"\((\d+)/(\d+)\)", message)
            if match:
                current, total = int(match.group(1)), max(1, int(match.group(2)))
                if stage == "visual_frames":
                    return 11 + 2 * (current / total)
                return 13 + 5 * (current / total)
        return float(base)

    def _event(self, job_id: str, message: str, level: str = "info") -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job["events"].append({"at": now_iso(), "level": level, "message": message})
            job["events"] = job["events"][-80:]

    def _progress(self, job_id: str, stage: str, message: str, target_index: int) -> None:
        now = now_iso()
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            total = max(1, int(job["progress"]["total"]))
            index = max(1, min(total, target_index))
            per_target = self._target_percent(stage, message)
            overall = ((index - 1) + per_target / 100.0) / total * 100.0
            job["progress"].update(
                {
                    "index": index - 1,
                    "total": total,
                    "current_target": index,
                    "stage": stage,
                    "message": message,
                    "target_percent": round(per_target, 1),
                    "percent": round(min(100.0, overall), 1),
                    "updated_at": now,
                }
            )
            last = job["events"][-1] if job["events"] else None
            if not last or last.get("message") != message:
                job["events"].append({"at": now, "level": "info", "message": message})
                job["events"] = job["events"][-80:]

    def _finish_target(self, job_id: str, index: int, total: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            percent = min(100.0, index / max(1, total) * 100.0)
            job["progress"].update(
                {
                    "index": index,
                    "total": total,
                    "stage": "target_done",
                    "percent": round(percent, 1),
                    "target_percent": 100.0,
                    "updated_at": now_iso(),
                }
            )

    def _complete_target(
        self,
        job_id: str,
        index: int,
        total: int,
        outcome: dict[str, Any],
        message: str,
        level: str = "info",
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is not None:
                job["results"].append(outcome)
        self._finish_target(job_id, index, total)
        self._event(job_id, message, level)

    def _prune(self) -> None:
        """Keeps at most 40 jobs, discarding the oldest finished ones first."""
        while len(self._order) > 40:
            for index, job_id in enumerate(self._order):
                old = self._jobs.get(job_id)
                if old is None or old.get("status") not in {"queued", "running"}:
                    self._order.pop(index)
                    self._jobs.pop(job_id, None)
                    break
            else:
                break

    def create(self, kind: str, targets: list[str], options: dict[str, Any]) -> dict[str, Any]:
        runners = {
            "analyze": self._run_analyze,
            "audit": self._run_audit,
            "verify": self._run_verify,
        }
        runner = runners.get(kind)
        if runner is None:
            raise ValueError(f"Unknown job type: {kind}")
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        timestamp = now_iso()
        job = {
            "id": job_id,
            "kind": kind,
            "status": "queued",
            "created_at": timestamp,
            "started_at": None,
            "finished_at": None,
            "options": options,
            "progress": {
                "index": 0,
                "current_target": 1,
                "total": len(targets),
                "percent": 0,
                "stage": "queued",
                "message": "Queued…",
                "target_percent": 0,
                "updated_at": timestamp,
            },
            "events": [{"at": timestamp, "level": "info", "message": "Job queued."}],
            "results": [],
            "error": None,
            "targets": list(targets),
        }
        with self._lock:
            self._jobs[job_id] = job
            self._order.append(job_id)
            self._prune()
        self._executor.submit(runner, job_id)
        return self.get(job_id) or job

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return copy.deepcopy(job) if job else None

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            jobs = [copy.deepcopy(self._jobs[jid]) for jid in self._order if jid in self._jobs]
        for job in jobs:
            job["events"] = job["events"][-8:]
        jobs.sort(key=lambda job: job.get("created_at") or "", reverse=True)
        return jobs

    def _fail_job(self, job_id: str, message: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job["status"] = "error"
            job["error"] = message
            job["finished_at"] = now_iso()
            job["progress"].update({"stage": "error", "updated_at": now_iso()})
        self._event(job_id, f"Job error: {message}", "error")

    def _finish_batch(
        self,
        job_id: str,
        *,
        empty_error: str,
        success_message: str,
        error_message: str,
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            results = job["results"]
            all_failed = bool(results) and not any(item.get("ok") for item in results)
            job["status"] = "error" if all_failed else "done"
            if all_failed:
                if len(results) == 1 and results[0].get("error"):
                    job["error"] = str(results[0]["error"])
                else:
                    job["error"] = empty_error
            job["finished_at"] = now_iso()
            job["progress"].update(
                {
                    "percent": 100,
                    "stage": "done" if not all_failed else "error",
                    "updated_at": now_iso(),
                }
            )
        self._event(
            job_id,
            success_message if not all_failed else error_message,
            "error" if all_failed else "success",
        )

    def _run_analyze(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            urls = list(job["targets"])
            options = dict(job.get("options") or {})
            job["status"] = "running"
            job["started_at"] = now_iso()
        self._event(job_id, "Starting analysis.", "info")
        try:
            config = load_config()
            model_extract = _option_text(options, "model_extract")
            model_evaluate = _option_text(options, "model_evaluate")
            if model_extract:
                config.extract_model = model_extract
            if model_evaluate:
                config.evaluate_model = model_evaluate
            _apply_budget_option(config, options)
            profile_id = _option_text(options, "profile_id")
            if profile_id:
                try:
                    profile = load_profile(profile_id=profile_id)
                except ConfigError:
                    profile = load_profile()
            else:
                profile = load_profile()
            profile_missing = profile_issues(profile)
            if profile_missing:
                raise ConfigError(
                    f"Profile '{profile.get('name') or profile.get('id') or ''}' is not configured yet: "
                    + "; ".join(profile_missing)
                    + "."
                )
            api_key = load_openrouter_key()
            total = len(urls)
            for index, url in enumerate(urls, start=1):
                self._progress(job_id, "fetch", f"Video {index}/{total}: preparing analysis…", index)
                self._event(job_id, f"[{index}/{total}] {url}", "info")
                client = OpenRouterClient(
                    api_key,
                    CACHE_DIR,
                    budget_usd=config.max_cost_usd_per_video,
                    timeout_seconds=config.request_timeout_seconds,
                    use_cache=True,
                )

                def progress(stage: str, message: str, _index: int = index) -> None:
                    self._progress(job_id, stage, message, _index)

                visual_choice = options.get("visual_analysis")
                visual_enabled = (
                    config.visual_analysis_default if visual_choice is None else bool(visual_choice)
                )
                try:
                    result = run_url(
                        url,
                        config,
                        profile,
                        client,
                        cache_dir=CACHE_DIR,
                        library_dir=LIBRARY_DIR,
                        progress=progress,
                        visual_enabled=visual_enabled,
                    )
                    bundle = _read_json(result.report_json)
                    video = bundle.get("video") or {}
                    evaluation = bundle.get("evaluation") or {}
                    outcome = {
                        "ok": True,
                        "url": url,
                        "folder": result.report_json.parent.name,
                        "video_id": result.video_id,
                        "title": video.get("title") or result.video_id,
                        "ideas": len(evaluation.get("ideas") or []),
                        "cost_usd": _as_float((bundle.get("usage") or {}).get("total_cost_usd")),
                        "execution_cost_usd": result.cost_usd,
                    }
                    self._complete_target(
                        job_id,
                        index,
                        total,
                        outcome,
                        f"Report ready: {outcome['title']} ({outcome['ideas']} ideas).",
                        "success",
                    )
                except YouTubeRateLimitError as exc:
                    outcome = {
                        "ok": False,
                        "url": url,
                        "error": str(exc),
                        "error_code": "youtube_rate_limit",
                        "retry_after": exc.retry_after,
                    }
                    self._complete_target(
                        job_id,
                        index,
                        total,
                        outcome,
                        f"YouTube rate-limited requests for {url}: {exc}",
                        "error",
                    )
                except (IngestError, LLMError, BudgetExceeded, PipelineError, ConfigError) as exc:
                    outcome = {"ok": False, "url": url, "error": str(exc)}
                    self._complete_target(
                        job_id, index, total, outcome, f"Error with {url}: {exc}", "error"
                    )
                except Exception as exc:  # network, disk, etc.
                    outcome = {"ok": False, "url": url, "error": f"Unexpected error: {exc}"}
                    self._complete_target(job_id, index, total, outcome, outcome["error"], "error")
            _refresh_library_index()
            self._finish_batch(
                job_id,
                empty_error="No video could be completed.",
                success_message="Job finished.",
                error_message="The job finished with errors.",
            )
        except Exception as exc:
            self._fail_job(job_id, str(exc))

    def _run_audit(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            targets = list(job["targets"])
            options = dict(job.get("options") or {})
            job["status"] = "running"
            job["started_at"] = now_iso()
        self._event(job_id, "Starting audit.", "info")
        try:
            config = load_config()
            model_extract = _option_text(options, "model_extract")
            model_judge = _option_text(options, "model_judge")
            judge_reasoning = _option_text(options, "judge_reasoning").lower()
            if model_extract:
                config.audit_extract_model = model_extract
            if model_judge:
                config.audit_judge_model = model_judge
            if judge_reasoning:
                config.audit_judge_reasoning_effort = judge_reasoning
            _apply_budget_option(config, options)
            api_key = load_openrouter_key()
            total = len(targets)
            for index, target in enumerate(targets, start=1):
                self._progress(job_id, "audit_extract", f"Audit {index}/{total}: preparing…", index)
                self._event(job_id, f"[{index}/{total}] Audit of {target}", "info")
                client = OpenRouterClient(
                    api_key,
                    CACHE_DIR,
                    budget_usd=config.max_cost_usd_per_video,
                    timeout_seconds=config.request_timeout_seconds,
                    use_cache=True,
                )

                def progress(stage: str, message: str, _index: int = index) -> None:
                    self._progress(job_id, stage, message, _index)

                try:
                    folder, audit = audit_target(
                        target,
                        config,
                        client,
                        library_dir=LIBRARY_DIR,
                        cache_dir=CACHE_DIR,
                        progress=progress,
                    )
                    judgment = audit.get("judgment") or {}
                    outcome = {
                        "ok": True,
                        "folder": folder.name,
                        "title": (audit.get("video") or {}).get("title"),
                        "completeness": judgment.get("completeness"),
                        "fidelity": judgment.get("fidelity"),
                        "omissions": len(judgment.get("omissions") or []),
                        "inventions": len(judgment.get("possible_inventions") or []),
                        "cost_usd": _as_float((audit.get("usage") or {}).get("total_cost_usd")),
                        "execution_cost_usd": _as_float((audit.get("usage") or {}).get("execution_cost_usd")),
                    }
                    self._complete_target(
                        job_id,
                        index,
                        total,
                        outcome,
                        f"Audit ready: {outcome['title']} — completeness {outcome['completeness']}, "
                        f"fidelity {outcome['fidelity']}.",
                        "success",
                    )
                except (AuditError, LLMError, BudgetExceeded, ConfigError) as exc:
                    outcome = {"ok": False, "target": target, "error": str(exc)}
                    self._complete_target(
                        job_id, index, total, outcome, f"Error auditing {target}: {exc}", "error"
                    )
                except Exception as exc:
                    outcome = {"ok": False, "target": target, "error": f"Unexpected error: {exc}"}
                    self._complete_target(job_id, index, total, outcome, outcome["error"], "error")
            _refresh_library_index()
            self._finish_batch(
                job_id,
                empty_error="No audit could be completed.",
                success_message="Audit finished.",
                error_message="The audit finished with errors.",
            )
        except Exception as exc:
            self._fail_job(job_id, str(exc))

    def _run_verify(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            folder = job["targets"][0]
            options = dict(job.get("options") or {})
            job["status"] = "running"
            job["started_at"] = now_iso()
        self._event(job_id, "Starting claim verification.", "info")
        try:
            config = load_config()
            model_query = _option_text(options, "model_query")
            model_judge = _option_text(options, "model_judge")
            if model_query:
                config.verify_query_model = model_query
            if model_judge:
                config.verify_judge_model = model_judge
            _apply_budget_option(config, options)
            api_key = load_openrouter_key()
            path = _report_folder(folder)
            bundle = _read_report_bundle(path)
            claims = options.get("claims")
            if claims is None:
                claims = claims_from_bundle(bundle)
            claims = [claim for claim in claims if isinstance(claim, dict)]
            client = OpenRouterClient(
                api_key,
                CACHE_DIR,
                budget_usd=config.max_cost_usd_per_video,
                timeout_seconds=config.request_timeout_seconds,
                use_cache=True,
            )

            def progress(stage: str, message: str) -> None:
                self._progress(job_id, stage, message, 1)

            verification = verify_claims(path, claims, config, client, progress=progress)
            verdicts: dict[str, int] = {}
            for claim in claims:
                record = (verification.get("claims") or {}).get(claim_id(str(claim.get("claim") or "")))
                if not record:
                    continue
                verdict = record.get("verdict") or "insufficient"
                verdicts[verdict] = verdicts.get(verdict, 0) + 1
            records = list(client.usage)
            execution_cost = round(sum(record.cost_usd or 0.0 for record in records if not record.cached), 8)
            analysis_cost = round(
                sum(
                    (record.original_cost_usd if record.cached and record.original_cost_usd is not None else record.cost_usd)
                    or 0.0
                    for record in records
                ),
                8,
            )
            outcome = {
                "ok": True,
                "folder": folder,
                "title": (bundle.get("video") or {}).get("title") or folder,
                "verified": len(claims),
                "verdicts": verdicts,
                "cost_usd": analysis_cost,
                "execution_cost_usd": execution_cost,
            }
            self._complete_target(
                job_id,
                1,
                1,
                outcome,
                f"Verification ready: {len(claims)} claim(s) · {verdicts or 'no results'}.",
                "success",
            )
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    job["status"] = "done"
                    job["finished_at"] = now_iso()
                    job["progress"].update({"percent": 100, "stage": "done", "updated_at": now_iso()})
        except (HTTPException, VerificationError, LLMError, BudgetExceeded, ConfigError) as exc:
            self._fail_job(job_id, str(getattr(exc, "detail", None) or exc))
        except Exception as exc:
            self._fail_job(job_id, f"Unexpected error: {exc}")


jobs = JobManager()
inbox = InboxStore()
_inbox_lock = threading.Lock()
_inbox_active: dict[str, str | None] = {"job_id": None, "item_id": None}
_inbox_stop = threading.Event()


def _inbox_view(profile_id: str | None = None) -> dict[str, Any]:
    data = inbox.list()
    if profile_id is not None:
        data["items"] = [
            item
            for item in data["items"]
            if str(item.get("profile_id") or DEFAULT_PROFILE_ID) == profile_id
        ]
        counts = {"pending": 0, "running": 0, "done": 0, "error": 0}
        for item in data["items"]:
            status = item.get("status")
            if status in counts:
                counts[status] += 1
        data["counts"] = counts
        data["total"] = len(data["items"])
    for item in data["items"]:
        if item.get("status") == "running" and item.get("job_id"):
            job = jobs.get(item["job_id"])
            if job:
                item["progress"] = job.get("progress") or {}
                item["job_status"] = job.get("status")
    return data


def _inbox_worker_loop() -> None:
    """Processes the persistent queue one at a time, respecting pause and the configured key."""
    while not _inbox_stop.wait(1.2):
        try:
            with _inbox_lock:
                active_job_id = _inbox_active["job_id"]
                active_item_id = _inbox_active["item_id"]
            if active_job_id:
                job = jobs.get(active_job_id)
                if job is None:
                    if active_item_id:
                        inbox.update(
                            active_item_id,
                            status="error",
                            error="The associated job is no longer available.",
                            finished_at=now_iso(),
                            job_id=None,
                        )
                    with _inbox_lock:
                        _inbox_active.update({"job_id": None, "item_id": None})
                    continue
                if job.get("status") not in {"done", "error"}:
                    continue
                results = job.get("results") or []
                ok_result = next((result for result in results if result.get("ok")), None)
                if job.get("status") == "done" and ok_result:
                    inbox.update(
                        active_item_id,
                        status="done",
                        folder=ok_result.get("folder"),
                        title=ok_result.get("title") or "",
                        finished_at=now_iso(),
                        error=None,
                        retry_at=None,
                    )
                else:
                    limited = next(
                        (result for result in results if result.get("error_code") == "youtube_rate_limit"),
                        None,
                    )
                    if limited:
                        retry_seconds = int(limited.get("retry_after") or 600)
                        retry_at = (datetime.now(timezone.utc) + timedelta(seconds=retry_seconds)).isoformat()
                        inbox.update(
                            active_item_id,
                            status="pending",
                            job_id=None,
                            started_at=None,
                            retry_at=retry_at,
                            error=str(limited.get("error") or "YouTube rate-limited requests."),
                        )
                    else:
                        error = job.get("error") or (
                            results[0].get("error") if results else "Unknown error"
                        ) or "Unknown error"
                        inbox.update(
                            active_item_id, status="error", error=str(error), finished_at=now_iso()
                        )
                with _inbox_lock:
                    _inbox_active.update({"job_id": None, "item_id": None})
                continue
            if inbox.is_paused():
                continue
            pending = inbox.next_pending()
            if pending is None or not _key_configured():
                continue
            started = inbox.mark_running(pending["id"])
            if not started:
                continue
            try:
                try:
                    profile_id = str(started.get("profile_id") or "").strip() or get_active_profile_id()
                except ConfigError:
                    profile_id = ""
                job = jobs.create("analyze", [started["url"]], ({"profile_id": profile_id} if profile_id else {}))
            except Exception as exc:
                inbox.update(
                    started["id"],
                    status="error",
                    error=f"Could not start the analysis: {exc}",
                    finished_at=now_iso(),
                )
                continue
            inbox.update(started["id"], job_id=job["id"])
            with _inbox_lock:
                _inbox_active.update({"job_id": job["id"], "item_id": started["id"]})
        except Exception:
            _inbox_stop.wait(1.5)


_inbox_thread: threading.Thread | None = None


def _start_inbox_worker() -> None:
    global _inbox_thread
    if _inbox_thread is not None and _inbox_thread.is_alive():
        return
    _inbox_stop.clear()
    _inbox_thread = threading.Thread(target=_inbox_worker_loop, name="ars-inbox", daemon=True)
    _inbox_thread.start()


def _stop_inbox_worker() -> None:
    _inbox_stop.set()
    if _inbox_thread is not None:
        _inbox_thread.join(timeout=3.0)


class AnalyzeIn(BaseModel):
    urls: list[str]
    profile_id: str | None = None
    model_extract: str | None = None
    model_evaluate: str | None = None
    budget: float | None = None
    visual_analysis: bool | None = None


class AuditIn(BaseModel):
    targets: list[str]
    model_extract: str | None = None
    model_judge: str | None = None
    judge_reasoning: str | None = None
    budget: float | None = None


class VerifyIn(BaseModel):
    claims: list[dict[str, Any]] | None = None
    model_query: str | None = None
    model_judge: str | None = None
    budget: float | None = None


class DecisionIn(BaseModel):
    status: str


class InboxIn(BaseModel):
    urls: list[str]
    profile_id: str | None = None


class PauseIn(BaseModel):
    paused: bool


class ApiKeyIn(BaseModel):
    api_key: str


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    return {
        "ok": True,
        "app": "autonomous_research_system",
        "version": __version__,
        "api_key_configured": _key_configured(),
        "reports": len(_all_summaries(_current_profile_id())),
        "active_jobs": sum(1 for job in jobs.list() if job.get("status") in {"queued", "running"}),
    }


@app.get("/api/overview")
def api_overview() -> dict[str, Any]:
    active_id = _current_profile_id()
    reports = _all_summaries(active_id)
    action_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    for report in reports:
        for key, value in (report.get("action_counts") or {}).items():
            action_counts[key] = action_counts.get(key, 0) + value
        for key, value in (report.get("type_counts") or {}).items():
            type_counts[key] = type_counts.get(key, 0) + value
    featured: list[dict[str, Any]] = []
    for report in reports:
        for idea in (report.get("top_ideas") or [])[:3]:
            if len(featured) >= 8:
                break
            featured.append(
                {
                    **idea,
                    "folder": report["folder"],
                    "report_title": report["title"],
                    "value_for_profile": report.get("value_for_profile"),
                }
            )
        if len(featured) >= 8:
            break
    active_profile = None
    if active_id:
        try:
            active_profile = load_profile(profile_id=active_id)
        except ConfigError:
            active_profile = None
    return {
        "generated_at": now_iso(),
        "reports": reports,
        "stats": {
            "reports": len(reports),
            "ideas": sum(report.get("idea_count", 0) for report in reports),
            "raw_ideas": sum(report.get("raw_count", 0) for report in reports),
            "cost_usd": round(sum(report.get("cost_usd", 0.0) for report in reports), 6),
            "audited": sum(1 for report in reports if report.get("audit")),
            "audit_cost_usd": round(
                sum((report.get("audit") or {}).get("cost_usd", 0.0) for report in reports), 6
            ),
            "words": sum(report.get("words", 0) for report in reports),
            "action_counts": action_counts,
            "type_counts": type_counts,
        },
        "featured_ideas": featured[:8],
        "profile": _clean_profile(active_profile) if active_profile else None,
        "profiles": list_profiles(),
        "active_profile_id": active_id,
        "config": config_to_dict(load_config()),
        "api_key_configured": _key_configured(),
        "ops": {
            "inbox": _inbox_view(active_id)["counts"],
            "inbox_paused": inbox.is_paused(),
            "audits_pending": sum(1 for report in reports if not report.get("audit")),
            "claims_total": sum((report.get("claims") or {}).get("total", 0) for report in reports),
            "claims_verified": sum((report.get("claims") or {}).get("verified", 0) for report in reports),
            "adoptions": adoption_counts(),
        },
    }


@app.get("/api/reports")
def api_reports() -> dict[str, Any]:
    return {"reports": _all_summaries(_current_profile_id())}


@app.get("/api/reports/{folder}")
def api_report_detail(folder: str) -> dict[str, Any]:
    path = _report_folder(folder)
    report = _read_report_bundle(path)
    report["folder"] = folder
    audit = _load_audit(path)
    verification = load_verification(path)
    has_transcript = (path / "transcript.txt").is_file()
    return {
        "report": report,
        "audit": audit,
        "verification": verification,
        "has_transcript": has_transcript,
    }


@app.get("/api/reports/{folder}/transcript")
def api_report_transcript(folder: str) -> dict[str, Any]:
    path = _report_folder(folder)
    transcript_path = path / "transcript.txt"
    if not transcript_path.is_file():
        return {"text": ""}
    return {"text": transcript_path.read_text(encoding="utf-8", errors="replace")}


@app.get("/api/reports/{folder}/frames/{filename}")
def api_report_frame(folder: str, filename: str) -> FileResponse:
    path = _report_folder(folder)
    if not filename or Path(filename).name != filename or Path(filename).suffix.lower() != ".jpg":
        raise HTTPException(status_code=400, detail="Invalid frame.")
    target = path / "frames" / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Frame not found.")
    return FileResponse(
        target,
        media_type="image/jpeg",
        filename=filename,
        content_disposition_type="inline",
    )


@app.get("/api/reports/{folder}/download/{kind}")
def api_report_download(folder: str, kind: str) -> FileResponse:
    path = _report_folder(folder)
    allowed = {
        "report.md": ("report.md", "text/markdown; charset=utf-8"),
        "report.json": ("report.json", "application/json; charset=utf-8"),
        "audit.md": ("audit.md", "text/markdown; charset=utf-8"),
        "audit.json": ("audit.json", "application/json; charset=utf-8"),
        "transcript.txt": ("transcript.txt", "text/plain; charset=utf-8"),
        "raw_ideas.json": ("raw_ideas.json", "application/json; charset=utf-8"),
        "verification.md": ("verification.md", "text/markdown; charset=utf-8"),
        "verification.json": ("verification.json", "application/json; charset=utf-8"),
        "metadata.json": ("metadata.json", "application/json; charset=utf-8"),
    }
    if kind not in allowed:
        raise HTTPException(status_code=404, detail="File not available.")
    filename, media_type = allowed[kind]
    target = path / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not available.")
    return FileResponse(target, media_type=media_type, filename=f"{folder}__{filename}")


@app.delete("/api/reports/{folder}")
def api_report_delete(folder: str) -> dict[str, Any]:
    path = _report_folder(folder)
    try:
        shutil.rmtree(path)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not delete the report: {exc}") from exc
    _refresh_library_index()
    return {"ok": True, "deleted": folder}


@app.post("/api/analyze")
def api_analyze(payload: AnalyzeIn) -> dict[str, Any]:
    urls = [url.strip() for url in payload.urls if url and url.strip()]
    if not urls:
        raise HTTPException(status_code=400, detail="Add at least one YouTube URL.")
    if len(urls) > 10:
        raise HTTPException(status_code=400, detail="Maximum 10 videos per job.")
    canonical_urls: list[str] = []
    for url in urls:
        try:
            _, canonical = normalize_video_id(url)
        except IngestError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if canonical not in canonical_urls:
            canonical_urls.append(canonical)
    urls = canonical_urls
    if payload.budget is not None and payload.budget <= 0:
        raise HTTPException(status_code=400, detail="The budget must be greater than zero.")
    if not _key_configured():
        raise HTTPException(
            status_code=400,
            detail="OPENROUTER_API_KEY is missing from data/.env. Analysis cannot run.",
        )
    requested_profile_id = (payload.profile_id or "").strip() or get_active_profile_id()
    try:
        profile = load_profile(profile_id=requested_profile_id)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    profile_missing = profile_issues(profile)
    if profile_missing:
        raise HTTPException(
            status_code=400,
            detail=f"Profile '{profile.get('name') or requested_profile_id}' is not configured yet: "
            + "; ".join(profile_missing)
            + ".",
        )
    profile_id = str(profile.get("id") or requested_profile_id)
    options = {
        "profile_id": profile_id,
        "profile_name": str(profile.get("name") or ""),
        "model_extract": payload.model_extract,
        "model_evaluate": payload.model_evaluate,
        "budget": payload.budget,
        "visual_analysis": payload.visual_analysis,
    }
    return jobs.create("analyze", urls, options)


@app.post("/api/audits")
def api_audit(payload: AuditIn) -> dict[str, Any]:
    targets = [target.strip() for target in payload.targets if target and target.strip()]
    if not targets:
        raise HTTPException(status_code=400, detail="Select at least one report to audit.")
    if len(targets) > 20:
        raise HTTPException(status_code=400, detail="Maximum 20 audits per job.")
    active_id = _current_profile_id()
    resolved_targets: list[str] = []
    for target in targets:
        try:
            folder = resolve_report_dir(LIBRARY_DIR, target)
        except AuditError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        bundle = _read_json_safe(folder / "report.json", {})
        if not isinstance(bundle, dict) or _bundle_profile_id(bundle) != active_id:
            raise HTTPException(status_code=400, detail="Report not found for the active profile.")
        if folder.name not in resolved_targets:
            resolved_targets.append(folder.name)
    targets = resolved_targets
    if payload.budget is not None and payload.budget <= 0:
        raise HTTPException(status_code=400, detail="The budget must be greater than zero.")
    if not _key_configured():
        raise HTTPException(
            status_code=400,
            detail="OPENROUTER_API_KEY is missing from data/.env. Audit cannot run.",
        )
    options = {
        "model_extract": payload.model_extract,
        "model_judge": payload.model_judge,
        "judge_reasoning": payload.judge_reasoning,
        "budget": payload.budget,
    }
    return jobs.create("audit", targets, options)


@app.get("/api/memory")
def api_memory() -> dict[str, Any]:
    return build_memory(LIBRARY_DIR, profile_id=_current_profile_id())


@app.get("/api/adoptions")
def api_adoptions() -> dict[str, Any]:
    return list_adoptions()


@app.get("/api/adoptions/{folder}/{idea_id}")
def api_adoption_get(folder: str, idea_id: str) -> dict[str, Any]:
    record = get_adoption(folder, idea_id, include_brief=True)
    if not record:
        raise HTTPException(status_code=404, detail="There is no adoption record for that idea.")
    return {"adoption": record}


@app.put("/api/adoptions/{folder}/{idea_id}")
def api_adoption_put(folder: str, idea_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid adoption data.")
    _report_folder(folder)
    title = idea_title_from_report(LIBRARY_DIR, folder, idea_id)
    if title is None:
        raise HTTPException(status_code=404, detail="Idea not found in the report.")
    try:
        record = set_adoption(folder, idea_id, payload, idea_title=title)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"adoption": record}


@app.delete("/api/adoptions/{folder}/{idea_id}")
def api_adoption_delete(folder: str, idea_id: str) -> dict[str, Any]:
    if not delete_adoption(folder, idea_id):
        raise HTTPException(status_code=404, detail="There is no adoption record for that idea.")
    return {"ok": True, "key": f"{folder}::{idea_id}"}


@app.get("/api/decisions")
def api_decisions() -> dict[str, Any]:
    return {"decisions": load_decisions()}


@app.put("/api/decisions/{folder}/{idea_id}")
def api_decision_put(folder: str, idea_id: str, payload: DecisionIn) -> dict[str, Any]:
    status = str(payload.status or "").strip()
    if status not in VALID_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid idea status.")
    path = _report_folder(folder)
    bundle = _read_report_bundle(path)
    idea = next((item for item in _bundle_ideas(bundle) if item.get("id") == idea_id), None)
    if idea is None:
        raise HTTPException(status_code=404, detail="Idea not found in the report.")
    entry = set_decision(folder, idea_id, status, title=str(idea.get("title") or ""))
    return {"decision": entry, "status": status}


@app.post("/api/reports/{folder}/verify")
def api_verify(folder: str, payload: VerifyIn) -> dict[str, Any]:
    path = _report_folder(folder)
    bundle = _read_report_bundle(path)
    default_claims = claims_from_bundle(bundle)
    if payload.claims is None:
        claims = default_claims
    else:
        titles = {idea.get("id"): idea.get("title") for idea in _bundle_ideas(bundle)}
        claims = []
        for item in payload.claims:
            if not isinstance(item, dict):
                continue
            claim_text = str(item.get("claim") or "").strip()
            if not claim_text:
                continue
            raw_idea_ids = item.get("idea_ids") or []
            if not isinstance(raw_idea_ids, list):
                raw_idea_ids = []
            idea_ids = [str(iid) for iid in raw_idea_ids if str(iid) in titles]
            claims.append(
                {
                    "claim": claim_text,
                    "why": str(item.get("why") or "").strip(),
                    "idea_ids": idea_ids,
                    "idea_context": [{"id": iid, "title": titles.get(iid, "")} for iid in idea_ids],
                }
            )
    if not claims:
        raise HTTPException(status_code=400, detail="There are no claims to verify.")
    if len(claims) > 30:
        raise HTTPException(status_code=400, detail="Maximum 30 claims per job.")
    if payload.budget is not None and payload.budget <= 0:
        raise HTTPException(status_code=400, detail="The budget must be greater than zero.")
    if not _key_configured():
        raise HTTPException(
            status_code=400,
            detail="OPENROUTER_API_KEY is missing from data/.env. Verification cannot run.",
        )
    options = {
        "claims": claims,
        "model_query": payload.model_query,
        "model_judge": payload.model_judge,
        "budget": payload.budget,
    }
    return jobs.create("verify", [folder], options)


@app.get("/api/inbox")
def api_inbox_get() -> dict[str, Any]:
    return _inbox_view(_current_profile_id())


@app.post("/api/inbox")
def api_inbox_add(payload: InboxIn) -> dict[str, Any]:
    urls = [url.strip() for url in payload.urls if url and url.strip()]
    if not urls:
        raise HTTPException(status_code=400, detail="Add at least one YouTube URL.")
    if len(urls) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 URLs at a time.")
    requested_profile_id = (payload.profile_id or "").strip() or get_active_profile_id()
    try:
        profile = load_profile(profile_id=requested_profile_id)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    profile_missing = profile_issues(profile)
    if profile_missing:
        raise HTTPException(
            status_code=400,
            detail=f"Profile '{profile.get('name') or requested_profile_id}' is not configured yet: "
            + "; ".join(profile_missing)
            + ".",
        )
    profile_id = str(profile.get("id") or requested_profile_id)
    profile_name = str(profile.get("name") or "")
    entries = []
    for url in urls:
        try:
            video_id, canonical = normalize_video_id(url)
        except IngestError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        entries.append(
            {
                "url": canonical,
                "video_id": video_id,
                "profile_id": profile_id,
                "profile_name": profile_name,
            }
        )
    added = inbox.add(entries)
    return {"added": len(added), "inbox": _inbox_view(profile_id)}


@app.delete("/api/inbox/{item_id}")
def api_inbox_delete(item_id: str) -> dict[str, Any]:
    active_id = _current_profile_id()
    own_ids = {item.get("id") for item in _inbox_view(active_id)["items"]}
    if item_id not in own_ids:
        raise HTTPException(status_code=404, detail="Queue item not found for the active profile.")
    if not inbox.remove(item_id):
        raise HTTPException(status_code=409, detail="Could not remove the item (it may be in progress).")
    return {"ok": True, "inbox": _inbox_view(active_id)}


@app.post("/api/inbox/pause")
def api_inbox_pause(payload: PauseIn) -> dict[str, Any]:
    inbox.set_paused(payload.paused)
    return _inbox_view(_current_profile_id())


@app.post("/api/inbox/retry")
def api_inbox_retry() -> dict[str, Any]:
    active_id = _current_profile_id()
    retried = inbox.retry_errors(active_id)
    return {"retried": retried, "inbox": _inbox_view(active_id)}


@app.post("/api/inbox/clear-finished")
def api_inbox_clear_finished() -> dict[str, Any]:
    active_id = _current_profile_id()
    removed = inbox.clear_finished(active_id)
    return {"removed": removed, "inbox": _inbox_view(active_id)}


@app.get("/api/jobs")
def api_jobs() -> dict[str, Any]:
    active_id = _current_profile_id()
    rows = []
    for job in jobs.list():
        options = job.get("options") if isinstance(job.get("options"), dict) else {}
        job_profile = str(options.get("profile_id") or DEFAULT_PROFILE_ID)
        if job_profile == active_id:
            rows.append(job)
    return {"jobs": rows}


@app.get("/api/jobs/{job_id}")
def api_job(job_id: str) -> dict[str, Any]:
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job


@app.get("/api/profiles")
def api_profiles_get() -> dict[str, Any]:
    return {"profiles": list_profiles(), "active_id": get_active_profile_id()}


@app.post("/api/profiles")
def api_profiles_create(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid profile.")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="The profile name cannot be empty.")
    source_id = str(payload.get("copy_from") or "").strip()
    if source_id:
        try:
            base = _clean_profile(load_profile(profile_id=source_id))
        except ConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        base["name"] = name
        if "owner" in payload:
            base["owner"] = payload.get("owner")
        if "summary" in payload:
            base["summary"] = payload.get("summary")
    else:
        base = {
            "name": name,
            "version": "1.0",
            "owner": str(payload.get("owner") or "").strip(),
            "summary": str(payload.get("summary") or "").strip(),
            "priorities": [
                {
                    "id": "primary_priority",
                    "name": "Primary priority",
                    "weight": "high",
                    "description": "",
                }
            ],
            "constraints": [],
            "ecosystem": {"description": "", "components": [], "evaluation_guidance": []},
            "benefit_horizons": {"short": "", "medium": "", "long": ""},
            "evaluation_guidance": [],
        }
    profile = _validate_profile_payload(base)
    new_id = _unique_profile_id(name)
    try:
        create_profile_file(new_id, profile)
        set_active_profile(new_id)
        saved = load_profile(profile_id=new_id)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _profile_state(saved)


@app.put("/api/profiles/{profile_id}")
def api_profile_update(profile_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        base = _clean_profile(load_profile(profile_id=profile_id))
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    profile = _validate_profile_payload(payload, base)
    profile["id"] = profile_id
    try:
        write_profile(profile_id, profile)
        saved = load_profile(profile_id=profile_id)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _profile_state(saved)


@app.delete("/api/profiles/{profile_id}")
def api_profiles_delete(profile_id: str) -> dict[str, Any]:
    known_ids = {row["id"] for row in list_profiles()}
    if profile_id not in known_ids:
        raise HTTPException(status_code=404, detail=f"Profile not found: {profile_id!r}")
    folders = _report_folders_for_profile(profile_id)
    if folders:
        try:
            for folder in folders:
                shutil.rmtree(folder)
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"Could not delete the profile's reports: {exc}") from exc
    try:
        active_id = delete_profile_file(profile_id)
        profile = load_profile(profile_id=active_id) if active_id else None
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if folders:
        _refresh_library_index()
    return {"deleted": profile_id, "deleted_reports": len(folders), **_profile_state(profile)}


@app.post("/api/profiles/{profile_id}/activate")
def api_profile_activate(profile_id: str) -> dict[str, Any]:
    try:
        set_active_profile(profile_id)
        profile = load_profile(profile_id=profile_id)
    except ConfigError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _profile_state(profile)


@app.get("/api/profile")
def api_profile_get(profile_id: str | None = Query(None)) -> dict[str, Any]:
    try:
        if profile_id:
            profile = load_profile(profile_id=profile_id)
        else:
            active_id = get_active_profile_id()
            profile = load_profile(profile_id=active_id) if active_id else None
    except ConfigError as exc:
        raise HTTPException(status_code=404 if profile_id else 400, detail=str(exc)) from exc
    return _profile_state(profile)


@app.put("/api/profile")
def api_profile_put(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        active_id = get_active_profile_id()
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not active_id:
        raise HTTPException(status_code=400, detail="Create or select a profile first.")
    try:
        base = _clean_profile(load_profile(profile_id=active_id))
    except ConfigError:
        base = {}
    profile = _validate_profile_payload(payload, base)
    profile["id"] = active_id
    try:
        write_profile(active_id, profile)
        saved = load_profile(profile_id=active_id)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _profile_state(saved)


@app.get("/api/config")
def api_config_get() -> dict[str, Any]:
    return {
        "config": config_to_dict(load_config()),
        "api_key_configured": _key_configured(),
        "storage": "sqlite",
        "local_config": True,
    }


@app.put("/api/config")
def api_config_put(payload: dict[str, Any]) -> dict[str, Any]:
    config = save_config(payload)
    return {
        "config": config_to_dict(config),
        "api_key_configured": _key_configured(),
        "storage": "sqlite",
        "local_config": True,
    }


@app.put("/api/config/openrouter-key")
def api_config_openrouter_key(payload: ApiKeyIn) -> dict[str, Any]:
    try:
        save_openrouter_key(payload.api_key)
    except ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "api_key_configured": _key_configured(), "storage": "env"}


_MODELS_CACHE: dict[str, Any] = {"ts": 0.0, "rows": []}
_MODELS_LOCK = threading.Lock()


@app.get("/api/models")
def api_models(
    q: str = Query(default=""),
    limit: int = Query(default=300, ge=1, le=1000),
) -> dict[str, Any]:
    now = time.time()
    with _MODELS_LOCK:
        if not _MODELS_CACHE["rows"] or now - _MODELS_CACHE["ts"] > 600:
            try:
                rows = _catalog_rows()
            except Exception as exc:
                if not _MODELS_CACHE["rows"]:
                    raise HTTPException(
                        status_code=503,
                        detail=f"Could not query OpenRouter: {exc}",
                    ) from exc
            else:
                _MODELS_CACHE.update({"ts": now, "rows": rows})
        rows = _MODELS_CACHE["rows"]
    needle = q.lower().strip()
    if needle:
        rows = [row for row in rows if needle in row["id"].lower() or needle in row["name"].lower()]
    return {"models": rows[:limit], "total": len(rows)}


app.mount("/css", StaticFiles(directory=STATIC_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=STATIC_DIR / "js"), name="js")
app.mount("/fonts", StaticFiles(directory=STATIC_DIR / "fonts"), name="fonts")
app.mount("/img", StaticFiles(directory=STATIC_DIR / "img"), name="img")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
