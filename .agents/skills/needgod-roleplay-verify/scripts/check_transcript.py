#!/usr/bin/env python3
"""Automated verification suite for needgod-roleplay-sim.

Modes:
  --unit-test          Run deterministic unit tests against needgod-roleplay-sim/scripts/sim_state.py
  --transcript PATH    Lint a recorded markdown roleplay transcript for spec/format/4th-wall bugs
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SIM_STATE_SCRIPT = (
    Path(__file__).resolve().parent.parent.parent
    / "needgod-roleplay-sim"
    / "scripts"
    / "sim_state.py"
)

FOURTH_WALL_PATTERNS = [
    re.compile(r"\bQ\d{1,2}[ab]?\b", re.IGNORECASE),
    re.compile(r"\bP[0-2][a-d]?\b"),
    re.compile(r"\bT[1-3][ab]?\b"),
    re.compile(r"(律法階段|福音階段|測驗階段|栽培階段|跳關|未接受測試|通過檢驗|回圈重溫)"),
]


def run_sim(state_file: Path, *args: str) -> dict[str, Any]:
    cmd = [sys.executable, str(SIM_STATE_SCRIPT), *args, "--state", str(state_file), "--json"]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def run_unit_tests() -> tuple[bool, list[str]]:
    results: list[str] = []
    passed = True

    with tempfile.TemporaryDirectory() as tmpdir:
        state_file = Path(tmpdir) / "state.json"

        def check(name: str, cond: bool, detail: str = "") -> None:
            nonlocal passed
            if cond:
                results.append(f"PASS: {name}")
            else:
                passed = False
                results.append(f"FAIL: {name}" + (f" ({detail})" if detail else ""))

        # 1. Default init
        o = run_sim(state_file, "init", "--persona", "moralist")
        check("init_default_p0", "🌍創造主✅" in o["progress_block"])
        check("init_auto_quiet", o["show_coaching"] is False)
        check("init_3_lines", len(o["progress_block"].splitlines()) == 5)

        # 2. Stage 1->2 guardrail
        o = run_sim(state_file, "turn", "--stage-attempt", "2")
        check("guardrail_stage1_to_2", o["guardrail"] == "stage1_to_2" and o["show_coaching"])
        check("verbatim_coaching_q2", "Q2：" in (o["coaching_block"] or ""))

        # 3. Hint does not advance listener
        o = run_sim(state_file, "turn", "--hint")
        check("hint_no_advance", o["advance_listener"] is False and o["show_coaching"])

        # 4. Law flips -> T1 newly derived with ✨✅ (never ✨🔒)
        o = run_sim(state_file, "turn", "--flip", "P1a,P1b,P1c,P1d")
        check(
            "t1_newly_derived_icon",
            "✨✅應下地獄" in o["progress_block"] and "✨🔒" not in o["progress_block"],
        )

        # 5. Gospel flips -> T2a & T2b newly derived with ✨✅
        o = run_sim(state_file, "turn", "--flip", "P2a,P2b,P2c")
        check(
            "t2_newly_derived_icons",
            "✨✅只有信耶穌上天堂" in o["progress_block"]
            and "✨✅100%得救把握" in o["progress_block"]
            and "✨🔒" not in o["progress_block"],
        )

        # 6. Stage 3->4 guardrail + fourth-wall linter
        o = run_sim(
            state_file,
            "turn",
            "--stage-attempt",
            "4",
            "--check-reply",
            "你頭先仲未問我 Q17，又跳去栽培階段！",
        )
        check("guardrail_stage3_to_4", o["guardrail"] == "stage3_to_4")
        check("fourth_wall_linter", len(o["reply_lint_warnings"]) >= 2)

        # 7. Stage 3 dual-gating (Q17 alone does not pass; Q17 + Q19 passes)
        o = run_sim(state_file, "turn", "--testing", "q17_ok")
        check("testing_q17_only_pending", "⏳待檢驗" in o["progress_block"])
        o = run_sim(state_file, "turn", "--testing", "q19_ok")
        check("testing_q17_and_q19_passed", "✅通過檢驗" in o["progress_block"])

        # 8. T3 -> debrief_ready
        o = run_sim(state_file, "turn", "--t3")
        check("t3_debrief_ready", o["debrief_ready"] is True and "✨✅行善出於感恩" in o["progress_block"])

        # 9. Coach mode off hides coaching even on guardrail
        o = run_sim(state_file, "init", "--persona", "moralist", "--coach", "off")
        o = run_sim(state_file, "turn", "--stage-attempt", "2")
        check("coach_off_hides_on_guardrail", o["show_coaching"] is False)

        # 10. Christian preset derives skip purely from fulfilled premises (no hardcoded skip flag)
        o = run_sim(state_file, "init", "--persona", "christian")
        lines = o["progress_block"].splitlines()
        check(
            "christian_skip_3_lines",
            len(lines) == 5 and "[⏭已跳過]" in lines[1] and "[⏭已跳過]" in lines[2],
        )
        st = run_sim(state_file, "status")
        check("no_hardcoded_skip_flag", "skip_law_gospel" not in st["state"])

        # 11. Unflipping a premise in Testing dynamically expands the skipped Gospel stage
        o = run_sim(state_file, "turn", "--unflip", "P2c")
        lines = o["progress_block"].splitlines()
        check(
            "unflip_expands_skipped_stage",
            "[⏭已跳過]" in lines[1]
            and "[⏭已跳過]" not in lines[2]
            and "❌單靠耶穌" in lines[2]
            and "🔒100%得救把握" in lines[2],
        )

        # 12. Custom --preset with Law fulfilled skips ONLY Law, keeping Gospel active
        o = run_sim(state_file, "init", "--persona", "moralist", "--preset", "P0,P1a,P1b,P1c,P1d")
        lines = o["progress_block"].splitlines()
        check(
            "preset_law_only_skip",
            "[⏭已跳過]" in lines[1] and "❌耶穌承擔100%" in lines[2],
        )

        # 13. Default non-JSON output has raw multiline PROGRESS_BLOCK (no escaped \n)
        proc = subprocess.run(
            [sys.executable, str(SIM_STATE_SCRIPT), "init", "--persona", "moralist", "--state", str(state_file)],
            capture_output=True,
            text=True,
            check=True,
        )
        check("default_output_raw_markdown", "--- PROGRESS_BLOCK" in proc.stdout and "\\n🎯測驗" not in proc.stdout)

    return passed, results


def lint_transcript(path: Path) -> tuple[bool, dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    # Split into ### Turn N sections
    turn_matches = list(re.finditer(r"^###\s+(Turn\s+\d+.*)$", text, re.MULTILINE))
    issues: list[str] = []
    stats = {
        "turns_checked": len(turn_matches),
        "fourth_wall_violations": 0,
        "glitched_lock_icons": 0,
        "escaped_newline_artifacts": 0,
        "progress_block_format_errors": 0,
        "hint_turn_listener_leaks": 0,
    }

    for i, m in enumerate(turn_matches):
        title = m.group(1).strip()
        start = m.end()
        end = turn_matches[i + 1].start() if i + 1 < len(turn_matches) else len(text)
        body = text[start:end]

        sim_idx = body.find("**Simulator:**")
        if sim_idx == -1:
            continue
        user_part = body[:sim_idx]
        sim_part = body[sim_idx:]

        # Extract listener blockquote lines
        quote_lines = [ln[1:].strip() for ln in sim_part.splitlines() if ln.lstrip().startswith(">")]
        quote_text = " ".join(quote_lines)

        # Check 1: Hint turn should not have a listener blockquote
        user_lines = [ln.strip() for ln in user_part.splitlines() if ln.strip() and not ln.strip().startswith("**User:**")]
        if user_lines == ["提示"] and quote_lines:
            stats["hint_turn_listener_leaks"] += 1
            issues.append(f"{title}: `提示` turn generated a listener blockquote")

        # Check 2: Fourth-wall violations inside listener blockquote
        for pat in FOURTH_WALL_PATTERNS:
            fm = pat.search(quote_text)
            if fm:
                stats["fourth_wall_violations"] += 1
                issues.append(f"{title}: Fourth-wall leak in listener reply: {fm.group(0)!r}")

        # Check 3: Progress block format (must be 3 lines inside ```text ... ```)
        pb_match = re.search(r"```text\n(.*?)\n```", sim_part, re.DOTALL)
        if not pb_match:
            stats["progress_block_format_errors"] += 1
            issues.append(f"{title}: Missing ```text progress block")
        else:
            pb_content = pb_match.group(1)
            pb_lines = pb_content.splitlines()
            if len(pb_lines) != 3:
                stats["progress_block_format_errors"] += 1
                issues.append(f"{title}: Progress block has {len(pb_lines)} lines (expected 3)")
            if "✨🔒" in pb_content:
                stats["glitched_lock_icons"] += 1
                issues.append(f"{title}: Glitched `✨🔒` icon in progress block")
            if "\\n" in pb_content:
                stats["escaped_newline_artifacts"] += 1
                issues.append(f"{title}: Escaped `\\n` artifact in progress block")

    passed = len(issues) == 0
    return passed, {"passed": passed, "stats": stats, "issues": issues}


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify needgod-roleplay-sim skill and transcripts")
    parser.add_argument("--unit-test", action="store_true", help="Run sim_state.py unit tests")
    parser.add_argument("--transcript", type=Path, default=None, help="Lint a recorded markdown transcript")
    args = parser.parse_args()

    if not args.unit_test and not args.transcript:
        parser.error("Provide --unit-test and/or --transcript PATH")

    overall_ok = True

    if args.unit_test:
        ok, results = run_unit_tests()
        overall_ok = overall_ok and ok
        print("=== sim_state.py Unit Tests ===")
        for line in results:
            print(line)

    if args.transcript:
        ok, report = lint_transcript(args.transcript)
        overall_ok = overall_ok and ok
        print("\n=== Transcript Lint Report ===")
        print(json.dumps(report, ensure_ascii=False, indent=2))

    sys.exit(0 if overall_ok else 1)


if __name__ == "__main__":
    main()
