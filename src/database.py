"""SQLite storage for profiles and application settings."""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"
DATABASE_PATH = DATA_DIR / "autonomous.db"
DEFAULT_PROFILE_ID = "sample"

_DB_LOCK = threading.RLock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_SAMPLE_PROFILE: dict[str, Any] = {
    "id": DEFAULT_PROFILE_ID,
    "name": "Sample profile",
    "version": "1.0",
    "owner": "",
    "summary": "Editable example profile for trying the system. It favors well-supported methods, reproducible experiments, and practical improvements for a small software project. Replace it with your own priorities in the Profile view.",
    "priorities": [
        {
            "id": "evidence_quality",
            "name": "Evidence quality",
            "weight": "very_high",
            "description": "Claims should be supported by clear reasoning, tests, or reliable sources rather than by hype or isolated anecdotes.",
        },
        {
            "id": "reproducibility",
            "name": "Reproducible methods",
            "weight": "high",
            "description": "Prefer methods that can be checked, rerun, and compared under consistent conditions.",
        },
        {
            "id": "practical_value",
            "name": "Practical value",
            "weight": "high",
            "description": "Useful improvements that can be tested with modest effort and fit the current workflow.",
        },
        {
            "id": "low_maintenance",
            "name": "Low maintenance and cost",
            "weight": "medium",
            "description": "Avoid unnecessary infrastructure, fragile dependencies, and expensive long-running processes.",
        },
    ],
    "constraints": [
        "The workspace is a single local machine with limited time and budget.",
        "Keep operating cost low; prefer local tools and free or inexpensive APIs.",
        "Prefer small, reversible changes over large speculative rewrites.",
    ],
    "ecosystem": {
        "description": "A small local software and research workspace built around Python scripts, notebooks, and a lightweight web interface.",
        "components": [
            "Python scripts and notebooks for experiments.",
            "Local datasets and cached API responses.",
            "Small local web interface with HTML, CSS, and JavaScript.",
        ],
        "evaluation_guidance": [
            "Distinguish ideas that can be tried now with existing Python tools from those that need new data, services, or infrastructure.",
            "Do not assume production machine-learning infrastructure or services that are not part of the workspace.",
            "An idea can be useful even if it is not implemented immediately; keep effort and benefit separate.",
        ],
    },
    "benefit_horizons": {
        "short": "Value that can be obtained in roughly 0 to 4 weeks with what already exists or with a small change.",
        "medium": "Value after building or integrating something, roughly 1 to 3 months.",
        "long": "Strategic capability, infrastructure, or compounding benefit that may matter after about 3 months.",
    },
    "evaluation_guidance": [
        "Benefit is contribution to this profile's priorities, not a universal property of an idea.",
        "Keep effort, cost, and dependencies separate from benefit.",
        "Plausibility of the mechanism and plausibility of performance claims in the video are different judgments.",
        "If information is missing, use 'uncertain' or 'insufficient' and explain what is missing.",
    ],
}

_DEFAULTS = {DEFAULT_PROFILE_ID: _SAMPLE_PROFILE}


@contextmanager
def _connection() -> Iterator[sqlite3.Connection]:
    with _DB_LOCK:
        path = Path(DATABASE_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            _init_schema(conn)
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def _init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS profiles (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            owner TEXT NOT NULL DEFAULT '',
            version TEXT NOT NULL DEFAULT '1.0',
            summary TEXT NOT NULL DEFAULT '',
            ecosystem_description TEXT NOT NULL DEFAULT '',
            horizon_short TEXT NOT NULL DEFAULT '',
            horizon_medium TEXT NOT NULL DEFAULT '',
            horizon_long TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS profile_priorities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            priority_id TEXT NOT NULL,
            name TEXT NOT NULL,
            weight TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS profile_constraints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            text TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS profile_evaluation_guidance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            text TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS profile_ecosystem_components (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            text TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS profile_ecosystem_guidance (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            text TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_profile_priorities_profile ON profile_priorities(profile_id);
        CREATE INDEX IF NOT EXISTS idx_profile_constraints_profile ON profile_constraints(profile_id);
        CREATE INDEX IF NOT EXISTS idx_profile_guidance_profile ON profile_evaluation_guidance(profile_id);
        CREATE INDEX IF NOT EXISTS idx_profile_eco_components_profile ON profile_ecosystem_components(profile_id);
        CREATE INDEX IF NOT EXISTS idx_profile_eco_guidance_profile ON profile_ecosystem_guidance(profile_id);
        """
    )


def _meta_get(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM metadata WHERE key = ?", (key,)).fetchone()
    return str(row["value"]) if row else ""


def _meta_set(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO metadata(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def _profile_sort_key(profile_id: str) -> tuple[int, str]:
    return (0 if profile_id == DEFAULT_PROFILE_ID else 1, profile_id)


def _ids(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT id FROM profiles").fetchall()
    return sorted((str(row["id"]) for row in rows), key=_profile_sort_key)


def _text_list(conn: sqlite3.Connection, table: str, profile_id: str) -> list[str]:
    rows = conn.execute(
        f"SELECT text FROM {table} WHERE profile_id = ? ORDER BY position, id",
        (profile_id,),
    ).fetchall()
    return [str(row["text"]) for row in rows]


def _write_profile_rows(conn: sqlite3.Connection, profile: dict[str, Any], *, create: bool) -> None:
    profile_id = str(profile.get("id") or "").strip()
    if not profile_id:
        raise ValueError("Profile id is required.")
    ecosystem = profile.get("ecosystem") if isinstance(profile.get("ecosystem"), dict) else {}
    horizons = profile.get("benefit_horizons") if isinstance(profile.get("benefit_horizons"), dict) else {}
    now = _now()
    existing = conn.execute("SELECT created_at FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if existing is None:
        if not create:
            raise KeyError(profile_id)
        conn.execute(
            """
            INSERT INTO profiles(
                id, name, owner, version, summary, ecosystem_description,
                horizon_short, horizon_medium, horizon_long, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                str(profile.get("name") or profile_id).strip() or profile_id,
                str(profile.get("owner") or "").strip(),
                str(profile.get("version") or "1.0").strip() or "1.0",
                str(profile.get("summary") or "").strip(),
                str(ecosystem.get("description") or "").strip(),
                str(horizons.get("short") or "").strip(),
                str(horizons.get("medium") or "").strip(),
                str(horizons.get("long") or "").strip(),
                now,
                now,
            ),
        )
    else:
        if create:
            raise ValueError(f"Profile already exists: {profile_id}")
        conn.execute(
            """
            UPDATE profiles SET
                name = ?, owner = ?, version = ?, summary = ?, ecosystem_description = ?,
                horizon_short = ?, horizon_medium = ?, horizon_long = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                str(profile.get("name") or profile_id).strip() or profile_id,
                str(profile.get("owner") or "").strip(),
                str(profile.get("version") or "1.0").strip() or "1.0",
                str(profile.get("summary") or "").strip(),
                str(ecosystem.get("description") or "").strip(),
                str(horizons.get("short") or "").strip(),
                str(horizons.get("medium") or "").strip(),
                str(horizons.get("long") or "").strip(),
                now,
                profile_id,
            ),
        )
    for table in (
        "profile_priorities",
        "profile_constraints",
        "profile_evaluation_guidance",
        "profile_ecosystem_components",
        "profile_ecosystem_guidance",
    ):
        conn.execute(f"DELETE FROM {table} WHERE profile_id = ?", (profile_id,))

    priorities = profile.get("priorities") if isinstance(profile.get("priorities"), list) else []
    for position, item in enumerate(priorities):
        if not isinstance(item, dict):
            continue
        conn.execute(
            """
            INSERT INTO profile_priorities(profile_id, position, priority_id, name, weight, description)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                profile_id,
                position,
                str(item.get("id") or f"priority_{position + 1}").strip(),
                str(item.get("name") or "").strip(),
                str(item.get("weight") or "medium").strip(),
                str(item.get("description") or "").strip(),
            ),
        )
    for table, values_key in (
        ("profile_constraints", "constraints"),
        ("profile_evaluation_guidance", "evaluation_guidance"),
    ):
        values = profile.get(values_key) if isinstance(profile.get(values_key), list) else []
        for position, value in enumerate(values):
            conn.execute(
                f"INSERT INTO {table}(profile_id, position, text) VALUES (?, ?, ?)",
                (profile_id, position, str(value)),
            )
    for table, values_key in (
        ("profile_ecosystem_components", "components"),
        ("profile_ecosystem_guidance", "evaluation_guidance"),
    ):
        values = ecosystem.get(values_key) if isinstance(ecosystem.get(values_key), list) else []
        for position, value in enumerate(values):
            conn.execute(
                f"INSERT INTO {table}(profile_id, position, text) VALUES (?, ?, ?)",
                (profile_id, position, str(value)),
            )


def _load_profile_row(conn: sqlite3.Connection, profile_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM profiles WHERE id = ?", (profile_id,)).fetchone()
    if not row:
        return None
    priorities = conn.execute(
        "SELECT priority_id, name, weight, description FROM profile_priorities WHERE profile_id = ? ORDER BY position, id",
        (profile_id,),
    ).fetchall()
    return {
        "id": row["id"],
        "name": row["name"],
        "owner": row["owner"],
        "version": row["version"],
        "summary": row["summary"],
        "priorities": [
            {
                "id": p["priority_id"],
                "name": p["name"],
                "weight": p["weight"],
                "description": p["description"],
            }
            for p in priorities
        ],
        "constraints": _text_list(conn, "profile_constraints", profile_id),
        "evaluation_guidance": _text_list(conn, "profile_evaluation_guidance", profile_id),
        "ecosystem": {
            "description": row["ecosystem_description"],
            "components": _text_list(conn, "profile_ecosystem_components", profile_id),
            "evaluation_guidance": _text_list(conn, "profile_ecosystem_guidance", profile_id),
        },
        "benefit_horizons": {
            "short": row["horizon_short"],
            "medium": row["horizon_medium"],
            "long": row["horizon_long"],
        },
    }


def _seed_profiles(conn: sqlite3.Connection) -> None:
    if _meta_get(conn, "profiles_initialized") == "1":
        return
    if not _ids(conn):
        _write_profile_rows(conn, _DEFAULTS[DEFAULT_PROFILE_ID], create=True)
    _meta_set(conn, "profiles_initialized", "1")
    ids = _ids(conn)
    active = _meta_get(conn, "active_profile_id")
    if active not in ids:
        _meta_set(conn, "active_profile_id", ids[0] if ids else "")


def ensure_profiles() -> list[str]:
    with _connection() as conn:
        _seed_profiles(conn)
        return _ids(conn)


def list_profile_data() -> list[dict[str, Any]]:
    with _connection() as conn:
        _seed_profiles(conn)
        rows: list[dict[str, Any]] = []
        for profile_id in _ids(conn):
            profile = _load_profile_row(conn, profile_id)
            if profile:
                rows.append(profile)
        return rows


def get_profile_data(profile_id: str) -> dict[str, Any] | None:
    with _connection() as conn:
        _seed_profiles(conn)
        return _load_profile_row(conn, profile_id)


def get_active_profile_id() -> str:
    with _connection() as conn:
        _seed_profiles(conn)
        ids = _ids(conn)
        if not ids:
            if _meta_get(conn, "active_profile_id"):
                _meta_set(conn, "active_profile_id", "")
            return ""
        active = _meta_get(conn, "active_profile_id")
        if active not in ids:
            active = ids[0]
            _meta_set(conn, "active_profile_id", active)
        return active


def set_active_profile_id(profile_id: str) -> str:
    with _connection() as conn:
        _seed_profiles(conn)
        if profile_id not in _ids(conn):
            raise KeyError(profile_id)
        _meta_set(conn, "active_profile_id", profile_id)
        return profile_id


def create_profile_data(profile_id: str, profile: dict[str, Any]) -> dict[str, Any]:
    with _connection() as conn:
        _seed_profiles(conn)
        payload = {**profile, "id": profile_id}
        _write_profile_rows(conn, payload, create=True)
        saved = _load_profile_row(conn, profile_id)
        if not saved:
            raise RuntimeError("Profile could not be created.")
        return saved


def update_profile_data(profile_id: str, profile: dict[str, Any]) -> dict[str, Any]:
    with _connection() as conn:
        _seed_profiles(conn)
        payload = {**profile, "id": profile_id}
        _write_profile_rows(conn, payload, create=False)
        saved = _load_profile_row(conn, profile_id)
        if not saved:
            raise KeyError(profile_id)
        return saved


def delete_profile_data(profile_id: str) -> str:
    with _connection() as conn:
        _seed_profiles(conn)
        ids = _ids(conn)
        if profile_id not in ids:
            raise KeyError(profile_id)
        conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        remaining = _ids(conn)
        active = _meta_get(conn, "active_profile_id")
        if active not in remaining:
            active = remaining[0] if remaining else ""
            _meta_set(conn, "active_profile_id", active)
        return active


def get_settings() -> dict[str, str]:
    with _connection() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        return {str(row["key"]): str(row["value"]) for row in rows}


def save_settings(values: dict[str, Any]) -> None:
    with _connection() as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(key), str(value)),
            )
