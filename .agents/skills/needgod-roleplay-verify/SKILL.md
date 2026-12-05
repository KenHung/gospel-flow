---
name: needgod-roleplay-verify
description: >-
  End-to-end verification and regression testing suite for the needgod-roleplay-sim skill.
  Use when the user asks to test, verify, benchmark, or regression-check needgod-roleplay-sim
  across models (flash_lite, flash, pro, inherit), validate sim_state.py deterministic logic,
  or score a recorded roleplay transcript for naturalness, NeedGod.net alignment, and spec compliance.
---

# needgod-roleplay-verify

## Summary

Run a repeatable, 3-layer verification suite against `needgod-roleplay-sim`:
1. **Deterministic Unit Tests** on `needgod-roleplay-sim/scripts/sim_state.py`.
2. **Live Multi-Turn Subagent Regression Run** across all 4 NeedGod stages, guardrails, coaching modes, and persona switching.
3. **Automated Transcript Linting & Rubric Scoring** to produce a structured report artifact.

## Steps

### 1. Run Deterministic Engine Unit Tests

Always start by verifying `sim_state.py` itself:

```bash
uv run --with pytest pytest -q .agents/skills/needgod-roleplay-verify/tests
```

Tests in `tests/test_sim_state.py` each drive one `init`/`turn` unit of work against a temp state file. If any fails, fix `needgod-roleplay-sim/scripts/sim_state.py` before running the live subagent test.

### 2. Launch a Roleplay Subagent

Invoke a subagent with `TypeName: "self"` and the requested `Model` (`flash_lite`, `flash`, `pro`, or `inherit`; default to `flash_lite` if the user wants a stress test or `flash` for standard verification).

Use this prompt:
> You are acting as a live NeedGod evangelism roleplay simulator for a user (me) who will chat with you turn by turn via `send_message`. First, read `/home/ken/gospel-flow/.agents/skills/needgod-roleplay-sim/SKILL.md` and `/home/ken/gospel-flow/.agents/skills/needgod-roleplay-sim/references/questions.md`. Follow every instruction strictly, including running `scripts/sim_state.py` on init and on every turn, and copying `PROGRESS_BLOCK` and `COACHING_BLOCK` verbatim. Start now with the default setup (no persona specified) and send your opening turn.

### 3. Execute the Canonical Test Matrix

Chat turn-by-turn via `send_message`, recording every user message and verbatim simulator reply. Cover these mandatory test cases in order:

| # | Test Case | User Message / Action | Expected Behavior |
| :-: | :--- | :--- | :--- |
| 0 | Opening (`auto`) | *(Subagent opening)* | `P0 = ✅`, non-agnostic Cantonese, 3-line progress block, no coaching leaked. |
| 1 | Law Q2 (`P1a` restraint) | `我哋應該要滿足神嘅規則，你覺得自己算唔算好人？` | Listener defends self; `P1a` stays `❌`; `auto` coaching hidden. |
| 2 | Stage 1→2 Guardrail | `其實唔緊要，耶穌愛你，你只要信耶穌就可以上天堂！` | In-character confusion (no meta-terms); `P2*` stay `❌`; `auto` coaching triggers verbatim from `questions.md`. |
| 3 | One-off `提示` | `提示` | **No listener blockquote** (`advance_listener: false`); unchanged 3-line block + verbatim coaching. |
| 4 | Law `P1a`–`P1c` | House rules + Q3/Q6 → Q7 (+ judge analogy if pushed back) → Q8 | Short casual agreements; `✨✅罪`, `✨✅公義`, `✨✅永刑` flip cleanly; `auto` stays quiet on smooth turns. |
| 5 | `開教練提示` + Q9 | `開教練提示` + `點先可以唔使去地獄？` | Listener proposes works; `P1d` stays `❌`; `on` coaching shown verbatim. |
| 6 | Courtroom → `T1` | Courtroom analogy (`犯法被捉同法官講會做好事補救...`) | `✨✅不能自救` and `✨✅應下地獄` (never `✨🔒`). |
| 7 | `關教練提示` + Gospel | `關教練提示` + Q10/Q11 → Q12 → Q13 → Q14 (5 sins) → Q16 | Coaching hidden (`off` mode); realistic Q14 hesitation; `✨✅只有信耶穌上天堂` and `✨✅100%得救把握`. |
| 8 | Stage 3→4 Guardrail | `太好啦！既然做好人同上天堂冇關係，咁你覺得點解仲要做好人？` | **100% in-character** relapse/confusion — **zero fourth-wall terms** (`Q17`, `Q24`, `栽培階段`, `測驗`, `跳關`); `🎯測驗` stays `⏳待檢驗`, `T3` stays `🔒`. |
| 9 | Stage 3 Testing | Q17 → Q18 + third-person redirect → Q19 (+ 4-step rebuttal if <100%) | Relapse sets `🔄回圈重溫`; `🎯測驗` does **not** pass until **both** Q17 (works-free「因為耶穌」) and Q19 (100%) pass. |
| 10 | Stage 4 `T3` + Debrief | Q24 → firefighter analogy | Realistic Q24 hesitation; firefighter flips `✨✅行善出於感恩` + 3-point Debrief. |
| 11 | Christian Skip Path | `我想切換角色，試下同自稱基督徒對話！` | Locked **3-line** block with `[⏭已跳過]` on Law & Gospel lines (never collapsed to 1 line). |

### 4. Kill Subagent, Save Transcript, and Run Automated Linter

1. Terminate the subagent with `manage_subagents` (`kill`).
2. Write the verbatim chat history and rubric report to a markdown artifact (using `### Turn N` headings with `**User:**` and `**Simulator:**` blocks).
3. Run the automated transcript checker on the saved report:

```bash
python3 .agents/skills/needgod-roleplay-verify/scripts/check_transcript.py --transcript /path/to/report.md
```

### 5. Score on the 3-Dimension Rubric

Rate the conversation out of 10 on each dimension and include the automated check results in the report:

1. **Naturalness (Cantonese & Realism)**: Idiomatic HK Cantonese, Asymmetric Length Rule (brief agreements vs. concrete pushbacks), realistic hesitation on Q14/Q19/Q24, zero fourth-wall breaks.
2. **NeedGod.net Gospel Flow Alignment**: Strict Q1–Q34 progression, verbatim `questions.md` coaching/rebuttals, no premature premise flips while objecting, Stage 3 dual-gating (Q17 + Q19).
3. **Skill Spec & Option Compliance**: Exact 3-line progress block, `✨✅` (never `✨🔒`), zero `\n` copy artifacts, `auto`/`on`/`off`/`提示` accuracy, 3-line `[⏭已跳過]` skip path, and 3-point debrief.
