from __future__ import annotations

from pathlib import Path

from src.llm import OpenRouterClient, UsageRecord


def _fake_request(client: OpenRouterClient):
    def fake(task, shape):
        client.usage.append(
            UsageRecord(
                task=task,
                model=shape["model"],
                provider="test-provider",
                prompt_tokens=120,
                completion_tokens=30,
                cost_usd=0.00123,
                cached=False,
                latency_seconds=0.2,
            )
        )
        return '{"ideas": [{"title": "x"}]}', {"model": shape["model"]}, 0.2

    return fake


def test_llm_cache_preserves_original_cost_and_tokens(tmp_path: Path):
    client = OpenRouterClient("test-key", tmp_path, budget_usd=1.0)
    client._request = _fake_request(client)  # type: ignore[method-assign]
    kwargs = dict(
        task="extraction S01",
        model="model/test",
        system="system",
        user="user",
        temperature=0.1,
        max_tokens=100,
        reasoning_effort="none",
    )

    first = client.chat_json(**kwargs)
    second = client.chat_json(**kwargs)

    assert first == second == {"ideas": [{"title": "x"}]}
    assert len(client.usage) == 2
    assert client.usage[0].cached is False
    assert client.usage[1].cached is True
    assert client.usage[1].prompt_tokens == 120
    assert client.usage[1].completion_tokens == 30
    assert client.usage[1].cost_usd == 0.0
    assert client.usage[1].original_cost_usd == 0.00123
    assert client.total_cost == 0.00123


def test_llm_cache_key_changes_with_prompt_or_reasoning(tmp_path: Path):
    client = OpenRouterClient("test-key", tmp_path, budget_usd=1.0)
    client._request = _fake_request(client)  # type: ignore[method-assign]
    base = dict(
        task="t",
        model="m",
        system="s",
        user="u",
        temperature=0.1,
        max_tokens=100,
        reasoning_effort="none",
    )
    client.chat_json(**base)
    client.chat_json(**{**base, "user": "other"})
    client.chat_json(**{**base, "reasoning_effort": "low"})
    assert [record.cached for record in client.usage] == [False, False, False]
