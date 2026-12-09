"""Vertical unit-of-work tests for HTTP guards, errors, rate limits, CORS, and static serving."""

import pytest

from backend.store import SessionConflictError, SessionNotFoundError


def test_health_and_config_endpoints(env):
    assert env.client.get("/healthz").json()["status"] == "ok"
    assert env.client.get("/api/health").status_code == 200
    assert env.client.get("/api/config").json()["max_input_chars"] > 0


@pytest.mark.parametrize(
    ("method", "path", "payload", "headers", "expected_status"),
    [
        ("POST", "/api/init", {"coach": "bad"}, {}, 400),
        ("POST", "/api/init", {"persona_json": {"tone": "x"}}, {}, 400),
        ("GET", "/api/status", None, {}, 400),
        ("GET", "/api/status", None, {"X-Session-Id": "missing"}, 404),
    ],
    ids=["invalid_coach", "persona_missing_label", "missing_session_id", "unknown_session"],
)
def test_session_endpoint_validation_errors(env, method, path, payload, headers, expected_status):
    resp = env.client.request(method, path, json=payload, headers=headers)
    assert resp.status_code == expected_status


@pytest.mark.parametrize(
    "body",
    [
        {"text": "hi", "coach": "bad"},
        {"text": "   "},
        {"text": "x" * 11},
    ],
    ids=["invalid_coach", "blank_text", "exceeds_max_chars"],
)
def test_turn_input_validation_returns_400(env, body):
    c = env.make(max_input_chars=10)
    _, h = env.init(c)

    assert c.post("/api/turn", json=body, headers=h).status_code == 400


def test_max_turns_per_session_returns_400(env):
    c = env.make(max_turns_per_session=2)
    _, h = env.init(c)

    statuses = [c.post("/api/turn", json={"text": t}, headers=h).status_code for t in ("一", "二", "三")]
    assert statuses == [200, 200, 400]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/persona", {"text": "阿明"}),
        ("/api/turn", {"text": "你好"}),
        ("/api/hint", {}),
        ("/api/debrief", {}),
    ],
    ids=["persona", "turn", "hint", "debrief"],
)
def test_llm_outage_returns_503_across_endpoints(env, path, body):
    _, h = env.init()
    env.llm.error = RuntimeError("upstream down")

    assert env.client.post(path, json=body, headers=h).status_code == 503


def test_rate_limit_and_daily_budget_circuit_breaker(env):
    c = env.make(rate_limit_per_min=2, daily_budget_hkd=0.05)
    _, h1 = env.init(c, user="u1")

    assert [c.post("/api/turn", json={"text": t}, headers=h1).status_code for t in ("一", "二", "三")] == [
        200,
        200,
        429,
    ]

    env.store.add_daily_usage(cost_hkd=0.06)
    _, h2 = env.init(c, user="u2")
    assert c.post("/api/turn", json={"text": "一"}, headers=h2).status_code == 503


@pytest.mark.parametrize("body", [{"hint": True}, {"text": "你好"}], ids=["hint_turn", "normal_turn"])
def test_concurrent_session_update_returns_409(env, monkeypatch, body):
    sid, h = env.init()
    with pytest.raises(SessionNotFoundError):
        env.store.update("missing", log={"kind": "x"})
    with pytest.raises(SessionConflictError):
        env.store.update(sid, expected_version=99, log={"kind": "stale"})

    monkeypatch.setattr(
        env.store,
        "update",
        lambda *a, **kw: (_ for _ in ()).throw(SessionConflictError("race")),
    )
    assert env.client.post("/api/turn", json=body, headers=h).status_code == 409


def test_cors_preflight_allows_github_pages_origin(env):
    c = env.make(serve_static=True)
    resp = c.options(
        "/api/init",
        headers={
            "Origin": "https://kenhung.github.io",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type,X-Session-Id,X-User-Id",
        },
    )

    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "https://kenhung.github.io"


@pytest.mark.parametrize(
    ("path", "expected_status"),
    [
        ("/", 200),
        ("/roleplay.html", 200),
        ("/css/common.css", 200),
        ("/js/roleplay.js", 200),
        ("/data/premises.json", 200),
        ("/decks/manifest.json", 200),
        ("/.git/config", 404),
        ("/backend/app.py", 404),
        ("/Dockerfile", 404),
    ],
)
def test_static_serving_exposes_only_web_directory(env, path, expected_status):
    c = env.make(serve_static=True)
    assert c.get(path).status_code == expected_status
