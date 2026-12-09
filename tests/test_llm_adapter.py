"""Unit-of-work tests for the external LLM adapter boundary (Gemini/Vertex/agy)."""

import json
from types import SimpleNamespace

import pytest

from backend.config import Settings, estimate_cost_hkd
from backend.llm import LLMClient, _parse_json


@pytest.mark.parametrize(
    ("model", "in_tok", "out_tok", "expected_hkd"),
    [
        ("gemini-3-flash-preview", 1_000_000, 1_000_000, 3.5 * 7.8),
        ("unknown-model", 1_000_000, 1_000_000, 3.5 * 7.8),
        ("gemini-3.1-pro", 1_000_000, 0, 2.0 * 7.8),
    ],
    ids=["flash", "default_fallback", "pro"],
)
def test_estimate_cost_hkd_pricing(model, in_tok, out_tok, expected_hkd):
    assert estimate_cost_hkd(model, in_tok, out_tok) == pytest.approx(expected_hkd)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"ok": true}', {"ok": True}),
        ("```json\n{\"ok\": 1}\n```", {"ok": 1}),
    ],
    ids=["raw_json", "fenced_json"],
)
def test_parse_json_handles_raw_and_markdown_fences(raw, expected):
    assert _parse_json(raw) == expected


@pytest.mark.parametrize(
    ("settings_kw", "expected_label"),
    [
        ({"llm_provider": "vertex", "llm_model": "gemini-3-flash"}, "vertex · gemini-3-flash"),
        ({"llm_provider": "agy", "agy_model": "g4"}, "agy · g4"),
        ({"llm_provider": "agy", "agy_model": ""}, "agy"),
    ],
    ids=["vertex", "agy_with_model", "agy_default"],
)
def test_model_label_formatting(settings_kw, expected_label):
    assert LLMClient(Settings(**settings_kw)).model_label() == expected_label


def test_generate_json_retries_bad_json_meters_tokens_and_rejects_empty():
    usage = SimpleNamespace(
        prompt_token_count=200, candidates_token_count=50, thoughts_token_count=30
    )
    replies = iter(
        [
            SimpleNamespace(text="{bad", usage_metadata=usage),
            SimpleNamespace(text='{"listener": "好呀"}', usage_metadata=usage),
        ]
    )
    llm = LLMClient(
        Settings(llm_provider="vertex", llm_model="gemini-3-flash", llm_thinking_level="LOW")
    )
    llm._client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **_: next(replies)))

    res = llm.generate_json("sys", "usr", {"type": "object"})
    assert res.data == {"listener": "好呀"}
    assert res.input_tokens == 200 and res.output_tokens == 80
    assert res.estimated_cost_hkd > 0

    llm._client = SimpleNamespace(
        models=SimpleNamespace(generate_content=lambda **_: SimpleNamespace(text="", usage_metadata=None))
    )
    with pytest.raises(RuntimeError, match="Empty response"):
        llm.generate_json("sys", "usr", {"type": "object"})


@pytest.mark.parametrize(
    ("provider", "match"),
    [("gemini", "GEMINI_API_KEY"), ("bogus", "Unsupported LLM_PROVIDER")],
)
def test_invalid_provider_configuration_raises(monkeypatch, provider, match):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with pytest.raises(RuntimeError, match=match):
        LLMClient(Settings(llm_provider=provider))._genai()


def test_agy_subprocess_success_and_error_paths(monkeypatch):
    agy = LLMClient(Settings(llm_provider="agy", agy_model="g4"))

    monkeypatch.setattr("shutil.which", lambda _: None)
    with pytest.raises(RuntimeError, match="agy CLI not found"):
        agy.generate_json("sys", "usr", {"type": "object"})

    monkeypatch.setattr("shutil.which", lambda _: "/usr/bin/agy")
    monkeypatch.setattr(
        "subprocess.run",
        lambda *a, **kw: SimpleNamespace(stdout=json.dumps({"structured_output": {"x": 1}}), stderr=""),
    )
    assert agy.generate_json("sys", "usr", {"type": "object"}).data == {"x": 1}

    monkeypatch.setattr(
        "subprocess.run", lambda *a, **kw: SimpleNamespace(stdout="bad", stderr="boom")
    )
    with pytest.raises(RuntimeError, match="agy failed"):
        agy.generate_json("sys", "usr", {"type": "object"})
