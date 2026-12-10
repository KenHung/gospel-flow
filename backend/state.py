#!/usr/bin/env python3
"""Deterministic state machine, progress renderer, guardrails, and coaching context."""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

DEFAULT_STATE_PATH = Path("/tmp/needgod_sim_state.json")
DEFAULT_OPENER = "Hi, 可以問你一條問題嗎"
ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
DATA_DIR = Path(os.environ.get("NEEDGOD_DATA_DIR", str(ROOT / "web/data")))
QUESTIONS_MD_PATH = DATA_DIR / "questions.md"
PREMISES_JSON_PATH = DATA_DIR / "premises.json"
REBUTTALS_MD_PATH = PROMPTS_DIR / "rebuttals.md"
SCHEMAS_JSON_PATH = PROMPTS_DIR / "schemas.json"

PREMISES_DATA = json.loads(PREMISES_JSON_PATH.read_text(encoding="utf-8"))
PREM_META = PREMISES_DATA["premises"]
CONCL_META = PREMISES_DATA["conclusions"]
LAW = tuple(k for k, v in PREM_META.items() if v["stage"] == 1)
GOSPEL = tuple(k for k, v in PREM_META.items() if v["stage"] == 2)
PREMISES = tuple(PREM_META)
CONCLUSIONS = ("T1", "T2a", "T2b", "T3")
LABELS = {k: v["short"] for k, v in PREM_META.items() if k != "P0"}
CONCL_LABELS = {k: v["label"] for k, v in CONCL_META.items()}
_Q_TAGS: dict[str, list[str]] = {}
for _k, _v in PREM_META.items():
    for _q in _v["qs"]:
        _Q_TAGS.setdefault(_q, []).append(_k)
for _q in PREMISES_DATA.get("diagram", {}).get("T3", {}).get("qs", []):
    _Q_TAGS.setdefault(_q, []).append("T3")
Q_TAG = {q: ",".join(ks) for q, ks in _Q_TAGS.items()}
TEST_LABELS = {"pending": "⏳待檢驗", "loop": "🔄回圈重溫", "passed": "✅通過檢驗"}
TESTING_VALUES = ("pending", "loop", "q17_ok", "q19_ok", "passed")
DIFFICULTIES = ("easy", "normal", "hard")
PERSONAS = {
    "moralist": {"label": "阿明（覺得自己係好人，靠做好事上天堂）", "premises": ["P0"]},
    "atheist": {"label": "阿傑（無神論者，唔信有神，信科學同大爆炸）", "premises": []},
    "agnostic": {
        "label": "阿文（不可知論者，唔確定有冇神，覺得死咗就冇）",
        "premises": [],
    },
    "christian": {
        "label": "阿欣（自稱基督徒，自細返教會）",
        "premises": list(PREMISES),
    },
}
FOCUS_TAG = {"testing_q17": "檢驗 P2c", "testing_q19": "檢驗 T2b", "T3": "T3"}
FOURTH_WALL = [
    *(
        re.compile(rf"(?<![A-Za-z0-9]){p}(?![A-Za-z0-9])")
        for p in (r"[Qq]\d{1,2}[ab]?", r"P[0-2][a-d]?", r"T[1-3][ab]?")
    ),
    re.compile(r"NeedGod", re.IGNORECASE),
    re.compile(
        r"(律法階段|福音階段|測驗階段|栽培階段|跳關|未接受測試|通過檢驗|回圈重溫|教練提示|💡|Stage\s*[1-4]|傳道者)",
        re.IGNORECASE,
    ),
]


def parse_questions_md(
    path: Path = QUESTIONS_MD_PATH, rebuttals_path: Path = REBUTTALS_MD_PATH
):
    qs, rebs, cur, sub, stage = {}, {}, None, 0, "開場"
    for line in (r.rstrip() for r in path.read_text(encoding="utf-8").splitlines()):
        if line.startswith("## "):
            stage = re.sub(r"^## [IVX]+\.\s*(\S+).*$", r"\1", line)
            continue
        if m := re.match(r"^(\d+)\.\s+(.+)$", line):
            cur, sub, qid, body = f"Q{m[1]}", 0, f"Q{m[1]}", m[2]
        elif cur and (ms := re.match(r"^\t(\d+)\.\s+(.+)$", line)):
            qid, body, sub = cur + chr(97 + sub), ms[2], sub + 1
        else:
            continue
        tag = Q_TAG.get(qid, "")
        qs[qid] = {"text": body.strip(), "tag": tag, "stage": stage}
    if rebuttals_path.exists():
        for line in rebuttals_path.read_text(encoding="utf-8").splitlines():
            if m := re.match(
                r"^\*\s+\*\*(.+?)\s*\(`([^`]+)`\)\*\*：(.+)$", line.rstrip()
            ):
                rebs[m[1].strip()] = {"tag": m[2], "text": m[3].strip()}
    return qs, rebs


def conclusions(s):
    p = s["premises"]
    t1 = all(p[k] for k in LAW)
    t2a = t1 and p["P2a"] and p["P2b"]
    return {"T1": t1, "T2a": t2a, "T2b": t2a and p["P2c"], "T3": bool(s.get("t3"))}


def render_progress_block(s, flipped=(), derived=()):
    p, c, pre = s["premises"], conclusions(s), set(s["prefulfilled_premises"])
    ip = lambda k: "✨✅" if p[k] and k in flipped else "✅" if p[k] else "❌"
    ic = lambda k: "✨✅" if c[k] and k in derived else "✅" if c[k] else "🔒"
    skip = lambda ks: all(p[k] and k in pre for k in ks)
    grp = lambda ks: " ".join(ip(k) + LABELS[k] for k in ks)
    law_skip = skip(LAW)
    l1 = f"🌍創造主{ip('P0')} │ ⚖️律法 " + (
        "[⏭已跳過] ➔ ⏭已跳過" if law_skip else f"[{grp(LAW)}] ➔ {ic('T1')}應下地獄"
    )
    l2 = "✝️福音 " + (
        "[⏭已跳過] ➔ ⏭已跳過"
        if law_skip and skip(GOSPEL)
        else f"[{grp(GOSPEL)}] ➔ {ic('T2a')}{CONCL_LABELS['T2a']} · {ic('T2b')}{CONCL_LABELS['T2b']}"
    )
    l3 = f"🎯測驗 {TEST_LABELS[s['testing_status']]} │ 🌱栽培 {ic('T3')}{CONCL_LABELS['T3']}"
    return f"```text\n{l1}\n{l2}\n{l3}\n```"


def focus_key(s):
    for k in PREMISES:
        if not s["premises"][k]:
            return k
    if s["testing_status"] != "passed":
        return "testing_q19" if s["q17_passed"] else "testing_q17"
    return "done" if s.get("t3") else "T3"


def focus_sequence(focus, questions):
    if focus == "done":
        return []
    if focus in PREMISES:
        return [q for q in PREM_META[focus]["qs"] if q in questions]
    stage = "測驗" if focus.startswith("testing") else "栽培"
    seq = [q for q, v in questions.items() if v["stage"] == stage]
    anchor = {"testing_q17": "Q17", "testing_q19": "Q19"}.get(focus)
    return seq[seq.index(anchor) :] if anchor in seq else seq


def view(s, flipped=(), derived=()):
    return {
        "persona": s["persona"],
        "persona_label": s["persona_label"],
        "persona_card": s["persona_card"],
        "premises": dict(s["premises"]),
        "conclusions": conclusions(s),
        "prefulfilled": list(s["prefulfilled_premises"]),
        "testing": s["testing_status"],
        "q17_passed": s["q17_passed"],
        "q19_passed": s["q19_passed"],
        "focus": focus_key(s),
        "asked": list(s["asked"]),
        "objection": s["objection"],
        "coach_mode": s["coach_mode"],
        "stuck_turns": s["stuck_turns"],
        "progress_block": render_progress_block(s, flipped, derived),
    }


def build_coaching(s, guardrail=None, mismatch=False, drift=False, reason=None):
    qs_all, rebs = parse_questions_md()
    focus = focus_key(s)
    why = (
        f"guardrail_{guardrail}"
        if guardrail
        else "mismatch"
        if mismatch
        else "drift"
        if drift
        else reason or "coach_on"
    )
    if focus == "done":
        return {
            "reason": why,
            "focus": "done",
            "note": "已完成全部階段（T3 已建立），可以進行 3 點總結（Debrief）。",
            "objection": None,
            "next_steps": [],
            "options": [],
        }
    seq = focus_sequence(focus, qs_all)
    qs = [q for q in seq if q not in set(s["asked"])] or seq[-1:]
    next_steps = [{"id": q, "text": qs_all[q]["text"]} for q in qs[:2]]
    step_preview = (
        f"`{qs[0]}`（其後再接 `{qs[1]}`）" if len(qs) >= 2 else f"`{qs[0]}`"
    )
    note = {
        "stage1_to_2": f"尚未建立 `{focus}` 及推導 `T1`（應下地獄、無法自救），不宜過早跳入福音；請先回到 {step_preview}。",
        "stage3_to_4": f"尚未完成 III. 測驗（需同時確認 Q17 第三人稱「因為耶穌」及 Q19 100% 把握），不宜過早進入栽培；請先回到 {step_preview}。",
    }.get(guardrail) or (
        f"所用比喻未對應對方嘅異議，目前焦點為 `{focus}`；建議改用對應應對，或按順序先推進 {step_preview}。"
        if mismatch
        else f"剛才傳道者長篇說教或大幅偏離腳本，容易令對方失焦；目前焦點為 `{focus}`，建議改用簡短單一問題拉返去 {step_preview}。"
        if drift
        else f"目前焦點為 `{focus}`，建議按順序先推進 {step_preview}。"
    )
    obj, tag = s["objection"], FOCUS_TAG.get(focus, focus)
    reb_id = (
        obj
        if obj in rebs
        else next((r for r, v in rebs.items() if v["tag"] == tag), None)
    )
    opts = [
        {"id": q, "kind": "question", "label": q, "text": qs_all[q]["text"]}
        for q in qs[:1]
    ]
    if reb_id:
        opts.append(
            {
                "id": reb_id,
                "kind": "rebuttal",
                "label": f"應對（{reb_id}）",
                "text": rebs[reb_id]["text"],
            }
        )
    return {
        "reason": why,
        "focus": focus,
        "note": note,
        "objection": obj,
        "next_steps": next_steps,
        "options": opts,
    }


def sanitize_judgment(
    raw: dict, prefulfilled: set[str] | list[str] | None = None
) -> tuple[dict, list[str]]:
    """Filter LLM judgment fields against valid catalog IDs; restrict unflip to prefulfilled."""
    qs, rebs = parse_questions_md()
    valid_q, valid_o, valid_p = set(qs), set(rebs), set(PREMISES)
    pre = set(prefulfilled) if prefulfilled is not None else None
    dropped: list[str] = []

    def _keep(val, valid, name):
        items = (
            [x.strip() for x in val.split(",") if x.strip()]
            if isinstance(val, str)
            else [str(x).strip() for x in (val or ()) if str(x).strip()]
        )
        kept = [x for x in items if x in valid]
        dropped.extend(f"{name}:{x}" for x in items if x not in valid)
        return kept

    unflips = _keep(raw.get("unflip"), valid_p, "unflip")
    if pre is not None:
        dropped.extend(f"unflip_non_prefulfilled:{u}" for u in unflips if u not in pre)
        unflips = [u for u in unflips if u in pre]

    obj = str(raw["objection"]).strip() if raw.get("objection") is not None else None
    if obj and obj not in valid_o:
        dropped.append(f"objection:{obj}")
        obj = None

    sa = raw.get("stage_attempt")
    if sa not in (2, 4):
        if sa is not None:
            dropped.append(f"stage_attempt:{sa}")
        sa = None

    tst = str(raw["testing"]).strip() if raw.get("testing") is not None else None
    if tst and tst not in TESTING_VALUES:
        dropped.append(f"testing:{tst}")
        tst = None

    listener_pushback = bool(raw.get("listener_pushback"))
    flips = _keep(raw.get("flip"), valid_p, "flip")
    t3_flag = bool(raw.get("t3"))
    if listener_pushback:
        if flips:
            dropped.extend(f"flip_during_pushback:{p}" for p in flips)
            flips = []
        if tst in ("q17_ok", "q19_ok", "passed"):
            dropped.append(f"testing_during_pushback:{tst}")
            tst = None
        if t3_flag:
            dropped.append("t3_during_pushback")
            t3_flag = False

    return {
        "listener": str(raw.get("listener") or "").strip(),
        "listener_pushback": listener_pushback,
        "asked": _keep(raw.get("asked"), valid_q, "asked"),
        "flip": flips,
        "unflip": unflips,
        "objection": obj or None,
        "progress": bool(raw.get("progress")),
        "mismatch": bool(raw.get("mismatch")),
        "drift": bool(raw.get("drift")),
        "stage_attempt": sa,
        "testing": tst or None,
        "t3": t3_flag,
    }, dropped


def split_ids(raw, valid, what):
    items = (
        [x.strip() for x in raw.split(",") if x.strip()]
        if isinstance(raw, str)
        else [str(x).strip() for x in (raw or ()) if str(x).strip()]
    )
    for k in items:
        if k not in valid:
            raise SystemExit(f"Invalid {what}: {k}. Valid: {', '.join(valid)}")
    return items


def load(path: Path):
    if not path.exists():
        raise SystemExit(f"State file not found: {path}. Run `init` first.")
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, s: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def catalog():
    qs, rebs = parse_questions_md()
    return {
        "questions": {
            q: f"[{v['stage']}|{v['tag'] or '-'}] {v['text']}" for q, v in qs.items()
        },
        "objections": {r: f"[{v['tag']}] {v['text']}" for r, v in rebs.items()},
    }


def schemas() -> dict:
    raw = json.loads(SCHEMAS_JSON_PATH.read_text(encoding="utf-8"))
    qs, rebs = parse_questions_md()
    premises, questions, objections = list(PREMISES), list(qs), list(rebs)
    tj = raw["turn_judgment"]["properties"]
    tj["asked"]["items"]["enum"] = questions
    tj["flip"]["items"]["enum"] = premises
    tj["unflip"]["items"]["enum"] = premises
    tj["objection"] = {
        "anyOf": [{"type": "string", "enum": objections}, {"type": "null"}]
    }
    tr = raw["turn_reply"]["properties"]
    tr["flip"]["items"]["enum"] = premises
    tr["unflip"]["items"]["enum"] = premises
    pc = raw["persona_card"]["properties"]
    pc["premises"]["items"]["enum"] = premises
    pc["objections"]["items"]["enum"] = objections
    return raw


def init_state(
    persona: str = "moralist",
    persona_json: str | dict | None = None,
    preset: str | list[str] | None = None,
    coach: str = "auto",
    coach_after: int = 2,
) -> tuple[dict, dict]:
    if persona_json:
        card = (
            json.loads(persona_json)
            if isinstance(persona_json, str)
            else dict(persona_json)
        )
        if not isinstance(card, dict) or not card.get("label"):
            raise SystemExit('--persona-json must be an object with at least "label".')
        name = card.get("name", "custom")
    else:
        if persona not in PERSONAS:
            raise SystemExit(
                f"Invalid persona: {persona}. Valid: {', '.join(PERSONAS)}"
            )
        card, name = dict(PERSONAS[persona]), persona
    initial = split_ids(
        preset if preset is not None else card.get("premises", []),
        PREMISES,
        "preset premise",
    )
    card["premises"] = initial
    s = {
        "persona": name,
        "persona_label": card["label"],
        "persona_card": card,
        "coach_mode": coach,
        "coach_after": coach_after,
        "premises": {k: k in initial for k in PREMISES},
        "prefulfilled_premises": initial,
        "q17_passed": False,
        "q19_passed": False,
        "testing_status": "pending",
        "t3": False,
        "asked": [],
        "objection": None,
        "last_focus": None,
        "stuck_turns": 0,
    }
    s["last_focus"] = focus_key(s)
    show = coach == "on"
    out = {
        **view(s),
        "default_opener": DEFAULT_OPENER,
        "advance_listener": True,
        "show_coaching": show,
        "coaching": build_coaching(s, reason="coach_on") if show else None,
    }
    return s, out


def init(
    state: Path = DEFAULT_STATE_PATH,
    persona: str = "moralist",
    persona_json: str | dict | None = None,
    preset: str | list[str] | None = None,
    coach: str = "auto",
    coach_after: int = 2,
):
    s, out = init_state(
        persona=persona,
        persona_json=persona_json,
        preset=preset,
        coach=coach,
        coach_after=coach_after,
    )
    save(state, s)
    return out


def apply_turn(
    state_dict: dict,
    asked="",
    flip="",
    unflip="",
    stage_attempt: int | None = None,
    testing: str | None = None,
    t3: bool = False,
    objection: str | None = None,
    progress: bool = False,
    mismatch: bool = False,
    drift: bool = False,
    coach: str | None = None,
    hint: bool = False,
    check_reply: str | None = None,
) -> tuple[dict, dict]:
    s = json.loads(json.dumps(state_dict))
    qs, rebs = parse_questions_md()
    asked_now = split_ids(asked, list(qs), "question ID (see `catalog`)")
    if objection:
        s["objection"] = split_ids(objection, list(rebs), "objection ID")[0]
    if coach:
        s["coach_mode"] = coach
    if hint:
        return s, {
            **view(s),
            "advance_listener": False,
            "guardrail": None,
            "mismatch": False,
            "drift": False,
            "show_coaching": True,
            "debrief_ready": False,
            "newly_flipped": [],
            "newly_derived": [],
            "coaching": build_coaching(s, reason="hint"),
            "reply_lint_warnings": [],
        }

    before = conclusions(s)
    flips = split_ids(flip, PREMISES, "premise")
    unflips = split_ids(unflip, PREMISES, "premise")
    pre = set(s["prefulfilled_premises"])
    for u in unflips:
        s["premises"][u] = False
        pre.discard(u)
    s["prefulfilled_premises"] = sorted(pre)

    stages, guardrail, blocked = {qs[q]["stage"] for q in asked_now}, None, set()
    if (
        stage_attempt == 2 or "福音" in stages or any(f.startswith("P2") for f in flips)
    ) and not before["T1"]:
        guardrail, flips = "stage1_to_2", [f for f in flips if not f.startswith("P2")]
        blocked.add("福音")
    if (stage_attempt == 4 or "栽培" in stages or t3) and s[
        "testing_status"
    ] != "passed":
        guardrail = "stage3_to_4"
        blocked.add("栽培")

    if "P1d" in flips and not all(s["premises"][k] for k in ("P1a", "P1b", "P1c")):
        flips = [f for f in flips if f != "P1d"]

    flipped = {f for f in flips if not s["premises"][f]}
    for f in flipped:
        s["premises"][f] = True

    if unflips and not conclusions(s)["T2b"]:
        s["q17_passed"] = s["q19_passed"] = False
        if s["testing_status"] == "passed":
            s["testing_status"] = "pending"
    if testing in ("loop", "pending") and (conclusions(s)["T2b"] or unflips):
        s["testing_status"] = testing
    elif testing and conclusions(s)["T2b"] and guardrail != "stage3_to_4":
        s["q17_passed"] = s["q17_passed"] or testing in ("q17_ok", "passed")
        s["q19_passed"] = s["q19_passed"] or testing in ("q19_ok", "passed")
        s["testing_status"] = (
            "passed" if s["q17_passed"] and s["q19_passed"] else "pending"
        )
    if t3 and s["testing_status"] == "passed":
        s["t3"] = True

    newly_asked = [
        q for q in asked_now if q not in s["asked"] and qs[q]["stage"] not in blocked
    ]
    s["asked"] += newly_asked
    derived = {k for k, v in conclusions(s).items() if v and not before[k]}
    focus = focus_key(s)
    if focus != s["last_focus"] and not objection:
        s["objection"] = None
    made_progress = (
        flipped
        or derived
        or newly_asked
        or (progress and guardrail is None and not drift and not mismatch)
        or testing in ("q17_ok", "q19_ok", "passed")
    )
    s["stuck_turns"] = (
        0 if made_progress or focus != s["last_focus"] else s["stuck_turns"] + 1
    )
    s["last_focus"] = focus

    mode, stuck = s["coach_mode"], s["stuck_turns"] >= s["coach_after"]
    show = mode == "on" or (
        mode == "auto" and (guardrail is not None or mismatch or drift or stuck)
    )
    warnings = [
        f"Fourth-wall violation detected in listener reply: {m.group(0)!r}"
        for pat in FOURTH_WALL
        if check_reply and (m := pat.search(check_reply))
    ]
    coaching = (
        build_coaching(
            s, guardrail, mismatch, drift, reason="stuck" if stuck else "coach_on"
        )
        if show
        else None
    )
    return s, {
        **view(s, flipped, derived),
        "advance_listener": True,
        "guardrail": guardrail,
        "mismatch": bool(mismatch),
        "drift": bool(drift),
        "show_coaching": show,
        "debrief_ready": "T3" in derived,
        "newly_flipped": [k for k in PREMISES if k in flipped],
        "newly_derived": [k for k in CONCLUSIONS if k in derived],
        "coaching": coaching,
        "reply_lint_warnings": warnings,
    }


def turn(
    state: Path = DEFAULT_STATE_PATH,
    asked="",
    flip="",
    unflip="",
    stage_attempt: int | None = None,
    testing: str | None = None,
    t3: bool = False,
    objection: str | None = None,
    progress: bool = False,
    mismatch: bool = False,
    drift: bool = False,
    coach: str | None = None,
    hint: bool = False,
    check_reply: str | None = None,
):
    s = load(state)
    new_s, out = apply_turn(
        s,
        asked=asked,
        flip=flip,
        unflip=unflip,
        stage_attempt=stage_attempt,
        testing=testing,
        t3=t3,
        objection=objection,
        progress=progress,
        mismatch=mismatch,
        drift=drift,
        coach=coach,
        hint=hint,
        check_reply=check_reply,
    )
    save(state, new_s)
    return out


def status_view(s: dict) -> dict:
    return {**view(s), "coaching": build_coaching(s, reason="status")}


def status(state: Path = DEFAULT_STATE_PATH):
    return status_view(load(state))


def format_text(cmd: str, out: dict) -> str:
    if cmd == "catalog":
        return "\n".join(
            [
                "=== QUESTIONS ===",
                *(f"{k}: {v}" for k, v in out["questions"].items()),
                "\n=== OBJECTIONS ===",
                *(f"{k}: {v}" for k, v in out["objections"].items()),
            ]
        )
    skip = {
        "progress_block",
        "coaching",
        "premises",
        "conclusions",
        "prefulfilled",
        "asked",
    }
    parts = [
        json.dumps({k: v for k, v in out.items() if k not in skip}, ensure_ascii=False)
    ]
    if out.get("progress_block"):
        parts.append(f"--- PROGRESS_BLOCK (copy verbatim) ---\n{out['progress_block']}")
    if out.get("coaching"):
        parts.append(
            "--- COACHING_CONTEXT (adapt per backend/prompts/rules.md) ---\n"
            + json.dumps(out["coaching"], ensure_ascii=False, indent=2)
        )
    return "\n\n".join(parts)


def main():
    ap = argparse.ArgumentParser(description="NeedGod roleplay state engine")
    sub, coach = ap.add_subparsers(dest="cmd", required=True), ["auto", "on", "off"]
    cmds = {n: sub.add_parser(n) for n in ("catalog", "init", "turn", "status")}
    for name, p in cmds.items():
        p.add_argument("--format", choices=["json", "text"], default="json")
        p.add_argument("--text", action="store_const", const="text", dest="format")
        if name != "catalog":
            p.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    i, t = cmds["init"], cmds["turn"]
    i.add_argument("--persona", choices=list(PERSONAS), default="moralist")
    i.add_argument("--persona-json", default=None)
    i.add_argument("--preset", default=None)
    i.add_argument("--coach", choices=coach, default="auto")
    i.add_argument("--coach-after", type=int, default=2)
    for flag in ("--asked", "--flip", "--unflip"):
        t.add_argument(flag, default="")
    t.add_argument("--stage-attempt", type=int, choices=[1, 2, 3, 4], default=None)
    t.add_argument(
        "--testing",
        choices=list(TESTING_VALUES),
        default=None,
    )
    t.add_argument("--coach", choices=coach, default=None)
    for flag in ("--objection", "--check-reply"):
        t.add_argument(flag, default=None)
    for flag in ("--t3", "--progress", "--mismatch", "--drift", "--hint"):
        t.add_argument(flag, action="store_true")
    kw = vars(ap.parse_args())
    cmd, fmt = kw.pop("cmd"), kw.pop("format")
    out = {"catalog": catalog, "init": init, "turn": turn, "status": status}[cmd](**kw)
    print(
        format_text(cmd, out)
        if fmt == "text"
        else json.dumps(out, ensure_ascii=False, indent=2)
    )


if __name__ == "__main__":
    main()
