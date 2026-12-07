#!/usr/bin/env python3
"""Lint a recorded markdown roleplay transcript for spec/format/4th-wall bugs."""

from __future__ import annotations

import argparse, json, re, sys
from pathlib import Path

FOURTH_WALL = [
    *(
        re.compile(rf"(?<![A-Za-z0-9]){p}(?![A-Za-z0-9])")
        for p in (r"[Qq]\d{1,2}[ab]?", r"P[0-2][a-d]?", r"T[1-3][ab]?")
    ),
    re.compile(
        r"(律法階段|福音階段|測驗階段|栽培階段|跳關|未接受測試|通過檢驗|回圈重溫)"
    ),
]


def lint_transcript(path: Path) -> tuple[bool, dict]:
    text = path.read_text(encoding="utf-8")
    matches = list(re.finditer(r"^###\s+(Turn\s+\d+.*)$", text, re.MULTILINE))
    issues: list[str] = []
    stats = {
        "turns_checked": len(matches),
        "fourth_wall_violations": 0,
        "glitched_lock_icons": 0,
        "escaped_newline_artifacts": 0,
        "progress_block_format_errors": 0,
        "hint_turn_listener_leaks": 0,
    }
    for i, m in enumerate(matches):
        title = m.group(1).strip()
        body = text[
            m.end() : matches[i + 1].start() if i + 1 < len(matches) else len(text)
        ]
        if (idx := body.find("**Simulator:**")) == -1:
            continue
        user_lines = [
            ln.strip()
            for ln in body[:idx].splitlines()
            if ln.strip() and not ln.strip().startswith("**User:**")
        ]
        sim_part = body[idx:]
        quotes = [
            ln[1:].strip()
            for ln in sim_part.splitlines()
            if ln.lstrip().startswith(">")
        ]
        if user_lines == ["提示"] and quotes:
            stats["hint_turn_listener_leaks"] += 1
            issues.append(f"{title}: `提示` turn generated a listener blockquote")
        for pat in FOURTH_WALL:
            if fm := pat.search(" ".join(quotes)):
                stats["fourth_wall_violations"] += 1
                issues.append(
                    f"{title}: Fourth-wall leak in listener reply: {fm.group(0)!r}"
                )
        if not (pb := re.search(r"```text\n(.*?)\n```", sim_part, re.DOTALL)):
            stats["progress_block_format_errors"] += 1
            issues.append(f"{title}: Missing ```text progress block")
        else:
            c = pb.group(1)
            if len(c.splitlines()) != 3:
                stats["progress_block_format_errors"] += 1
                issues.append(
                    f"{title}: Progress block has {len(c.splitlines())} lines (expected 3)"
                )
            if "✨🔒" in c:
                stats["glitched_lock_icons"] += 1
                issues.append(f"{title}: Glitched `✨🔒` icon in progress block")
            if "\\n" in c:
                stats["escaped_newline_artifacts"] += 1
                issues.append(f"{title}: Escaped `\\n` artifact in progress block")
    return not issues, {"passed": not issues, "stats": stats, "issues": issues}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        description="Lint a recorded needgod-roleplay-sim transcript"
    )
    ap.add_argument("--transcript", type=Path, required=True)
    ok, report = lint_transcript(ap.parse_args().transcript)
    print(
        "\n=== Transcript Lint Report ===\n"
        + json.dumps(report, ensure_ascii=False, indent=2)
    )
    sys.exit(0 if ok else 1)
