"""Unit tests for backend.state, CLI formats, and shared prompt/data references."""

import inspect
import json
import re
import subprocess
import sys
from pathlib import Path
import pytest

from backend import state as ss

ROOT = Path(__file__).resolve().parent.parent
LAW_DONE, ALL = "P0,P1a,P1b,P1c,P1d", ",".join(ss.PREMISES)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state.json"


def cli(*args):
    p = subprocess.run(
        [sys.executable, "-m", "backend.state", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert p.returncode == 0, p.stderr or p.stdout
    return p.stdout


def test_init_defaults_and_custom_persona(state):
    out = ss.init(state)
    assert [k for k, v in out["premises"].items() if v] == ["P0"]
    assert out["coaching"] is None and out["progress_block"].count("\n") == 4
    with pytest.raises(SystemExit):
        ss.init(state, persona_json='{"tone":"rude"}')
    with pytest.raises(SystemExit):
        ss.init(state, preset="P9")
    c = ss.init(
        state, persona_json={"label": "阿玲", "tone": "rude", "premises": ["P0"]}
    )
    assert c["persona_card"]["tone"] == "rude" and c["persona_label"] == "阿玲"


def test_asked_stuck_and_objection(state):
    ss.init(state)
    with pytest.raises(SystemExit):
        ss.turn(state, asked="Q99")
    with pytest.raises(SystemExit):
        ss.turn(state, objection="不存在")
    assert ss.turn(state, asked=["Q2"])["stuck_turns"] == 0
    assert "Q2" in ss.status(state)["asked"]
    assert ss.turn(state)["stuck_turns"] == 1
    obj = next(iter(ss.parse_questions_md()[1]))
    assert ss.turn(state, objection=obj)["objection"] == obj
    assert ss.turn(state, flip="P1a")["objection"] is None


def test_guardrails_block_flips_and_asked(state):
    ss.init(state)
    out = ss.turn(state, flip="P2a")
    assert out["guardrail"] == "stage1_to_2" and not out["premises"]["P2a"]
    assert (
        out["coaching"]["reason"] == "guardrail_stage1_to_2"
        and out["coaching"]["options"]
    )
    assert ss.turn(state, asked="Q2,Q10")["asked"] == ["Q2"]

    ss.init(state, preset=ALL)
    out4 = ss.turn(state, asked="Q24")
    assert (
        out4["guardrail"] == "stage3_to_4"
        and "Q24" not in out4["asked"]
        and out4["stuck_turns"] == 1
    )
    assert ss.turn(state, t3=True)["guardrail"] == "stage3_to_4"
    ss.turn(state, testing="passed")
    ok = ss.turn(state, asked="Q24")
    assert ok["guardrail"] is None and "Q24" in ok["asked"] and ok["stuck_turns"] == 0


def test_testing_dual_gate_and_unflip(state):
    ss.init(state, preset=ALL)
    assert ss.turn(state, testing="q17_ok")["progress_block"].count("待檢驗") == 1
    assert "通過檢驗" in ss.turn(state, testing="q19_ok")["progress_block"]
    r = ss.turn(state, unflip="P2c")
    assert not r["q17_passed"] and not r["q19_passed"] and r["testing"] == "pending"

    ss.init(state, preset=ALL)
    ss.turn(state, testing="q17_ok")
    assert ss.turn(state, unflip="P2c", testing="loop")["testing"] == "loop"
    ss.turn(state, flip="P2c")
    assert "通過檢驗" not in ss.turn(state, testing="q19_ok")["progress_block"]


def test_coaching_modes_hint_and_lint(state):
    ss.init(state)
    h = ss.turn(state, hint=True, flip="P1a", asked="Q2")
    assert (
        h["advance_listener"] is False
        and not h["premises"]["P1a"]
        and h["coaching"]["reason"] == "hint"
    )
    assert ss.turn(state)["coaching"] is None
    mm = ss.turn(state, mismatch=True)
    assert mm["coaching"]["reason"] == "mismatch" and "未對應" in mm["coaching"]["note"]

    ss.init(state, coach="on")
    seq = ss.focus_sequence("P1a", ss.parse_questions_md()[0])
    c = ss.turn(state, asked=seq[0])["coaching"]
    assert c["options"][0]["id"] == seq[1] and f"`{seq[1]}`" in c["note"]

    ss.init(state, coach="off")
    off = ss.turn(state, flip="P2a")
    assert off["guardrail"] and off["coaching"] is None

    ss.init(state, coach_after=3)
    ss.turn(state, asked="Q2")
    assert [ss.turn(state)["show_coaching"] for _ in range(3)] == [False, False, True]

    bad = ss.turn(state, check_reply="我哋講到 Q17 同 P2c")["reply_lint_warnings"]
    ok = ss.turn(state, check_reply="我覺得第Q唔係問題，APQ123")["reply_lint_warnings"]
    assert len(bad) == 2 and ok == []


def test_rendering_skip_paths_and_t3(state):
    ss.init(state, preset="P0,P1a,P1b,P1c")
    t1 = ss.turn(state, flip="P1d")
    assert t1["newly_flipped"] == ["P1d"] and t1["newly_derived"] == ["T1"]
    assert "✨✅應下地獄" in t1["progress_block"] and "✨🔒" not in t1["progress_block"]

    lines = (
        ss.init(state, persona="christian")["progress_block"]
        .strip("`")
        .strip()
        .splitlines()[1:]
    )
    assert len(lines) == 3 and "已跳過" in lines[0] and "已跳過" in lines[1]
    assert (
        "已跳過" not in ss.turn(state, unflip="P2c")["progress_block"].splitlines()[2]
    )

    law_lines = ss.init(state, preset=LAW_DONE)["progress_block"].splitlines()
    assert "已跳過" in law_lines[1] and "已跳過" not in law_lines[2]

    ss.init(state, preset=ALL, coach="on")
    ss.turn(state, testing="q17_ok")
    ss.turn(state, testing="q19_ok")
    t3 = ss.turn(state, t3=True)
    assert t3["debrief_ready"] and "✨✅行善出於感恩" in t3["progress_block"]
    assert t3["coaching"]["focus"] == "done" and t3["coaching"]["options"] == []


def test_cli_json_default_and_text_option(state):
    data = json.loads(cli("init", "--state", str(state)))
    assert (
        data["persona"] == "moralist"
        and data["premises"]["P0"]
        and data["coaching"] is None
    )
    ht = json.loads(cli("turn", "--state", str(state), "--hint"))
    assert ht["advance_listener"] is False and ht["coaching"]["options"]
    txt0 = cli("init", "--state", str(state), "--text")
    assert (
        "--- PROGRESS_BLOCK (copy verbatim) ---" in txt0
        and "--- COACHING_CONTEXT" not in txt0
    )
    txt1 = cli("turn", "--state", str(state), "--hint", "--format", "text")
    assert (
        "--- PROGRESS_BLOCK (copy verbatim) ---" in txt1
        and "--- COACHING_CONTEXT" in txt1
    )


def test_conclusions_catalog_and_shared_refs():
    s = {"premises": {k: True for k in ss.PREMISES}, "t3": False}
    assert ss.conclusions(s) == {"T1": True, "T2a": True, "T2b": True, "T3": False}
    s["premises"]["P1d"] = False
    assert not any(ss.conclusions(s).values())
    cat = ss.catalog()
    assert {"Q1", "Q34"} <= set(cat["questions"]) and cat["objections"]
    assert (
        ss.PREMISES_JSON_PATH.is_file()
        and ss.PREMISES_JSON_PATH.resolve() == (ROOT / "web/data/premises.json").resolve()
        and ss.QUESTIONS_MD_PATH.is_file()
        and ss.QUESTIONS_MD_PATH.resolve() == (ROOT / "web/data/questions.md").resolve()
        and ss.REBUTTALS_MD_PATH.is_file()
    )
    rules = (ss.PROMPTS_DIR / "rules.md").read_text(encoding="utf-8")
    assert {"Listener", "Coaching", "Persona"} <= set(
        re.findall(r"^## (\w+)$", rules, re.M)
    )
    schemas = ss.schemas()
    assert {"turn_judgment", "persona_card", "dynamic_hint"} <= set(schemas)
    qs, rebs = ss.parse_questions_md()
    assert rebs
    tj = schemas["turn_judgment"]["properties"]
    pc = schemas["persona_card"]["properties"]
    assert tj["flip"]["items"]["enum"] == list(ss.PREMISES)
    assert tj["unflip"]["items"]["enum"] == list(ss.PREMISES)
    assert pc["premises"]["items"]["enum"] == list(ss.PREMISES)
    assert tj["asked"]["items"]["enum"] == list(qs)
    assert tj["objection"]["anyOf"][0]["enum"] == list(rebs)
    assert pc["objections"]["items"]["enum"] == list(rebs)
    assert tj["testing"]["anyOf"][0]["enum"] == list(ss.TESTING_VALUES)
    assert tj["stage_attempt"]["anyOf"][0]["enum"] == [2, 4]
    assert pc["difficulty"]["enum"] == list(ss.DIFFICULTIES)
    for sec in ("premises", "conclusions", "diagram"):
        for node, entry in ss.PREMISES_DATA[sec].items():
            for qid in entry.get("qs", []):
                assert qid in qs, f"{sec}.{node} references unknown {qid}"


def test_reply_lint_blocks_hard_fourth_wall_tokens(state):
    """Hard deterministic 4th-wall tokens must be flagged; semantic flow ignorance is checked by LLM judge."""
    ss.init(state)
    hard_leaks = [
        "我哋仲喺律法階段，你唔可以跳關",
        "你係咪跟緊 NeedGod 講到 Q17？",
        "未通過檢驗就要回圈重溫",
    ]
    for reply in hard_leaks:
        warnings = ss.turn(state, check_reply=reply)["reply_lint_warnings"]
        assert warnings, f"Expected reply lint warning for hard 4th-wall token: {reply!r}"
    clean = ss.turn(
        state, check_reply="我都唔明你講乜，我覺得自己平時都有幫人，神咁有愛心應該會饒恕啦"
    )["reply_lint_warnings"]
    assert clean == []


def test_coaching_options_do_not_expose_skippable_steps(state):
    """Showing next 2 steps in coaching note/preview is fine, but options must not offer skippable later steps."""
    qs_all, _ = ss.parse_questions_md()
    cases = [
        ("P1a", None, ["Q2"]),
        ("P2a", LAW_DONE, ["Q10"]),
        ("testing_q17", ALL, []),
    ]
    for focus, preset, asked in cases:
        ss.init(state, preset=preset, coach="on")
        for q in asked:
            ss.turn(state, asked=q)
        out = ss.turn(state, hint=True)
        c = out["coaching"]
        assert c["focus"] == focus
        seq = ss.focus_sequence(focus, qs_all)
        remaining = [q for q in seq if q not in asked]
        expected_next = remaining[0]
        q_opts = [o for o in c["options"] if o["kind"] == "question"]
        assert len(q_opts) <= 1, (
            f"Focus {focus} exposed multiple sequential question options "
            f"{[o['id'] for o in q_opts]}, letting the user skip {expected_next}"
        )
        if q_opts:
            assert q_opts[0]["id"] == expected_next
        if len(remaining) >= 2 and "next_steps" in c:
            assert [s["id"] for s in c["next_steps"]] == remaining[:2]


def test_coaching_triggers_on_monologue_or_heavy_drift(state):
    """Auto mode must trigger hints immediately when user monologues or drifts far off-script."""
    params = set(inspect.signature(ss.turn).parameters)
    drift_params = {"drift", "monologue", "off_script", "user_text", "user_message"}
    matched = params & drift_params
    assert matched, (
        "backend.state.turn lacks a drift/monologue trigger parameter "
        f"(checked {sorted(drift_params)}; available: {sorted(params)})"
    )
    ss.init(state, coach="auto")
    param = next(iter(sorted(matched)))
    val = (
        "我覺得香港人生活好忙，平時返工已經好大壓力，其實教會歷史都好長，"
        "大家都要學識點樣對人好啲，唔好成日咁計較，人生好短暫要珍惜眼前人。"
        if param in {"user_text", "user_message"}
        else True
    )
    out = ss.turn(state, **{param: val})
    assert out["show_coaching"] is True, (
        f"Expected auto coaching to trigger on heavy drift/monologue via {param!r}"
    )
    assert out["coaching"]["reason"] == "drift"
    # Even if a monologue tangentially touches a scripted question, drift still shows coaching
    ss.init(state, coach="auto")
    out2 = ss.turn(state, asked="Q2", **{param: val})
    assert out2["show_coaching"] is True and out2["coaching"]["reason"] == "drift"


def test_stuck_vs_following_script_without_flips(state):
    """Following scripted questions step-by-step without flipping a premise yet is NOT stuck."""
    ss.init(state, coach="auto", coach_after=2)
    # 4 consecutive Law turns following Q2 -> Q3 -> Q4 -> Q5 with zero flips: must NOT be stuck
    for q in ("Q2", "Q3", "Q4", "Q5"):
        out = ss.turn(state, asked=q)
        assert not out["premises"]["P1a"]
        assert out["stuck_turns"] == 0, f"Scripted step {q} falsely incremented stuck_turns"
        assert out["show_coaching"] is False, f"Scripted step {q} falsely triggered auto coaching"

    # 4 consecutive Gospel turns following Q10 -> Q11 -> Q12 -> Q13 with zero flips: must NOT be stuck
    ss.init(state, preset=LAW_DONE, coach="auto", coach_after=2)
    for q in ("Q10", "Q11", "Q12", "Q13"):
        out = ss.turn(state, asked=q)
        assert not out["premises"]["P2a"]
        assert out["stuck_turns"] == 0, f"Scripted step {q} falsely incremented stuck_turns"
        assert out["show_coaching"] is False, f"Scripted step {q} falsely triggered auto coaching"

    # Repeating the same already-asked question with no flip IS genuinely stuck
    ss.init(state, coach="auto", coach_after=2)
    ss.turn(state, asked="Q2")
    r1 = ss.turn(state, asked="Q2")
    r2 = ss.turn(state, asked="Q2")
    assert r1["stuck_turns"] == 1 and r1["show_coaching"] is False
    assert r2["stuck_turns"] == 2 and r2["show_coaching"] is True
    assert r2["coaching"]["reason"] == "stuck"

    # Consecutive non-scripted stalled turns with no flip ARE genuinely stuck
    ss.init(state, coach="auto", coach_after=2)
    ss.turn(state, asked="Q2")
    s1 = ss.turn(state)
    s2 = ss.turn(state)
    assert s1["stuck_turns"] == 1 and s1["show_coaching"] is False
    assert s2["stuck_turns"] == 2 and s2["show_coaching"] is True
    assert s2["coaching"]["reason"] == "stuck"

    # Script-free progress flag also prevents false stuck turns without passing `asked`
    ss.init(state, coach="auto", coach_after=2)
    for _ in range(3):
        p = ss.turn(state, progress=True)
        assert p["stuck_turns"] == 0 and p["show_coaching"] is False
    # Guardrail/drift still trigger coaching even if progress=True
    g = ss.turn(state, stage_attempt=2, progress=True)
    assert g["guardrail"] == "stage1_to_2" and g["show_coaching"] is True
