"""Vertical unit-of-work tests for the chat-skill CLI (`backend.state`) and shared data contracts."""

import json
import re
import sys
from pathlib import Path

import pytest

from backend import state as ss

ROOT = Path(__file__).resolve().parent.parent
LAW_DONE = "P0,P1a,P1b,P1c,P1d"
ALL_PREMISES = ",".join(ss.PREMISES)


def test_cli_catalog_init_and_turn_json_and_text_formats(tmp_path: Path, monkeypatch, capsys):
    sf = tmp_path / "state.json"

    def run_cli(*args: str) -> str:
        monkeypatch.setattr(sys, "argv", ["backend.state", *args])
        ss.main()
        return capsys.readouterr().out

    with pytest.raises(SystemExit):
        ss.load(sf)

    assert "=== QUESTIONS ===" in run_cli("catalog", "--text")
    assert json.loads(run_cli("init", "--state", str(sf)))["premises"]["P0"] is True
    assert json.loads(run_cli("turn", "--state", str(sf), "--hint"))["advance_listener"] is False

    txt_init = run_cli("init", "--state", str(sf), "--text")
    assert "--- PROGRESS_BLOCK (copy verbatim) ---" in txt_init
    assert "--- COACHING_CONTEXT" not in txt_init

    txt_hint = run_cli("turn", "--state", str(sf), "--hint", "--format", "text")
    assert "--- PROGRESS_BLOCK (copy verbatim) ---" in txt_hint
    assert "--- COACHING_CONTEXT" in txt_hint


@pytest.mark.parametrize(
    ("preset", "sequence", "premise"),
    [
        (None, ("Q2", "Q3", "Q4", "Q5"), "P1a"),
        (LAW_DONE, ("Q10", "Q11", "Q12", "Q13"), "P2a"),
    ],
    ids=["law_sequence", "gospel_sequence"],
)
def test_scripted_progression_without_flips_is_not_stuck(tmp_path: Path, preset, sequence, premise):
    sf = tmp_path / "state.json"
    ss.init(sf, preset=preset, coach="auto", coach_after=2)

    for qid in sequence:
        out = ss.turn(sf, asked=qid)
        assert out["premises"][premise] is False
        assert out["stuck_turns"] == 0
        assert out["show_coaching"] is False


def test_script_tracking_objections_stalls_and_stage_guardrails(tmp_path: Path):
    sf = tmp_path / "state.json"
    ss.init(sf, coach="auto", coach_after=2)

    # Gospel question filtered out before T1; repeating same question triggers stuck coaching
    assert ss.turn(sf, asked="Q2,Q10")["asked"] == ["Q2"]
    assert ss.turn(sf, asked="Q2")["show_coaching"] is False
    stuck = ss.turn(sf, asked="Q2")
    assert stuck["show_coaching"] is True and stuck["coaching"]["reason"] == "stuck"

    # Objection tracked until premise flips
    obj = next(iter(ss.parse_questions_md()[1]))
    assert ss.turn(sf, objection=obj)["objection"] == obj
    assert ss.turn(sf, flip="P1a")["objection"] is None

    # Custom coach_after threshold, progress flag, law-only skip, Stage 3->4 asked guardrail
    ss.init(sf, coach_after=3)
    ss.turn(sf, asked="Q2")
    assert [ss.turn(sf)["show_coaching"] for _ in range(3)] == [False, False, True]
    assert ss.turn(sf, progress=True)["stuck_turns"] == 0
    assert "已跳過" in ss.init(sf, preset=LAW_DONE)["progress_block"].splitlines()[1]
    assert ss.turn(sf, check_reply="我覺得第Q唔係問題，APQ123")["reply_lint_warnings"] == []

    ss.init(sf, preset=ALL_PREMISES)
    assert ss.turn(sf, asked="Q24")["guardrail"] == "stage3_to_4"
    ss.turn(sf, testing="passed")
    assert "Q24" in ss.turn(sf, asked="Q24")["asked"]


@pytest.mark.parametrize(
    ("focus", "preset", "asked"),
    [
        ("P1a", None, ["Q2"]),
        ("P2a", LAW_DONE, ["Q10"]),
        ("testing_q17", ALL_PREMISES, []),
    ],
    ids=["law_p1a", "gospel_p2a", "testing_q17"],
)
def test_coaching_options_never_expose_skippable_sequential_steps(
    tmp_path: Path, focus, preset, asked
):
    sf = tmp_path / "state.json"
    qs_all, _ = ss.parse_questions_md()
    ss.init(sf, preset=preset, coach="on")
    for qid in asked:
        ss.turn(sf, asked=qid)

    coaching = ss.turn(sf, hint=True)["coaching"]
    remaining = [q for q in ss.focus_sequence(focus, qs_all) if q not in asked]
    q_opts = [opt for opt in coaching["options"] if opt["kind"] == "question"]

    assert coaching["focus"] == focus
    assert len(q_opts) <= 1
    if q_opts:
        assert q_opts[0]["id"] == remaining[0]
    if len(remaining) >= 2 and "next_steps" in coaching:
        assert [s["id"] for s in coaching["next_steps"]] == remaining[:2]


@pytest.mark.parametrize(
    ("fn", "kwargs"),
    [
        ("init", {"persona": "unknown"}),
        ("init", {"preset": "P9"}),
        ("turn", {"asked": "Q99"}),
        ("turn", {"objection": "不存在"}),
    ],
    ids=["unknown_persona", "unknown_preset", "unknown_qid", "unknown_objection"],
)
def test_invalid_cli_arguments_exit(tmp_path: Path, fn, kwargs):
    sf = tmp_path / "state.json"
    if fn == "turn":
        ss.init(sf)
    with pytest.raises(SystemExit):
        getattr(ss, fn)(sf, **kwargs)


def test_shared_data_prompts_schemas_and_judgment_sanitization():
    assert ss.PREMISES_JSON_PATH.resolve() == (ROOT / "web/data/premises.json").resolve()
    assert ss.QUESTIONS_MD_PATH.resolve() == (ROOT / "web/data/questions.md").resolve()
    assert ss.REBUTTALS_MD_PATH.is_file()
    rules = (ss.PROMPTS_DIR / "rules.md").read_text("utf-8")
    assert {"Listener", "Coaching", "Persona"} <= set(re.findall(r"^## (\w+)$", rules, re.M))

    qs, rebs = ss.parse_questions_md()
    schemas = ss.schemas()
    tj, pc = schemas["turn_judgment"]["properties"], schemas["persona_card"]["properties"]
    assert {"Q1", "Q34"} <= set(ss.catalog()["questions"]) and rebs
    assert tj["flip"]["items"]["enum"] == list(ss.PREMISES) == pc["premises"]["items"]["enum"]
    assert tj["asked"]["items"]["enum"] == list(qs)
    assert tj["objection"]["anyOf"][0]["enum"] == list(rebs) == pc["objections"]["items"]["enum"]
    assert tj["testing"]["anyOf"][0]["enum"] == list(ss.TESTING_VALUES)
    assert tj["stage_attempt"]["anyOf"][0]["enum"] == [2, 4]
    assert pc["difficulty"]["enum"] == list(ss.DIFFICULTIES)

    for sec in ("premises", "conclusions", "diagram"):
        for node, entry in ss.PREMISES_DATA[sec].items():
            assert all(qid in qs for qid in entry.get("qs", [])), f"{sec}.{node}"

    cleaned, dropped = ss.sanitize_judgment(
        {
            "listener": "好",
            "flip": ["P1a", "BAD"],
            "unflip": ["P1a", "P2c"],
            "objection": "無",
            "stage_attempt": 3,
            "testing": "nope",
        },
        prefulfilled=["P2c"],
    )
    assert cleaned["flip"] == ["P1a"] and cleaned["unflip"] == ["P2c"]
    assert cleaned["objection"] is None and cleaned["stage_attempt"] is None and cleaned["testing"] is None
    assert {"flip:BAD", "unflip_non_prefulfilled:P1a", "objection:無", "stage_attempt:3", "testing:nope"} <= set(dropped)

    pb_clean, pb_dropped = ss.sanitize_judgment(
        {
            "listener": "可能要去地獄喇……但係會唔會咁嚴重呀？",
            "listener_pushback": True,
            "flip": ["P1c"],
            "testing": "q19_ok",
            "t3": True,
        }
    )
    assert pb_clean["listener_pushback"] is True
    assert pb_clean["flip"] == [] and pb_clean["testing"] is None and pb_clean["t3"] is False
    assert {
        "flip_during_pushback:P1c",
        "testing_during_pushback:q19_ok",
        "t3_during_pushback",
    } <= set(pb_dropped)
