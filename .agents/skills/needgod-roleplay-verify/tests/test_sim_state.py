"""Unit tests for sim_state.py, CLI formats, and shared skill references."""

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2] / "needgod-roleplay-sim/scripts/sim_state.py"
)
spec = importlib.util.spec_from_file_location("sim_state", SCRIPT)
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

LAW_DONE, ALL = "P0,P1a,P1b,P1c,P1d", ",".join(ss.PREMISES)


@pytest.fixture
def state(tmp_path):
    return tmp_path / "state.json"


def cli(*args):
    p = subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True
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
        ss.PREMISES_JSON_PATH.is_symlink()
        and ss.QUESTIONS_MD_PATH.is_symlink()
        and ss.REBUTTALS_MD_PATH.exists()
    )
    rules = (ss.REFERENCES_DIR / "rules.md").read_text(encoding="utf-8")
    assert {"Listener", "Coaching", "Persona"} <= set(
        re.findall(r"^## (\w+)$", rules, re.M)
    )
    schemas = json.loads(
        (ss.REFERENCES_DIR / "schemas.json").read_text(encoding="utf-8")
    )
    assert {"turn_judgment", "persona_card", "dynamic_hint"} <= set(schemas)
    qs, rebs = ss.parse_questions_md()
    assert rebs
    for sec in ("premises", "conclusions", "diagram"):
        for node, entry in ss.PREMISES_DATA[sec].items():
            for qid in entry.get("qs", []):
                assert qid in qs, f"{sec}.{node} references unknown {qid}"
