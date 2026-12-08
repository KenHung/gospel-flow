"""Thin FastAPI multi-user wrapper around roleplay_engine + FirestoreStore."""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from collections import deque
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from backend.config import ROOT, SKILL_DIR, Settings
from backend.llm import LLMClient
from backend.store import FirestoreStore, MemoryStore, SessionConflictError, SessionNotFoundError

if str(SKILL_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(SKILL_DIR / "scripts"))
import roleplay_engine as eng  # noqa: E402
import sim_state as ss  # noqa: E402

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PUBLIC_FILES = {
    "index.html", "roleplay.html", "flashcards.html", "questions.html",
    "common.css", "style.css", "roleplay.css", "flashcards.css", "questions.css",
    "nav.js", "app.js", "diagram.js", "roleplay.js",
}


class _RateLimiter:
    def __init__(self, per_min: int, per_day: int):
        self.per_min, self.per_day = per_min, per_day
        self._lock = threading.Lock()
        self._m: dict[str, deque[float]] = {}
        self._d: dict[str, deque[float]] = {}

    def check(self, key: str) -> tuple[bool, str | None]:
        now = time.monotonic()
        with self._lock:
            for q, win, lim, msg in (
                (self._m.setdefault(key, deque()), 60.0, self.per_min, "請求過於頻繁，請稍候一分鐘再試。"),
                (self._d.setdefault(key, deque()), 86400.0, self.per_day, "今日使用次數已達上限，請聽日再試。"),
            ):
                while q and now - q[0] > win:
                    q.popleft()
                if len(q) >= lim:
                    return False, msg
            self._m[key].append(now)
            self._d[key].append(now)
            return True, None


def _log(severity: str, event: str, **fields: Any) -> None:
    print(json.dumps({"severity": severity, "event": event, **{k: v for k, v in fields.items() if v is not None}}, ensure_ascii=False), flush=True)


def _uid(raw: str | None) -> str:
    return raw.strip() if raw and SAFE_ID_RE.match(raw.strip()) else "anonymous"


def _ip(req: Request) -> str:
    xff = req.headers.get("x-forwarded-for")
    return xff.split(",")[0].strip() if xff else (req.client.host if req.client else "unknown")


class InitReq(BaseModel):
    persona: str = "moralist"
    persona_json: dict[str, Any] | str | None = None
    coach: str = "auto"


class PersonaReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    difficulty: str = "normal"


class TurnReq(BaseModel):
    session_id: str | None = None
    text: str = Field(default="", max_length=1000)
    hint: bool = False
    coach: str | None = None


class HintReq(BaseModel):
    session_id: str | None = None
    coaching: dict[str, Any] | None = None


class DebriefReq(BaseModel):
    session_id: str | None = None


def create_app(settings: Settings | None = None, store: Any = None, llm_client: LLMClient | None = None) -> FastAPI:
    cfg = settings or Settings()
    db = store or (FirestoreStore(cfg.gcp_project, cfg.firestore_database) if cfg.store_backend == "firestore" else MemoryStore())
    llm = llm_client or LLMClient(cfg)
    limiter = _RateLimiter(cfg.rate_limit_per_min, cfg.rate_limit_per_day)

    app = FastAPI(title="NeedGod Flow Roleplay API", version="0.2.0")
    app.state.settings, app.state.store, app.state.llm = cfg, db, llm
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "X-Session-Id", "X-User-Id"],
    )

    @app.exception_handler(HTTPException)
    async def _err(_req: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": exc.detail})

    def _sid(*vals: str | None) -> str:
        s = next((v.strip() for v in vals if v and v.strip()), "")
        if not SAFE_ID_RE.match(s):
            raise HTTPException(400, "Missing or invalid session_id. Call /api/init first.")
        return s

    def _load(sid: str) -> dict[str, Any]:
        try:
            return db.get(sid)
        except SessionNotFoundError as exc:
            raise HTTPException(404, "找不到對話狀態，請重新開始。") from exc

    def _guard_and_meter(req: Request, uid: str):
        ok, msg = limiter.check(f"{_ip(req)}:{uid}")
        if not ok:
            raise HTTPException(429, msg)
        if cfg.daily_budget_hkd > 0:
            u = db.daily_usage()
            if u["estimated_cost_hkd"] >= cfg.daily_budget_hkd:
                _log("WARNING", "daily_budget_exceeded", day=u["day"], estimated_cost_hkd=round(u["estimated_cost_hkd"], 4), limit_hkd=cfg.daily_budget_hkd)
                raise HTTPException(503, "今日系統 AI 配額已達上限，請聽日再試。")
        totals = {"in": 0, "out": 0, "cost": 0.0, "model": cfg.llm_model}

        def metered_llm(sp: str, up: str, schema: dict[str, Any]) -> dict[str, Any]:
            r = llm.generate_json(sp, up, schema)
            totals["in"] += r.input_tokens
            totals["out"] += r.output_tokens
            totals["cost"] += r.estimated_cost_hkd
            totals["model"] = r.model
            return r.data

        return metered_llm, totals

    @app.get("/healthz")
    @app.get("/api/health")
    def health():
        return {"status": "ok", "store": cfg.store_backend, "model": llm.model_label()}

    @app.get("/api/config")
    def config():
        return {"model": llm.model_label(), "opener": ss.DEFAULT_OPENER, "max_input_chars": cfg.max_input_chars, "max_turns_per_session": cfg.max_turns_per_session}

    @app.get("/api/sessions")
    def sessions(x_user_id: str | None = Header(default=None)):
        u = _uid(x_user_id)
        return {"user_id": u, "sessions": db.list_by_user(u)}

    @app.get("/api/status")
    def status(session_id: str | None = Query(default=None), x_session_id: str | None = Header(default=None)):
        rec = _load(_sid(x_session_id, session_id))
        return {**ss.status_view(rec["state"]), "session_id": rec["session_id"], "status": rec["status"], "turn_count": rec["turn_count"], "history": rec["history"]}

    @app.post("/api/init")
    def init_session(body: InitReq, x_user_id: str | None = Header(default=None)):
        u = _uid(x_user_id)
        if body.coach not in ("auto", "on", "off"):
            raise HTTPException(400, "Invalid coach mode")
        try:
            st, out = ss.init_state(persona=body.persona, persona_json=body.persona_json, coach=body.coach)
        except SystemExit as exc:
            raise HTTPException(400, str(exc)) from exc
        rec = db.create(u, st, out["default_opener"], eng.OPENER_REPLY)
        _log("INFO", "session_init", session_id=rec["session_id"], user_id=u, persona=st.get("persona"), coach_mode=body.coach)
        return {**out, "session_id": rec["session_id"], "opener": out["default_opener"], "opener_reply": eng.OPENER_REPLY}

    @app.post("/api/persona")
    def persona(body: PersonaReq, req: Request, x_user_id: str | None = Header(default=None)):
        u = _uid(x_user_id)
        llm_fn, tot = _guard_and_meter(req, u)
        t0 = time.monotonic()
        try:
            card = eng.build_persona(body.text, body.difficulty, llm_fn)
        except Exception as exc:
            _log("ERROR", "persona_error", user_id=u, error=str(exc))
            raise HTTPException(503, f"無法建立角色：{exc}") from exc
        db.add_daily_usage(requests=1, input_tokens=tot["in"], output_tokens=tot["out"], cost_hkd=tot["cost"])
        _log("INFO", "persona_built", user_id=u, model=tot["model"], latency_ms=int((time.monotonic() - t0) * 1000), input_tokens=tot["in"], output_tokens=tot["out"])
        return {"card": card}

    @app.post("/api/turn")
    def turn(body: TurnReq, req: Request, x_session_id: str | None = Header(default=None), x_user_id: str | None = Header(default=None)):
        u, sid = _uid(x_user_id), _sid(body.session_id, x_session_id)
        rec = _load(sid)
        if body.coach is not None and body.coach not in ("auto", "on", "off"):
            raise HTTPException(400, "Invalid coach mode")
        if body.hint:
            new_st, out = ss.apply_turn(rec["state"], coach=body.coach, hint=True)
            try:
                db.update(sid, expected_version=rec["version"], new_state=new_st, log={"kind": "hint_request", "coaching": out.get("coaching")})
            except SessionConflictError as exc:
                raise HTTPException(409, "上一句仲處理緊，請稍等再試。") from exc
            return {**out, "session_id": sid, "listener": None}

        text = body.text.strip()
        if not text:
            raise HTTPException(400, "請輸入對話內容。")
        if len(text) > cfg.max_input_chars:
            raise HTTPException(400, f"輸入內容過長（上限 {cfg.max_input_chars} 字）。")
        if rec["turn_count"] >= cfg.max_turns_per_session:
            raise HTTPException(400, "呢輪對話已達上限回合數，請按「總結」或「重新開始」。")

        llm_fn, tot = _guard_and_meter(req, u)
        t0 = time.monotonic()
        try:
            new_st, out, meta = eng.run_turn(rec["state"], rec["history"], text, llm_fn, coach=body.coach)
        except SystemExit as exc:
            raise HTTPException(400, str(exc)) from exc
        except Exception as exc:
            _log("ERROR", "turn_llm_error", session_id=sid, user_id=u, error=str(exc))
            raise HTTPException(503, f"AI 回覆失敗：{exc}") from exc

        ms = int((time.monotonic() - t0) * 1000)
        log_entry = {
            "kind": "turn", "user_text": text, "listener_text": meta["listener"],
            "judgment": meta["judgment"], "dropped_judgment_fields": meta["dropped"],
            "newly_flipped": out.get("newly_flipped", []), "newly_derived": out.get("newly_derived", []),
            "guardrail": out.get("guardrail"), "reply_lint_warnings": out.get("reply_lint_warnings", []),
            "rewritten": meta["rewritten"], "show_coaching": out.get("show_coaching", False),
            "focus": out.get("focus"), "model": tot["model"], "latency_ms": ms,
            "input_tokens": tot["in"], "output_tokens": tot["out"], "estimated_cost_hkd": tot["cost"],
        }
        try:
            db.update(
                sid, expected_version=rec["version"], new_state=new_st,
                append_history=[{"who": "user", "text": text}, {"who": "listener", "text": meta["listener"]}],
                log=log_entry, status="completed" if out.get("debrief_ready") else None,
                tokens=(tot["in"], tot["out"]), cost_hkd=tot["cost"], inc_turn=True,
            )
        except SessionConflictError as exc:
            raise HTTPException(409, "上一句仲處理緊，請稍等再試。") from exc

        db.add_daily_usage(requests=1, turns=1, input_tokens=tot["in"], output_tokens=tot["out"], cost_hkd=tot["cost"])
        _log("INFO", "turn_completed", session_id=sid, user_id=u, model=tot["model"], latency_ms=ms, input_tokens=tot["in"], output_tokens=tot["out"], estimated_cost_hkd=round(tot["cost"], 6), guardrail=out.get("guardrail"), newly_flipped=out.get("newly_flipped"), newly_derived=out.get("newly_derived"), rewritten=meta["rewritten"], dropped_fields=meta["dropped"] or None)
        return {**out, "session_id": sid}

    @app.post("/api/hint")
    def hint(body: HintReq, req: Request, x_session_id: str | None = Header(default=None), x_user_id: str | None = Header(default=None)):
        u, sid = _uid(x_user_id), _sid(body.session_id, x_session_id)
        rec = _load(sid)
        llm_fn, tot = _guard_and_meter(req, u)
        t0 = time.monotonic()
        try:
            data = eng.generate_hint(rec["state"], rec["history"], body.coaching, llm_fn)
        except Exception as exc:
            _log("ERROR", "hint_llm_error", session_id=sid, user_id=u, error=str(exc))
            raise HTTPException(503, f"無法生成建議：{exc}") from exc
        ms = int((time.monotonic() - t0) * 1000)
        db.update(sid, log={"kind": "hint", "hint": data, "model": tot["model"], "latency_ms": ms, "input_tokens": tot["in"], "output_tokens": tot["out"], "estimated_cost_hkd": tot["cost"]}, tokens=(tot["in"], tot["out"]), cost_hkd=tot["cost"])
        db.add_daily_usage(requests=1, input_tokens=tot["in"], output_tokens=tot["out"], cost_hkd=tot["cost"])
        _log("INFO", "hint_generated", session_id=sid, user_id=u, model=tot["model"], latency_ms=ms, input_tokens=tot["in"], output_tokens=tot["out"])
        return data

    @app.post("/api/debrief")
    def debrief(body: DebriefReq, req: Request, x_session_id: str | None = Header(default=None), x_user_id: str | None = Header(default=None)):
        u, sid = _uid(x_user_id), _sid(body.session_id, x_session_id)
        rec = _load(sid)
        llm_fn, tot = _guard_and_meter(req, u)
        t0 = time.monotonic()
        try:
            data = eng.generate_debrief(rec["state"], rec["history"], llm_fn)
        except Exception as exc:
            _log("ERROR", "debrief_llm_error", session_id=sid, user_id=u, error=str(exc))
            raise HTTPException(503, f"無法生成總結：{exc}") from exc
        ms = int((time.monotonic() - t0) * 1000)
        db.update(sid, log={"kind": "debrief", "debrief": data, "model": tot["model"], "latency_ms": ms, "input_tokens": tot["in"], "output_tokens": tot["out"], "estimated_cost_hkd": tot["cost"]}, status="completed", tokens=(tot["in"], tot["out"]), cost_hkd=tot["cost"])
        db.add_daily_usage(requests=1, input_tokens=tot["in"], output_tokens=tot["out"], cost_hkd=tot["cost"])
        _log("INFO", "debrief_generated", session_id=sid, user_id=u, model=tot["model"], latency_ms=ms, input_tokens=tot["in"], output_tokens=tot["out"])
        return data

    if cfg.serve_static:
        @app.get("/")
        def _root():
            return FileResponse(ROOT / "index.html")

        @app.get("/{rel_path:path}")
        def _static(rel_path: str):
            clean = rel_path.lstrip("/")
            if ".." not in clean.split("/") and (clean in PUBLIC_FILES or clean.startswith(("docs/", "decks/"))):
                target = (ROOT / clean).resolve()
                if target.is_file() and str(target).startswith(str(ROOT.resolve())):
                    return FileResponse(target)
            raise HTTPException(404, "not found")

    return app


app = create_app()
