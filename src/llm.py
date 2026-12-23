"""Minimal OpenRouter client with strict JSON, caching, and budgeting."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import requests

from .utils import now_iso, write_json_atomic

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"


class LLMError(RuntimeError):
    """Recoverable failure of a model call."""


class BudgetExceeded(LLMError):
    """The cost reported by OpenRouter exceeded the per-video budget."""


@dataclass
class UsageRecord:
    task: str
    model: str
    provider: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    cost_usd: float | None
    cached: bool
    latency_seconds: float
    original_cost_usd: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_json_content(content: str) -> Any:
    """Extracts a JSON object even if the model wraps it in markdown."""
    raw = (content or "").strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if lines and lines[0].lstrip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        raw = "\n".join(lines).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end <= start:
            raise LLMError("The model did not return a JSON object.")
        try:
            return json.loads(raw[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMError(f"Invalid JSON from the model: {exc}") from exc


def _extract_content(response_json: dict[str, Any]) -> str:
    choices = response_json.get("choices")
    if not isinstance(choices, list) or not choices:
        raise LLMError("OpenRouter response without 'choices'.")
    choice = choices[0] if isinstance(choices[0], dict) else {}
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
    content = message.get("content")
    finish_reason = choice.get("finish_reason")
    if isinstance(content, list):
        content = "\n".join(
            str(item.get("text", ""))
            for item in content
            if isinstance(item, dict) and item.get("text")
        )
    if not isinstance(content, str) or not content.strip():
        suffix = f" (finish_reason={finish_reason})" if finish_reason else ""
        raise LLMError(f"OpenRouter response without content{suffix}.")
    return content.strip()


class OpenRouterClient:
    """Calls OpenRouter and records tokens/cost for each request."""

    def __init__(
        self,
        api_key: str,
        cache_dir: str | Path,
        *,
        budget_usd: float = 0.25,
        timeout_seconds: int = 180,
        use_cache: bool = True,
    ) -> None:
        if not api_key:
            raise LLMError("OPENROUTER_API_KEY is empty.")
        self._api_key = api_key
        self.cache_dir = Path(cache_dir)
        self.budget_usd = float(budget_usd)
        self.timeout_seconds = int(timeout_seconds)
        self.use_cache = use_cache
        self.usage: list[UsageRecord] = []

    @property
    def total_cost(self) -> float:
        return sum(record.cost_usd or 0.0 for record in self.usage if not record.cached)

    def chat_json(
        self,
        *,
        task: str,
        model: str,
        system: str,
        user: str | list[dict[str, Any]],
        temperature: float,
        max_tokens: int,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        """Requests a JSON object; retries once if the content is not JSON."""
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        request_shape: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
        }
        effort = (reasoning_effort or "").strip().lower()
        if effort and effort not in {"default", "auto"}:
            request_shape["reasoning"] = {"effort": effort}
        cache_path = self._cache_path(request_shape)
        if self.use_cache and cache_path.exists():
            try:
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                parsed = cached["parsed"]
                if isinstance(parsed, dict):
                    cached_usage = cached.get("usage")
                    if isinstance(cached_usage, list) and cached_usage:
                        for saved in cached_usage:
                            if not isinstance(saved, dict):
                                continue
                            self.usage.append(
                                UsageRecord(
                                    task=task,
                                    model=str(saved.get("model") or model),
                                    provider=saved.get("provider"),
                                    prompt_tokens=saved.get("prompt_tokens"),
                                    completion_tokens=saved.get("completion_tokens"),
                                    cost_usd=0.0,
                                    cached=True,
                                    latency_seconds=0.0,
                                    original_cost_usd=saved.get("cost_usd"),
                                )
                            )
                    else:
                        self.usage.append(
                            UsageRecord(
                                task=task, model=model, provider=None, prompt_tokens=None,
                                completion_tokens=None, cost_usd=0.0, cached=True,
                                latency_seconds=0.0,
                            )
                        )
                    return parsed
            except (OSError, ValueError, KeyError, TypeError):
                pass

        if self.total_cost >= self.budget_usd:
            raise BudgetExceeded(
                f"Budget exhausted before '{task}': ${self.total_cost:.4f} "
                f"of ${self.budget_usd:.2f}."
            )

        usage_start = len(self.usage)
        content, response_json, latency = self._request(task, request_shape)
        try:
            parsed = parse_json_content(content)
            if not isinstance(parsed, dict):
                raise LLMError("The model JSON is not an object.")
        except LLMError as first_error:
            repair_messages = messages + [
                {"role": "assistant", "content": content[:12000]},
                {
                    "role": "user",
                    "content": (
                        "Your previous response was not a valid JSON object. "
                        "Return only the corrected JSON object, with no markdown or extra text."
                    ),
                },
            ]
            repair_shape = dict(request_shape, messages=repair_messages)
            content, response_json, repair_latency = self._request(task + " (JSON repair)", repair_shape)
            latency += repair_latency
            try:
                parsed = parse_json_content(content)
                if not isinstance(parsed, dict):
                    raise LLMError("The repaired JSON is not an object.")
            except LLMError as second_error:
                raise LLMError(f"Could not get valid JSON for '{task}': {second_error}") from first_error

        if self.use_cache:
            write_json_atomic(
                cache_path,
                {
                    "task": task,
                    "model": model,
                    "saved_at": now_iso(),
                    "usage": [record.to_dict() for record in self.usage[usage_start:]],
                    "parsed": parsed,
                },
            )
        return parsed

    def _cache_path(self, shape: dict[str, Any]) -> Path:
        digest = hashlib.sha256(
            json.dumps(shape, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:32]
        return self.cache_dir / "llm" / f"{digest}.json"

    def _request(
        self, task: str, request_shape: dict[str, Any]
    ) -> tuple[str, dict[str, Any], float]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "X-Title": "Autonomous Research System",
        }
        last_error: Exception | None = None
        for attempt in range(2):
            started = time.monotonic()
            try:
                response = requests.post(
                    OPENROUTER_URL,
                    headers=headers,
                    json=request_shape,
                    timeout=(15, self.timeout_seconds),
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(2)
                    continue
                raise LLMError(f"Network error in '{task}': {exc}") from exc

            latency = time.monotonic() - started
            if response.status_code == 429 or response.status_code >= 500:
                last_error = LLMError(f"HTTP {response.status_code} in '{task}'")
                if attempt == 0:
                    time.sleep(3)
                    continue
            if response.status_code != 200:
                detail = response.text[:500]
                try:
                    body = response.json()
                except ValueError:
                    body = None
                if isinstance(body, dict):
                    error = body.get("error")
                    if isinstance(error, dict) and error.get("message"):
                        detail = str(error["message"])
                raise LLMError(f"OpenRouter HTTP {response.status_code} in '{task}': {detail}")

            try:
                response_json = response.json()
                if not isinstance(response_json, dict):
                    raise LLMError("The OpenRouter JSON response is not an object.")
                content = _extract_content(response_json)
            except (ValueError, LLMError) as exc:
                raise LLMError(f"Invalid OpenRouter response in '{task}': {exc}") from exc

            usage = response_json.get("usage") if isinstance(response_json.get("usage"), dict) else {}
            prompt_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
            completion_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
            raw_cost = usage.get("cost")
            try:
                cost: float | None = float(raw_cost) if raw_cost is not None else None
            except (TypeError, ValueError):
                cost = None
            self.usage.append(
                UsageRecord(
                    task=task,
                    model=str(response_json.get("model") or request_shape["model"]),
                    provider=response_json.get("provider"),
                    prompt_tokens=int(prompt_tokens) if isinstance(prompt_tokens, (int, float)) else None,
                    completion_tokens=int(completion_tokens) if isinstance(completion_tokens, (int, float)) else None,
                    cost_usd=round(cost, 8) if cost is not None else None,
                    cached=False,
                    latency_seconds=round(latency, 2),
                )
            )
            return content, response_json, latency
        raise LLMError(f"Could not complete the call '{task}': {last_error}")


def _model_price(value: float) -> float | None:
    return round(value, 4) if value >= 0 else None


def list_openrouter_models(*, prompt_price_max: float | None = None) -> list[dict[str, Any]]:
    """Public OpenRouter catalog sorted by input price."""
    response = requests.get(OPENROUTER_MODELS_URL, timeout=30)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise LLMError("The OpenRouter catalog did not return a JSON object.")
    rows: list[dict[str, Any]] = []
    for item in payload.get("data") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        model_id = str(item["id"])
        pricing = item.get("pricing") if isinstance(item.get("pricing"), dict) else {}
        try:
            prompt_m = float(pricing.get("prompt") or 0) * 1_000_000
            completion_m = float(pricing.get("completion") or 0) * 1_000_000
        except (TypeError, ValueError):
            continue
        prompt_price = _model_price(prompt_m)
        completion_price = _model_price(completion_m)
        if prompt_price_max is not None and (prompt_price is None or prompt_price > prompt_price_max):
            continue
        try:
            context_length = int(item.get("context_length") or 0)
        except (TypeError, ValueError):
            context_length = 0
        rows.append(
            {
                "id": model_id,
                "name": str(item.get("name") or model_id),
                "context_length": context_length,
                "prompt_usd_per_million": prompt_price,
                "completion_usd_per_million": completion_price,
            }
        )
    return sorted(
        rows,
        key=lambda row: (
            row["prompt_usd_per_million"] is None,
            row["prompt_usd_per_million"] if row["prompt_usd_per_million"] is not None else 0.0,
            row["completion_usd_per_million"] if row["completion_usd_per_million"] is not None else 0.0,
        ),
    )
