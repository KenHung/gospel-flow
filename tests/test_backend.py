"""Unit and integration tests for the multi-user NeedGod FastAPI backend."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import Settings
from backend.llm import LLMResult
from backend.store import MemoryStore


class FakeLLM:
    def __init__(self, responses: list[dict[str, Any]] | None = None):
        self.responses = list(responses or [])
        self.calls: list[dict[str, Any]] = []

    def model_label(self) -> str:
        return "fake · test-model"

    def generate_json(
        self,
        sys_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        *,
        temperature: float | None = None,
    ) -> LLMResult:
        self.calls.append({"sys": sys_prompt, "user": user_prompt, "schema": schema})
        if self.responses:
            data = self.responses.pop(0)
        elif "diagnosis" in schema.get("properties", {}):
            data = {
                "diagnosis": "對方未承認自己有罪，建議先問 Q2。",
                "options": [
                    {"ref": "Q2", "why": "了解好人標準", "say": "你覺得自己算唔算好人？"}
                ],
            }
        elif "best_analogies" in schema.get("properties", {}):
            data = {
                "best_analogies": "提問清晰自然。",
                "guardrail_notes": "全程按步驟推進。",
                "real_life_tip": "每次問一條短問題。",
            }
        elif "premises" in schema.get("properties", {}):
            data = {
                "label": "阿玲（佛教徒，語氣溫和）",
                "premises": ["P0"],
                "tone": "溫和",
                "difficulty": "normal",
                "objections": [],
                "notes": "講嘢簡短",
            }
        else:
            data = {
                "listener": "我覺得自己都算好人呀。",
                "flip": [],
                "unflip": [],
                "progress": True,
                "mismatch": False,
                "drift": False,
                "stage_attempt": None,
                "testing": None,
                "t3": False,
            }
        return LLMResult(
            data=data,
            model="fake-model",
            input_tokens=100,
            output_tokens=40,
            latency_ms=120,
            estimated_cost_hkd=0.001,
        )


def _make_client(**setting_overrides) -> tuple[TestClient, MemoryStore, FakeLLM]:
    cfg = Settings(store_backend="memory", **setting_overrides)
    store = MemoryStore()
    llm = FakeLLM()
    app = create_app(settings=cfg, store=store, llm_client=llm)
    return TestClient(app), store, llm


def test_multi_user_state_isolation_and_chat_logging():
    client, store, llm = _make_client()

    r_a = client.post(
        "/api/init",
        json={"persona": "moralist", "coach": "auto"},
        headers={"X-User-Id": "user-a"},
    )
    assert r_a.status_code == 200
    sid_a = r_a.json()["session_id"]

    r_b = client.post(
        "/api/init",
        json={"persona": "atheist", "coach": "on"},
        headers={"X-User-Id": "user-b"},
    )
    assert r_b.status_code == 200
    sid_b = r_b.json()["session_id"]
    assert sid_a != sid_b

    # User A flips P1a
    llm.responses.append(
        {
            "listener": "係喎，咁睇我真係有罪。",
            "flip": ["P1a"],
            "unflip": [],
            "progress": True,
            "mismatch": False,
            "drift": False,
            "stage_attempt": None,
            "testing": None,
            "t3": False,
        }
    )
    t_a = client.post(
        "/api/turn",
        json={"text": "如果神根據呢啲嘢審判我哋，你覺得自己會有罪定無罪？"},
        headers={"X-User-Id": "user-a", "X-Session-Id": sid_a},
    )
    assert t_a.status_code == 200
    assert t_a.json()["premises"]["P1a"] is True

    # User B remains completely unaffected
    st_b = client.get("/api/status", headers={"X-Session-Id": sid_b})
    assert st_b.status_code == 200
    assert st_b.json()["persona"] == "atheist"
    assert st_b.json()["premises"]["P0"] is False
    assert st_b.json()["premises"]["P1a"] is False
    assert len(st_b.json()["history"]) == 2

    # User A status has restored chat history (opener + turn)
    st_a = client.get("/api/status", headers={"X-Session-Id": sid_a})
    assert st_a.status_code == 200
    assert len(st_a.json()["history"]) == 4

    # Request hint & debrief for User A and verify audit logs
    h_a = client.post(
        "/api/hint", json={}, headers={"X-User-Id": "user-a", "X-Session-Id": sid_a}
    )
    assert h_a.status_code == 200
    d_a = client.post(
        "/api/debrief", json={}, headers={"X-User-Id": "user-a", "X-Session-Id": sid_a}
    )
    assert d_a.status_code == 200

    msgs = store.messages(sid_a)
    assert [m["kind"] for m in msgs] == ["opener", "turn", "hint", "debrief"]
    assert msgs[1]["newly_flipped"] == ["P1a"]
    assert msgs[1]["input_tokens"] == 100

    # /api/sessions scopes per user
    sess_a = client.get("/api/sessions", headers={"X-User-Id": "user-a"}).json()
    assert len(sess_a["sessions"]) == 1
    assert sess_a["sessions"][0]["session_id"] == sid_a
    assert sess_a["sessions"][0]["status"] == "completed"


def test_cors_github_pages_and_static_security():
    client, _, _ = _make_client(serve_static=True)
    pre = client.options(
        "/api/init",
        headers={
            "Origin": "https://kenhung.github.io",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type,X-Session-Id,X-User-Id",
        },
    )
    assert pre.status_code == 200
    assert pre.headers.get("access-control-allow-origin") == "https://kenhung.github.io"

    # Public static assets under web/ work, internal files blocked
    assert client.get("/").status_code == 200
    assert client.get("/roleplay.html").status_code == 200
    assert client.get("/css/common.css").status_code == 200
    assert client.get("/js/roleplay.js").status_code == 200
    assert client.get("/data/premises.json").status_code == 200
    assert client.get("/decks/manifest.json").status_code == 200
    assert client.get("/.git/config").status_code == 404
    assert client.get("/backend/app.py").status_code == 404
    assert client.get("/Dockerfile").status_code == 404


def test_rate_limit_and_daily_budget_circuit_breaker():
    client, store, _ = _make_client(rate_limit_per_min=2, daily_budget_hkd=0.05)
    sid = client.post("/api/init", json={}, headers={"X-User-Id": "u1"}).json()[
        "session_id"
    ]
    assert (
        client.post(
            "/api/turn",
            json={"text": "你覺得自己算唔算好人？"},
            headers={"X-User-Id": "u1", "X-Session-Id": sid},
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/turn",
            json={"text": "你有冇講過大話？"},
            headers={"X-User-Id": "u1", "X-Session-Id": sid},
        ).status_code
        == 200
    )
    # 3rd call in same minute blocked by rate limiter
    assert (
        client.post(
            "/api/turn",
            json={"text": "你有冇講過粗口？"},
            headers={"X-User-Id": "u1", "X-Session-Id": sid},
        ).status_code
        == 429
    )

    # Exceed daily budget -> 503 even for a new user
    store.add_daily_usage(cost_hkd=0.06)
    sid2 = client.post("/api/init", json={}, headers={"X-User-Id": "u2"}).json()[
        "session_id"
    ]
    r_budget = client.post(
        "/api/turn",
        json={"text": "你覺得自己算唔算好人？"},
        headers={"X-User-Id": "u2", "X-Session-Id": sid2},
    )
    assert r_budget.status_code == 503


def test_turn_prompt_and_schema_have_no_script_or_q14_leaks():
    """Turn call must not leak Q1-Q34 script, rebuttals, or Q14 '5 sins' spoilers into prompt or schema."""
    client, _, llm = _make_client()
    r = client.post(
        "/api/init",
        json={
            "persona_json": {
                "label": "阿明（覺得自己係好人）",
                "premises": ["P0"],
                "tone": "平和",
                "difficulty": "normal",
                "objections": ["神會饒恕所有人", "聽日犯 5 罪話落地獄", "不明白恩典"],
            },
            "coach": "auto",
        },
        headers={"X-User-Id": "u-leak"},
    )
    assert r.status_code == 200
    sid = r.json()["session_id"]

    t = client.post(
        "/api/turn",
        json={"text": "你覺得自己算唔算好人？"},
        headers={"X-User-Id": "u-leak", "X-Session-Id": sid},
    )
    assert t.status_code == 200
    assert t.json()["stuck_turns"] == 0
    assert t.json()["show_coaching"] is False

    turn_call = llm.calls[-1]
    sys_prompt = turn_call["sys"]
    schema_str = str(turn_call["schema"])
    assert "Questions:" not in sys_prompt
    assert "Objections:" not in sys_prompt
    assert "聽日犯" not in sys_prompt
    assert "5 件罪" not in sys_prompt and "5件罪" not in sys_prompt
    assert "不明白恩典" not in sys_prompt  # Gospel-stage objection filtered before T1
    assert "神會饒恕所有人" in sys_prompt  # Law-stage objection kept when P1b is unheld
    assert "asked" not in turn_call["schema"]["properties"]
    assert "objection" not in turn_call["schema"]["properties"]
    assert "聽日犯" not in schema_str

    # Hint call SHOULD receive focus questions and rebuttals
    h = client.post(
        "/api/hint",
        json={},
        headers={"X-User-Id": "u-leak", "X-Session-Id": sid},
    )
    assert h.status_code == 200
    hint_sys = llm.calls[-1]["sys"]
    assert "Focus questions (ordered):" in hint_sys
    assert "Rebuttals:" in hint_sys
