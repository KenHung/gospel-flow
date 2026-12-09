---
name: decks
description: >
  Validate and edit Recall flashcard decks and the static pages in web/ that
  serve them. Checks decks against web/decks/card.schema.json, keeps gospel.json
  and gospel_zh.json index-aligned, and keeps the shared nav and common.css
  cache-buster in sync across web/index.html, web/questions.html, and
  web/flashcards.html. Use when editing decks, cards, web/decks/manifest.json,
  web/data/questions.md, site navigation, or stylesheet cache-busters, and when
  the user runs /decks.
---

# Decks

Recall is static files under `web/`. The browser loads decks and the question guide with `fetch`, so work from a local HTTP server rooted at `web/`. Opening the HTML files directly fails those requests.

```bash
python3 -m http.server -d web 8000
```

Then use `http://localhost:8000/`.

## Deck edits

`web/decks/card.schema.json` is the deck contract. `web/decks/manifest.json` is the picker list: each entry needs a unique `id`, the label shown on the picker (`name`), and a `file` that exists (relative to `web/`). `web/js/flashcards.js` stamps `deck.name` from the deck file onto each card, falling back to the manifest label.

`web/decks/gospel.json` and `web/decks/gospel_zh.json` are one translation. Cards stay index-aligned: same count, same `type` at each index, and for `mc` cards the same option count and the same `answer` index.

Before finishing a deck or manifest change, run:

```bash
uv run --with jsonschema python .agents/skills/decks/scripts/check_decks.py
```

The script validates every `web/decks/*.json` except `manifest.json` and `card.schema.json` against `web/decks/card.schema.json`, rejects an `mc` answer index past the last option, checks manifest paths, and checks the translation pair. Fix failures. Do not weaken the script to match a broken deck.

## Shared chrome

`header.site-nav` is copied in `web/index.html`, `web/questions.html`, and `web/flashcards.html`. The blocks match except `aria-current="page"`, which is set only on the link for that page. `web/index.html` has none.

`css/common.css?v=` is the same token on all three pages. After editing `web/css/common.css`, set one new token on every `common.css` link. After editing `web/css/home.css`, `web/css/questions.css`, or `web/css/flashcards.css`, bump only the link that points at that file.

`web/questions.html` (via `web/js/questions.js`) fetches `web/data/questions.md` and renders it. The human reference files in `docs/` are not loaded by the site.

## Check in the browser

Use the served origin, and reload so a cached deck is not what you are looking at.

- Deck or manifest change: `/flashcards.html`. The deck is listed. Start it, answer one multiple-choice card, and reveal one open-ended card.
- `web/data/questions.md`: `/questions.html` shows the guide.
- Nav or `web/css/common.css`: `/`, `/questions.html`, and `/flashcards.html`.
- A page stylesheet: that page at a desktop width and a narrow viewport.
