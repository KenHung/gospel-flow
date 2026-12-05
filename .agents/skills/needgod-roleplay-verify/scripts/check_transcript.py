#!/usr/bin/env python3
"""Automated verification suite for needgod-roleplay-sim.

Modes:
  --transcript PATH    Lint a recorded markdown roleplay transcript for spec/format/4th-wall bugs
(sim_state.py unit tests live in ../tests: uv run --with pytest pytest <tests dir>)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# Post-hoc transcript heuristic (report-only). ID tokens use ASCII lookarounds because `\b`
# does not fire between CJK characters and ASCII (e.g. 「問我Q17」).
_ID = r"(?<![A-Za-z0-9]){}(?![A-Za-z0-9])"
FOURTH_WALL_PATTERNS = [
    re.compile(_ID.format(r"[Qq]\d{1,2}[ab]?")),
    re.compile(_ID.format(r"P[0-2][a-d]?")),
    re.compile(_ID.format(r"T[1-3][ab]?")),
    re.compile(r"(律法階段|福音階段|測驗階段|栽培階段|跳關|未接受測試|通過檢驗|回圈重溫)"),
]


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
    parser.add_argument("--transcript", type=Path, required=True, help="Lint a recorded markdown transcript")
    args = parser.parse_args()

    overall_ok = True

    if args.transcript:
        ok, report = lint_transcript(args.transcript)
        overall_ok = overall_ok and ok
        print("\n=== Transcript Lint Report ===")
        print(json.dumps(report, ensure_ascii=False, indent=2))

    sys.exit(0 if overall_ok else 1)


if __name__ == "__main__":
    main()
