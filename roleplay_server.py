#!/usr/bin/env python3
"""Tiny stdlib server: serves the static site + a JSON API for roleplay.html.

    python3 roleplay_server.py [port]   # uses agy if installed (BACKEND=agy|gemini to force; AGY_MODEL optional)
    GEMINI_API_KEY=... python3 roleplay_server.py [port]   # Gemini REST
    python3 roleplay_server.py [port]                      # Director mode (you type listener replies)

Single source of truth: all roleplay rules, schemas, references, and state-machine
logic are loaded directly from `.agents/skills/needgod-roleplay-sim/`.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL_DIR = ROOT / ".agents/skills/needgod-roleplay-sim"
SIM = SKILL_DIR / "scripts/sim_state.py"
REF_DIR = SKILL_DIR / "references"
SCHEMAS = json.loads((REF_DIR / "schemas.json").read_text(encoding="utf-8"))
LISTENER_RULES = (REF_DIR / "listener-rules.md").read_text(encoding="utf-8")
COACHING_RULES = (REF_DIR / "coaching-rules.md").read_text(encoding="utf-8")
PERSONA_RULES = (REF_DIR / "persona-rules.md").read_text(encoding="utf-8")
PREMISES_DATA = json.loads((REF_DIR / "premises.json").read_text(encoding="utf-8"))
VALID_PREMS = list(PREMISES_DATA["premises"])
PREM_DESC = ", ".join(f"{k} {v['label']}" for k, v in PREMISES_DATA["premises"].items())

STATE = Path("/tmp/needgod_web_state.json")
KEY = os.environ.get("GEMINI_API_KEY")
AGY = shutil.which("agy")
BACKEND = os.environ.get("BACKEND") or ("gemini" if KEY else "agy" if AGY else None)
if BACKEND == "gemini" and not KEY:
    BACKEND = None
if BACKEND == "agy" and not AGY:
    BACKEND = None
AGY_MODEL = os.environ.get("AGY_MODEL", "gemini-4-hydrogen-low")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

HISTORY: list[dict] = []
OPENER = "Hi, 可以問你一條問題嗎"
OPENER_REPLY = "好呀，咩問題？"


def sim(*args: str) -> dict:
    cmd = ([sys.executable, str(SIM), "catalog"]
           if args[0] == "catalog"
           else [sys.executable, str(SIM), *args, "--state", str(STATE)])
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip())
    return json.loads(p.stdout)


def agy_call(sys_prompt: str, user_prompt: str, schema: dict) -> dict:
    prompt = f"{sys_prompt}\n\nYou are a pure text generator: do not use tools or read files.\n\n{user_prompt}"
    cmd = ([AGY, "-p", prompt, "--output-format", "json", "--json-schema", json.dumps(schema),
            "--disable-slash-commands"] + (["--model", AGY_MODEL] if AGY_MODEL else []))
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=cwd)
    try:
        out = json.loads(p.stdout)
        return out.get("structured_output") or json.loads(out["response"])
    except Exception:
        raise RuntimeError("agy failed: " + (p.stderr or p.stdout)[-300:])


def gemini_call(sys_prompt: str, contents: list[dict], temperature: float = 0.7) -> dict:
    body = {"systemInstruction": {"parts": [{"text": sys_prompt}]}, "contents": contents,
            "generationConfig": {"responseMimeType": "application/json", "temperature": temperature}}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={KEY}",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)
    return json.loads(out["candidates"][0]["content"]["parts"][0]["text"])


def llm_judge(user_text: str) -> dict:
    cat = sim("catalog")
    snap = sim("status")["snapshot"]
    sys_prompt = f"""{LISTENER_RULES}

## Current State
- Persona: {snap['persona_label']}
- Persona card: {json.dumps(snap['persona_card'], ensure_ascii=False)}
- Premises currently held: {json.dumps(snap['premises'])}
- Conclusions currently derived: {json.dumps(snap['conclusions'])}
- Stage 3 testing status: {snap['testing']} (q17_passed={snap['q17_passed']}, q19_passed={snap['q19_passed']})
- Current focus: {snap['focus']}
- Question catalog: {json.dumps(cat['questions'], ensure_ascii=False)}
- Objection IDs: {json.dumps(list(cat['objections']), ensure_ascii=False)}

Return JSON matching this schema only: {json.dumps(SCHEMAS['turn_judgment'])}"""
    if BACKEND == "agy":
        convo = "\n".join(("傳道者: " if h["who"] == "user" else "聽眾: ") + h["text"] for h in HISTORY)
        return agy_call(
            sys_prompt,
            f"Conversation so far:\n{convo}\n\n傳道者: {user_text}\n\nProduce the listener's next reply and closed-set judgments as JSON.",
            SCHEMAS["turn_judgment"],
        )
    contents = [{"role": "user" if h["who"] == "user" else "model", "parts": [{"text": h["text"]}]}
                for h in HISTORY] + [{"role": "user", "parts": [{"text": user_text}]}]
    return gemini_call(sys_prompt, contents, temperature=0.8)


def build_persona(text: str, difficulty: str) -> dict:
    """Turn free-text description into a sim_state persona card."""
    text = text.strip()
    if not BACKEND:
        return {"label": (text[:24] or "自訂聽眾"), "premises": ["P0"], "difficulty": difficulty, "notes": text}
    cat = sim("catalog")
    sys_prompt = f"""{PERSONA_RULES}

## Valid Closed-Set IDs
- Valid premise IDs: {VALID_PREMS} ({PREM_DESC})
- Requested difficulty: {difficulty}
- Valid objection IDs: {json.dumps(list(cat['objections']), ensure_ascii=False)}

Return JSON matching this schema only: {json.dumps(SCHEMAS['persona_card'])}"""
    if BACKEND == "agy":
        card = agy_call(sys_prompt, f"User description:\n{text}", SCHEMAS["persona_card"])
    else:
        card = gemini_call(sys_prompt, [{"role": "user", "parts": [{"text": text}]}], temperature=0.5)
    card["premises"] = [p for p in card.get("premises", []) if p in VALID_PREMS]
    card["objections"] = [o for o in card.get("objections", []) if o in cat["objections"]]
    card["difficulty"] = difficulty if difficulty in ("easy", "normal", "hard") else card.get("difficulty", "normal")
    return card


def dynamic_hint(coaching_ctx: dict | None) -> dict:
    """Context-aware coaching grounded in sim_state.py coaching context and coaching-rules.md."""
    if not BACKEND:
        raise RuntimeError("NO_LLM")
    st = sim("status")
    snap = st["snapshot"]
    ctx = coaching_ctx if isinstance(coaching_ctx, dict) else st["coaching"]
    convo = "\n".join(("傳道者: " if h["who"] == "user" else "聽眾: ") + h["text"] for h in HISTORY) or "(未開始)"
    sys_prompt = f"""{COACHING_RULES}

## Current State & Deterministic Coaching Context
- Persona: {snap['persona_label']}
- Persona card: {json.dumps(snap['persona_card'], ensure_ascii=False)}
- Premises held: {json.dumps(snap['premises'])}
- Questions already asked: {json.dumps(snap['asked'])}
- Coaching context from sim_state.py: {json.dumps(ctx, ensure_ascii=False)}

Return JSON matching this schema only: {json.dumps(SCHEMAS['dynamic_hint'])}"""
    prompt = f"Conversation:\n{convo}\n\nSuggest the evangelist's next move as JSON."
    if BACKEND == "agy":
        return agy_call(sys_prompt, prompt, SCHEMAS["dynamic_hint"])
    return gemini_call(sys_prompt, [{"role": "user", "parts": [{"text": prompt}]}], temperature=0.6)


def do_turn(d: dict) -> dict:
    text = d.get("text", "").strip()
    if d.get("hint"):
        r = sim("turn", "--hint")
        return format_turn_response(r, None)
    if d.get("listener") is not None:
        listener = d["listener"]
        j = d.get("judgments") or {}
    elif not BACKEND:
        raise RuntimeError("NO_LLM")
    else:
        j = llm_judge(text)
        listener = j.get("listener", "")
    args = ["turn"]
    if j.get("asked"):
        args += ["--asked", ",".join(j["asked"])]
    if j.get("flip"):
        args += ["--flip", ",".join(j["flip"])]
    if j.get("unflip"):
        args += ["--unflip", ",".join(j["unflip"])]
    if j.get("stage_attempt"):
        args += ["--stage-attempt", str(j["stage_attempt"])]
    if j.get("testing"):
        args += ["--testing", j["testing"]]
    if j.get("t3"):
        args.append("--t3")
    if j.get("objection"):
        args += ["--objection", j["objection"]]
    if j.get("mismatch"):
        args.append("--mismatch")
    if d.get("coach"):
        args += ["--coach", d["coach"]]
    args += ["--check-reply", listener]
    r = sim(*args)
    if text:
        HISTORY.append({"who": "user", "text": text})
    HISTORY.append({"who": "listener", "text": listener})
    return format_turn_response(r, listener)


def format_turn_response(r: dict, listener: str | None) -> dict:
    return {
        "listener": listener,
        "snapshot": r["snapshot"],
        "newly_flipped": r.get("newly_flipped", []),
        "newly_derived": r.get("newly_derived", []),
        "guardrail": r.get("guardrail"),
        "show_coaching": r.get("show_coaching"),
        "coaching": r.get("coaching"),
        "debrief_ready": r.get("debrief_ready"),
        "stuck_turns": r.get("stuck_turns"),
        "lint": r.get("reply_lint_warnings", []),
        "advance_listener": r.get("advance_listener", True),
    }


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT), **k)

    def send_json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/api/config":
            model = (MODEL if BACKEND == "gemini" else "agy" + (f" · {AGY_MODEL}" if AGY_MODEL else "")) if BACKEND else None
            return self.send_json({"llm": bool(BACKEND), "model": model, "opener": OPENER})
        if self.path == "/api/catalog":
            return self.send_json(sim("catalog"))
        if self.path == "/api/status":
            try:
                return self.send_json({"snapshot": sim("status")["snapshot"], "history": HISTORY})
            except Exception as e:
                return self.send_json({"error": str(e)}, 404)
        super().do_GET()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        d = json.loads(self.rfile.read(n) or b"{}")
        try:
            if self.path == "/api/init":
                HISTORY.clear()
                args = ["init", "--coach", d.get("coach", "auto")]
                if d.get("persona_json"):
                    args += ["--persona-json", json.dumps(d["persona_json"], ensure_ascii=False)]
                else:
                    args += ["--persona", d.get("persona", "moralist")]
                r = sim(*args)
                opener = r.get("default_opener", OPENER)
                HISTORY.extend([{"who": "user", "text": opener}, {"who": "listener", "text": OPENER_REPLY}])
                return self.send_json({
                    "snapshot": r["snapshot"],
                    "opener": opener,
                    "opener_reply": OPENER_REPLY,
                    "show_coaching": r.get("show_coaching"),
                    "coaching": r.get("coaching"),
                })
            if self.path == "/api/persona":
                return self.send_json({"card": build_persona(d.get("text", ""), d.get("difficulty", "normal"))})
            if self.path == "/api/hint":
                return self.send_json(dynamic_hint(d.get("coaching")))
            if self.path == "/api/turn":
                return self.send_json(do_turn(d))
            self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 503 if str(e) == "NO_LLM" else 400)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"http://localhost:{port}/roleplay.html  ({'AI listener via ' + BACKEND if BACKEND else 'Director mode'})")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
