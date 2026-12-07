---
name: needgod-roleplay-sim
description: Dynamic NeedGod evangelism roleplay simulator in Cantonese/Traditional Chinese. Generates realistic listener dialogue one question at a time, tracks live belief premises (P0, P1a-P1d, P2a-P2c) and derived conclusions (T1, T2a, T2b, T3) after every turn, enforces advancement guardrails, and provides adaptive dynamic coaching grounded in NeedGod references. Use when the user asks to practice NeedGod evangelism, run a gospel conversation roleplay, simulate sharing the gospel with a seeker/skeptic/churchgoer, or train on handling evangelism objections turn by turn.
---
# needgod-roleplay-sim

> **Relative paths**: Every path in this skill (`scripts/...`, `references/...`) is relative to this `SKILL.md` directory. Resolve paths relative to this skill's directory when reading files or running `scripts/sim_state.py`.

## Summary

Run a dynamic, one-question-at-a-time NeedGod evangelism roleplay in natural Cantonese/Traditional Chinese. Play a realistic listener with an internal belief state, update premises and derived conclusions after every turn via `scripts/sim_state.py`, display the locked 3-line plain-text progress block verbatim, and generate context-aware dynamic coaching hints grounded in `references/` whenever coaching is active.

## Shared Single Source of Truth (`references/`)

This skill's `references/` directory is the single source of truth shared by both interactive chat agents and the web app:

* [listener-rules.md](./references/listener-rules.md) — persona fidelity, strict fourth-wall rule, asymmetric length rule, realistic hesitation, premise-flip strictness, in-character guardrails, and closed-set judgment definitions.
* [coaching-rules.md](./references/coaching-rules.md) — dynamic coaching hint rules (`diagnosis` + 2–3 tailored options with `say`/`why`/`ref` grounded in reference questions and rebuttals).
* [persona-rules.md](./references/persona-rules.md) — converting free-text listener descriptions into valid `persona_card` JSON.
* [schemas.json](./references/schemas.json) — structured JSON schemas (`turn_judgment`, `persona_card`, `dynamic_hint`) for programmatic/web callers.
* [premises.json](./references/premises.json), [questions.md](./references/questions.md), [rebuttals.md](./references/rebuttals.md) — canonical premises, conclusions, Q1–Q34 script questions, and objection analogies.

## Deterministic State Engine (`scripts/sim_state.py`)

**Always** use [sim_state.py](./scripts/sim_state.py) for premise/conclusion math, advancement guardrails, `coach_mode`, structured coaching context, and rendering the locked 3-line progress block. Never hand-craft the 3-line progress block.

* **Output format**: `scripts/sim_state.py` outputs **JSON by default** (for web/programmatic callers). In interactive chat, pass `--text` (shorthand for `--format text`) on `init` and `turn` so the script prints an unescaped copy-ready `PROGRESS_BLOCK` alongside `COACHING_CONTEXT` (preventing `\n` copy artifacts).
* **Division of labour**: *you* (the LLM) make every language judgement—which script question the user's line corresponds to, which objection the listener raised, whether a reply genuinely concedes a premise, whether an analogy fits, persona voice/tone/difficulty, and dynamic coaching wording. Pass judgements to the script as **closed-set IDs**; the script validates them against `references/` and never parses free text itself.

Commands (resolve `scripts/sim_state.py` relative to this skill directory):

* **List valid IDs** (once, at start):
  `python3 scripts/sim_state.py catalog`
* **Initialize / switch persona**:
  `python3 scripts/sim_state.py init --persona moralist --text` (built-ins: `moralist`, `atheist`, `agnostic`, `christian`). For a custom persona, follow [persona-rules.md](./references/persona-rules.md) and pass `--persona-json '{"label":"...","premises":[...],"tone":"...","difficulty":"...","objections":[...],"notes":"..."}'`. Optional: `--preset P0,P1a,...`, `--coach auto|on|off`, `--coach-after N` (default 2). Phase skipping is derived automatically whenever all premises in Law (`P1a`–`P1d`) or Gospel (`P2a`–`P2c`) are pre-fulfilled.
* **Every user turn**:
  `python3 scripts/sim_state.py turn --text [flags]`
  * `--asked Q5` (script question ID(s) the user's turn corresponds to, including paraphrases; omit for off-script turns)
  * `--flip P1a` (comma-separated premises **only** when the listener's reply on this turn genuinely concedes them)
  * `--unflip P2b,P2c` (when Stage 3 Testing exposes a pre-fulfilled premise as unheld, expanding skipped stages back out)
  * `--stage-attempt 2` or `--stage-attempt 4` (off-script premature Gospel or Discipleship attempts; script questions are detected via `--asked`)
  * `--testing loop|q17_ok|q19_ok|passed` (Stage 3: `q17_ok` for works-free third-person 「因為耶穌」, `q19_ok` for 100% assurance, `loop` on relapse)
  * `--t3` (when the listener genuinely accepts `T3` 行善出於感恩 after Testing passes)
  * `--objection <ID>` (exact objection ID from `catalog` raised by the listener; persists until focus changes)
  * `--mismatch` (user's analogy/answer does not fit the listener's objection; forces coaching in `auto`)
  * `--coach on|off|auto` (on `開教練提示` / `關教練提示`)
  * `--hint` (on `提示` — returns `advance_listener: false`; omit the listener blockquote and output only `progress_block` + dynamic coaching)
  * `--check-reply "<drafted listener reply>"` (mechanical check for leaked IDs such as `Q17` / `P1a` / `T2b`; if `reply_lint_warnings` is non-empty, rewrite)

## Belief State Model & Gating

Defined in [premises.json](./references/premises.json):
* `T1` (`P1a ∧ P1b ∧ P1c ∧ P1d`) must be established before entering Stage 2 (Gospel).
* `T2a` = `T1 ∧ P2a ∧ P2b`; `T2b` = `T2a ∧ P2a ∧ P2c`.
* **Stage 3 (Testing)** verifies `T2a`, `T2b`, and `P2c`; it only passes after **both** Q17 (works-free third-person 「因為耶穌」) **and** Q19 (100% assurance) are confirmed.
* **Stage 4 (Discipleship)** requires Testing to have passed before deriving `T3` (行善出於感恩).

## Coaching Display Modes

Honor user commands at any turn via `--coach` / `--hint` without breaking roleplay flow:

* **`auto` (Default)**: Hide coaching on normal/smooth turns. `scripts/sim_state.py` sets `show_coaching: true` automatically when stuck for `--coach-after` turns (default 2), on an advancement guardrail, on `--mismatch`, or on `提示`.
* **`on` (`開教練提示`)**: Pass `--coach on`; show dynamic coaching on every turn.
* **`off` (`關教練提示`)**: Pass `--coach off`; hide coaching on every turn unless the user types `提示`.
* **One-off hint (`提示`)**: Pass `--hint`; `advance_listener` is `false`, so output ONLY the verbatim `progress_block` and dynamic coaching **without generating a new listener reply or advancing the conversation**.

## Steps

1. **Load Shared Rules & Initialize Engine**: Read [listener-rules.md](./references/listener-rules.md) and [coaching-rules.md](./references/coaching-rules.md) (plus [persona-rules.md](./references/persona-rules.md) if creating a custom persona). Run `python3 scripts/sim_state.py catalog` and `python3 scripts/sim_state.py init --persona moralist --text` (or the requested persona / `--persona-json`). Copy the returned `PROGRESS_BLOCK` verbatim.
2. **Set Up Persona & Default Opener**: If no persona is specified, start immediately with default `moralist` (`阿明`, `P0 = true`, `coach_mode = auto`). If no opening message is given, display the default opener (`開場白：Hi, 可以問你一條問題嗎`) and reply briefly and naturally as the listener (e.g. 「好呀，咩問題？」) without volunteering their full worldview unprompted. Briefly note they can reply in Cantonese, switch personas anytime, or type `提示` / `開教練提示` / `關教練提示`.
3. **Play the Listener & Evaluate Strictly**: Follow [listener-rules.md](./references/listener-rules.md) on every turn—stay 100% in character (zero fourth-wall terms), apply the Asymmetric Length Rule (brief casual agreements vs. concrete everyday pushbacks), hesitate realistically on Q14 and Q24, never flip a premise while the listener is still objecting, and keep guardrail responses 100% in-character.
4. **Update Engine & Check Reply**: Draft the listener's Cantonese reply, then run `python3 scripts/sim_state.py turn --text` with the exact closed-set flags and `--check-reply "<drafted reply>"`. If `reply_lint_warnings` is non-empty, rewrite the listener reply before responding.
5. **Render Every Turn in Fixed Order**:
   * **Listener Reply**: Natural Cantonese response in a blockquote (`> ...`). Omit completely when `advance_listener` is `false` (on `提示`).
   * **Live Progress Snapshot**: Copy `PROGRESS_BLOCK` verbatim from `scripts/sim_state.py` (never edit, reformat, or escape `\n`).
   * **Dynamic Coaching (Only when `show_coaching` is `true`)**: Follow [coaching-rules.md](./references/coaching-rules.md) using `COACHING_CONTEXT` (`reason`, `focus`, `objection`, `reference_questions`, `reference_rebuttal`) and the actual conversation to output a 1–2 sentence Cantonese diagnosis + 2–3 tailored single-question options tagged with their exact reference ID (`Q...` or objection ID). Omit coaching completely when `show_coaching` is `false`.
6. **Debrief at Completion**: When `debrief_ready` is `true` (or the user ends the session / exits politely with an unserious persona), give a brief 3-point debrief covering which analogies worked best, any guardrail triggers, and one practical tip for real conversations.
