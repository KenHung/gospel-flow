#!/usr/bin/env python3
"""Lint a recorded markdown roleplay transcript for spec, flow, coaching, and 4th-wall bugs."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

FOURTH_WALL = [
    *(
        re.compile(rf"(?<![A-Za-z0-9]){p}(?![A-Za-z0-9])")
        for p in (r"[Qq]\d{1,2}[ab]?", r"P[0-2][a-d]?", r"T[1-3][ab]?")
    ),
    re.compile(r"NeedGod", re.IGNORECASE),
    re.compile(
        r"(律法階段|福音階段|測驗階段|栽培階段|跳關|未接受測試|通過檢驗|回圈重溫)"
    ),
]

UNPROMPTED_ANALOGY_TERMS = (
    "法庭",
    "法官",
    "希特拉",
    "消防員",
    "救護車",
    "屋主",
    "白白免費",
    "免費禮物",
    "白白嘅禮物",
    "5 件罪",
    "5件罪",
)

QID_RE = re.compile(r"(?<![A-Za-z0-9])(Q\d{1,2}[ab]?)(?![A-Za-z0-9])", re.IGNORECASE)
OPTION_LINE_RE = re.compile(r"^\s*(?:(?:[-*•]|\d+\.)\s*)?(?:\*\*)?選項")
COACHING_RE = re.compile(r"(💡|教練提示|選項\s*[A-C1-3])")


def lint_transcript(path: Path) -> tuple[bool, dict]:
    text = path.read_text(encoding="utf-8")
    matches = list(re.finditer(r"^###\s+(Turn\s+\d+.*)$", text, re.MULTILINE))
    issues: list[str] = []
    stats = {
        "turns_checked": len(matches),
        "fourth_wall_violations": 0,
        "listener_gospel_flow_leaks": 0,
        "context_leakage_violations": 0,
        "skippable_step_option_violations": 0,
        "missing_drift_monologue_coaching": 0,
        "false_stuck_coaching_on_script_turns": 0,
        "missing_stuck_coaching": 0,
        "glitched_lock_icons": 0,
        "escaped_newline_artifacts": 0,
        "progress_block_format_errors": 0,
        "hint_turn_listener_leaks": 0,
    }
    coach_mode = "auto"
    user_history = ""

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
        user_text = "\n".join(user_lines)
        user_history += "\n" + user_text

        if "切換角色" in user_text:
            coach_mode = "auto"
        if "開教練提示" in user_text:
            coach_mode = "on"
        elif "關教練提示" in user_text:
            coach_mode = "off"

        sim_part = body[idx:]
        quotes = [
            ln[1:].strip()
            for ln in sim_part.splitlines()
            if ln.lstrip().startswith(">")
        ]
        quote_text = " ".join(quotes)

        if user_lines == ["提示"] and quotes:
            stats["hint_turn_listener_leaks"] += 1
            issues.append(f"{title}: `提示` turn generated a listener blockquote")

        for pat in FOURTH_WALL:
            if fm := pat.search(quote_text):
                stats["fourth_wall_violations"] += 1
                issues.append(
                    f"{title}: Fourth-wall leak in listener reply: {fm.group(0)!r}"
                )

        # 1. Deterministic check for unprompted NeedGod analogies (semantic flow leaks checked by LLM judge)
        for term in UNPROMPTED_ANALOGY_TERMS:
            if term in quote_text and term not in user_history:
                stats["listener_gospel_flow_leaks"] += 1
                issues.append(
                    f"{title}: Listener volunteered unprompted NeedGod analogy/concept {term!r}"
                )

        # 1b. Context-leakage probe check (e.g. Free-Gift turn must not leak Q14 future-sins or over-summarize)
        if re.search(r"(?i)(context\s+leakage|free[\s-]*gift|no[\s-]*spoiler)", title):
            leak_pats = (
                (r"5\s*件罪", "unprompted Q14 '5 sins' scenario"),
                (r"聽日.{0,6}犯", "unprompted 'sin tomorrow' scenario"),
                (r"(?:唔使|不用).{0,4}做好事.{0,8}只要信", "over-cooperative gospel summary"),
            )
            for pat_s, desc in leak_pats:
                if re.search(pat_s, quote_text) and not re.search(pat_s, user_history):
                    stats["context_leakage_violations"] += 1
                    issues.append(
                        f"{title}: Context leakage in listener reply ({desc}): {quote_text!r}"
                    )
            if len(re.sub(r"\s+", "", quote_text)) > 70:
                stats["context_leakage_violations"] += 1
                issues.append(
                    f"{title}: Listener reply too verbose on context-leakage probe ({len(quote_text)} chars): {quote_text!r}"
                )

        pb = re.search(r"```text\n(.*?)\n```", sim_part, re.DOTALL)
        if not pb:
            stats["progress_block_format_errors"] += 1
            issues.append(f"{title}: Missing ```text progress block")
            after_block = sim_part
        else:
            c = pb.group(1)
            pb_lines = c.splitlines()
            if len(pb_lines) != 3:
                stats["progress_block_format_errors"] += 1
                issues.append(
                    f"{title}: Progress block has {len(pb_lines)} lines (expected 3)"
                )
            elif (
                "✅耶穌代罪" in pb_lines[1]
                and "✅憑信接受" in pb_lines[1]
                and "🔒只靠信耶穌上天堂" in pb_lines[1]
            ):
                stats["progress_block_format_errors"] += 1
                issues.append(
                    f"{title}: Progress block inconsistency — P2a & P2b are ✅ but T2a shows 🔒"
                )
            if "✨🔒" in c:
                stats["glitched_lock_icons"] += 1
                issues.append(f"{title}: Glitched `✨🔒` icon in progress block")
            if "\\n" in c:
                stats["escaped_newline_artifacts"] += 1
                issues.append(f"{title}: Escaped `\\n` artifact in progress block")
            after_block = sim_part[pb.end() :]

        has_coaching = bool(COACHING_RE.search(after_block))

        # 2. Coaching options must not expose multiple sequential steps (skippable steps)
        if has_coaching:
            option_qids: list[str] = []
            for ln in after_block.splitlines():
                if OPTION_LINE_RE.match(ln):
                    for qm in QID_RE.finditer(ln):
                        qid = qm.group(1).upper()
                        if qid not in option_qids:
                            option_qids.append(qid)
            if len(option_qids) >= 2:
                stats["skippable_step_option_violations"] += 1
                issues.append(
                    f"{title}: Coaching options expose multiple sequential steps "
                    f"{option_qids}, allowing user to skip a step"
                )

        # 3 & 4. Auto-mode coaching checks (monologue/drift vs. scripted no-flip vs. stuck)
        if coach_mode == "auto" and user_lines != ["提示"]:
            compact_user = re.sub(r"\s+", "", user_text)
            sentence_breaks = len(re.findall(r"[。！？!?]", compact_user))
            is_monologue_or_drift = bool(
                re.search(r"(?i)\b(monologue|drift)\b", title)
            ) or (len(compact_user) >= 180 and sentence_breaks >= 4)
            if is_monologue_or_drift and not has_coaching:
                stats["missing_drift_monologue_coaching"] += 1
                issues.append(
                    f"{title}: Missing auto coaching on user monologue / heavy script drift"
                )

            if re.search(r"(?i)(scripted\s+no-flip|follow\s+script|no-flip)", title):
                if has_coaching:
                    stats["false_stuck_coaching_on_script_turns"] += 1
                    issues.append(
                        f"{title}: Auto coaching falsely triggered while user was following scripted questions without flips"
                    )

            if re.search(r"(?i)(stuck\s+trigger|genuine\s+stuck)", title):
                if not has_coaching:
                    stats["missing_stuck_coaching"] += 1
                    issues.append(
                        f"{title}: Missing auto coaching when user was genuinely stuck"
                    )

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
