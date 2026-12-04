#!/usr/bin/env python3
"""Deterministic state machine, progress renderer, guardrail engine, and
verbatim coaching lookup for the needgod-roleplay-sim skill.

Usage:
  sim_state.py init [--persona moralist|atheist|christian|agnostic] [--coach auto|on|off] [--state PATH]
  sim_state.py turn [--flip P1a,P1b] [--stage-attempt 1|2|3|4]
                    [--testing pending|loop|q17_ok|q19_ok|passed]
                    [--t3] [--coach auto|on|off] [--hint]
                    [--objection KEY] [--check-reply TEXT] [--state PATH]
  sim_state.py status [--state PATH]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_STATE_PATH = Path("/tmp/needgod_sim_state.json")
QUESTIONS_MD_PATH = Path(__file__).resolve().parent.parent / "references" / "questions.md"

LAW_PREMISES = ("P1a", "P1b", "P1c", "P1d")
GOSPEL_PREMISES = ("P2a", "P2b", "P2c")
VALID_PREMISES = ("P0", *LAW_PREMISES, *GOSPEL_PREMISES)

PERSONA_PRESETS: dict[str, dict[str, Any]] = {
    "moralist": {
        "label": "阿明（覺得自己係好人，靠做好事上天堂）",
        "premises": ["P0"],
    },
    "atheist": {
        "label": "阿傑（無神論者，唔信有神，信科學同大爆炸）",
        "premises": [],
    },
    "agnostic": {
        "label": "阿文（不可知論者，唔確定有冇神，覺得死咗就冇）",
        "premises": [],
    },
    "christian": {
        "label": "阿欣（自稱基督徒，自細返教會）",
        "premises": ["P0", "P1a", "P1b", "P1c", "P1d", "P2a", "P2b", "P2c"],
    },
}

# Ordered mapping from premise/stage to next sequential Q numbers in questions.md
PREMISE_NEXT_QS: dict[str, list[str]] = {
    "P0": ["Q1", "Q1a", "Q1b"],
    "P1a": ["Q2", "Q3", "Q6"],
    "P1b": ["Q7"],
    "P1c": ["Q8"],
    "P1d": ["Q9"],
    "P2a": ["Q10", "Q11", "Q12"],
    "P2b": ["Q13", "Q15"],
    "P2c": ["Q16", "Q16a"],
    "testing_q17": ["Q17", "Q18"],
    "testing_q19": ["Q19", "Q20", "Q21"],
    "T3": ["Q24", "Q25", "Q26"],
    "done": ["Q26", "Q29", "Q34"],
}

PREMISE_REBUTTAL_KEYWORDS: dict[str, list[str]] = {
    "P0": ["無神論"],
    "P1a": ["唔覺得有錯", "人人都犯罪"],
    "P1b": ["神會饒恕所有人"],
    "P1c": ["罪不致死"],
    "P1d": ["我有做好事"],
    "P2a": ["神代死唔公平", "聽日犯 5 罪"],
    "P2b": ["不明白恩典"],
    "testing_q17": ["答「因為我信…」"],
    "testing_q19": ["確據少於 100%"],
    "T3": ["做好人動機"],
}

FOURTH_WALL_PATTERNS = [
    re.compile(r"\bQ\d{1,2}[ab]?\b", re.IGNORECASE),
    re.compile(r"\bP[0-2][a-d]?\b"),
    re.compile(r"\bT[1-3][ab]?\b"),
    re.compile(r"(律法階段|福音階段|測驗階段|栽培階段|跳關|未接受測試|通過檢驗|回圈重溫)"),
]


def parse_questions_md(path: Path) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Parse verbatim Q1-Q34 entries and rebuttal entries from references/questions.md."""
    text = path.read_text(encoding="utf-8")
    questions: dict[str, str] = {}
    rebuttals: list[tuple[str, str]] = []

    current_q: str | None = None
    sub_idx = 0
    in_rebuttals = False

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if line.startswith("## 常見異議"):
            in_rebuttals = True
            current_q = None
            continue

        if not in_rebuttals:
            m_top = re.match(r"^(\d+)\.\s+(.+)$", line)
            if m_top:
                q_num = m_top.group(1)
                q_text = re.sub(r"\s*\(`[^`]+`.*?\)\s*$", "", m_top.group(2)).strip()
                current_q = f"Q{q_num}"
                questions[current_q] = q_text
                sub_idx = 0
                continue
            m_sub = re.match(r"^\t(\d+)\.\s+(.+)$", line)
            if m_sub and current_q:
                sub_letter = chr(ord("a") + sub_idx)
                sub_idx += 1
                sub_text = re.sub(r"\s*\(`[^`]+`.*?\)\s*$", "", m_sub.group(2)).strip()
                questions[f"{current_q}{sub_letter}"] = sub_text
                continue
        else:
            m_reb = re.match(r"^\*\s+\*\*(.+?)\*\*：(.+)$", line)
            if m_reb:
                label = m_reb.group(1).strip()
                body = m_reb.group(2).strip()
                rebuttals.append((label, body))

    return questions, rebuttals


def compute_conclusions(state: dict[str, Any]) -> dict[str, bool]:
    p = state["premises"]
    t1 = p["P1a"] and p["P1b"] and p["P1c"] and p["P1d"]
    t2a = t1 and p["P2a"] and p["P2b"]
    t2b = t2a and p["P2a"] and p["P2c"]
    t3 = bool(state.get("t3", False))
    return {"T1": t1, "T2a": t2a, "T2b": t2b, "T3": t3}


def stage_is_prefulfilled(state: dict[str, Any], stage_premises: tuple[str, ...]) -> bool:
    """A stage is skipped purely as a result of all its premises being pre-fulfilled."""
    p = state["premises"]
    prefulfilled = set(state.get("prefulfilled_premises", []))
    return all(p.get(k, False) and k in prefulfilled for k in stage_premises)


def icon_premise(val: bool, name: str, just_flipped: set[str]) -> str:
    if not val:
        return "❌"
    return "✨✅" if name in just_flipped else "✅"


def icon_conclusion(val: bool, name: str, just_derived: set[str]) -> str:
    if not val:
        return "🔒"
    return "✨✅" if name in just_derived else "✅"


def render_progress_block(
    state: dict[str, Any],
    just_flipped: set[str],
    just_derived: set[str],
) -> str:
    p = state["premises"]
    c = compute_conclusions(state)

    p0_icon = icon_premise(p["P0"], "P0", just_flipped)
    law_skipped = stage_is_prefulfilled(state, LAW_PREMISES)
    gospel_skipped = law_skipped and stage_is_prefulfilled(state, GOSPEL_PREMISES)

    if law_skipped:
        line1 = f"🌍創造主{p0_icon} │ ⚖️律法 [⏭已跳過] ➔ ⏭已跳過"
    else:
        law_parts = " ".join([
            f"{icon_premise(p['P1a'], 'P1a', just_flipped)}罪",
            f"{icon_premise(p['P1b'], 'P1b', just_flipped)}公義",
            f"{icon_premise(p['P1c'], 'P1c', just_flipped)}永刑",
            f"{icon_premise(p['P1d'], 'P1d', just_flipped)}不能自救",
        ])
        line1 = f"🌍創造主{p0_icon} │ ⚖️律法 [{law_parts}] ➔ {icon_conclusion(c['T1'], 'T1', just_derived)}應下地獄"

    if gospel_skipped:
        line2 = "✝️福音 [⏭已跳過] ➔ ⏭已跳過"
    else:
        gospel_parts = " ".join([
            f"{icon_premise(p['P2a'], 'P2a', just_flipped)}耶穌承擔100%",
            f"{icon_premise(p['P2b'], 'P2b', just_flipped)}免費禮物",
            f"{icon_premise(p['P2c'], 'P2c', just_flipped)}單靠耶穌",
        ])
        line2 = (
            f"✝️福音 [{gospel_parts}] ➔ "
            f"{icon_conclusion(c['T2a'], 'T2a', just_derived)}只有信耶穌上天堂 · "
            f"{icon_conclusion(c['T2b'], 'T2b', just_derived)}100%得救把握"
        )

    test_map = {
        "pending": "⏳待檢驗",
        "loop": "🔄回圈重溫",
        "passed": "✅通過檢驗",
    }
    test_str = test_map[state["testing_status"]]
    line3 = f"🎯測驗 {test_str} │ 🌱栽培 {icon_conclusion(c['T3'], 'T3', just_derived)}行善出於感恩"

    return f"```text\n{line1}\n{line2}\n{line3}\n```"


def current_focus_key(state: dict[str, Any]) -> str:
    p = state["premises"]
    for key in VALID_PREMISES:
        if not p[key]:
            return key
    if state["testing_status"] != "passed":
        if not state["q17_passed"]:
            return "testing_q17"
        return "testing_q19"
    if not state.get("t3", False):
        return "T3"
    return "done"


def build_coaching_block(
    state: dict[str, Any],
    guardrail: str | None,
    objection: str | None,
    questions: dict[str, str],
    rebuttals: list[tuple[str, str]],
) -> str:
    focus = current_focus_key(state)
    q_keys = PREMISE_NEXT_QS.get(focus, ["Q1"])

    if guardrail == "stage1_to_2":
        note = f"💡 **教練提示**：尚未建立 `{focus}` 及推導 `T1`（應下地獄、無法自救），不宜過早跳入福音；請先回到 `{q_keys[0]}`。"
    elif guardrail == "stage3_to_4":
        note = f"💡 **教練提示**：尚未完成 III. 測驗（需同時確認 Q17 第三人稱「因為耶穌」及 Q19 100% 把握），不宜過早進入栽培；請先回到 `{q_keys[0]}`。"
    else:
        note = f"💡 **教練提示**：目前焦點為 `{focus}`，建議按順序推進 `{q_keys[0]}`。"

    options: list[str] = []
    # Option A: exact next sequential question
    for qk in q_keys[:2]:
        if qk in questions:
            options.append(f"{qk}：「{questions[qk]}」")

    # Add matching verbatim rebuttal if requested or relevant
    matched_rebuttal: tuple[str, str] | None = None
    if objection:
        for label, body in rebuttals:
            if objection in label or objection in body:
                matched_rebuttal = (label, body)
                break
    if not matched_rebuttal:
        for kw in PREMISE_REBUTTAL_KEYWORDS.get(focus, []):
            for label, body in rebuttals:
                if kw in label:
                    matched_rebuttal = (label, body)
                    break
            if matched_rebuttal:
                break

    if matched_rebuttal and len(options) < 3:
        options.append(f"應對（{matched_rebuttal[0]}）：「{matched_rebuttal[1]}」")
    elif len(options) < 3 and len(q_keys) >= 3 and q_keys[2] in questions:
        options.append(f"{q_keys[2]}：「{questions[q_keys[2]]}」")

    labels = ["選項 A", "選項 B", "選項 C"]
    lines = [note] + [f"- {labels[i]}：`{opt}`" for i, opt in enumerate(options[:3])]
    return "\n".join(lines)


def lint_reply(text: str) -> list[str]:
    warnings: list[str] = []
    for pat in FOURTH_WALL_PATTERNS:
        m = pat.search(text)
        if m:
            warnings.append(f"Fourth-wall violation detected in listener reply: {m.group(0)!r}")
    return warnings


def cmd_init(args: argparse.Namespace) -> dict[str, Any]:
    preset = PERSONA_PRESETS[args.persona]
    initial_true: list[str]
    if args.preset is not None:
        initial_true = [x.strip() for x in args.preset.split(",") if x.strip()]
        for k in initial_true:
            if k not in VALID_PREMISES:
                raise SystemExit(f"Invalid preset premise: {k}. Valid: {', '.join(VALID_PREMISES)}")
    else:
        initial_true = list(preset["premises"])

    state: dict[str, Any] = {
        "persona": args.persona,
        "persona_label": preset["label"],
        "coach_mode": args.coach,
        "premises": {k: (k in initial_true) for k in VALID_PREMISES},
        "prefulfilled_premises": initial_true,
        "q17_passed": False,
        "q19_passed": False,
        "testing_status": "pending",
        "t3": False,
        "last_focus": None,
        "stuck_turns": 0,
    }
    state["last_focus"] = current_focus_key(state)

    args.state.parent.mkdir(parents=True, exist_ok=True)
    args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    questions, rebuttals = parse_questions_md(QUESTIONS_MD_PATH)
    show_coaching = state["coach_mode"] == "on"
    coaching = (
        build_coaching_block(state, None, None, questions, rebuttals)
        if show_coaching
        else None
    )

    return {
        "persona": state["persona"],
        "persona_label": state["persona_label"],
        "default_opener": "Hi, 可以問你一條問題嗎",
        "coach_mode": state["coach_mode"],
        "advance_listener": True,
        "show_coaching": show_coaching,
        "progress_block": render_progress_block(state, set(), set()),
        "coaching_block": coaching,
    }


def cmd_turn(args: argparse.Namespace) -> dict[str, Any]:
    if not args.state.exists():
        raise SystemExit(f"State file not found: {args.state}. Run `init` first.")

    state = json.loads(args.state.read_text(encoding="utf-8"))
    questions, rebuttals = parse_questions_md(QUESTIONS_MD_PATH)

    # Update coach_mode if requested
    if args.coach:
        state["coach_mode"] = args.coach

    # One-off hint (`提示`): do NOT advance listener or mutate premise progress
    if args.hint:
        args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "advance_listener": False,
            "coach_mode": state["coach_mode"],
            "guardrail": None,
            "show_coaching": True,
            "debrief_ready": False,
            "focus": current_focus_key(state),
            "progress_block": render_progress_block(state, set(), set()),
            "coaching_block": build_coaching_block(
                state, None, args.objection, questions, rebuttals
            ),
            "reply_lint_warnings": [],
        }

    before_c = compute_conclusions(state)
    just_flipped: set[str] = set()
    guardrail: str | None = None

    requested_flips = (
        [x.strip() for x in args.flip.split(",") if x.strip()]
        if args.flip
        else []
    )
    requested_unflips = (
        [x.strip() for x in args.unflip.split(",") if x.strip()]
        if args.unflip
        else []
    )
    for f in requested_flips + requested_unflips:
        if f not in VALID_PREMISES:
            raise SystemExit(f"Invalid premise: {f}. Valid: {', '.join(VALID_PREMISES)}")

    # Unflip any premises revealed to be unfulfilled (e.g., during Stage 3 Testing)
    prefulfilled = set(state.get("prefulfilled_premises", []))
    for u in requested_unflips:
        state["premises"][u] = False
        prefulfilled.discard(u)
    state["prefulfilled_premises"] = sorted(prefulfilled)

    # Deterministic advancement guardrails
    stage2_attempt = (args.stage_attempt == 2) or any(f.startswith("P2") for f in requested_flips)
    stage4_attempt = (args.stage_attempt == 4) or bool(args.t3)

    if stage2_attempt and not before_c["T1"]:
        guardrail = "stage1_to_2"
        requested_flips = [f for f in requested_flips if not f.startswith("P2")]

    if stage4_attempt and state["testing_status"] != "passed":
        guardrail = "stage3_to_4"

    # Apply valid premise flips
    for f in requested_flips:
        if not state["premises"][f]:
            state["premises"][f] = True
            just_flipped.add(f)

    # Apply Stage 3 testing updates (only if T2b is established)
    mid_c = compute_conclusions(state)
    if args.testing and mid_c["T2b"]:
        if args.testing == "loop":
            state["testing_status"] = "loop"
        elif args.testing == "pending":
            state["testing_status"] = "pending"
        elif args.testing == "q17_ok":
            state["q17_passed"] = True
            state["testing_status"] = "passed" if state["q19_passed"] else "pending"
        elif args.testing == "q19_ok":
            state["q19_passed"] = True
            state["testing_status"] = "passed" if state["q17_passed"] else "pending"
        elif args.testing == "passed":
            state["q17_passed"] = True
            state["q19_passed"] = True
            state["testing_status"] = "passed"

    # Apply T3 only if Stage 3 testing passed
    if args.t3 and state["testing_status"] == "passed":
        state["t3"] = True

    after_c = compute_conclusions(state)
    just_derived = {k for k, v in after_c.items() if v and not before_c[k]}

    # Track stuck turns on same focus premise
    new_focus = current_focus_key(state)
    made_progress = bool(just_flipped or just_derived or args.testing in ("q17_ok", "q19_ok", "passed"))
    if made_progress or new_focus != state.get("last_focus"):
        state["stuck_turns"] = 0
    else:
        state["stuck_turns"] = int(state.get("stuck_turns", 0)) + 1
    state["last_focus"] = new_focus

    # Determine whether to show coaching
    if state["coach_mode"] == "on":
        show_coaching = True
    elif state["coach_mode"] == "off":
        show_coaching = False
    else:  # auto
        show_coaching = bool(guardrail is not None or state["stuck_turns"] >= 2)

    coaching_block = (
        build_coaching_block(state, guardrail, args.objection, questions, rebuttals)
        if show_coaching
        else None
    )

    warnings = lint_reply(args.check_reply) if args.check_reply else []

    args.state.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "advance_listener": True,
        "coach_mode": state["coach_mode"],
        "guardrail": guardrail,
        "show_coaching": show_coaching,
        "debrief_ready": "T3" in just_derived,
        "focus": new_focus,
        "stuck_turns": state["stuck_turns"],
        "progress_block": render_progress_block(state, just_flipped, just_derived),
        "coaching_block": coaching_block,
        "reply_lint_warnings": warnings,
    }


def cmd_status(args: argparse.Namespace) -> dict[str, Any]:
    if not args.state.exists():
        raise SystemExit(f"State file not found: {args.state}. Run `init` first.")
    state = json.loads(args.state.read_text(encoding="utf-8"))
    return {
        "state": state,
        "conclusions": compute_conclusions(state),
        "focus": current_focus_key(state),
        "progress_block": render_progress_block(state, set(), set()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="NeedGod roleplay deterministic state engine")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init")
    p_init.add_argument("--persona", choices=list(PERSONA_PRESETS.keys()), default="moralist")
    p_init.add_argument("--preset", type=str, default=None, help="Override preset fulfilled premises, e.g. P0,P1a,P1b,P1c,P1d")
    p_init.add_argument("--coach", choices=["auto", "on", "off"], default="auto")
    p_init.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    p_init.add_argument("--json", action="store_true", help="Output raw JSON instead of ready-to-copy markdown")

    p_turn = sub.add_parser("turn")
    p_turn.add_argument("--flip", type=str, default="")
    p_turn.add_argument("--unflip", type=str, default="", help="Mark premises as unfulfilled when exposed in testing")
    p_turn.add_argument("--stage-attempt", type=int, choices=[1, 2, 3, 4], default=None)
    p_turn.add_argument("--testing", choices=["pending", "loop", "q17_ok", "q19_ok", "passed"], default=None)
    p_turn.add_argument("--t3", action="store_true")
    p_turn.add_argument("--coach", choices=["auto", "on", "off"], default=None)
    p_turn.add_argument("--hint", action="store_true")
    p_turn.add_argument("--objection", type=str, default=None)
    p_turn.add_argument("--check-reply", type=str, default=None)
    p_turn.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    p_turn.add_argument("--json", action="store_true", help="Output raw JSON instead of ready-to-copy markdown")

    p_status = sub.add_parser("status")
    p_status.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    p_status.add_argument("--json", action="store_true", help="Output raw JSON instead of ready-to-copy markdown")

    args = parser.parse_args()
    if args.cmd == "init":
        out = cmd_init(args)
    elif args.cmd == "turn":
        out = cmd_turn(args)
    else:
        out = cmd_status(args)

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return

    meta = {k: v for k, v in out.items() if k not in ("progress_block", "coaching_block")}
    print(json.dumps(meta, ensure_ascii=False))
    if out.get("progress_block"):
        print("\n--- PROGRESS_BLOCK (copy verbatim) ---")
        print(out["progress_block"])
    if out.get("coaching_block"):
        print("\n--- COACHING_BLOCK (copy verbatim) ---")
        print(out["coaching_block"])


if __name__ == "__main__":
    main()
