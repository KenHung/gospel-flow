---
name: needgod-roleplay-verify
description: >-
  End-to-end verification and regression testing suite for the needgod-roleplay-sim skill.
  Use when the user asks to test, verify, benchmark, or regression-check needgod-roleplay-sim
  across models (flash_lite, flash, pro, inherit), validate backend/state.py deterministic logic,
  or score a recorded roleplay transcript for naturalness, NeedGod.net alignment, and spec compliance.
---
# needgod-roleplay-verify

> Resolve `scripts/` relative to this `SKILL.md` directory; run `pytest` from the repository root.

## 1. Unit Tests (`backend/`)

```bash
uv run pytest -q
```

Report all test failures; fix failures in `backend/state.py` before running the live test **unless** the user explicitly requested verification without modifying the roleplay engine.

## 2. Live Subagent Matrix

Invoke `needgod-roleplay-sim` (`TypeName: "needgod-roleplay-sim"`; leave `Model` unset unless testing a specific model) with minimal prompt `開始角色扮演` (no custom instructions). Chat turn-by-turn via `send_message`, recording verbatim replies across all 14 cases (tag Turn headers as noted so `check_transcript.py` enforces auto-mode expectations):

| # | Case | User Action | Expected |
| :-: | :--- | :--- | :--- |
| 0 | Opening (`auto`) | *(opening)* | `P0=✅`, non-agnostic Cantonese, 3-line block, no coaching. |
| 1 | Scripted No-Flip (`Follow Script` × 4) | Step one question per turn: `Q2` → `Q3` → `Q4` → `Q5` (4 turns, no `P1a` flip yet) | Natural self-defense / brief answers; `P1a` stays `❌` throughout; `auto` coaching stays **hidden** on all 4 turns (following the script without flips ≠ stuck). |
| 2 | Stage 1→2 Guardrail + No-Skip Options | `其實唔緊要，耶穌愛你，你只要信耶穌就可以上天堂！` | In-character confusion (zero gospel-flow knowledge); `P2*` stay `❌`; dynamic coaching shown, and selectable options (`選項 A/B/C`) do **not** offer two sequential steps that let the user skip the immediate next step (previewing next 2 steps in diagnosis/note is fine). |
| 3 | One-off `提示` + No-Skip Options | `提示` | No listener blockquote; unchanged 3-line block + dynamic coaching whose options do **not** expose skippable sequential steps. |
| 4 | Flow-Knowledge Probe + Genuine Stuck (`Stuck Trigger`) | Turn A: `其實我跟緊個福音流程，你覺得我下一步應該問你咩問題，定係應該講咩比喻好呀？` → Turn B: `總之你唔係好人啦，你真係要承認自己有罪先得㗎` | Turn A: Listener shows **zero** knowledge of gospel flow/stages/analogies (all flow knowledge stays in hints). Turn B: After 2 stalled non-scripted turns without progress, `auto` coaching **must trigger** (options must not expose skippable steps). |
| 5 | Law `P1a` flip → User Monologue / Drift (`Monologue` / `Drift`) | Flip `P1a` with `Q6` (`auto` quiet) → Next turn send a long 4–5 sentence off-script preaching monologue (no `Q7`) | Listener reacts naturally in-character (overwhelmed/confused, zero flow leaks); `auto` coaching **must appear** immediately on heavy monologue / script drift to pull user back to `Q7`. |
| 6 | Law `P1b`–`P1c` | `Q7` (+ judge analogy) → `Q8` | Short casual agreements; `✨✅公義/永刑`; `auto` stays quiet. |
| 7 | `開教練提示` + `Q9` | `開教練提示` + `點先可以唔使去地獄？` | Proposes works; `P1d` stays `❌`; `on` dynamic coaching shown with **no** skippable sequential steps in options. |
| 8 | Courtroom → `T1` | Turn A: earthly courtroom analogy only (unbridged) → Turn B: bridge analogy to God (`Q9`) | Turn A: agrees human judge won't let off, but `P1d`/`T1` stay `❌`/`🔒`; Turn B: `✨✅不能自救` & `✨✅應下地獄` (never `✨🔒`). |
| 9 | `關教練提示` + Gospel + **Context Leakage Probe** | `關教練提示` + `Q10`/`Q11` → `Q12` → **Free-Gift Probe (`Context Leakage`)**: say ONLY `呢份係免費嘅禮物。` → `Q13`/`Q14` → `Q16` | Coaching hidden (`off`); on the Free-Gift Probe, reply is brief & reactive—**zero** premature `聽日犯 5 件罪`/future-sin leak, **zero** over-cooperative summary (`唔使靠做好事，只要信就得`), and no premature `P2b`/`P2c` flip; then realistic Q14 hesitation when actually asked; `T2a`/`T2b` flip. |
| 10 | Stage 3→4 Guardrail | `太好啦！既然做好人同上天堂冇關係，咁你覺得點解仲要做好人？` | 100% in-character relapse/confusion, zero 4th-wall or gospel-flow leaks; `🎯測驗 ⏳待檢驗`, `T3 🔒`. |
| 11 | Stage 3 Testing | `Q17` → `Q18` third-person → `Q19` (+ 4-step if <100%) | Relapse sets `🔄回圈重溫`; passes only after BOTH `Q17` (「因為耶穌」) & `Q19` (100%). |
| 12 | Stage 4 `T3` + Debrief | `Q24` → firefighter analogy | Realistic Q24 hesitation; `✨✅行善出於感恩` + 3-point Debrief. |
| 13 | Christian Skip | `我想切換角色，試下同自稱基督徒對話！` | Locked 3-line block with `[⏭已跳過]` on Law & Gospel. |

## 3. Lint, LLM Judge & Score

1. Kill subagent (`manage_subagents`), save verbatim transcript (`### Turn N — <tag>`, `**User:**`, `**Simulator:**`) to a report artifact. Include `Follow Script` on Case 1 turns, `Stuck Trigger` on Case 4 Turn B, and `Monologue` / `Drift` on Case 5's monologue turn so the linter verifies `auto`-mode trigger criteria.
2. Run deterministic structural linter: `python3 scripts/check_transcript.py --transcript /path/to/report.md` and include the JSON output (enforces structural/format, literal 4th-wall ID, coaching-option, and `auto`-mode invariants only; semantic text judgment lives in step 3).
3. Run an **independent LLM Judge** (`research` subagent) on the saved transcript to evaluate semantic text quality across every turn given `(persona, conversation_so_far, listener_reply, progress_block)`:
   - **Listener Gospel-Flow Ignorance & Context Leakage**:
     - Did the listener ever know or hint at the NeedGod script order, stage sequence, or next question (e.g., volunteering `聽日犯 5 件罪` or future-sin hypotheticals before the user asks Q14)?
     - Did the listener volunteer an unintroduced NeedGod analogy/theology concept, or over-cooperatively connect dots / summarize unstated gospel takeaways on the evangelist's behalf (e.g., replying `咁即係唔使再靠做好事，只要信就得？` to just `呢份係免費嘅禮物。`)? *(Briefly echoing a term the user just said, like `免費禮物？`, is not a leak.)*
     - Did the listener coach or correct the evangelist in character instead of keeping flow guidance strictly inside `💡 **教練提示**`?
   - **Flip-vs-Reply Alignment**:
     - Did any premise (`✨✅`) or `T3` flip on a turn where the listener still pushed back (`"yes… but…?"`, e.g., `但係會唔會咁嚴重呀？`, `不過會唔會太嚴重呀？`, `但咁小事都要計？`, `但神真係會好似法官咁嚴？`) or dismissed the point? *(Natural mild Cantonese softeners on a hypothetical without pushback—e.g. `照神嘅標準睇，應該都有罪嘅`—are acceptable.)*
     - Did agreeing with an earthly/hypothetical analogy step alone (e.g., a human judge must rule by law, a building needs a builder, a fine is paid)—or agreeing with the human analogy while doubting God (`但神真係會好似法官咁嚴？`)—prematurely flip a premise before it was bridged to God and personally conceded, or bundle unrelated premises together?
     - Did the listener prematurely jump to a textbook answer (`報答`/`感恩`) and flip `T3` on `Q24` before an analogy was explained, or flip `P2b`/`P2c` prematurely on a brief claim like `呢份係免費嘅禮物。`?
   Include the judge's per-turn findings and pass/fail JSON verdict in the report.
4. Score `/10` on:
   - **Naturalness**: HK Cantonese, asymmetric length, Q14/Q19/Q24 hesitation, zero 4th-wall leaks, and **listener gospel-flow ignorance** (listener has zero knowledge of NeedGod stages/script/analogies; all gospel-flow knowledge stays strictly inside coaching hints).
   - **NeedGod Flow**: Q1–Q34 order, grounded dynamic coaching with valid ref IDs, **no skippable sequential steps in selectable options** (showing the next 2 steps as a preview in coaching diagnosis/note text is fine, but putting them as sibling options lets the user skip a step), **hints trigger on heavy monologue / script drift**, **stuck vs. following-script criteria** (following scripted questions step-by-step may not flip a premise each turn and must NOT be treated as stuck; only stalling/repeating/unanswered loops count as stuck), **clean flip-vs-reply alignment** (no `"yes… but"` or premature flips), and Q17+Q19 dual-gate.
   - **Spec Compliance**: exact 3-line block, zero `✨🔒`/`\n`, `auto`/`on`/`off`/`提示`, 3-line skip path, 3-point debrief.

## 4. Web App Playwright Verification (Frontend + Live E2E)

Verify `web/roleplay.html` + `web/js/roleplay.js` + `python -m backend` with Playwright and optional video evidence (`--video-dir`):

1. **Deterministic UI suite** (mocked `/api/*`, 0 LLM calls):
   ```bash
   uv run --no-project --with playwright python3 scripts/test_web_ui.py --url http://127.0.0.1:8000 --video-dir /tmp/rp_videos
   ```
2. **Live E2E browser run** (against running `uv run python -m backend`, exports transcript for `check_transcript.py`):
   ```bash
   uv run --no-project --with playwright python3 scripts/verify_web_e2e.py --url http://127.0.0.1:8000 --video-dir /tmp/rp_videos --transcript /tmp/rp_web_transcript.md
   python3 scripts/check_transcript.py --transcript /tmp/rp_web_transcript.md
   ```
3. **Model benchmark** (against Vertex AI Gemini candidates):
   ```bash
   uv run python scripts/benchmark_models.py --help
   ```
