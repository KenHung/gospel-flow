"""Vertical unit-of-work tests for end-to-end roleplay conversation flows."""

import pytest

from backend import engine as eng
from backend import state as ss
from tests.conftest import turn_reply

ALL_OBJECTIONS = [
    "神會饒恕所有人",
    "聽日犯 5 罪話落地獄",
    "不明白恩典",
    "確據少於 100%",
    "做好人動機",
]


def test_session_lifecycle_multi_user_isolation_and_audit_log(env):
    sid_a, ha = env.init(user="user-a", persona="moralist", coach="auto")
    sid_b, hb = env.init(user="user-b", persona="atheist", coach="on")
    assert sid_a != sid_b

    env.llm.responses.append(turn_reply(listener="係喎，我有罪。", flip=["P1a"]))
    assert env.client.post("/api/turn", json={"hint": True}, headers=ha).json()["listener"] is None
    turn_a = env.client.post("/api/turn", json={"text": "審判會有罪定無罪？"}, headers=ha)

    assert turn_a.status_code == 200
    assert turn_a.json()["premises"]["P1a"] is True

    status_b = env.client.get("/api/status", headers=hb).json()
    assert status_b["persona"] == "atheist"
    assert status_b["premises"]["P0"] is False
    assert len(status_b["history"]) == 2
    assert len(env.client.get("/api/status", headers=ha).json()["history"]) == 4

    assert env.client.post("/api/hint", json={}, headers=ha).status_code == 200
    debrief = env.client.post("/api/debrief", json={}, headers=ha)
    assert {"best_analogies", "guardrail_notes", "real_life_tip"} <= set(debrief.json())
    assert [m["kind"] for m in env.store.messages(sid_a)] == [
        "opener",
        "hint_request",
        "turn",
        "hint",
        "debrief",
    ]

    sessions = env.client.get("/api/sessions", headers={"X-User-Id": "user-a"}).json()["sessions"]
    assert len(sessions) == 1
    assert sessions[0]["session_id"] == sid_a
    assert sessions[0]["status"] == "completed"


@pytest.mark.parametrize(
    ("llm_reply", "extra_body", "expected_reason", "expect_guardrail"),
    [
        (turn_reply(flip=["P2a"]), {}, "guardrail_stage1_to_2", "stage1_to_2"),
        (turn_reply(mismatch=True, progress=False), {}, "mismatch", None),
        (turn_reply(drift=True), {}, "drift", None),
        (turn_reply(flip=["P2a"]), {"coach": "off"}, None, "stage1_to_2"),
    ],
    ids=["law_to_gospel_guardrail", "mismatch", "monologue_drift", "coach_off_suppresses"],
)
def test_turn_coaching_triggers_and_modes(
    env, llm_reply, extra_body, expected_reason, expect_guardrail
):
    _, headers = env.init(persona="moralist", coach="auto")
    env.llm.responses.append(llm_reply)

    out = env.client.post("/api/turn", json={"text": "測試對話", **extra_body}, headers=headers).json()

    assert out["guardrail"] == expect_guardrail
    assert out["premises"]["P2a"] is False
    if expected_reason is None:
        assert out["coaching"] is None
    else:
        assert out["coaching"]["reason"] == expected_reason


@pytest.mark.parametrize(
    ("initial", "flips", "expected_flipped"),
    [
        (["P0"], ["P1a", "P1d"], ["P1a"]),
        (["P0", "P1a"], ["P1d"], []),
        (["P0", "P1a", "P1b"], ["P1c", "P1d"], ["P1c"]),
    ],
    ids=["before_p1a", "after_p1a_only", "same_turn_as_p1c"],
)
def test_p1d_cannot_flip_before_p1a_p1b_p1c_are_established(
    env, initial, flips, expected_flipped
):
    _, headers = env.init(persona_json={"label": "阿明", "premises": initial})
    env.llm.responses.append(turn_reply(flip=flips))

    out = env.client.post("/api/turn", json={"text": "法庭比喻"}, headers=headers).json()

    assert out["newly_flipped"] == expected_flipped
    assert out["premises"]["P1d"] is False
    assert out["conclusions"]["T1"] is False


def test_deriving_t1_renders_sparkle_without_glitched_lock(env):
    _, headers = env.init(
        persona_json={"label": "阿明", "premises": ["P0", "P1a", "P1b", "P1c"]}
    )
    env.llm.responses.append(turn_reply(flip=["P1d"]))

    out = env.client.post("/api/turn", json={"text": "法庭比喻"}, headers=headers).json()

    assert out["newly_flipped"] == ["P1d"]
    assert out["newly_derived"] == ["T1"]
    assert "✨✅應下地獄" in out["progress_block"]
    assert "✨🔒" not in out["progress_block"]


def test_christian_skip_path_dual_gate_loop_and_t3_debrief(env):
    _, h = env.init(persona="christian", coach="on")
    status = env.client.get("/api/status", headers=h).json()
    stage_lines = status["progress_block"].strip("`").strip().splitlines()[1:]
    assert len(stage_lines) == 3
    assert "已跳過" in stage_lines[0] and "已跳過" in stage_lines[1]

    # Stage 4 blocked before Testing passes
    env.llm.responses.append(turn_reply(t3=True))
    assert env.client.post("/api/turn", json={"text": "點解做好人？"}, headers=h).json()["guardrail"] == "stage3_to_4"

    # Q17 alone stays pending; loop + unflip expands skipped Gospel and resets Q17
    env.llm.responses.append(turn_reply(testing="q17_ok"))
    assert env.client.post("/api/turn", json={"text": "Q17"}, headers=h).json()["progress_block"].count("待檢驗") == 1

    env.llm.responses.append(turn_reply(unflip=["P2c"], testing="loop"))
    looped = env.client.post("/api/turn", json={"text": "Q19 唔肯定"}, headers=h).json()
    assert looped["testing"] == "loop"
    assert "已跳過" not in looped["progress_block"].splitlines()[2]

    # Re-confirming P2c + Q19 alone does not pass until Q17 is also re-passed
    env.llm.responses.append(turn_reply(flip=["P2c"]))
    env.client.post("/api/turn", json={"text": "重溫福音"}, headers=h)
    env.llm.responses.append(turn_reply(testing="q19_ok"))
    assert "通過檢驗" not in env.client.post("/api/turn", json={"text": "Q19"}, headers=h).json()["progress_block"]

    env.llm.responses.append(turn_reply(testing="q17_ok"))
    assert "通過檢驗" in env.client.post("/api/turn", json={"text": "Q17"}, headers=h).json()["progress_block"]

    # Stage 4 T3 unlocks debrief
    env.llm.responses.append(turn_reply(t3=True))
    t3 = env.client.post("/api/turn", json={"text": "消防員比喻"}, headers=h).json()
    assert t3["debrief_ready"] is True
    assert "✨✅行善出於感恩" in t3["progress_block"]
    assert t3["coaching"]["focus"] == "done" and t3["coaching"]["options"] == []


def test_turn_prompt_and_schema_have_no_script_or_spoiler_leaks(env):
    _, h = env.init(
        persona_json={"label": "阿明", "premises": ["P0"], "objections": ALL_OBJECTIONS}
    )

    out = env.client.post("/api/turn", json={"text": "你覺得自己算唔算好人？"}, headers=h).json()
    turn_call = env.llm.calls[-1]

    assert out["stuck_turns"] == 0 and out["show_coaching"] is False
    assert "Questions:" not in turn_call["sys"] and "Objections:" not in turn_call["sys"]
    assert "聽日犯" not in turn_call["sys"] and "聽日犯" not in str(turn_call["schema"])
    assert "神會饒恕所有人" in turn_call["sys"]
    assert "不明白恩典" not in turn_call["sys"]
    assert "asked" not in turn_call["schema"]["properties"]
    assert "objection" not in turn_call["schema"]["properties"]

    # Hint call SHOULD receive focus questions and rebuttals
    assert env.client.post("/api/hint", json={}, headers=h).json()["options"]
    hint_sys = env.llm.calls[-1]["sys"]
    assert "Focus questions (ordered):" in hint_sys and "Rebuttals:" in hint_sys


@pytest.mark.parametrize(
    ("premises", "pass_testing", "expected_objection"),
    [
        (["P0", "P1a", "P1b", "P1c", "P1d"], False, "不明白恩典"),
        (list(ss.PREMISES), False, "確據少於 100%"),
        (list(ss.PREMISES), True, "做好人動機"),
    ],
    ids=["stage2_gospel", "stage3_testing", "stage4_disciple"],
)
def test_stage_objections_unlock_only_in_their_active_stage(
    env, premises, pass_testing, expected_objection
):
    _, h = env.init(
        persona_json={"label": "阿明", "premises": premises, "objections": ALL_OBJECTIONS}
    )
    if pass_testing:
        env.llm.responses.append(turn_reply(testing="passed"))
        env.client.post("/api/turn", json={"text": "通過檢驗"}, headers=h)

    env.client.post("/api/turn", json={"text": "繼續"}, headers=h)

    assert expected_objection in env.llm.calls[-1]["sys"]


def test_fourth_wall_listener_reply_triggers_automatic_rewrite(env):
    sid, h = env.init(persona="moralist")
    env.llm.responses.extend(
        [
            turn_reply(listener="我哋仲喺律法階段，未講到 Q17 喎。"),
            {"listener": "我都唔係好明你意思，平時我有幫人㗎。"},
        ]
    )

    out = env.client.post("/api/turn", json={"text": "你算唔算好人？"}, headers=h).json()

    assert out["listener"] == "我都唔係好明你意思，平時我有幫人㗎。"
    assert out["reply_lint_warnings"] == []
    assert env.store.messages(sid)[-1]["rewritten"] is True


def test_custom_persona_creation_filters_invalid_fields(env):
    valid_obj = next(iter(eng.CATALOG["objections"]))
    env.llm.responses.append(
        {
            "label": "阿玲",
            "premises": ["P0", "BAD"],
            "difficulty": "easy",
            "objections": [valid_obj, "無"],
        }
    )

    resp = env.client.post(
        "/api/persona",
        json={"text": "佛教徒阿玲", "difficulty": "hard"},
        headers={"X-User-Id": "u1"},
    )
    card = resp.json()["card"]

    assert resp.status_code == 200
    assert card["premises"] == ["P0"]
    assert card["objections"] == [valid_obj]
    assert card["difficulty"] == "hard"


@pytest.mark.parametrize(
    ("initial", "reply", "attempted_flip", "target_premise"),
    [
        (
            ["P0"],
            "咁照咁計法……神睇落可能真係算有罪嘅，但咁小事都要計？",
            ["P1a"],
            "P1a",
        ),
        (
            ["P0", "P1a"],
            "法官應該唔會聽啦，犯咗法點都要罰㗎啦……但神真係會好似法官咁嚴？",
            ["P1b"],
            "P1b",
        ),
        (
            ["P0", "P1a", "P1b"],
            "可能要去地獄喇……但係會唔會咁嚴重呀？",
            ["P1c"],
            "P1c",
        ),
    ],
    ids=["p1a_minimizing_but", "p1b_analogy_but_god", "p1c_severity_but"],
)
def test_listener_pushback_blocks_premature_flip(
    env, initial, reply, attempted_flip, target_premise
):
    sid, h = env.init(persona_json={"label": "阿明", "premises": initial})
    env.llm.responses.append(
        turn_reply(
            listener=reply,
            listener_pushback=True,
            flip=attempted_flip,
        )
    )

    out = env.client.post("/api/turn", json={"text": "測試提問"}, headers=h).json()

    assert out["premises"][target_premise] is False
    assert out["newly_flipped"] == []
    assert (
        f"flip_during_pushback:{target_premise}"
        in env.store.messages(sid)[-1]["dropped_judgment_fields"]
    )
