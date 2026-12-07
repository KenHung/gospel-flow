"""FastAPI multi-user backend for the NeedGod evangelism roleplay simulator."""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from backend.config import REF_DIR, ROOT, SKILL_DIR, Settings
from backend.llm import LLMClient, LLMResult
from backend.rate_limit import SlidingWindowRateLimiter
from backend.store import (
    FirestoreSessionStore,
    InMemorySessionStore,
    SessionConflictError,
    SessionNotFoundError,
    SessionRecord,
    SessionStore,
)

if str(SKILL_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
import sim_state as ss  # noqa: E402

OPENER_REPLY = "好呀，咩問題？"
SCHEMAS = ss.schemas()
RULES = {
    m[1]: m[2].strip()
    for m in re.finditer(
        r"(?ms)^## (\w+)\n(.*?)(?=^## |\Z)",
        (REF_DIR / "rules.md").read_text(encoding="utf-8"),
    )
}
PREM_DESC = ", ".join(f"{k} {v['label']}" for k, v in ss.PREM_META.items())
CATALOG = ss.catalog()
VALID_QUESTIONS = set(CATALOG["questions"])
VALID_OBJECTIONS = set(CATALOG["objections"])
VALID_PREMISES = set(ss.PREMISES)
VALID_TESTING = set(ss.TESTING_VALUES)
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _log_json(severity: str, event: str, **fields: Any) -> None:
    payload = {
        "severity": severity,
        "event": event,
        **{k: v for k, v in fields.items() if v is not None},
    }
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def _clean_id(raw: str | None, default: str = "anonymous") -> str:
    if not raw:
        return default
    val = raw.strip()
    return val if SAFE_ID_RE.match(val) else default


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _convo_text(history: list[dict[str, Any]]) -> str:
    return (
        "\n".join(
            ("傳道者: " if h["who"] == "user" else "聽眾: ") + h["text"]
            for h in history
        )
        or "(未開始)"
    )


def _sanitize_judgment(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    dropped: list[str] = []

    def _filter_list(val: Any, valid: set[str], name: str) -> list[str]:
        if isinstance(val, str):
            items = [x.strip() for x in val.split(",") if x.strip()]
        elif isinstance(val, list):
            items = [str(x).strip() for x in val if str(x).strip()]
        else:
            items = []
        kept = []
        for item in items:
            if item in valid:
                kept.append(item)
            else:
                dropped.append(f"{name}:{item}")
        return kept

    obj = raw.get("objection")
    if obj is not None:
        obj = str(obj).strip()
        if obj not in VALID_OBJECTIONS:
            dropped.append(f"objection:{obj}")
            obj = None

    stage_attempt = raw.get("stage_attempt")
    if stage_attempt not in (2, 4):
        if stage_attempt is not None:
            dropped.append(f"stage_attempt:{stage_attempt}")
        stage_attempt = None

    testing = raw.get("testing")
    if testing is not None:
        testing = str(testing).strip()
        if testing not in VALID_TESTING:
            dropped.append(f"testing:{testing}")
            testing = None

    cleaned = {
        "listener": str(raw.get("listener") or "").strip(),
        "asked": _filter_list(raw.get("asked"), VALID_QUESTIONS, "asked"),
        "flip": _filter_list(raw.get("flip"), VALID_PREMISES, "flip"),
        "unflip": _filter_list(raw.get("unflip"), VALID_PREMISES, "unflip"),
        "objection": obj,
        "mismatch": bool(raw.get("mismatch")),
        "drift": bool(raw.get("drift")),
        "stage_attempt": stage_attempt,
        "testing": testing,
        "t3": bool(raw.get("t3")),
    }
    return cleaned, dropped


class InitRequest(BaseModel):
    persona: str = "moralist"
    persona_json: dict[str, Any] | str | None = None
    coach: str = "auto"


class PersonaRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    difficulty: str = "normal"


class TurnRequest(BaseModel):
    session_id: str | None = None
    text: str = Field(default="", max_length=1000)
    hint: bool = False
    coach: str | None = None


class HintRequest(BaseModel):
    session_id: str | None = None
    coaching: dict[str, Any] | None = None


class DebriefRequest(BaseModel):
    session_id: str | None = None


def create_store(settings: Settings) -> SessionStore:
    if settings.store_backend == "firestore":
        return FirestoreSessionStore(
            project=settings.gcp_project,
            database=settings.firestore_database,
        )
    return InMemorySessionStore()


def create_app(
    settings: Settings | None = None,
    store: SessionStore | None = None,
    llm_client: LLMClient | None = None,
) -> FastAPI:
    cfg = settings or Settings()
    db = store or create_store(cfg)
    llm = llm_client or LLMClient(cfg)
    limiter = SlidingWindowRateLimiter(
        max_per_min=cfg.rate_limit_per_min,
        max_per_day=cfg.rate_limit_per_day,
    )

    app = FastAPI(title="NeedGod Flow Roleplay API", version="0.2.0")
    app.state.settings = cfg
    app.state.store = db
    app.state.llm = llm

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Session-Id", "X-User-Id"],
    )

    def _guard_llm_budget(request: Request, user_id: str) -> None:
        key = f"{_client_ip(request)}:{user_id}"
        ok, msg = limiter.check_and_record(key)
        if not ok:
            raise HTTPException(status_code=429, detail=msg)
        if cfg.daily_budget_hkd > 0:
            usage = db.get_daily_usage()
            if usage["estimated_cost_hkd"] >= cfg.daily_budget_hkd:
                _log_json(
                    "WARNING",
                    "daily_budget_exceeded",
                    day=usage["day"],
                    estimated_cost_hkd=round(usage["estimated_cost_hkd"], 4),
                    limit_hkd=cfg.daily_budget_hkd,
                )
                raise HTTPException(
                    status_code=503,
                    detail="今日系統 AI 配額已達上限，請聽日再試。",
                )

    def _resolve_session_id(
        body_sid: str | None, header_sid: str | None, query_sid: str | None = None
    ) -> str:
        sid = (body_sid or header_sid or query_sid or "").strip()
        if not sid or not SAFE_ID_RE.match(sid):
            raise HTTPException(
                status_code=400, detail="Missing or invalid session_id. Call /api/init first."
            )
        return sid

    def _load_session(sid: str) -> SessionRecord:
        try:
            return db.get_session(sid)
        except SessionNotFoundError as exc:
            raise HTTPException(status_code=404, detail="找不到對話狀態，請重新開始。") from exc

    def _llm_judge(rec: SessionRecord, user_text: str) -> LLMResult:
        st = ss.status_view(rec.state)
        sp = (
            f"{RULES['Listener']}\n\nPersona: {st['persona_label']}\n"
            f"Card: {json.dumps(st['persona_card'], ensure_ascii=False)}\n"
            f"Premises: {json.dumps(st['premises'])} | Conclusions: {json.dumps(st['conclusions'])}\n"
            f"Testing: {st['testing']} (q17={st['q17_passed']}, q19={st['q19_passed']}) | Focus: {st['focus']}\n"
            f"Questions: {json.dumps(CATALOG['questions'], ensure_ascii=False)}\n"
            f"Objections: {json.dumps(CATALOG['objections'], ensure_ascii=False)}"
        )
        return llm.generate_json(
            sp,
            f"Conversation:\n{_convo_text(rec.history)}\n\n傳道者: {user_text}\n\nProduce listener reply and judgments as JSON.",
            SCHEMAS["turn_judgment"],
        )

    def _rewrite_listener(
        rec: SessionRecord, user_text: str, draft: str, warnings: list[str]
    ) -> LLMResult:
        st = ss.status_view(rec.state)
        sp = (
            f"{RULES['Listener']}\n\nPersona: {st['persona_label']}\n"
            f"Card: {json.dumps(st['persona_card'], ensure_ascii=False)}\n"
            "Rewrite ONLY the listener reply in natural everyday Cantonese so it stays 100% in character "
            "and removes all fourth-wall / internal terms."
        )
        up = (
            f"Conversation:\n{_convo_text(rec.history)}\n\n傳道者: {user_text}\n\n"
            f"Draft listener reply (violates fourth-wall lint: {'; '.join(warnings)}):\n{draft}\n\n"
            "Return a clean rewritten listener reply as JSON."
        )
        return llm.generate_json(sp, up, SCHEMAS["rewrite_reply"])

    def _dynamic_hint(rec: SessionRecord, coaching_ctx: dict[str, Any] | None) -> LLMResult:
        st = ss.status_view(rec.state)
        ctx = coaching_ctx if isinstance(coaching_ctx, dict) else st["coaching"]
        sp = (
            f"{RULES['Coaching']}\n\nPersona: {st['persona_label']} | "
            f"Card: {json.dumps(st['persona_card'], ensure_ascii=False)}\n"
            f"Premises: {json.dumps(st['premises'])} | Asked: {json.dumps(st['asked'])}\n"
            f"Coaching context: {json.dumps(ctx, ensure_ascii=False)}"
        )
        return llm.generate_json(
            sp,
            f"Conversation:\n{_convo_text(rec.history)}\n\nSuggest the evangelist's next move as JSON.",
            SCHEMAS["dynamic_hint"],
        )

    def _debrief_summary(rec: SessionRecord) -> LLMResult:
        st = ss.status_view(rec.state)
        sp = (
            f"{RULES['Debrief']}\n\nPersona: {st['persona_label']}\n"
            f"Premises: {json.dumps(st['premises'])} | Conclusions: {json.dumps(st['conclusions'])}\n"
            f"Testing: {st['testing']} (q17={st['q17_passed']}, q19={st['q19_passed']}) | Focus: {st['focus']}\n"
            f"Asked: {json.dumps(st['asked'])}"
        )
        return llm.generate_json(
            sp,
            f"Conversation:\n{_convo_text(rec.history)}\n\nProduce the 3-point Cantonese debrief as JSON.",
            SCHEMAS["debrief"],
        )

    def _build_persona(text: str, difficulty: str) -> tuple[dict[str, Any], LLMResult]:
        sp = (
            f"{RULES['Persona']}\n\nValid premises: {list(ss.PREMISES)} ({PREM_DESC})\n"
            f"Difficulty: {difficulty}\n"
            f"Valid objections: {json.dumps(list(CATALOG['objections']), ensure_ascii=False)}"
        )
        res = llm.generate_json(sp, text.strip(), SCHEMAS["persona_card"])
        card = dict(res.data)
        card["premises"] = [p for p in card.get("premises", []) if p in VALID_PREMISES]
        card["objections"] = [
            o for o in card.get("objections", []) if o in VALID_OBJECTIONS
        ]
        card["difficulty"] = (
            difficulty
            if difficulty in ss.DIFFICULTIES
            else card.get("difficulty", "normal")
        )
        return card, res

    @app.exception_handler(HTTPException)
    async def _http_exc_handler(_req: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

    @app.get("/healthz")
    @app.get("/api/health")
    def healthz():
        return {
            "status": "ok",
            "store": cfg.store_backend,
            "model": llm.model_label(),
        }

    @app.get("/api/config")
    def api_config():
        return {
            "model": llm.model_label(),
            "opener": ss.DEFAULT_OPENER,
            "max_input_chars": cfg.max_input_chars,
            "max_turns_per_session": cfg.max_turns_per_session,
        }

    @app.get("/api/sessions")
    def api_sessions(x_user_id: str | None = Header(default=None)):
        uid = _clean_id(x_user_id)
        return {"user_id": uid, "sessions": db.list_user_sessions(uid)}

    @app.get("/api/status")
    def api_status(
        session_id: str | None = Query(default=None),
        x_session_id: str | None = Header(default=None),
    ):
        sid = _resolve_session_id(None, x_session_id, session_id)
        rec = _load_session(sid)
        return {
            **ss.status_view(rec.state),
            "session_id": rec.session_id,
            "status": rec.status,
            "turn_count": rec.turn_count,
            "history": rec.history,
        }

    @app.post("/api/init")
    def api_init(
        body: InitRequest,
        x_user_id: str | None = Header(default=None),
    ):
        uid = _clean_id(x_user_id)
        if body.coach not in ("auto", "on", "off"):
            raise HTTPException(status_code=400, detail="Invalid coach mode")
        try:
            state_dict, out = ss.init_state(
                persona=body.persona,
                persona_json=body.persona_json,
                coach=body.coach,
            )
        except SystemExit as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        opener = out["default_opener"]
        rec = db.create_session(
            user_id=uid,
            state=state_dict,
            opener=opener,
            opener_reply=OPENER_REPLY,
        )
        _log_json(
            "INFO",
            "session_init",
            session_id=rec.session_id,
            user_id=uid,
            persona=state_dict.get("persona"),
            coach_mode=body.coach,
        )
        return {
            **out,
            "session_id": rec.session_id,
            "opener": opener,
            "opener_reply": OPENER_REPLY,
        }

    @app.post("/api/persona")
    def api_persona(
        body: PersonaRequest,
        request: Request,
        x_user_id: str | None = Header(default=None),
    ):
        uid = _clean_id(x_user_id)
        _guard_llm_budget(request, uid)
        try:
            card, res = _build_persona(body.text, body.difficulty)
        except Exception as exc:
            _log_json("ERROR", "persona_error", user_id=uid, error=str(exc))
            raise HTTPException(status_code=503, detail=f"無法建立角色：{exc}") from exc

        db.record_daily_usage(
            requests=1,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            estimated_cost_hkd=res.estimated_cost_hkd,
        )
        _log_json(
            "INFO",
            "persona_built",
            user_id=uid,
            model=res.model,
            latency_ms=res.latency_ms,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
        )
        return {"card": card}

    @app.post("/api/turn")
    def api_turn(
        body: TurnRequest,
        request: Request,
        x_session_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        uid = _clean_id(x_user_id)
        sid = _resolve_session_id(body.session_id, x_session_id)
        rec = _load_session(sid)

        if body.coach is not None and body.coach not in ("auto", "on", "off"):
            raise HTTPException(status_code=400, detail="Invalid coach mode")

        if body.hint:
            new_state, out = ss.apply_turn(rec.state, coach=body.coach, hint=True)
            try:
                db.commit_turn(
                    session_id=sid,
                    expected_version=rec.version,
                    new_state=new_state,
                    appended_history=[],
                    message_log={"kind": "hint_request", "coaching": out.get("coaching")},
                    increment_turn=False,
                )
            except SessionConflictError as exc:
                raise HTTPException(status_code=409, detail="上一句仲處理緊，請稍等再試。") from exc
            return {**out, "session_id": sid, "listener": None}

        text = body.text.strip()
        if not text:
            raise HTTPException(status_code=400, detail="請輸入對話內容。")
        if len(text) > cfg.max_input_chars:
            raise HTTPException(
                status_code=400, detail=f"輸入內容過長（上限 {cfg.max_input_chars} 字）。"
            )
        if rec.turn_count >= cfg.max_turns_per_session:
            raise HTTPException(
                status_code=400,
                detail="呢輪對話已達上限回合數，請按「總結」或「重新開始」。",
            )

        _guard_llm_budget(request, uid)
        t0 = time.monotonic()
        try:
            judge_res = _llm_judge(rec, text)
        except Exception as exc:
            _log_json("ERROR", "turn_llm_error", session_id=sid, user_id=uid, error=str(exc))
            raise HTTPException(status_code=503, detail=f"AI 回覆失敗：{exc}") from exc

        j, dropped = _sanitize_judgment(judge_res.data)
        # Per rules.md, unflip applies only to pre-fulfilled premises exposed in Stage 3 Testing
        prefulfilled = set(rec.state.get("prefulfilled_premises", []))
        if j["unflip"]:
            valid_unflips = [u for u in j["unflip"] if u in prefulfilled]
            if len(valid_unflips) != len(j["unflip"]):
                dropped.extend(
                    f"unflip_non_prefulfilled:{u}"
                    for u in j["unflip"]
                    if u not in prefulfilled
                )
            j["unflip"] = valid_unflips
        listener = j["listener"]
        try:
            new_state, out = ss.apply_turn(
                rec.state,
                asked=j["asked"],
                flip=j["flip"],
                unflip=j["unflip"],
                stage_attempt=j["stage_attempt"],
                testing=j["testing"],
                t3=j["t3"],
                objection=j["objection"],
                mismatch=j["mismatch"],
                drift=j["drift"],
                coach=body.coach,
                check_reply=listener,
            )
        except SystemExit as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        total_in = judge_res.input_tokens
        total_out = judge_res.output_tokens
        total_cost = judge_res.estimated_cost_hkd
        rewritten = False

        if out.get("reply_lint_warnings") and listener:
            try:
                rw_res = _rewrite_listener(rec, text, listener, out["reply_lint_warnings"])
                total_in += rw_res.input_tokens
                total_out += rw_res.output_tokens
                total_cost += rw_res.estimated_cost_hkd
                cleaned = str(rw_res.data.get("listener") or "").strip()
                if cleaned:
                    listener = cleaned
                    rewritten = True
                    out["reply_lint_warnings"] = [
                        f"Fourth-wall violation detected in listener reply: {m.group(0)!r}"
                        for pat in ss.FOURTH_WALL
                        if (m := pat.search(listener))
                    ]
            except Exception as exc:
                _log_json(
                    "WARNING",
                    "rewrite_failed",
                    session_id=sid,
                    error=str(exc),
                )

        appended = [
            {"who": "user", "text": text},
            {"who": "listener", "text": listener},
        ]
        total_ms = int((time.monotonic() - t0) * 1000)
        msg_log = {
            "kind": "turn",
            "user_text": text,
            "listener_text": listener,
            "judgment": {k: v for k, v in j.items() if k != "listener"},
            "dropped_judgment_fields": dropped,
            "newly_flipped": out.get("newly_flipped", []),
            "newly_derived": out.get("newly_derived", []),
            "guardrail": out.get("guardrail"),
            "reply_lint_warnings": out.get("reply_lint_warnings", []),
            "rewritten": rewritten,
            "show_coaching": out.get("show_coaching", False),
            "focus": out.get("focus"),
            "model": judge_res.model,
            "latency_ms": total_ms,
            "input_tokens": total_in,
            "output_tokens": total_out,
            "estimated_cost_hkd": total_cost,
        }
        new_status = "completed" if out.get("debrief_ready") else None
        try:
            db.commit_turn(
                session_id=sid,
                expected_version=rec.version,
                new_state=new_state,
                appended_history=appended,
                message_log=msg_log,
                status=new_status,
                input_tokens=total_in,
                output_tokens=total_out,
                estimated_cost_hkd=total_cost,
                increment_turn=True,
            )
        except SessionConflictError as exc:
            raise HTTPException(status_code=409, detail="上一句仲處理緊，請稍等再試。") from exc

        db.record_daily_usage(
            requests=1,
            turns=1,
            input_tokens=total_in,
            output_tokens=total_out,
            estimated_cost_hkd=total_cost,
        )
        _log_json(
            "INFO",
            "turn_completed",
            session_id=sid,
            user_id=uid,
            model=judge_res.model,
            latency_ms=total_ms,
            input_tokens=total_in,
            output_tokens=total_out,
            estimated_cost_hkd=round(total_cost, 6),
            guardrail=out.get("guardrail"),
            newly_flipped=out.get("newly_flipped"),
            newly_derived=out.get("newly_derived"),
            rewritten=rewritten,
            dropped_fields=dropped or None,
        )
        return {**out, "session_id": sid, "listener": listener}

    @app.post("/api/hint")
    def api_hint(
        body: HintRequest,
        request: Request,
        x_session_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        uid = _clean_id(x_user_id)
        sid = _resolve_session_id(body.session_id, x_session_id)
        rec = _load_session(sid)
        _guard_llm_budget(request, uid)
        try:
            res = _dynamic_hint(rec, body.coaching)
        except Exception as exc:
            _log_json("ERROR", "hint_llm_error", session_id=sid, user_id=uid, error=str(exc))
            raise HTTPException(status_code=503, detail=f"無法生成建議：{exc}") from exc

        db.append_event(
            session_id=sid,
            event_log={
                "kind": "hint",
                "hint": res.data,
                "model": res.model,
                "latency_ms": res.latency_ms,
                "input_tokens": res.input_tokens,
                "output_tokens": res.output_tokens,
                "estimated_cost_hkd": res.estimated_cost_hkd,
            },
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            estimated_cost_hkd=res.estimated_cost_hkd,
        )
        db.record_daily_usage(
            requests=1,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            estimated_cost_hkd=res.estimated_cost_hkd,
        )
        _log_json(
            "INFO",
            "hint_generated",
            session_id=sid,
            user_id=uid,
            model=res.model,
            latency_ms=res.latency_ms,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
        )
        return res.data

    @app.post("/api/debrief")
    def api_debrief(
        body: DebriefRequest,
        request: Request,
        x_session_id: str | None = Header(default=None),
        x_user_id: str | None = Header(default=None),
    ):
        uid = _clean_id(x_user_id)
        sid = _resolve_session_id(body.session_id, x_session_id)
        rec = _load_session(sid)
        _guard_llm_budget(request, uid)
        try:
            res = _debrief_summary(rec)
        except Exception as exc:
            _log_json("ERROR", "debrief_llm_error", session_id=sid, user_id=uid, error=str(exc))
            raise HTTPException(status_code=503, detail=f"無法生成總結：{exc}") from exc

        db.append_event(
            session_id=sid,
            event_log={
                "kind": "debrief",
                "debrief": res.data,
                "model": res.model,
                "latency_ms": res.latency_ms,
                "input_tokens": res.input_tokens,
                "output_tokens": res.output_tokens,
                "estimated_cost_hkd": res.estimated_cost_hkd,
            },
            status="completed",
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            estimated_cost_hkd=res.estimated_cost_hkd,
        )
        db.record_daily_usage(
            requests=1,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            estimated_cost_hkd=res.estimated_cost_hkd,
        )
        _log_json(
            "INFO",
            "debrief_generated",
            session_id=sid,
            user_id=uid,
            model=res.model,
            latency_ms=res.latency_ms,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
        )
        return res.data

    if cfg.serve_static:
        allowed_root_files = {
            "index.html",
            "roleplay.html",
            "flashcards.html",
            "questions.html",
            "common.css",
            "style.css",
            "roleplay.css",
            "flashcards.css",
            "questions.css",
            "nav.js",
            "app.js",
            "diagram.js",
            "roleplay.js",
        }
        allowed_dirs = ("docs/", "decks/")

        @app.get("/")
        def _static_root():
            return FileResponse(ROOT / "index.html")

        @app.get("/{rel_path:path}")
        def _static_asset(rel_path: str):
            clean = rel_path.lstrip("/")
            if ".." in clean.split("/"):
                raise HTTPException(status_code=404, detail="not found")
            if clean in allowed_root_files or clean.startswith(allowed_dirs):
                target = (ROOT / clean).resolve()
                if target.is_file() and str(target).startswith(str(ROOT.resolve())):
                    return FileResponse(target)
            raise HTTPException(status_code=404, detail="not found")

    return app


app = create_app()
