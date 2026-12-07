#!/usr/bin/env python3
"""Tiny stdlib server for roleplay.html; all rules, schemas, and state math live in needgod-roleplay-sim."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SKILL = ROOT / ".agents/skills/needgod-roleplay-sim"
sys.path.insert(0, str(SKILL / "scripts"))
import sim_state as ss  # noqa: E402

REF = SKILL / "references"
SCHEMAS = ss.schemas()
RULES = {
    m[1]: m[2].strip()
    for m in re.finditer(
        r"(?ms)^## (\w+)\n(.*?)(?=^## |\Z)",
        (REF / "rules.md").read_text(encoding="utf-8"),
    )
}
PREM_DESC = ", ".join(f"{k} {v['label']}" for k, v in ss.PREM_META.items())
STATE = Path("/tmp/needgod_web_state.json")
AGY = shutil.which("agy")
AGY_MODEL = os.environ.get("AGY_MODEL", "gemini-4-hydrogen-low")
HISTORY: list[dict] = []
OPENER_REPLY = "好呀，咩問題？"


def llm(sys_prompt: str, user_prompt: str, schema: dict) -> dict:
    if not AGY:
        raise RuntimeError("agy CLI not found")
    prompt = f"{sys_prompt}\n\nPure text generator: do not use tools or read files.\n\n{user_prompt}"
    cmd = [
        AGY,
        "-p",
        prompt,
        "--output-format",
        "json",
        "--json-schema",
        json.dumps(schema),
        "--disable-slash-commands",
        *(["--model", AGY_MODEL] if AGY_MODEL else []),
    ]
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=cwd)
    try:
        out = json.loads(p.stdout)
        return out.get("structured_output") or json.loads(out["response"])
    except Exception:
        raise RuntimeError("agy failed: " + (p.stderr or p.stdout)[-300:])


def convo_text() -> str:
    return (
        "\n".join(
            ("傳道者: " if h["who"] == "user" else "聽眾: ") + h["text"]
            for h in HISTORY
        )
        or "(未開始)"
    )


def llm_judge(user_text: str) -> dict:
    cat, st = ss.catalog(), ss.status(STATE)
    sp = (
        f"{RULES['Listener']}\n\nPersona: {st['persona_label']}\n"
        f"Card: {json.dumps(st['persona_card'], ensure_ascii=False)}\n"
        f"Premises: {json.dumps(st['premises'])} | Conclusions: {json.dumps(st['conclusions'])}\n"
        f"Testing: {st['testing']} (q17={st['q17_passed']}, q19={st['q19_passed']}) | Focus: {st['focus']}\n"
        f"Questions: {json.dumps(cat['questions'], ensure_ascii=False)}\n"
        f"Objections: {json.dumps(cat['objections'], ensure_ascii=False)}"
    )
    return llm(
        sp,
        f"Conversation:\n{convo_text()}\n\n傳道者: {user_text}\n\nProduce listener reply and judgments as JSON.",
        SCHEMAS["turn_judgment"],
    )


def build_persona(text: str, difficulty: str) -> dict:
    text = text.strip()
    cat = ss.catalog()
    sp = (
        f"{RULES['Persona']}\n\nValid premises: {list(ss.PREMISES)} ({PREM_DESC})\n"
        f"Difficulty: {difficulty}\n"
        f"Valid objections: {json.dumps(list(cat['objections']), ensure_ascii=False)}"
    )
    card = llm(sp, text, SCHEMAS["persona_card"])
    card["premises"] = [p for p in card.get("premises", []) if p in ss.PREMISES]
    card["objections"] = [
        o for o in card.get("objections", []) if o in cat["objections"]
    ]
    card["difficulty"] = (
        difficulty
        if difficulty in ss.DIFFICULTIES
        else card.get("difficulty", "normal")
    )
    return card


def dynamic_hint(coaching_ctx: dict | None) -> dict:
    st = ss.status(STATE)
    ctx = coaching_ctx if isinstance(coaching_ctx, dict) else st["coaching"]
    sp = (
        f"{RULES['Coaching']}\n\nPersona: {st['persona_label']} | "
        f"Card: {json.dumps(st['persona_card'], ensure_ascii=False)}\n"
        f"Premises: {json.dumps(st['premises'])} | Asked: {json.dumps(st['asked'])}\n"
        f"Coaching context: {json.dumps(ctx, ensure_ascii=False)}"
    )
    return llm(
        sp,
        f"Conversation:\n{convo_text()}\n\nSuggest the evangelist's next move as JSON.",
        SCHEMAS["dynamic_hint"],
    )


def rewrite_listener(user_text: str, draft: str, warnings: list[str]) -> str:
    st = ss.status(STATE)
    sp = (
        f"{RULES['Listener']}\n\nPersona: {st['persona_label']}\n"
        f"Card: {json.dumps(st['persona_card'], ensure_ascii=False)}\n"
        "Rewrite ONLY the listener reply in natural everyday Cantonese so it stays 100% in character "
        "and removes all fourth-wall / internal terms."
    )
    up = (
        f"Conversation:\n{convo_text()}\n\n傳道者: {user_text}\n\n"
        f"Draft listener reply (violates fourth-wall lint: {'; '.join(warnings)}):\n{draft}\n\n"
        "Return a clean rewritten listener reply as JSON."
    )
    return llm(sp, up, SCHEMAS["rewrite_reply"]).get("listener", draft)


def debrief_summary() -> dict:
    st = ss.status(STATE)
    sp = (
        f"{RULES['Debrief']}\n\nPersona: {st['persona_label']}\n"
        f"Premises: {json.dumps(st['premises'])} | Conclusions: {json.dumps(st['conclusions'])}\n"
        f"Testing: {st['testing']} (q17={st['q17_passed']}, q19={st['q19_passed']}) | Focus: {st['focus']}\n"
        f"Asked: {json.dumps(st['asked'])}"
    )
    return llm(
        sp,
        f"Conversation:\n{convo_text()}\n\nProduce the 3-point Cantonese debrief as JSON.",
        SCHEMAS["debrief"],
    )


def do_turn(d: dict) -> dict:
    text = d.get("text", "").strip()
    if d.get("hint"):
        return {**ss.turn(STATE, hint=True), "listener": None}
    j = llm_judge(text)
    listener = j.get("listener", "")
    r = ss.turn(
        STATE,
        asked=j.get("asked", ""),
        flip=j.get("flip", ""),
        unflip=j.get("unflip", ""),
        stage_attempt=j.get("stage_attempt"),
        testing=j.get("testing"),
        t3=bool(j.get("t3")),
        objection=j.get("objection"),
        mismatch=bool(j.get("mismatch")),
        drift=bool(j.get("drift")),
        coach=d.get("coach"),
        check_reply=listener,
    )
    if r.get("reply_lint_warnings") and listener:
        cleaned = rewrite_listener(text, listener, r["reply_lint_warnings"])
        if cleaned:
            listener = cleaned
            r["reply_lint_warnings"] = [
                f"Fourth-wall violation detected in listener reply: {m.group(0)!r}"
                for pat in ss.FOURTH_WALL
                if (m := pat.search(listener))
            ]
    if text:
        HISTORY.append({"who": "user", "text": text})
    HISTORY.append({"who": "listener", "text": listener})
    return {**r, "listener": listener}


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
            model = "agy" + (f" · {AGY_MODEL}" if AGY_MODEL else "")
            return self.send_json({"model": model, "opener": ss.DEFAULT_OPENER})
        if self.path == "/api/status":
            try:
                return self.send_json({**ss.status(STATE), "history": HISTORY})
            except (Exception, SystemExit) as e:
                return self.send_json({"error": str(e)}, 404)
        super().do_GET()

    def do_POST(self):
        d = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}"
        )
        try:
            if self.path == "/api/init":
                HISTORY.clear()
                r = ss.init(
                    STATE,
                    persona=d.get("persona", "moralist"),
                    persona_json=d.get("persona_json"),
                    coach=d.get("coach", "auto"),
                )
                opener = r["default_opener"]
                HISTORY.extend(
                    [
                        {"who": "user", "text": opener},
                        {"who": "listener", "text": OPENER_REPLY},
                    ]
                )
                return self.send_json(
                    {**r, "opener": opener, "opener_reply": OPENER_REPLY}
                )
            if self.path == "/api/persona":
                return self.send_json(
                    {
                        "card": build_persona(
                            d.get("text", ""), d.get("difficulty", "normal")
                        )
                    }
                )
            if self.path == "/api/hint":
                return self.send_json(dynamic_hint(d.get("coaching")))
            if self.path == "/api/debrief":
                return self.send_json(debrief_summary())
            if self.path == "/api/turn":
                return self.send_json(do_turn(d))
            self.send_json({"error": "not found"}, 404)
        except (Exception, SystemExit) as e:
            self.send_json({"error": str(e)}, 503 if "not found" in str(e) else 400)


if __name__ == "__main__":
    if not AGY:
        raise SystemExit("agy CLI not found in PATH")
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    host = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("HOST", "127.0.0.1")
    print(f"http://{host}:{port}/roleplay.html  (agy · {AGY_MODEL})")
    ThreadingHTTPServer((host, port), H).serve_forever()
