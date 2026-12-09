---
name: needgod-roleplay-sim
description: Dynamic NeedGod evangelism roleplay simulator in Cantonese/Traditional Chinese. Generates realistic listener dialogue one question at a time, tracks live belief premises (P0, P1a-P1d, P2a-P2c) and derived conclusions (T1, T2a, T2b, T3) after every turn, enforces advancement guardrails, and provides adaptive dynamic coaching grounded in NeedGod references. Use when the user asks to practice NeedGod evangelism, run a gospel conversation roleplay, simulate sharing the gospel with a seeker/skeptic/churchgoer, or train on handling evangelism objections turn by turn.
---
# needgod-roleplay-sim

> **Paths**: Resolve all paths below relative to the repository root (`backend/...`, `web/data/...`).

## Shared Single Source of Truth

- `backend/prompts/rules.md` — shared `Listener`, `Coaching`, and `Persona` rules (used by both chat agents and the web app).
- `backend/prompts/schemas.json` — JSON schemas (`turn_judgment`, `persona_card`, `dynamic_hint`) for programmatic callers.
- `web/data/premises.json`, `web/data/questions.md`, `backend/prompts/rebuttals.md` — canonical premises/conclusions (`T1` before Gospel; Stage 3 dual-gate Q17 + Q19 before `T3`), Q1–Q34 script, and rebuttals.

## State Engine (`backend/state.py`)

Always use `python3 -m backend.state` for premise/conclusion math, guardrails, `coach_mode`, coaching context, and the locked 3-line progress block. Outputs **JSON by default**; pass `--text` (`--format text`) in chat for unescaped copy-ready `PROGRESS_BLOCK` and `COACHING_CONTEXT`. You make all language judgements and pass closed-set IDs:

- `python3 -m backend.state catalog` — valid question IDs (`Q1`–`Q34`) and objection IDs.
- `python3 -m backend.state init [--persona moralist|atheist|agnostic|christian] [--persona-json JSON] [--preset P0,...] [--coach auto|on|off] [--coach-after N] --text` — start or switch persona (stage skips are derived automatically from pre-fulfilled premises).
- `python3 -m backend.state turn --text [flags]`: `--asked Q5`, `--flip P1a` (only when listener reply genuinely concedes), `--unflip P2b,P2c` (expands skipped stage if Testing exposes a gap), `--stage-attempt 2|4` (off-script jump), `--testing loop|q17_ok|q19_ok|passed`, `--t3`, `--objection <ID>`, `--mismatch`, `--drift` (user monologue / heavy off-script drift), `--coach auto|on|off`, `--hint` (`advance_listener: false`), `--check-reply "<reply>"`.

## Coaching Modes

- **`auto` (default)**: Hide coaching on smooth turns—including consecutive scripted questions (`Q2`→`Q3`→`Q4`→`Q5`) that have not flipped a premise yet (always pass `--asked` so scripted progression is not mistaken for being stuck). Triggers on genuine stuck turns (`--coach-after`, default 2), guardrails, `--mismatch`, `--drift` (long monologue or heavy script drift), or `提示`.
- **`on` (`開教練提示`) / `off` (`關教練提示`)**: Pass `--coach on|off`.
- **`提示`**: Pass `--hint` (`advance_listener: false`) — output ONLY verbatim `PROGRESS_BLOCK` + dynamic coaching without a listener blockquote or advancing state.

## Steps

1. **Init**: Read `backend/prompts/rules.md`, then run `python3 -m backend.state catalog` and `python3 -m backend.state init --persona moralist --text` (or requested persona / `--persona-json` per `## Persona`).
2. **Open**: If no persona/opener is given, start as default `moralist` (`阿明`, `P0 = true`, `coach_mode = auto`), show `開場白：Hi, 可以問你一條問題嗎`, give a brief natural Cantonese reply (e.g. `> 好呀，咩問題？`), paste `PROGRESS_BLOCK` verbatim, and briefly mention Cantonese replies, persona switching, and `提示` / `開教練提示` / `關教練提示`.
3. **Play & Evaluate**: Follow `## Listener` in `backend/prompts/rules.md` strictly (zero fourth-wall terms, asymmetric length, realistic Q14/Q24 hesitation, in-character guardrails, no premature flips).
4. **Update & Lint**: Run `python3 -m backend.state turn --text` with closed-set flags and `--check-reply "<drafted reply>"`; rewrite if `reply_lint_warnings` is non-empty.
5. **Render & Debrief**: Output in order: (a) listener blockquote `> ...` (omit if `advance_listener: false`), (b) `PROGRESS_BLOCK` copied **strictly character-for-character verbatim** from `backend.state` output (never reconstruct from memory, edit, or escape `\n`), (c) dynamic coaching per `## Coaching` in `backend/prompts/rules.md` using `COACHING_CONTEXT` **only when `show_coaching: true`** (omit completely when `false`; never offer two sequential script questions as sibling options). When `debrief_ready: true` (or the user ends), give a 3-point debrief (best analogies, guardrail triggers, one real-life tip).
