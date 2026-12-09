"""Shared, storage-agnostic NeedGod roleplay orchestration engine."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from backend import state as ss

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
OPENER_REPLY = "好呀，咩問題？"
SCHEMAS = ss.schemas()
CATALOG = ss.catalog()
RULES = {
    m[1]: m[2].strip()
    for m in re.finditer(
        r"(?ms)^## (\w+)\n(.*?)(?=^## |\Z)",
        (PROMPTS_DIR / "rules.md").read_text(encoding="utf-8"),
    )
}
PREM_DESC = ", ".join(f"{k} {v['label']}" for k, v in ss.PREM_META.items())
QS_ALL, REBS_ALL = ss.parse_questions_md()
SPOILER_OBJECTIONS = {"聽日犯 5 罪話落地獄"}

LLMFn = Callable[[str, str, dict[str, Any]], dict[str, Any]]


def _safe_persona_card(card: dict[str, Any], st: dict[str, Any]) -> dict[str, Any]:
    """Strip future-stage or Q14-spoiler objections from persona_card before sending to listener."""
    out = dict(card)
    objs = out.get("objections")
    if not objs:
        return out
    t1 = bool(st["conclusions"].get("T1"))
    t2b = bool(st["conclusions"].get("T2b"))
    kept = []
    for o in objs:
        if o in SPOILER_OBJECTIONS:
            continue
        tag = (REBS_ALL.get(o) or {}).get("tag", "")
        if tag in ("P0", "P1a", "P1b", "P1c", "P1d"):
            if not st["premises"].get(tag, False):
                kept.append(o)
        elif tag in ("P2a", "P2b", "P2c"):
            if t1 and not st["premises"].get(tag, False):
                kept.append(o)
        elif tag.startswith("檢驗"):
            if t2b and st["testing"] != "passed":
                kept.append(o)
        elif tag == "T3":
            if st["testing"] == "passed" and not st["conclusions"].get("T3"):
                kept.append(o)
    out["objections"] = kept
    return out


def convo_text(history: list[dict[str, Any]]) -> str:
    return (
        "\n".join(
            ("傳道者: " if h["who"] == "user" else "聽眾: ") + h["text"]
            for h in history
        )
        or "(未開始)"
    )


def run_turn(
    state: dict[str, Any],
    history: list[dict[str, Any]],
    user_text: str,
    llm_fn: LLMFn,
    *,
    coach: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    st = ss.status_view(state)
    card = _safe_persona_card(st["persona_card"], st)
    sp = (
        f"{RULES['Listener']}\n\nPersona: {st['persona_label']}\n"
        f"Card: {json.dumps(card, ensure_ascii=False)}\n"
        f"Premise meanings: {PREM_DESC}\n"
        f"Premises: {json.dumps(st['premises'])} | Conclusions: {json.dumps(st['conclusions'])}\n"
        f"Testing: {st['testing']} (q17={st['q17_passed']}, q19={st['q19_passed']})"
    )
    raw = llm_fn(
        sp,
        f"Conversation:\n{convo_text(history)}\n\n傳道者: {user_text}\n\nProduce listener reply and judgments as JSON.",
        SCHEMAS["turn_reply"],
    )
    j, dropped = ss.sanitize_judgment(raw, state.get("prefulfilled_premises", []))
    listener = j["listener"]
    new_state, out = ss.apply_turn(
        state,
        asked=j["asked"],
        flip=j["flip"],
        unflip=j["unflip"],
        stage_attempt=j["stage_attempt"],
        testing=j["testing"],
        t3=j["t3"],
        objection=j["objection"],
        progress=j["progress"],
        mismatch=j["mismatch"],
        drift=j["drift"],
        coach=coach,
        check_reply=listener,
    )
    rewritten = False
    if out.get("reply_lint_warnings") and listener:
        rw_sp = (
            f"{RULES['Listener']}\n\nPersona: {st['persona_label']}\n"
            f"Card: {json.dumps(card, ensure_ascii=False)}\n"
            "Rewrite ONLY the listener reply in natural everyday Cantonese so it stays 100% in character "
            "and removes all fourth-wall / internal terms."
        )
        rw_up = (
            f"Conversation:\n{convo_text(history)}\n\n傳道者: {user_text}\n\n"
            f"Draft listener reply (violates fourth-wall lint: {'; '.join(out['reply_lint_warnings'])}):\n{listener}\n\n"
            "Return a clean rewritten listener reply as JSON."
        )
        cleaned = str(llm_fn(rw_sp, rw_up, SCHEMAS["rewrite_reply"]).get("listener") or "").strip()
        if cleaned:
            listener, rewritten = cleaned, True
            out["reply_lint_warnings"] = [
                f"Fourth-wall violation detected in listener reply: {m.group(0)!r}"
                for pat in ss.FOURTH_WALL
                if (m := pat.search(listener))
            ]
    meta = {
        "listener": listener,
        "judgment": {k: v for k, v in j.items() if k != "listener"},
        "dropped": dropped,
        "rewritten": rewritten,
    }
    return new_state, {**out, "listener": listener}, meta


def build_persona(text: str, difficulty: str, llm_fn: LLMFn) -> dict[str, Any]:
    sp = (
        f"{RULES['Persona']}\n\nValid premises: {list(ss.PREMISES)} ({PREM_DESC})\n"
        f"Difficulty: {difficulty}\n"
        f"Valid objections: {json.dumps(list(CATALOG['objections']), ensure_ascii=False)}"
    )
    card = dict(llm_fn(sp, text.strip(), SCHEMAS["persona_card"]))
    card["premises"] = [p for p in card.get("premises", []) if p in ss.PREMISES]
    card["objections"] = [o for o in card.get("objections", []) if o in CATALOG["objections"]]
    card["difficulty"] = difficulty if difficulty in ss.DIFFICULTIES else card.get("difficulty", "normal")
    return card


def generate_hint(
    state: dict[str, Any],
    history: list[dict[str, Any]],
    coaching_ctx: dict[str, Any] | None,
    llm_fn: LLMFn,
) -> dict[str, Any]:
    st = ss.status_view(state)
    ctx = coaching_ctx if isinstance(coaching_ctx, dict) else st["coaching"]
    focus = ctx.get("focus", st["focus"]) if isinstance(ctx, dict) else st["focus"]
    focus_qs = {q: QS_ALL[q]["text"] for q in ss.focus_sequence(focus, QS_ALL)}
    sp = (
        f"{RULES['Coaching']}\n\nPersona: {st['persona_label']} | "
        f"Card: {json.dumps(st['persona_card'], ensure_ascii=False)}\n"
        f"Premises: {json.dumps(st['premises'])}\n"
        f"Coaching context: {json.dumps(ctx, ensure_ascii=False)}\n"
        f"Focus questions (ordered): {json.dumps(focus_qs, ensure_ascii=False)}\n"
        f"Rebuttals: {json.dumps(CATALOG['objections'], ensure_ascii=False)}"
    )
    return llm_fn(sp, f"Conversation:\n{convo_text(history)}\n\nSuggest the evangelist's next move as JSON.", SCHEMAS["dynamic_hint"])


def generate_debrief(
    state: dict[str, Any], history: list[dict[str, Any]], llm_fn: LLMFn
) -> dict[str, Any]:
    st = ss.status_view(state)
    sp = (
        f"{RULES['Debrief']}\n\nPersona: {st['persona_label']}\n"
        f"Premises: {json.dumps(st['premises'])} | Conclusions: {json.dumps(st['conclusions'])}\n"
        f"Testing: {st['testing']} (q17={st['q17_passed']}, q19={st['q19_passed']}) | Focus: {st['focus']}\n"
        f"Asked: {json.dumps(st['asked'])}"
    )
    return llm_fn(sp, f"Conversation:\n{convo_text(history)}\n\nProduce the 3-point Cantonese debrief as JSON.", SCHEMAS["debrief"])
