"""Unit-of-work tests for sim_state.py: each test drives one command (init/turn/CLI) and asserts on its outcome.

Run: uv run --with pytest pytest .agents/skills/needgod-roleplay-verify/tests
"""
import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "needgod-roleplay-sim" / "scripts" / "sim_state.py"
spec = importlib.util.spec_from_file_location("sim_state", SCRIPT)
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

LAW_DONE = "P0,P1a,P1b,P1c,P1d"
ALL = ",".join(ss.PREMISES)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state.json"


def init(state, **kw):
    args = dict(state=state, persona="moralist", persona_json=None, preset=None, coach="auto", coach_after=2)
    return ss.cmd_init(argparse.Namespace(**{**args, **kw}))


def turn(state, **kw):
    args = dict(state=state, asked="", flip="", unflip="", stage_attempt=None, testing=None, t3=False,
                objection=None, mismatch=False, coach=None, hint=False, check_reply=None)
    return ss.cmd_turn(argparse.Namespace(**{**args, **kw}))


def status(state):
    return ss.load(state)


def run_cli(*args):
    p = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr or p.stdout
    return p.stdout


# ---- init ----------------------------------------------------------------

def test_init_default_persona_has_only_p0(state):
    out = init(state)
    s = status(state)
    assert [k for k, v in s["premises"].items() if v] == ["P0"]
    assert out["coaching"] is None and out["progress_block"].count("\n") == 4  # fence + 3 lines + fence
    assert out["snapshot"]["premises"] == s["premises"]


def test_init_custom_persona_requires_label(state):
    with pytest.raises(SystemExit):
        init(state, persona_json='{"tone": "rude"}')


def test_init_custom_persona_card_stored(state):
    out = init(state, persona_json='{"label": "阿玲", "tone": "rude", "premises": ["P0"]}')
    assert out["persona_card"]["tone"] == "rude"
    assert status(state)["persona_card"]["label"] == "阿玲"


def test_init_invalid_preset_rejected(state):
    with pytest.raises(SystemExit):
        init(state, preset="P9")


# ---- turn: asked / objection --------------------------------------------

def test_asked_unknown_question_rejected(state):
    init(state)
    with pytest.raises(SystemExit):
        turn(state, asked="Q99")


def test_asked_counts_as_progress_and_is_recorded(state):
    init(state)
    out = turn(state, asked="Q2")
    assert out["stuck_turns"] == 0 and "Q2" in status(state)["asked"]


def test_stuck_turns_increment_without_new_question(state):
    init(state)
    turn(state, asked="Q2")
    assert turn(state)["stuck_turns"] == 1


def test_objection_invalid_rejected(state):
    init(state)
    with pytest.raises(SystemExit):
        turn(state, objection="不存在")


def test_objection_cleared_when_focus_changes(state):
    init(state)
    obj = next(iter(ss.parse_questions_md()[1]))
    assert turn(state, objection=obj)["objection"] == obj
    assert turn(state, flip="P1a")["objection"] is None


# ---- turn: guardrails -----------------------------------------------------

def test_stage1_to_2_guardrail_blocks_gospel_flip(state):
    init(state)
    out = turn(state, flip="P2a")
    assert out["guardrail"] == "stage1_to_2" and not status(state)["premises"]["P2a"]
    assert out["coaching"]["reason"] == "guardrail_stage1_to_2"
    assert out["coaching"]["reference_questions"] and out["coaching"]["fallback_options"]


def test_blocked_asked_is_not_recorded_nor_progress(state):
    init(state, preset=ALL)
    s = status(state)
    s["testing_status"] = "pending"
    ss.save(state, s)
    out = turn(state, asked="Q24")
    assert out["guardrail"] == "stage3_to_4"
    assert "Q24" not in status(state)["asked"]
    assert out["stuck_turns"] == 1


def test_blocked_question_can_be_asked_later_legitimately(state):
    init(state, preset=ALL)
    turn(state, asked="Q24")  # blocked
    turn(state, testing="passed")
    turn(state, testing="q17_ok")
    turn(state, testing="q19_ok")
    out = turn(state, asked="Q24")
    assert out["guardrail"] is None and "Q24" in status(state)["asked"] and out["stuck_turns"] == 0


def test_unblocked_questions_in_same_turn_still_recorded(state):
    init(state)
    turn(state, asked="Q2,Q10")  # Q10 is gospel -> blocked, Q2 kept
    assert status(state)["asked"] == ["Q2"]


# ---- turn: testing / unflip ---------------------------------------------

def test_testing_requires_both_q17_and_q19(state):
    init(state, preset=ALL)
    assert turn(state, testing="q17_ok")["progress_block"].count("待檢驗") == 1
    assert "通過檢驗" in turn(state, testing="q19_ok")["progress_block"]


def test_unflip_voids_prior_testing_passes(state):
    init(state, preset=ALL)
    turn(state, testing="q17_ok")
    turn(state, testing="q19_ok")
    turn(state, unflip="P2c")
    s = status(state)
    assert not s["q17_passed"] and not s["q19_passed"] and s["testing_status"] == "pending"


def test_unflip_with_testing_loop_applies_loop(state):
    init(state, preset=ALL)
    turn(state, unflip="P2c", testing="loop")
    assert status(state)["testing_status"] == "loop"


def test_testing_loop_then_pass_requires_fresh_confirmations(state):
    init(state, preset=ALL)
    turn(state, testing="q17_ok")
    turn(state, unflip="P2c", testing="loop")
    turn(state, flip="P2c")
    assert "通過檢驗" not in turn(state, testing="q19_ok")["progress_block"]


# ---- turn: coaching / hint / lint ---------------------------------------

def test_hint_never_advances(state):
    init(state)
    out = turn(state, hint=True, flip="P1a", asked="Q2")
    s = status(state)
    assert out["advance_listener"] is False and not s["premises"]["P1a"] and s["asked"] == []
    assert out["coaching"]["reason"] == "hint"


def test_coaching_suggests_next_unasked_question(state):
    init(state, coach="on")
    focus_seq = ss.focus_sequence("P1a", ss.parse_questions_md()[0])
    out = turn(state, asked=focus_seq[0])
    assert out["coaching"]["reference_questions"][0]["id"] == focus_seq[1]
    assert f"`{focus_seq[1]}`" in out["coaching"]["note"]
    assert f"`{focus_seq[1]}`" in ss.format_coaching_text(out["coaching"]).split("\n")[0]


def test_mismatch_forces_coaching_in_auto(state):
    init(state)
    assert turn(state)["coaching"] is None
    out = turn(state, mismatch=True)
    assert out["coaching"]["reason"] == "mismatch" and "未對應" in out["coaching"]["note"]


def test_coach_off_suppresses_guardrail_coaching(state):
    init(state, coach="off")
    out = turn(state, flip="P2a")
    assert out["guardrail"] and out["coaching"] is None


def test_coach_after_threshold(state):
    init(state, coach_after=3)
    turn(state, asked="Q2")
    shown = [turn(state)["show_coaching"] for _ in range(3)]
    assert shown == [False, False, True]


def test_fourth_wall_lint_flags_ids_only(state):
    init(state)
    bad = turn(state, check_reply="我哋講到 Q17 同 P2c")["reply_lint_warnings"]
    ok = turn(state, check_reply="我覺得第Q唔係問題，APQ123")["reply_lint_warnings"]
    assert len(bad) == 2 and ok == []


# ---- rendering / skip path / derivations ----------------------------------

def test_flipping_last_law_premise_derives_t1_with_sparkle(state):
    init(state, preset="P0,P1a,P1b,P1c")
    out = turn(state, flip="P1d")
    assert out["newly_flipped"] == ["P1d"] and out["newly_derived"] == ["T1"]
    assert "✨✅應下地獄" in out["progress_block"] and "✨🔒" not in out["progress_block"]


def test_christian_persona_renders_3_lines_with_skipped_stages(state):
    out = init(state, persona="christian")["progress_block"]
    lines = out.strip("`").strip().splitlines()[1:]
    assert len(lines) == 3 and "已跳過" in lines[0] and "已跳過" in lines[1]


def test_law_only_preset_skips_law_but_not_gospel(state):
    lines = init(state, preset=LAW_DONE)["progress_block"].splitlines()
    assert "已跳過" in lines[1] and "已跳過" not in lines[2]


def test_unflip_expands_skipped_stage(state):
    init(state, persona="christian")
    out = turn(state, unflip="P2c")["progress_block"]
    assert "已跳過" not in out.splitlines()[2]


def test_t3_after_testing_passed_marks_debrief_ready(state):
    init(state, preset=ALL, coach="on")
    turn(state, testing="q17_ok")
    turn(state, testing="q19_ok")
    out = turn(state, t3=True)
    assert out["debrief_ready"] and "✨✅行善出於感恩" in out["progress_block"]
    assert out["coaching"]["focus"] == "done" and out["coaching"]["fallback_options"] == []


def test_t3_before_testing_passed_is_blocked(state):
    init(state, preset=ALL)
    out = turn(state, t3=True)
    assert out["guardrail"] == "stage3_to_4" and not out["debrief_ready"]


# ---- CLI formats (JSON default + --format text / --text) -----------------

def test_cli_outputs_json_by_default(state):
    data = json.loads(run_cli("init", "--state", str(state)))
    assert data["persona"] == "moralist" and "snapshot" in data and data["coaching"] is None
    turn_data = json.loads(run_cli("turn", "--state", str(state), "--hint"))
    assert turn_data["advance_listener"] is False
    assert isinstance(turn_data["coaching"], dict) and turn_data["coaching"]["reference_questions"]


def test_cli_text_format_includes_progress_and_coaching_context(state):
    init_txt = run_cli("init", "--state", str(state), "--text")
    assert "--- PROGRESS_BLOCK (copy verbatim) ---" in init_txt
    assert "--- COACHING_CONTEXT" not in init_txt
    hint_txt = run_cli("turn", "--state", str(state), "--hint", "--format", "text")
    assert "--- PROGRESS_BLOCK (copy verbatim) ---" in hint_txt
    assert "--- COACHING_CONTEXT" in hint_txt
    assert "--- COACHING_FALLBACK (static text) ---" in hint_txt


# ---- pure helpers & shared references ------------------------------------

def test_conclusions_derive_from_premises():
    s = {"premises": {k: True for k in ss.PREMISES}, "t3": False}
    assert ss.conclusions(s) == {"T1": True, "T2a": True, "T2b": True, "T3": False}
    s["premises"]["P1d"] = False
    assert not any(ss.conclusions(s).values())


def test_catalog_lists_questions_and_objections():
    out = ss.cmd_catalog(None)
    assert {"Q1", "Q34"} <= set(out["questions"]) and out["objections"]


def test_shared_references_and_schemas_sync():
    assert ss.PREMISES_JSON_PATH.is_symlink() and ss.PREMISES_JSON_PATH.exists()
    assert ss.QUESTIONS_MD_PATH.is_symlink() and ss.QUESTIONS_MD_PATH.exists()
    assert ss.REBUTTALS_MD_PATH.exists()
    for name in ("listener-rules.md", "coaching-rules.md", "persona-rules.md", "schemas.json"):
        assert (ss.REFERENCES_DIR / name).exists(), f"Missing shared reference: {name}"
    schemas = json.loads((ss.REFERENCES_DIR / "schemas.json").read_text(encoding="utf-8"))
    assert {"turn_judgment", "persona_card", "dynamic_hint"} <= set(schemas)
    questions, rebuttals = ss.parse_questions_md()
    assert rebuttals, "rebuttals.md should not be empty"
    for section in ("premises", "conclusions", "diagram"):
        for node_id, entry in ss.PREMISES_DATA[section].items():
            for qid in entry.get("qs", []):
                assert qid in questions, f"{section}.{node_id} references unknown question {qid}"
