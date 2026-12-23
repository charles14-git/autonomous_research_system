"""Configuration, profiles, and safe loading of the OpenRouter key."""

from __future__ import annotations

import json
import math
import os
import re
import unicodedata
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from . import database
from .utils import write_text_atomic

PROJECT_DIR = Path(__file__).resolve().parent.parent
LOCAL_CONFIG_PATH = PROJECT_DIR / "config.json"
DATA_DIR = database.DATA_DIR
DATABASE_PATH = database.DATABASE_PATH
DEFAULT_PROFILE_ID = database.DEFAULT_PROFILE_ID


class ConfigError(RuntimeError):
    """User-readable configuration error."""


@dataclass
class Config:
    extract_model: str = "deepseek/deepseek-v4.1-flash"
    evaluate_model: str = "openai/gpt-6-luna"
    extract_temperature: float = 0.1
    evaluate_temperature: float = 0.1
    extract_max_tokens: int = 9000
    evaluate_max_tokens: int = 20000
    extract_reasoning_effort: str = "none"
    evaluate_reasoning_effort: str = "none"
    audit_extract_model: str = "google/gemini-2.5-flash-lite"
    audit_judge_model: str = "google/gemini-3.6-flash"
    audit_extract_max_tokens: int = 9000
    audit_judge_max_tokens: int = 12000
    audit_judge_reasoning_effort: str = "low"
    verify_query_model: str = "deepseek/deepseek-v4.1-flash"
    verify_judge_model: str = "openai/gpt-6-luna"
    verify_judge_max_tokens: int = 3000
    youtube_cookies_from_browser: str = ""
    youtube_proxy: str = ""
    youtube_cookies_file: str = ""
    youtube_transcription_mode: str = "auto"
    whisper_model: str = "base"
    visual_analysis_default: bool = True
    visual_model: str = "google/gemini-2.5-flash-lite"
    visual_max_frames: int = 40
    visual_frame_interval_seconds: int = 20
    visual_image_width: int = 768
    visual_max_tokens_per_frame: int = 1400
    max_cost_usd_per_video: float = 0.25
    segment_max_words: int = 1700
    segment_max_seconds: int = 480
    request_timeout_seconds: int = 180


OPTIONAL_STRING_FIELDS = {"youtube_cookies_from_browser", "youtube_proxy", "youtube_cookies_file"}
WHISPER_MODELS = {"tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en"}
VALID_TRANSCRIPTION_MODES = {"auto", "subtitles", "audio"}
VALID_REASONING_EFFORTS = {"none", "minimal", "low", "medium", "high", "default", "auto"}
_ENUM_FIELDS = {
    "youtube_transcription_mode": VALID_TRANSCRIPTION_MODES,
    "whisper_model": WHISPER_MODELS,
    "extract_reasoning_effort": VALID_REASONING_EFFORTS,
    "evaluate_reasoning_effort": VALID_REASONING_EFFORTS,
    "audit_judge_reasoning_effort": VALID_REASONING_EFFORTS,
}


def _parse_bool(value: Any, field_name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    key = str(value or "").strip().lower()
    if key in {"true", "1", "yes", "on"}:
        return True
    if key in {"false", "0", "no", "off"}:
        return False
    raise ConfigError(f"Invalid boolean value for '{field_name}': {value!r}")


def _coerce_field(current: Any, value: Any, field_name: str, *, source: str) -> Any:
    if isinstance(current, bool):
        return _parse_bool(value, field_name)
    try:
        if isinstance(current, int):
            parsed: Any = int(value)
        elif isinstance(current, float):
            parsed = float(value)
        else:
            parsed = "" if value is None else str(value).strip()
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Invalid value for '{field_name}' in {source}: {value!r}") from exc
    if isinstance(current, (int, float)) and not isinstance(current, bool):
        if not math.isfinite(parsed) or parsed <= 0:
            raise ConfigError(f"'{field_name}' must be a positive number in {source}")
    if isinstance(current, str) and not parsed and field_name not in OPTIONAL_STRING_FIELDS:
        raise ConfigError(f"'{field_name}' cannot be empty in {source}")
    allowed = _ENUM_FIELDS.get(field_name)
    if allowed is not None and parsed not in allowed:
        valid = ", ".join(sorted(allowed))
        raise ConfigError(f"'{field_name}' must be one of [{valid}] in {source}; got {parsed!r}")
    return parsed


def _apply_config_data(config: Config, data: dict[str, Any], *, source: str) -> Config:
    for field in fields(Config):
        if field.name in data:
            value = _coerce_field(getattr(config, field.name), data[field.name], field.name, source=source)
            setattr(config, field.name, value)
    return config


def _read_json(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"File does not exist: {path}") from exc
    except (OSError, ValueError) as exc:
        raise ConfigError(f"Could not read valid JSON from {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"The file must contain a JSON object: {path}")
    return data


def load_config(path: str | Path | None = None) -> Config:
    """Loads settings from SQLite by default, or from an explicit JSON path."""
    if path is not None:
        config_path = Path(path)
        data = _read_json(config_path)
        return _apply_config_data(Config(), data, source=str(config_path))
    stored = database.get_settings()
    saved = {field.name: stored[field.name] for field in fields(Config) if field.name in stored}
    return _apply_config_data(Config(), saved, source="database")


def config_to_dict(config: Config) -> dict[str, Any]:
    return {field.name: getattr(config, field.name) for field in fields(Config)}


def _config_value_to_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def save_config(data: dict[str, Any], path: str | Path | None = None) -> Config:
    """Validates and saves settings in SQLite, or in an explicit JSON path."""
    if not isinstance(data, dict):
        raise ConfigError("Configuration must be a JSON object.")
    if path is not None:
        target = Path(path)
        base = load_config(target) if target.exists() else Config()
        config = _apply_config_data(base, data, source=str(target))
        try:
            write_text_atomic(
                target,
                json.dumps(config_to_dict(config), ensure_ascii=False, indent=2) + "\n",
            )
        except OSError as exc:
            raise ConfigError(f"Could not save configuration to {target}: {exc}") from exc
        return config
    config = _apply_config_data(load_config(), data, source="database")
    database.save_settings(
        {field.name: _config_value_to_text(getattr(config, field.name)) for field in fields(Config)}
    )
    return config


def profile_slug(value: str) -> str:
    """Builds a safe profile id from a display name."""
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "_", normalized.lower()).strip("_")
    return (slug or "profile")[:48].strip("_") or "profile"


def _profile_id_valid(profile_id: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", profile_id))


def _normalize_profile(profile: dict[str, Any], profile_id: str, profile_path: str) -> dict[str, Any]:
    if not isinstance(profile.get("priorities"), list) or not profile["priorities"]:
        raise ConfigError(f"The profile must include a non-empty 'priorities' list: {profile_path}")
    profile = dict(profile)
    profile["id"] = profile_id
    profile["name"] = str(profile.get("name") or profile.get("owner") or profile_id).strip() or profile_id
    profile["owner"] = str(profile.get("owner") or "").strip()
    profile["summary"] = str(profile.get("summary") or "").strip()
    profile.setdefault("version", "unversioned")
    profile.setdefault("evaluation_guidance", [])
    profile.setdefault("constraints", [])
    profile.setdefault("benefit_horizons", {})
    profile.setdefault("ecosystem", {})
    profile["_path"] = profile_path
    return profile


def ensure_profiles() -> list[str]:
    """Ensures the SQLite profile store exists and returns its ids."""
    try:
        return database.ensure_profiles()
    except Exception as exc:
        raise ConfigError(f"Could not open the profile database: {exc}") from exc


def get_active_profile_id() -> str:
    try:
        return database.get_active_profile_id()
    except Exception as exc:
        raise ConfigError(f"Could not read the active profile: {exc}") from exc


def set_active_profile(profile_id: str) -> str:
    try:
        return database.set_active_profile_id(profile_id)
    except KeyError as exc:
        raise ConfigError(f"Profile not found: {profile_id!r}") from exc
    except Exception as exc:
        raise ConfigError(f"Could not switch profile: {exc}") from exc


def profile_issues(profile: dict[str, Any] | None) -> list[str]:
    """Returns the missing pieces that keep a profile from being ready for analysis."""
    if not isinstance(profile, dict):
        return ["create or select a profile"]
    issues: list[str] = []
    priorities = profile.get("priorities") if isinstance(profile.get("priorities"), list) else []
    if not any(isinstance(item, dict) and str(item.get("name") or "").strip() for item in priorities):
        issues.append("add at least one priority")
    constraints = profile.get("constraints") if isinstance(profile.get("constraints"), list) else []
    if not any(str(item or "").strip() for item in constraints):
        issues.append("add at least one constraint")
    ecosystem = profile.get("ecosystem") if isinstance(profile.get("ecosystem"), dict) else {}
    ecosystem_description = str(ecosystem.get("description") or "").strip()
    ecosystem_components = [str(item).strip() for item in (ecosystem.get("components") or []) if str(item).strip()]
    ecosystem_guidance = [str(item).strip() for item in (ecosystem.get("evaluation_guidance") or []) if str(item).strip()]
    if not (ecosystem_description or ecosystem_components or ecosystem_guidance):
        issues.append("complete the ecosystem section")
    horizons = profile.get("benefit_horizons") if isinstance(profile.get("benefit_horizons"), dict) else {}
    if not all(str(horizons.get(key) or "").strip() for key in ("short", "medium", "long")):
        issues.append("define short, medium, and long benefit horizons")
    guidance = profile.get("evaluation_guidance") if isinstance(profile.get("evaluation_guidance"), list) else []
    if not any(str(item or "").strip() for item in guidance):
        issues.append("add at least one evaluation guideline")
    return issues


def list_profiles() -> list[dict[str, Any]]:
    ensure_profiles()
    active = get_active_profile_id()
    rows: list[dict[str, Any]] = []
    for profile in database.list_profile_data():
        if not isinstance(profile.get("priorities"), list) or not profile["priorities"]:
            continue
        profile_id = str(profile.get("id") or "")
        issues = profile_issues(profile)
        rows.append(
            {
                "id": profile_id,
                "name": str(profile.get("name") or profile.get("owner") or profile_id).strip() or profile_id,
                "owner": str(profile.get("owner") or "").strip(),
                "version": str(profile.get("version") or "unversioned").strip() or "unversioned",
                "summary": str(profile.get("summary") or "").strip(),
                "priority_count": len(profile.get("priorities") or []),
                "is_complete": not issues,
                "issues": issues,
                "is_active": profile_id == active,
            }
        )
    return rows


def write_profile(profile_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Validates and updates one profile in the database."""
    ids = ensure_profiles()
    if not _profile_id_valid(profile_id):
        raise ConfigError(f"Invalid profile id: {profile_id!r}")
    if profile_id not in ids:
        raise ConfigError(f"Profile not found: {profile_id!r}")
    payload = dict(data)
    payload["id"] = profile_id
    payload["name"] = str(payload.get("name") or profile_id).strip() or profile_id
    try:
        database.update_profile_data(profile_id, payload)
    except KeyError as exc:
        raise ConfigError(f"Profile not found: {profile_id!r}") from exc
    except Exception as exc:
        raise ConfigError(f"Could not save the profile: {exc}") from exc
    return load_profile(profile_id=profile_id)


def create_profile_file(profile_id: str, data: dict[str, Any]) -> dict[str, Any]:
    ids = ensure_profiles()
    if not _profile_id_valid(profile_id):
        raise ConfigError(f"Invalid profile id: {profile_id!r}")
    if profile_id in ids:
        raise ConfigError(f"A profile with id '{profile_id}' already exists.")
    payload = dict(data)
    payload["id"] = profile_id
    payload["name"] = str(payload.get("name") or profile_id).strip() or profile_id
    try:
        database.create_profile_data(profile_id, payload)
    except Exception as exc:
        raise ConfigError(f"Could not create the profile: {exc}") from exc
    return load_profile(profile_id=profile_id)


def delete_profile_file(profile_id: str) -> str:
    ids = ensure_profiles()
    if profile_id not in ids:
        raise ConfigError(f"Profile not found: {profile_id!r}")
    try:
        return database.delete_profile_data(profile_id)
    except KeyError as exc:
        raise ConfigError(f"Profile not found: {profile_id!r}") from exc
    except Exception as exc:
        raise ConfigError(f"Could not delete the profile: {exc}") from exc


def load_profile(path: str | Path | None = None, profile_id: str | None = None) -> dict[str, Any]:
    """Loads one profile by explicit JSON path (CLI), id, or the active profile."""
    if path is not None:
        profile_path = Path(path)
        raw = _read_json(profile_path)
        if not isinstance(raw, dict):
            raise ConfigError(f"The profile must be a JSON object: {profile_path}")
        profile_id_value = str(raw.get("id") or profile_path.stem or DEFAULT_PROFILE_ID).strip()
        if not _profile_id_valid(profile_id_value):
            profile_id_value = profile_slug(profile_id_value)
        return _normalize_profile(raw, profile_id_value, str(profile_path))
    ids = ensure_profiles()
    if not ids:
        raise ConfigError("No evaluation profile is available. Create one in Profile first.")
    profile_id_value = (profile_id or "").strip() or get_active_profile_id()
    if not profile_id_value:
        raise ConfigError("No active profile. Select one in Profile first.")
    if profile_id_value not in ids:
        raise ConfigError(f"Profile not found: {profile_id_value!r}")
    data = database.get_profile_data(profile_id_value)
    if not isinstance(data, dict):
        raise ConfigError(f"Profile not found: {profile_id_value!r}")
    return _normalize_profile(data, profile_id_value, f"database:{profile_id_value}")


def _key_from_env_file(path: Path) -> str:
    if not path.exists():
        return ""
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise ConfigError(f"Could not read the project environment file {path}: {exc}") from exc
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        name, _, raw_value = line.partition("=")
        if name.strip() != "OPENROUTER_API_KEY":
            continue
        parsed = raw_value.strip().strip('"').strip("'")
        if parsed:
            return parsed
    return ""


def _env_path() -> Path:
    return Path(PROJECT_DIR) / "data" / ".env"


def load_openrouter_key() -> str:
    """Gets OPENROUTER_API_KEY from the environment or data/.env."""
    value = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if value:
        return value

    env_path = _env_path()
    value = _key_from_env_file(env_path)
    if value:
        return value
    raise ConfigError(
        "Missing OPENROUTER_API_KEY. Open Settings in the panel and save your OpenRouter key, "
        f"which writes it to {env_path}, or set the OPENROUTER_API_KEY environment variable."
    )


def save_openrouter_key(api_key: str) -> None:
    """Writes OPENROUTER_API_KEY to data/.env without exposing it."""
    key = str(api_key or "").strip()
    if not key:
        raise ConfigError("The API key cannot be empty.")
    if any(ch in key for ch in ("\r", "\n", "\x00")):
        raise ConfigError("The API key must be a single line.")
    if len(key) > 512:
        raise ConfigError("The API key is too long.")
    env_path = _env_path()
    env_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if env_path.exists():
        try:
            lines = env_path.read_text(encoding="utf-8-sig").splitlines()
        except OSError as exc:
            raise ConfigError(f"Could not read the project environment file {env_path}: {exc}") from exc
    output: list[str] = []
    replaced = False
    for raw_line in lines:
        stripped = raw_line.strip()
        candidate = stripped[7:].strip() if stripped.startswith("export ") else stripped
        if candidate and not candidate.startswith("#") and "=" in candidate:
            name, _, _ = candidate.partition("=")
            if name.strip() == "OPENROUTER_API_KEY":
                if not replaced:
                    output.append(f"OPENROUTER_API_KEY={key}")
                    replaced = True
                continue
        output.append(raw_line)
    if not replaced:
        output.append(f"OPENROUTER_API_KEY={key}")
    try:
        write_text_atomic(env_path, "\n".join(output) + "\n")
    except OSError as exc:
        raise ConfigError(f"Could not write the project environment file {env_path}: {exc}") from exc
