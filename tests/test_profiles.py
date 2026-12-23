from __future__ import annotations

import json

import pytest

from src import config as config_module
from src import database
from src import server
from src.config import ConfigError
from src.inbox import InboxStore


@pytest.fixture()
def isolated_profiles(tmp_path, monkeypatch):
    db_path = tmp_path / "data" / "autonomous.db"
    monkeypatch.setattr(database, "DATABASE_PATH", db_path)
    monkeypatch.setattr(database, "DATA_DIR", db_path.parent)
    monkeypatch.setattr(config_module, "DATABASE_PATH", db_path)
    monkeypatch.setattr(config_module, "DATA_DIR", db_path.parent)
    return db_path


def test_profile_store_seeds_sample_and_switches(isolated_profiles):
    ids = config_module.ensure_profiles()
    assert ids == ["sample"]
    assert config_module.get_active_profile_id() == "sample"

    rows = config_module.list_profiles()
    assert len(rows) == 1
    assert rows[0]["id"] == "sample"
    assert rows[0]["is_active"] is True
    assert rows[0]["is_complete"] is True

    sample = config_module.load_profile()
    assert sample["id"] == "sample"
    assert sample["priorities"]

    with pytest.raises(ConfigError):
        config_module.set_active_profile("missing")


def test_profile_crud_endpoints_and_empty_state(isolated_profiles, tmp_path, monkeypatch):
    monkeypatch.setattr(server, "LIBRARY_DIR", tmp_path / "library")
    initial = server.api_profiles_get()
    assert initial["active_id"] == "sample"

    created = server.api_profiles_create({"name": "Research Lab"})
    assert created["profile"]["id"] == "research_lab"
    assert created["profile"]["name"] == "Research Lab"
    assert created["active_id"] == "research_lab"
    assert [row["id"] for row in created["profiles"]] == ["sample", "research_lab"]

    updated_payload = dict(created["profile"])
    updated_payload["name"] = "Lab Notes"
    updated_payload["summary"] = "External research."
    updated = server.api_profile_update("research_lab", updated_payload)
    assert updated["profile"]["name"] == "Lab Notes"
    assert updated["profile"]["summary"] == "External research."

    activated = server.api_profile_activate("sample")
    assert activated["active_id"] == "sample"
    assert activated["profile"]["id"] == "sample"

    duplicated = server.api_profiles_create({"name": "Lab copy", "copy_from": "research_lab"})
    assert duplicated["active_id"] == "lab_copy"
    assert duplicated["profile"]["priorities"] == config_module.load_profile(profile_id="research_lab")["priorities"]

    deleted = server.api_profiles_delete("lab_copy")
    assert deleted["deleted"] == "lab_copy"
    assert deleted["active_id"] == "sample"

    server.api_profiles_delete("research_lab")
    assert [row["id"] for row in server.api_profiles_get()["profiles"]] == ["sample"]

    # The last profile can also be deleted so the panel works with no profiles.
    empty = server.api_profiles_delete("sample")
    assert empty["profile"] is None
    assert empty["profiles"] == []
    assert empty["active_id"] == ""
    assert config_module.ensure_profiles() == []
    assert config_module.get_active_profile_id() == ""

    overview = server.api_overview()
    assert overview["profile"] is None
    assert overview["profiles"] == []
    assert overview["reports"] == []
    assert server.api_reports() == {"reports": []}
    assert server.api_memory()["stats"]["reports"] == 0

    created_again = server.api_profiles_create({"name": "Fresh start"})
    assert created_again["active_id"] == "fresh_start"
    assert created_again["profile"]["name"] == "Fresh start"


def test_analyze_api_passes_selected_profile_to_job(isolated_profiles, monkeypatch):
    captured = {}

    def fake_create(kind, urls, options):
        captured.update({"kind": kind, "urls": urls, "options": options})
        return {"id": "job_test", "kind": kind, "options": options}

    monkeypatch.setattr(server, "_key_configured", lambda: True)
    monkeypatch.setattr(server.jobs, "create", fake_create)

    created = server.api_profiles_create({"name": "Research Lab", "copy_from": "sample"})
    profile_id = created["profile"]["id"]
    result = server.api_analyze(
        server.AnalyzeIn(
            urls=["https://www.youtube.com/watch?v=abcdefghijk"],
            profile_id=profile_id,
        )
    )
    assert result["id"] == "job_test"
    assert captured["kind"] == "analyze"
    assert captured["options"]["profile_id"] == profile_id
    assert captured["options"]["profile_name"] == "Research Lab"


def test_reports_and_memory_are_scoped_to_active_profile(isolated_profiles, tmp_path, monkeypatch):
    from fastapi import HTTPException

    server.api_profiles_create({"name": "Research Lab", "copy_from": "sample"})
    library = tmp_path / "library"
    for folder, profile_id, title in (
        ("sample-video__aaaaaaaaaaa", "sample", "Sample video"),
        ("lab-video__bbbbbbbbbbb", "research_lab", "Lab video"),
    ):
        directory = library / folder
        directory.mkdir(parents=True)
        bundle = {
            "video": {
                "video_id": folder.rsplit("__", 1)[1],
                "title": title,
                "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
                "duration": 10,
                "duration_fmt": "00:10",
            },
            "evaluation": {
                "ideas": [
                    {
                        "id": "I01",
                        "title": f"{title} idea",
                        "summary": "Walk-forward validation with rolling windows",
                        "type": "other",
                        "recommended_action": "watch",
                    }
                ]
            },
            "profile": {"id": profile_id, "name": title, "version": "1.0", "owner": title},
        }
        (directory / "report.json").write_text(json.dumps(bundle), encoding="utf-8")
    monkeypatch.setattr(server, "LIBRARY_DIR", library)

    config_module.set_active_profile("sample")
    assert [row["profile_id"] for row in server.api_reports()["reports"]] == ["sample"]
    assert server.api_memory()["stats"]["reports"] == 1
    assert server.api_report_detail("sample-video__aaaaaaaaaaa")["report"]["profile"]["id"] == "sample"
    with pytest.raises(HTTPException):
        server.api_report_detail("lab-video__bbbbbbbbbbb")

    config_module.set_active_profile("research_lab")
    assert [row["profile_id"] for row in server.api_reports()["reports"]] == ["research_lab"]
    assert server.api_memory()["stats"]["reports"] == 1
    with pytest.raises(HTTPException):
        server.api_report_detail("sample-video__aaaaaaaaaaa")


def _write_minimal_report(library, folder, profile_id, title):
    directory = library / folder
    directory.mkdir(parents=True)
    bundle = {
        "video": {
            "video_id": folder.rsplit("__", 1)[1],
            "title": title,
            "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
            "duration": 10,
            "duration_fmt": "00:10",
        },
        "evaluation": {"ideas": []},
        "profile": {"id": profile_id, "name": title, "version": "1.0", "owner": title},
    }
    (directory / "report.json").write_text(json.dumps(bundle), encoding="utf-8")


def test_deleting_profile_removes_only_its_reports(isolated_profiles, tmp_path, monkeypatch):
    server.api_profiles_create({"name": "Research Lab", "copy_from": "sample"})
    library = tmp_path / "library"
    _write_minimal_report(library, "sample-video__aaaaaaaaaaa", "sample", "Sample")
    _write_minimal_report(library, "lab-video__bbbbbbbbbbb", "research_lab", "Lab")
    monkeypatch.setattr(server, "LIBRARY_DIR", library)

    deleted = server.api_profiles_delete("sample")
    assert deleted["deleted_reports"] == 1
    assert not (library / "sample-video__aaaaaaaaaaa").exists()
    assert (library / "lab-video__bbbbbbbbbbb").exists()
    assert deleted["active_id"] == "research_lab"

    deleted_lab = server.api_profiles_delete("research_lab")
    assert deleted_lab["deleted_reports"] == 1
    assert not (library / "lab-video__bbbbbbbbbbb").exists()
    assert deleted_lab["active_id"] == ""


def test_analyze_blocks_incomplete_profile(isolated_profiles, monkeypatch):
    from fastapi import HTTPException

    captured = {}

    def fake_create(kind, urls, options):
        captured.update({"kind": kind, "options": options})
        return {"id": "job_test", "kind": kind, "options": options}

    monkeypatch.setattr(server, "_key_configured", lambda: True)
    monkeypatch.setattr(server.jobs, "create", fake_create)

    draft = server.api_profiles_create({"name": "Draft profile"})
    draft_id = draft["profile"]["id"]
    with pytest.raises(HTTPException) as exc:
        server.api_analyze(
            server.AnalyzeIn(
                urls=["https://www.youtube.com/watch?v=abcdefghijk"],
                profile_id=draft_id,
            )
        )
    assert exc.value.status_code == 400
    assert "not configured yet" in exc.value.detail
    assert "constraint" in exc.value.detail
    assert "ecosystem" in exc.value.detail

    complete_payload = dict(draft["profile"])
    complete_payload["constraints"] = ["Low cost."]
    complete_payload["ecosystem"] = {
        "description": "Research ecosystem.",
        "components": ["Notebook"],
        "evaluation_guidance": [],
    }
    complete_payload["benefit_horizons"] = {
        "short": "Weeks.",
        "medium": "Months.",
        "long": "Long term.",
    }
    complete_payload["evaluation_guidance"] = ["Judge benefit separately from effort."]
    updated = server.api_profile_update(draft_id, complete_payload)
    assert updated["is_complete"] is True
    assert updated["issues"] == []

    result = server.api_analyze(
        server.AnalyzeIn(
            urls=["https://www.youtube.com/watch?v=abcdefghijk"],
            profile_id=draft_id,
        )
    )
    assert result["id"] == "job_test"
    assert captured["options"]["profile_id"] == draft_id


def test_config_and_openrouter_key_use_local_storage(isolated_profiles, tmp_path, monkeypatch):
    saved = config_module.save_config({"max_cost_usd_per_video": 0.12, "visual_analysis_default": False})
    assert saved.max_cost_usd_per_video == 0.12
    loaded = config_module.load_config()
    assert loaded.max_cost_usd_per_video == 0.12
    assert loaded.visual_analysis_default is False

    env_path = tmp_path / "data" / ".env"
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("OTHER_SETTING=keep-me\nOPENROUTER_API_KEY=old-placeholder\n", encoding="utf-8")
    monkeypatch.setattr(config_module, "PROJECT_DIR", tmp_path)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    config_module.save_openrouter_key("  test-local-key  ")
    env_text = env_path.read_text(encoding="utf-8")
    assert "OTHER_SETTING=keep-me" in env_text
    assert env_text.count("OPENROUTER_API_KEY=") == 1
    assert config_module.load_openrouter_key() == "test-local-key"
    config_module.save_openrouter_key("replacement-key")
    assert config_module.load_openrouter_key() == "replacement-key"
    assert env_path.read_text(encoding="utf-8").count("OPENROUTER_API_KEY=") == 1


def test_inbox_store_keeps_profile_per_item(tmp_path):
    store = InboxStore(tmp_path / "inbox.json")
    added = store.add(
        [
            {
                "url": "https://www.youtube.com/watch?v=abcdefghijk",
                "video_id": "abcdefghijk",
                "profile_id": "research_lab",
                "profile_name": "Research Lab",
            }
        ]
    )
    assert added[0]["profile_id"] == "research_lab"
    assert added[0]["profile_name"] == "Research Lab"
    reloaded = InboxStore(tmp_path / "inbox.json").list()
    assert reloaded["items"][0]["profile_id"] == "research_lab"
