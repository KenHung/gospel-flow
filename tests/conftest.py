"""Shared pytest fixtures and helpers for vertical unit-of-work tests."""

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.llm import LLMResult
from backend.store import MemoryStore


def turn_reply(**overrides: Any) -> dict[str, Any]:
    return {
        "listener": "我覺得自己都算好人呀。",
        "listener_pushback": False,
        "flip": [],
        "unflip": [],
        "progress": True,
        "mismatch": False,
        "drift": False,
        "stage_attempt": None,
        "testing": None,
        "t3": False,
        **overrides,
    }


class FakeLLM:
    def __init__(self):
        self.responses: list[dict[str, Any]] = []
        self.calls: list[dict[str, Any]] = []
        self.error: Exception | None = None

    def model_label(self) -> str:
        return "fake · test-model"

    def generate_json(
        self, sys_prompt: str, user_prompt: str, schema: dict[str, Any]
    ) -> LLMResult:
        self.calls.append({"sys": sys_prompt, "user": user_prompt, "schema": schema})
        if self.error is not None:
            raise self.error
        props = schema.get("properties", {})
        if self.responses:
            data = self.responses.pop(0)
        elif "diagnosis" in props:
            data = {
                "diagnosis": "先問 Q2。",
                "options": [
                    {"ref": "Q2", "why": "了解標準", "say": "你覺得自己算唔算好人？"}
                ],
            }
        elif "best_analogies" in props:
            data = {
                "best_analogies": "清晰。",
                "guardrail_notes": "按步推進。",
                "real_life_tip": "問短問題。",
            }
        elif "premises" in props:
            data = {
                "label": "阿玲",
                "premises": ["P0"],
                "tone": "溫和",
                "difficulty": "normal",
                "objections": [],
                "notes": "簡短",
            }
        elif list(props) == ["listener"]:
            data = {"listener": "我都係講緊平時做人咋。"}
        else:
            data = turn_reply()
        return LLMResult(data, "fake-model", 100, 40, 120, 0.001)


@pytest.fixture
def env():
    store, llm = MemoryStore(), FakeLLM()

    def make(**overrides: Any) -> TestClient:
        cfg = Settings(store_backend="memory", **overrides)
        return TestClient(create_app(cfg, store, llm))

    def init_session(
        client: TestClient | None = None, user: str = "u1", **payload: Any
    ) -> tuple[str, dict[str, str]]:
        target = client or default_client
        resp = target.post("/api/init", json=payload, headers={"X-User-Id": user})
        assert resp.status_code == 200
        sid = resp.json()["session_id"]
        return sid, {"X-User-Id": user, "X-Session-Id": sid}

    default_client = make()
    return SimpleNamespace(
        store=store,
        llm=llm,
        make=make,
        client=default_client,
        init=init_session,
    )
