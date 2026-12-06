#!/usr/bin/env python3
"""Tiny stdlib server: serves the static site + a JSON API for roleplay.html.

    python3 roleplay_server.py [port]   # uses agy if installed (BACKEND=agy|gemini to force; AGY_MODEL optional)
    GEMINI_API_KEY=... python3 roleplay_server.py [port]   # Gemini REST
    python3 roleplay_server.py [port]                      # Director mode (you type listener replies)

All premise/guardrail math is delegated to sim_state.py (single source of truth).
The LLM (if configured) only makes language judgements, passed as closed-set IDs.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import sys
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SIM = ROOT / ".agents/skills/needgod-roleplay-sim/scripts/sim_state.py"
STATE = Path("/tmp/needgod_web_state.json")
KEY = os.environ.get("GEMINI_API_KEY")
AGY = shutil.which("agy")
BACKEND = os.environ.get("BACKEND") or ("gemini" if KEY else "agy" if AGY else None)
if BACKEND == "gemini" and not KEY: BACKEND = None
if BACKEND == "agy" and not AGY: BACKEND = None
AGY_MODEL = os.environ.get("AGY_MODEL", "gemini-4-hydrogen-low")
SCHEMA = {"type": "object", "properties": {
    "listener": {"type": "string"}, "asked": {"type": "array", "items": {"type": "string"}},
    "flip": {"type": "array", "items": {"type": "string"}}, "unflip": {"type": "array", "items": {"type": "string"}},
    "objection": {"type": ["string", "null"]}, "mismatch": {"type": "boolean"},
    "stage_attempt": {"type": ["integer", "null"]}, "testing": {"type": ["string", "null"]},
    "t3": {"type": "boolean"}}, "required": ["listener"]}
MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
HISTORY: list[dict] = []
OPENER = "Hi, 可以問你一條問題嗎"
OPENER_REPLY = "好呀，咩問題？"


def sim(*args: str) -> dict:
    p = subprocess.run([sys.executable, str(SIM), *args, "--state", str(STATE), "--json"]
                       if args[0] != "catalog" else [sys.executable, str(SIM), "catalog"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip())
    return json.loads(p.stdout)


def snapshot() -> dict:
    st = sim("status")
    return {"premises": st["state"]["premises"], "conclusions": st["conclusions"],
            "testing": st["state"]["testing_status"], "focus": st["focus"],
            "prefulfilled": st["state"].get("prefulfilled_premises", []),
            "asked": st["state"].get("asked", []), "objection": st["state"].get("objection"),
            "coach_mode": st["state"]["coach_mode"], "progress_block": st["progress_block"],
            "persona_label": st["state"]["persona_label"],
            "persona_card": st["state"].get("persona_card", {})}


def agy_call(sys_prompt: str, user_text: str, schema: dict | None = None) -> dict:
    convo = "\n".join(("傳道者: " if h["who"] == "user" else "聽眾: ") + h["text"] for h in HISTORY)
    prompt = (sys_prompt + "\n\nYou are a pure text generator: do not use tools or read files.\n"
              f"Conversation so far:\n{convo}\n\n傳道者: {user_text}\n\nNow produce the listener's next reply and judgments as JSON.")
    cmd = [AGY, "-p", prompt, "--output-format", "json", "--json-schema", json.dumps(schema or SCHEMA),
           "--disable-slash-commands"] + (["--model", AGY_MODEL] if AGY_MODEL else [])
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=cwd)
    try:
        out = json.loads(p.stdout)
        return out.get("structured_output") or json.loads(out["response"])
    except Exception:
        raise RuntimeError("agy failed: " + (p.stderr or p.stdout)[-300:])


def llm_judge(user_text: str) -> dict:
    cat = sim("catalog")
    snap = snapshot()
    sys_prompt = f"""You role-play a real everyday Cantonese-speaking listener in a NeedGod evangelism practice.
Persona: {snap['persona_label']}. Persona card (follow its tone, difficulty and any notes/extra requirements strictly): {json.dumps(snap['persona_card'], ensure_ascii=False)}. Premises currently held: {json.dumps(snap['premises'])}.
Rules: reply in short natural Cantonese (Traditional Chinese). Never mention question numbers, stages, or premise IDs.
When agreeing to a leading question, be very brief. When disagreeing, give concrete everyday objections.
Only flip a premise if YOUR reply on this turn genuinely concedes it. Don't capitulate easily.
Question catalog: {json.dumps(cat['questions'], ensure_ascii=False)}
Objection IDs: {json.dumps(list(cat['objections']), ensure_ascii=False)}
Return JSON only: {{"listener": str, "asked": [question ids or []], "flip": [premise ids], "unflip": [],
"objection": objection id or null, "mismatch": bool, "stage_attempt": 2|4|null,
"testing": "loop"|"q17_ok"|"q19_ok"|"passed"|null, "t3": bool}}"""
    if BACKEND == "agy":
        return agy_call(sys_prompt, user_text)
    contents = [{"role": "user" if h["who"] == "user" else "model", "parts": [{"text": h["text"]}]}
                for h in HISTORY] + [{"role": "user", "parts": [{"text": user_text}]}]
    body = {"systemInstruction": {"parts": [{"text": sys_prompt}]}, "contents": contents,
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8}}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={KEY}",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)
    return json.loads(out["candidates"][0]["content"]["parts"][0]["text"])


PERSONA_SCHEMA = {"type": "object", "properties": {
    "label": {"type": "string"}, "premises": {"type": "array", "items": {"type": "string"}},
    "tone": {"type": "string"}, "difficulty": {"type": "string"},
    "objections": {"type": "array", "items": {"type": "string"}}, "notes": {"type": "string"}},
    "required": ["label", "premises"]}
PREMISES_DATA = json.loads((ROOT / "docs/premises.json").read_text(encoding="utf-8"))
VALID_PREMS = list(PREMISES_DATA["premises"])
PREM_DESC = ", ".join(f"{k} {v['label']}" for k, v in PREMISES_DATA["premises"].items())


def build_persona(text: str, difficulty: str) -> dict:
    """Turn free-text description into a sim_state persona card."""
    text = text.strip()
    if not BACKEND:
        return {"label": (text[:24] or "自訂聽眾"), "premises": ["P0"], "difficulty": difficulty, "notes": text}
    cat = sim("catalog")
    sys_prompt = f"""Convert the user's free-text description of a listener into a persona card for a NeedGod evangelism roleplay.
label: short Cantonese name + one-line description, e.g. "阿玲（佛教徒，語氣溫和）".
premises: premises the person ALREADY genuinely holds, chosen honestly from {VALID_PREMS}
({PREM_DESC}). Be conservative; a non-believer has [] and an atheist excludes P0.
tone: short Cantonese tone description. difficulty: easy|normal|hard (requested: {difficulty}).
objections: up to 3 likely objection IDs from {json.dumps(list(cat['objections']), ensure_ascii=False)}.
notes: any extra requirements from the user, verbatim-ish (speech style, background, behaviours, length...). Return JSON only."""
    card = (agy_call(sys_prompt, text, PERSONA_SCHEMA) if BACKEND == "agy" else None)
    if card is None:
        body = {"systemInstruction": {"parts": [{"text": sys_prompt}]}, "contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": {"responseMimeType": "application/json"}}
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={KEY}",
            data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            card = json.loads(json.load(r)["candidates"][0]["content"]["parts"][0]["text"])
    card["premises"] = [p for p in card.get("premises", []) if p in VALID_PREMS]
    card["objections"] = [o for o in card.get("objections", []) if o in cat["objections"]]
    card["difficulty"] = difficulty if difficulty in ("easy", "normal", "hard") else card.get("difficulty", "normal")
    return card


HINT_SCHEMA = {"type": "object", "properties": {
    "diagnosis": {"type": "string"},
    "options": {"type": "array", "items": {"type": "object", "properties": {
        "say": {"type": "string"}, "why": {"type": "string"}, "ref": {"type": "string"}},
        "required": ["say", "why"]}}}, "required": ["diagnosis", "options"]}


def dynamic_hint(static_coaching: str | None) -> dict:
    """Context-aware coaching grounded in the script/rebuttal references."""
    if not BACKEND:
        raise RuntimeError("NO_LLM")
    cat = sim("catalog")
    snap = snapshot()
    f = snap["focus"]
    qs = {k: v for k, v in cat["questions"].items() if f and f in v.split("]", 1)[0].split("|")[-1].split(",")}
    obj = snap.get("objection")
    convo = "\n".join(("傳道者: " if h["who"] == "user" else "聽眾: ") + h["text"] for h in HISTORY) or "(未開始)"
    sys_prompt = f"""You are a NeedGod evangelism coach. Look at the conversation and suggest what the evangelist (傳道者) could say NEXT, in natural Cantonese.
Current focus premise: {f}. Premises held by listener: {json.dumps(snap['premises'])}. Questions already asked: {snap['asked']}.
Active listener objection: {obj}. Persona: {snap['persona_label']}. Persona card: {json.dumps(snap['persona_card'], ensure_ascii=False)}.
REFERENCE script questions for this focus: {json.dumps(qs, ensure_ascii=False)}
REFERENCE rebuttal for the objection: {json.dumps(cat['objections'].get(obj), ensure_ascii=False) if obj else 'none'}
Static engine hint (fallback): {static_coaching}
Rules: 1) First diagnose in 1-2 short sentences what the listener just said/means and why the focus premise isn't conceded yet (in Cantonese, may name the premise ID).
2) Give 2-3 options. Each 'say' is ONE short sentence/question the evangelist can say, adapted to the listener's actual words (e.g. refer to their example), but faithful to the reference questions/rebuttals — adapt wording, don't invent new theology and don't bundle several questions. 'why' = brief reason. 'ref' = the reference ID used (e.g. Q7 or the objection ID).
3) Don't repeat what the evangelist already said verbatim. Return JSON only."""
    prompt = f"Conversation:\n{convo}\n\nSuggest the evangelist's next move."
    if BACKEND == "agy":
        return agy_call(sys_prompt, prompt, HINT_SCHEMA)
    body = {"systemInstruction": {"parts": [{"text": sys_prompt}]}, "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.6}}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent?key={KEY}",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(json.load(r)["candidates"][0]["content"]["parts"][0]["text"])


def do_turn(d: dict) -> dict:
    text = d.get("text", "").strip()
    before = snapshot()
    if d.get("hint"):
        r = sim("turn", "--hint")
        return reply(r, before, None, [])
    if d.get("listener") is not None:
        listener = d["listener"]
        j = d.get("judgments") or {}
    elif not BACKEND:
        raise RuntimeError("NO_LLM")
    else:
        j = llm_judge(text)
        listener = j.get("listener", "")
    args = ["turn"]
    if j.get("asked"): args += ["--asked", ",".join(j["asked"])]
    if j.get("flip"): args += ["--flip", ",".join(j["flip"])]
    if j.get("unflip"): args += ["--unflip", ",".join(j["unflip"])]
    if j.get("stage_attempt"): args += ["--stage-attempt", str(j["stage_attempt"])]
    if j.get("testing"): args += ["--testing", j["testing"]]
    if j.get("t3"): args.append("--t3")
    if j.get("objection"): args += ["--objection", j["objection"]]
    if j.get("mismatch"): args.append("--mismatch")
    if d.get("coach"): args += ["--coach", d["coach"]]
    args += ["--check-reply", listener]
    r = sim(*args)
    if text: HISTORY.append({"who": "user", "text": text})
    HISTORY.append({"who": "listener", "text": listener})
    return reply(r, before, listener, j.get("flip", []))


def reply(r: dict, before: dict, listener: str | None, flipped: list) -> dict:
    after = snapshot()
    newly = [k for k, v in after["premises"].items() if v and not before["premises"].get(k)]
    newc = [k for k, v in after["conclusions"].items() if v and not before["conclusions"].get(k)]
    return {"listener": listener, "snapshot": after, "newly_flipped": newly, "newly_derived": newc,
            "guardrail": r.get("guardrail"), "show_coaching": r.get("show_coaching"),
            "coaching": r.get("coaching_block"), "debrief_ready": r.get("debrief_ready"),
            "stuck_turns": r.get("stuck_turns"), "lint": r.get("reply_lint_warnings", []),
            "advance_listener": r.get("advance_listener", True)}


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
            return self.send_json({"llm": bool(BACKEND), "model": (MODEL if BACKEND == "gemini" else "agy" + (f" · {AGY_MODEL}" if AGY_MODEL else "")) if BACKEND else None, "opener": OPENER})
        if self.path == "/api/catalog":
            return self.send_json(sim("catalog"))
        if self.path == "/api/status":
            try: return self.send_json({"snapshot": snapshot(), "history": HISTORY})
            except Exception as e: return self.send_json({"error": str(e)}, 404)
        super().do_GET()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        d = json.loads(self.rfile.read(n) or b"{}")
        try:
            if self.path == "/api/init":
                HISTORY.clear()
                args = ["init", "--coach", d.get("coach", "auto")]
                if d.get("persona_json"): args += ["--persona-json", json.dumps(d["persona_json"], ensure_ascii=False)]
                else: args += ["--persona", d.get("persona", "moralist")]
                sim(*args)
                HISTORY.extend([{"who": "user", "text": OPENER}, {"who": "listener", "text": OPENER_REPLY}])
                return self.send_json({"snapshot": snapshot(), "opener": OPENER, "opener_reply": OPENER_REPLY})
            if self.path == "/api/persona":
                return self.send_json({"card": build_persona(d.get("text", ""), d.get("difficulty", "normal"))})
            if self.path == "/api/hint":
                return self.send_json(dynamic_hint(d.get("static")))
            if self.path == "/api/turn":
                return self.send_json(do_turn(d))
            self.send_json({"error": "not found"}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 503 if str(e) == "NO_LLM" else 400)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    print(f"http://localhost:{port}/roleplay.html  ({'AI listener via ' + BACKEND if BACKEND else 'Director mode'})")
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
