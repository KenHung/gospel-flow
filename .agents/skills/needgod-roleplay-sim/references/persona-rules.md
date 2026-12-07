# Persona Card Rules

Convert a user's free-text description of a listener into a structured `persona_card` JSON object for `scripts/sim_state.py init --persona-json`.

## Fields

- `label` *(required)*: short Cantonese name + one-line description, e.g. `"阿玲（佛教徒，語氣溫和）"`.
- `premises` *(required)*: array of premise IDs from `references/premises.json` that the person **already genuinely holds**.
  - Be conservative: an atheist or agnostic excludes `P0` (`[]`).
  - A typical moralist or theist starts with `["P0"]`.
  - Do **not** preset Law or Gospel premises as fulfilled for agnostics who merely had childhood baptism or vague religious exposure.
  - A self-professed Christian may preset all premises (`P0`–`P2c`); `scripts/sim_state.py` automatically derives stage skips and expands stages back out if Stage 3 Testing triggers `--unflip`.
- `tone`: short Cantonese tone description (e.g. `"溫和但堅持"`, `"直接懷疑"`).
- `difficulty`: `"easy"`, `"normal"`, or `"hard"`.
- `objections`: up to 3 likely objection IDs chosen strictly from `scripts/sim_state.py catalog`.
- `notes`: any extra requirements from the user kept faithful to their request (speech style, background, habits, reply length, distractions).
