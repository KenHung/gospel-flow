# NeedGod Gospel Flow

Cantonese/Traditional Chinese evangelism guide, interactive flow diagram, flashcard review app, and AI roleplay simulator based on [needgod.net](https://www.needgod.net/).

- **Static frontend (`web/`)**: Build-free HTML, CSS, and JavaScript (Vue 3 + Pico CSS via CDN), deployed to **GitHub Pages** via `.github/workflows/pages.yml`.
- **Roleplay backend (`backend/`)**: FastAPI + Uvicorn service backed by Vertex AI / Gemini and Firestore, deployed to **Cloud Run** via `deploy/deploy.sh`.

## Run locally

### Static site only (Flow diagram, Questions, Flashcards)

```bash
python3 -m http.server -d web 8000
```

Open <http://localhost:8000/>.

### Full stack (including AI Roleplay simulator)

```bash
uv run python -m backend
```

Open <http://127.0.0.1:8000/roleplay.html>.

## Test & validate

```bash
# Backend + state engine unit tests
uv run pytest

# Validate flashcard decks against web/decks/card.schema.json & check EN/ZH alignment
uv run --with jsonschema python .agents/skills/decks/scripts/check_decks.py
```

## Add a flashcard deck

1. Create a JSON file in `web/decks/`, e.g. `web/decks/history.json`, matching `web/decks/card.schema.json`:

   ```json
   {
     "name": "World History",
     "cards": [
       {
         "type": "mc",
         "question": "In which year did World War II end?",
         "options": ["1943", "1945", "1948"],
         "answer": 1,
         "explanation": "Japan formally surrendered in September 1945."
       },
       {
         "type": "open",
         "question": "Who was the first President of the United States?",
         "answer": "George Washington, who served from 1789 to 1797."
       }
     ]
   }
   ```

2. Register it in `web/decks/manifest.json` (paths relative to `web/`):

   ```json
   {
     "decks": [
       { "id": "history", "name": "World History", "file": "./decks/history.json" }
     ]
   }
   ```

3. Run `uv run --with jsonschema python .agents/skills/decks/scripts/check_decks.py`.

## Deployment

- **Frontend (GitHub Pages)**: In GitHub **Settings → Pages**, set **Source** to **GitHub Actions**. Pushes to `main` touching `web/` automatically publish `web/` via `.github/workflows/pages.yml`.
- **Backend (Cloud Run)**: Run `./deploy/setup_gcp.sh` once, then `./deploy/deploy.sh`.

## Project layout

```text
web/                        # Static site published to GitHub Pages
  index.html                # Flow diagram + NeedGod guide
  questions.html            # Question list rendered from web/data/questions.md
  flashcards.html           # Vue 3 flashcard review app
  roleplay.html             # AI roleplay simulator UI
  css/                      # common.css, home.css, questions.css, flashcards.css, roleplay.css
  js/                       # nav.js, diagram.js, questions.js, flashcards.js, roleplay.js
  data/                     # Runtime shared data (premises.json, questions.md)
  decks/                    # Flashcard decks, manifest.json, card.schema.json
backend/                    # FastAPI server + NeedGod roleplay engine
  __main__.py               # Local server entrypoint (`uv run python -m backend`)
  app.py                    # FastAPI routes & static serving (local dev)
  config.py                 # Env-driven Settings & cost estimation
  engine.py                 # LLM turn / persona / hint / debrief orchestration
  state.py                  # Deterministic premise state machine & CLI (`python3 -m backend.state`)
  llm.py                    # Vertex AI / Gemini / agy LLM client
  store.py                  # Firestore & in-memory session storage
  prompts/                  # Shared roleplay rules, rebuttals, and JSON schemas
tests/                      # Unit-of-work pytest suite (conversation flow, API guards, skill CLI, LLM adapter)
deploy/                     # GCP setup & Cloud Run deployment scripts
docs/                       # Human reference scripts & palette docs
.agents/                    # Project-local agents & self-contained skills (decks, roleplay-sim, roleplay-verify)
```
