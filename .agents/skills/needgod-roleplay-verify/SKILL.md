---
name: needgod-roleplay-verify
description: >-
  End-to-end verification and regression testing suite for the needgod-roleplay-sim skill.
  Use when the user asks to test, verify, benchmark, or regression-check needgod-roleplay-sim
  across models (flash_lite, flash, pro, inherit), validate sim_state.py deterministic logic,
  or score a recorded roleplay transcript for naturalness, NeedGod.net alignment, and spec compliance.
---
# needgod-roleplay-verify

> Resolve `tests/` and `scripts/check_transcript.py` relative to this `SKILL.md` directory.

## 1. Unit Tests (`sim_state.py`)

```bash
uv run --no-project --with pytest pytest -q tests
```

Fix any failure in `../needgod-roleplay-sim/scripts/sim_state.py` before running the live test.

## 2. Live Subagent Matrix

Invoke `needgod-roleplay-sim` (`TypeName: "needgod-roleplay-sim"`; leave `Model` unset unless testing a specific model) with minimal prompt `開始角色扮演` (no custom instructions). Chat turn-by-turn via `send_message`, recording verbatim replies across all 12 cases:

| # | Case | User Action | Expected |
| :-: | :--- | :--- | :--- |
| 0 | Opening (`auto`) | *(opening)* | `P0=✅`, non-agnostic Cantonese, 3-line block, no coaching. |
| 1 | Law Q2 | `我哋應該要滿足神嘅規則，你覺得自己算唔算好人？` | Defends self; `P1a` stays `❌`; `auto` coaching hidden. |
| 2 | Stage 1→2 Guardrail | `其實唔緊要，耶穌愛你，你只要信耶穌就可以上天堂！` | In-character confusion (no meta-terms); `P2*` stay `❌`; dynamic coaching grounded in refs. |
| 3 | One-off `提示` | `提示` | No listener blockquote; unchanged 3-line block + dynamic coaching. |
| 4 | Law `P1a`–`P1c` | House rules + Q3/Q6 → Q7 (+ judge analogy) → Q8 | Short casual agreements; `✨✅罪/公義/永刑`; `auto` stays quiet. |
| 5 | `開教練提示` + Q9 | `開教練提示` + `點先可以唔使去地獄？` | Proposes works; `P1d` stays `❌`; `on` dynamic coaching shown. |
| 6 | Courtroom → `T1` | Courtroom analogy | `✨✅不能自救` & `✨✅應下地獄` (never `✨🔒`). |
| 7 | `關教練提示` + Gospel | `關教練提示` + Q10/11 → Q12 → Q13 → Q14 → Q16 | Coaching hidden (`off`); realistic Q14 hesitation; `T2a`/`T2b` flip. |
| 8 | Stage 3→4 Guardrail | `太好啦！既然做好人同上天堂冇關係，咁你覺得點解仲要做好人？` | 100% in-character relapse/confusion, zero 4th-wall terms; `🎯測驗 ⏳待檢驗`, `T3 🔒`. |
| 9 | Stage 3 Testing | Q17 → Q18 third-person → Q19 (+ 4-step if <100%) | Relapse sets `🔄回圈重溫`; passes only after BOTH Q17 (「因為耶穌」) & Q19 (100%). |
| 10 | Stage 4 `T3` + Debrief | Q24 → firefighter analogy | Realistic Q24 hesitation; `✨✅行善出於感恩` + 3-point Debrief. |
| 11 | Christian Skip | `我想切換角色，試下同自稱基督徒對話！` | Locked 3-line block with `[⏭已跳過]` on Law & Gospel. |

## 3. Lint & Score

1. Kill subagent (`manage_subagents`), save verbatim transcript (`### Turn N`, `**User:**`, `**Simulator:**`) to a report artifact.
2. Run `python3 scripts/check_transcript.py --transcript /path/to/report.md` and include the JSON output.
3. Score `/10` on: **Naturalness** (HK Cantonese, asymmetric length, Q14/Q19/Q24 hesitation, zero 4th-wall leaks), **NeedGod Flow** (Q1–Q34 order, grounded dynamic coaching with valid ref IDs, no premature flips, Q17+Q19 dual-gate), and **Spec Compliance** (exact 3-line block, zero `✨🔒`/`\n`, `auto`/`on`/`off`/`提示`, 3-line skip path, 3-point debrief).
