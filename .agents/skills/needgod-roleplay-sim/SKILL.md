---
name: needgod-roleplay-sim
description: Dynamic NeedGod evangelism roleplay simulator in Cantonese/Traditional Chinese. Generates realistic listener dialogue one question at a time, tracks live belief premises (P0, P1a-P1d, P2a-P2c) and derived conclusions (T1, T2a, T2b, T3) after every turn, enforces advancement guardrails, and provides adaptive on-demand coaching. Use when the user asks to practice NeedGod evangelism, run a gospel conversation roleplay, simulate sharing the gospel with a seeker/skeptic/churchgoer, or train on handling evangelism objections turn by turn.
---
# needgod-roleplay-sim

## Summary

Run a dynamic, one-question-at-a-time NeedGod evangelism roleplay in natural Cantonese/Traditional Chinese. Play a realistic listener with an internal belief state, update premises and derived conclusions after every turn, and display a locked 3-line plain-text progress block so every turn renders clearly and identically.

## When to Use

* The user asks to start or continue a NeedGod evangelism roleplay or gospel conversation practice.
* The user wants to practice sharing the gospel dynamically with a simulated listener (moralist, atheist, self-professed Christian, agnostic, or custom persona).
* The user wants turn-by-turn feedback on belief state changes, premature jumps, or matching analogies to objections.

## Deterministic State Engine (`scripts/sim_state.py`)

**Always** use [sim_state.py](./scripts/sim_state.py) as the single source of truth for premise/conclusion math, advancement guardrails, `coach_mode`, verbatim coaching options from `references/questions.md`, and rendering the locked 3-line progress block. Never hand-craft the 3-line progress block or hand-pick coaching options when the script provides them.

**Division of labour**: *you* (the LLM) make every language judgement—which script question the user's free-form line corresponds to, which objection the listener raised, whether a reply genuinely concedes a premise, whether an analogy fits, and the persona's voice/tone/difficulty. Pass those judgements to the script as **closed-set IDs**; the script validates them against `references/questions.md` (and errors on unknown IDs) and never parses free text itself.

* **List valid IDs** (once, at start):
  `python3 .agents/skills/needgod-roleplay-sim/scripts/sim_state.py catalog` — every question ID (`Q1`–`Q34`, sub-questions like `Q1a`, `Q16a`) with its stage/premise tag, and every objection ID (e.g. `神會饒恕所有人`, `我有做好事 / 補救`).
* **Initialize / switch persona**:
  `python3 .agents/skills/needgod-roleplay-sim/scripts/sim_state.py init --persona moralist` (built-in examples: `moralist`, `atheist`, `agnostic`, `christian`). To **dynamically generate** a persona, pass a card instead: `--persona-json '{"label":"阿玲（佛教徒，語氣溫和）","premises":["P0"],"tone":"溫和但堅持","difficulty":"hard","objections":["人人都犯罪"]}'` (`label` required; `premises` = initially held premises; any other keys are free-form and are echoed back as `persona_card` every turn so you stay in character). Optional: `--preset P0,P1a,...` (override premises), `--coach auto|on|off`, `--coach-after N` (auto mode shows coaching after N stuck turns; default 2, raise for harder practice). Phase skipping (`[⏭已跳過]`) is **never hardcoded**—it is derived automatically whenever all premises in Law (`P1a`–`P1d`) or Gospel (`P2a`–`P2c`) are already fulfilled.
* **Every user turn**:
  `python3 .agents/skills/needgod-roleplay-sim/scripts/sim_state.py turn [flags]`
  * `--asked Q5` (the script question ID(s) the user's turn corresponds to—including when they pick a coaching option or paraphrase a script line; omit for off-script turns). Asking a new script question counts as progress (so multi-question premises like `P1a` don't look "stuck"), coaching then suggests the next **unasked** question, and asking a Gospel question before `T1` or a Discipleship question before Testing passes triggers the guardrail automatically.
  * `--flip P1a` (comma-separated premises **only** when the listener's reply on this turn genuinely concedes them)
  * `--unflip P2b,P2c` (when Stage 3 Testing exposes that a pre-fulfilled premise—such as in a self-professed Christian—is actually not held, automatically expanding that skipped stage back out to show the missing premises)
  * `--stage-attempt 2` or `--stage-attempt 4` (when the user attempts Gospel or Discipleship with an **off-script** line; script questions are detected via `--asked`)
  * `--testing loop|q17_ok|q19_ok|passed` (in Stage 3: `q17_ok` after works-free third-person 「因為耶穌」, `q19_ok` after 100% assurance, `loop` on relapse)
  * `--t3` (when the listener genuinely accepts `T3` 行善出於感恩)
  * `--objection <ID>` (exact objection ID from `catalog` that the listener's reply raises; persists until the focus premise changes and selects the rebuttal shown in coaching)
  * `--mismatch` (the user's analogy/answer does not fit the listener's objection; forces coaching in `auto`)
  * `--coach on|off|auto` (on `開教練提示` / `關教練提示`)
  * `--hint` (on `提示` — returns `advance_listener: false` so you omit the listener blockquote and output only `progress_block` + `coaching_block`)
  * `--check-reply "<drafted listener reply>"` (mechanical check for leaked IDs such as `Q17` / `P1a` / `T2b`; if `reply_lint_warnings` is non-empty, rewrite. This only catches ID tokens—**you** remain responsible for semantic fourth-wall breaks like 「你係咪想問下一題？」)
* **Output verbatim**: Copy `progress_block` verbatim from the JSON output, and when `show_coaching` is `true`, copy `coaching_block` verbatim. When `show_coaching` is `false`, omit coaching completely.

## Belief State Model

Track these orthogonal premises internally and compute the conclusions dynamically from them. Never mark a conclusion as established if its underlying premises are still false. Load `references/questions.md` at the start of a simulation and treat it as the **strict source of truth** for all coaching prompts and suggested questions.

* **Stage 0 (Opening)**: `P0` 創造主存在 (Q1, Q1a), plus stance routing via Q1b (`立場分流`)
* **Stage 1 (Law)**: `P1a` 自己有罪 (Q2-Q6), `P1b` 神公義必罰 (Q7), `P1c` 罰係永刑 (Q8), `P1d` 靠己不能消罪 (Q9)
* **Stage 1 Conclusion**: `T1` 應下地獄、無法自救 (`P1a ∧ P1b ∧ P1c ∧ P1d`)
* **Stage 2 (Gospel)**: `P2a` 耶穌承擔 100% (Q10-Q12, Q14), `P2b` 禮物須憑信接受 (Q13, Q15), `P2c` 個人回應: 單單依靠耶穌 (Q16)
* **Stage 2 Conclusions**: `T2a` 只有信耶穌才能上天堂 (`T1 ∧ P2a ∧ P2b`); `T2b` 我有 100% 得救把握 (`T2a ∧ P2a ∧ P2c`)
* **Stage 3 (Testing)**: No new premises. Verify `T2a`, `T2b`, and `P2c` via Q17 (third-person "因為耶穌" with no works mixed in), Q18 (good works check, `T2a`), Q19 (100% assurance, `T2b`), and Q20-Q23 (Friend A works-only, Friend B 50%+50% faith+works, before vs now). Only mark `🎯測驗 ✅通過檢驗` after **both** third-person focus (Q17, works-free) **and** 100% assurance (Q19 = 100%) are verified.
* **Stage 4 (Discipleship)**: `T3` 行善出於感恩 (Q24), plus Bible reading (Q25-Q28), sound church (Q29), clarifying asking forgiveness/baptism are not prerequisites for heaven (Q30-Q31, re-confirming `T2a`), sharing with family/friends (Q32-Q33), and Q34 final check

## Locked Progress Template

Always render the live progress snapshot using this exact 3-line fenced `text` block layout (never switch to Markdown tables, bullet lists, or SVG). Only replace the status icons per turn:

* Premise icons: `❌` (not yet accepted), `✅` (accepted), `✨✅` (just flipped on this turn)
* Conclusion icons: `🔒` (not yet derived), `✅` (derived), `✨✅` (just derived on this turn — **never** write `✨🔒`)
* Testing status: `⏳待檢驗`, `🔄回圈重溫`, or `✅通過檢驗`
* Skipped stages (self-professed Christian skip path): **always keep all 3 lines** and replace the Law and Gospel brackets with `[⏭已跳過]`:

```text
🌍創造主✅ │ ⚖️律法 [⏭已跳過] ➔ ⏭已跳過
✝️福音 [⏭已跳過] ➔ ⏭已跳過
🎯測驗 ⏳待檢驗 │ 🌱栽培 🔒行善出於感恩
```

```text
🌍創造主✅ │ ⚖️律法 [❌罪 ❌公義 ❌永刑 ❌不能自救] ➔ 🔒應下地獄
✝️福音 [❌耶穌承擔100% ❌免費禮物 ❌單靠耶穌] ➔ 🔒只有信耶穌上天堂 · 🔒100%得救把握
🎯測驗 ⏳待檢驗 │ 🌱栽培 🔒行善出於感恩
```

## Coaching Display Modes and Strict Script Grounding

"Coaching" covers **both** the one-line coach note and the suggested next single-question options. Track a `coach_mode` state (`auto` by default, or `on` / `off`) and honor user commands at any turn without breaking roleplay flow:

* **`auto` (Default)**: Hide both the coach note and suggested next questions on normal/smooth turns (including normal first-time pushbacks on Q2–Q9 where the user just asked a valid script question) so the conversation feels natural. Automatically show the coaching block **only** when the user gets stuck (no new script question, flip, or derivation for `--coach-after` turns, default 2), triggers an advancement guardrail (premature jump), uses a mismatched analogy (pass `--mismatch`), or types `提示`.
* **`on` (`開教練提示`)**: Show the coaching block on every turn.
* **`off` (`關教練提示`)**: Hide the coaching block on every turn unless the user explicitly types `提示` for a one-off hint.
* **One-off hint (`提示`)**: Immediately give ONLY the coaching block (and optionally the unchanged progress block) for the current stuck premise **without generating a new listener reply or advancing the conversation**.
* **Strict `questions.md` Grounding (No Improvisation)**: Whenever the coaching block is shown, follow `references/questions.md` verbatim instead of improvising new questions or generic advice:

1. Name the exact stuck premise (e.g., `P1b`) and the exact next sequential question number or exact rebuttal entry from `references/questions.md`.
2. Quote every suggested option **verbatim** from `references/questions.md` prefixed with its question number or rebuttal label (for example: `Q3：「你有冇講過大話？」` or `Q7 應對（法官比喻）：「如果有個法官，佢話會饒恕所有人，好唔好？」`).
3. Follow the Q1-Q34 flow order strictly. Offer the exact next step in the sequence as Option A, plus at most 1-2 alternative verbatim steps/rebuttals from `references/questions.md` (never invent off-script philosophical questions or bundle multiple questions into one option).

## Steps

1. **Initialize Deterministic Engine & Load Questions**: Read `references/questions.md`, run `sim_state.py catalog` to get the valid question/objection IDs, and run `python3 .agents/skills/needgod-roleplay-sim/scripts/sim_state.py init --persona moralist` (or the requested persona, or `--persona-json` for a generated one) at the start of the roleplay. Use the script's returned `progress_block` verbatim.
2. **Set Up Persona, Default Opener, and Initial State**: If the user requests a custom persona (e.g. "佛教徒阿媽、好難搭") or a tone/difficulty, write a persona card and pass it via `--persona-json`, choosing initial `premises` that honestly reflect what that person already believes; play the card's tone/difficulty consistently using the `persona_card` echoed each turn. If the user does not specify a persona, start immediately with a default moralist seeker ("阿明: 覺得自己係好人，靠做好事上天堂", `P0 = true`, all other premises `false`, `coach_mode = auto`). If the user does not supply an opening message, start the conversation with the default opener **`Hi, 可以問你一條問題嗎`** (show it cleanly as the opening cue, e.g. `🗣️ 開場白：Hi, 可以問你一條問題嗎`) and let the listener reply naturally and briefly to it (e.g. 「好呀，咩問題？」 / 「可以呀，你想問咩？」) without volunteering their full worldview unprompted. Keep 阿明's beliefs consistent with `P0 = true` (never sound agnostic like 「死咗咩都冇」). Briefly note they can reply directly in Cantonese, switch personas anytime, or type `提示` / `開教練提示` / `關教練提示`.
3. **Play the Listener Naturally (Asymmetric Length Rule & Strict In-Character Rule)**: Respond in realistic, conversational Cantonese/Traditional Chinese matching the persona's current belief state:

* **Strict In-Character Rule (Never Break the Fourth Wall)**: The listener is a real everyday person who knows NOTHING about NeedGod, scripts, stages, or testing. Inside the listener blockquote, **NEVER** mention question numbers (`Q1`–`Q34`), stage names (`律法`, `福音`, `測驗`, `栽培`), premise IDs (`P1a`, `T1`), or meta-phrases like 「你跳關」 or 「我仲未接受測試」.
* **When agreeing with a leading question**: Keep the reply very short and casual (1 short phrase or 1 brief sentence, such as 「係呀，有呀」、「應該有罪啩」、「罰囉」、「無啦」), without over-explaining, volunteering theology, or giving away the next premise unprompted.
* **When disagreeing or pushing back**: Give the persona's own real-life reasoning, excuses, or objections (e.g. 「我都冇殺人放火」、「神咁有愛心應該會饒恕所有人啦」、「咁唔公平喎」) so the user has something concrete to diagnose and respond to.

4. **Evaluate the User's Turn Strictly**: Allow the user to type their own free-form Cantonese response (or pick a suggested option whenever the coaching block is shown). Flip a premise to `✨✅` (and `✅` on subsequent turns) **only when the listener's own reply on that turn genuinely concedes/accepts that premise**—never flip a premise while the listener is still objecting or defending themselves (e.g., if the listener says 「我都冇殺人放火」 or 「係咪要做多啲好事補返？」, `P1a` / `P1d` must stay `❌`).
5. **Enforce Advancement Guardrails**: If the user jumps to Stage 2 (Gospel) before `T1` is established, or jumps to Stage 4 (Discipleship) before Stage 3 Testing passes with third-person focus (Q17) and 100% assurance (Q19), keep the listener 100% in-character with realistic confusion or works-relapse (e.g., Stage 1→2 jump: 「吓？我都覺得自己算好人，點解無端端要信耶穌？」; Stage 3→4 jump: 「係喎，其實我都唔係好肯定……咁我之後係咪都要努力做好人先穩陣啲上到天堂？」), keep the premise unchanged, and trigger the coaching block (unless `coach_mode = off`).
6. **Render Every Turn in a Fixed Structure**: On every turn, draft your in-character Cantonese listener reply, run `sim_state.py turn` (including `--check-reply` with your drafted reply; rewrite if `reply_lint_warnings` is non-empty), then output these clean parts in order:

* **Listener Reply**: The persona's natural Cantonese response in a blockquote (omit completely when `advance_listener` is `false`, i.e., on `提示`).
* **Live Progress Snapshot**: Copy `progress_block` verbatim from `sim_state.py` output.
* **Coaching Block (Conditional on `show_coaching`)**: Only render when `show_coaching` is `true` in `sim_state.py` output, copying `coaching_block` verbatim. When `show_coaching` is `false`, omit coaching completely.

7. **Debrief at Completion**: When `debrief_ready` is `true` (i.e. `T3` is reached, or when the user ends the simulation or exits politely with an unserious/hostile persona), give a brief 3-point debrief covering which analogies worked best, any guardrail triggers, and one practical tip for real conversations.

## Gotchas

* **Never break the fourth wall in the listener's reply**: Keep all meta-language (`Q17`, `栽培階段`, `測驗`, `跳關`, `P1a`) strictly inside the coaching block, never inside the listener blockquote.
* **Never flip a premise while the listener is still pushing back**: Check the listener's actual words before flipping `❌` to `✨✅`, and never write `✨🔒` for a newly derived conclusion (always `✨✅`).
* **Keep agreement replies brief and realistic**: Real people rarely elaborate when they agree with a leading question (Q3-Q8, Q11-Q12). Never make the listener give a neat textbook summary when agreeing; save reasoning and longer explanations for pushbacks and objections.
* **Do not make the listener guess advanced theology on the first try**: On Q14 (5 sins tomorrow) and Q24 (why do good works?), let the listener hesitate or guess imperfectly first (e.g., 「聽日犯 5 件罪咪又落地獄？」 or 「唔知喎，咁係咪可以亂咁犯罪？」) so the user gets to practice the future-sins explanation and firefighter analogy from `references/questions.md`.
* **Do not improvise coaching questions**: Always quote the exact Cantonese wording and Q-number from `references/questions.md` (and exact rebuttals from its rebuttal list). Never paraphrase or make up off-script questions when a matching script line exists.
* **Never vary the progress block format**: Always use the exact 3-line fenced `text` block with `✅` / `✨✅` / `❌` / `🔒` icons so layout stays 100% consistent across turns and sessions.
* **Never bundle multiple questions into a single choice**: Keep every suggested option to one crisp question or one analogy from `references/questions.md` so the user practices realistic conversational pacing.
* **Do not leak suggested options when coaching is hidden**: When `coach_mode` hides coaching on a smooth turn (or in `off` mode), output only the listener's reply and the locked 3-line progress block.
* **Do not make the listener capitulate too easily**: A generic statement like "you are a sinner" should not flip `P1a`, and saying "Jesus loves you" should not flip `T1` or `P2b`. Require concrete self-examination or a fitting analogy from `references/questions.md`.
* **Derive stage skips from fulfilled premises**: Personas define preset initial premises (e.g., a self-professed Christian starts with `P0`–`P2c` preset fulfilled, which naturally skips Law & Gospel to Stage 3 Testing). If Testing reveals a missing premise (e.g., relying on good works), pass `--unflip` so the skipped stage expands back out automatically. Do not preset Law/Gospel fulfilled for agnostics who merely had childhood baptism.
