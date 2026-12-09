"""Multi-user session state and chat history storage (Firestore + In-Memory)."""

from __future__ import annotations

import copy
import threading
import uuid
from datetime import datetime, timezone
from typing import Any


class SessionNotFoundError(KeyError):
    pass


class SessionConflictError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _new_session_docs(
    user_id: str, state: dict[str, Any], opener: str, opener_reply: str
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    sid, now = uuid.uuid4().hex, _now()
    session = {
        "session_id": sid,
        "user_id": user_id,
        "persona": state.get("persona"),
        "persona_label": state.get("persona_label"),
        "coach_mode": state.get("coach_mode", "auto"),
        "status": "active",
        "state": copy.deepcopy(state),
        "history": [{"who": "user", "text": opener}, {"who": "listener", "text": opener_reply}],
        "turn_count": 0,
        "message_seq": 1,
        "version": 1,
        "total_input_tokens": 0,
        "total_output_tokens": 0,
        "estimated_cost_hkd": 0.0,
        "created_at": now,
        "updated_at": now,
    }
    opener_log = {
        "seq": 0,
        "kind": "opener",
        "user_text": opener,
        "listener_text": opener_reply,
        "persona": state.get("persona"),
        "persona_label": state.get("persona_label"),
        "created_at": now,
    }
    return sid, session, opener_log


def _apply_update(
    doc: dict[str, Any],
    *,
    expected_version: int | None = None,
    new_state: dict[str, Any] | None = None,
    append_history: list[dict[str, Any]] = (),
    log: dict[str, Any] | None = None,
    status: str | None = None,
    tokens: tuple[int, int] = (0, 0),
    cost_hkd: float = 0.0,
    inc_turn: bool = False,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    cur_ver = int(doc.get("version", 1))
    if expected_version is not None and cur_ver != expected_version:
        raise SessionConflictError(f"Concurrent modification on {doc.get('session_id')}")
    now = _now()
    seq = int(doc.get("message_seq", 0))
    updated = {
        **doc,
        "state": copy.deepcopy(new_state) if new_state is not None else doc["state"],
        "coach_mode": (new_state or doc["state"]).get("coach_mode", doc.get("coach_mode", "auto")),
        "history": [*doc.get("history", []), *copy.deepcopy(list(append_history))],
        "turn_count": int(doc.get("turn_count", 0)) + (1 if inc_turn else 0),
        "message_seq": seq + (1 if log is not None else 0),
        "status": status or doc.get("status", "active"),
        "version": cur_ver + (1 if expected_version is not None else 0),
        "total_input_tokens": int(doc.get("total_input_tokens", 0)) + tokens[0],
        "total_output_tokens": int(doc.get("total_output_tokens", 0)) + tokens[1],
        "estimated_cost_hkd": float(doc.get("estimated_cost_hkd", 0.0)) + cost_hkd,
        "updated_at": now,
    }
    entry = {**copy.deepcopy(log), "seq": seq, "created_at": now} if log is not None else None
    return updated, entry


SUMMARY_FIELDS = (
    "session_id",
    "user_id",
    "persona",
    "persona_label",
    "status",
    "turn_count",
    "created_at",
    "updated_at",
)


def _summary(d: dict[str, Any]) -> dict[str, Any]:
    return {k: d.get(k) for k in SUMMARY_FIELDS}


def _empty_usage(day: str) -> dict[str, Any]:
    return {"day": day, "requests": 0, "turns": 0, "input_tokens": 0, "output_tokens": 0, "estimated_cost_hkd": 0.0}


class MemoryStore:
    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: dict[str, dict[str, Any]] = {}
        self._msgs: dict[str, list[dict[str, Any]]] = {}
        self._usage: dict[str, dict[str, Any]] = {}

    def create(self, user_id: str, state: dict[str, Any], opener: str, opener_reply: str) -> dict[str, Any]:
        sid, doc, opener_log = _new_session_docs(user_id, state, opener, opener_reply)
        with self._lock:
            self._sessions[sid] = doc
            self._msgs[sid] = [opener_log]
            return copy.deepcopy(doc)

    def get(self, session_id: str) -> dict[str, Any]:
        with self._lock:
            if session_id not in self._sessions:
                raise SessionNotFoundError(session_id)
            return copy.deepcopy(self._sessions[session_id])

    def list_by_user(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = [_summary(d) for d in self._sessions.values() if d.get("user_id") == user_id]
        return sorted(rows, key=lambda r: r["updated_at"] or "", reverse=True)[:limit]

    def update(self, session_id: str, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            if session_id not in self._sessions:
                raise SessionNotFoundError(session_id)
            updated, entry = _apply_update(self._sessions[session_id], **kwargs)
            self._sessions[session_id] = updated
            if entry is not None:
                self._msgs.setdefault(session_id, []).append(entry)
            return copy.deepcopy(updated)

    def messages(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            if session_id not in self._sessions:
                raise SessionNotFoundError(session_id)
            return copy.deepcopy(self._msgs.get(session_id, []))

    def daily_usage(self, day: str | None = None) -> dict[str, Any]:
        key = day or _today()
        with self._lock:
            return copy.deepcopy(self._usage.get(key, _empty_usage(key)))

    def add_daily_usage(self, *, requests: int = 1, turns: int = 0, input_tokens: int = 0, output_tokens: int = 0, cost_hkd: float = 0.0) -> None:
        key = _today()
        with self._lock:
            u = self._usage.setdefault(key, _empty_usage(key))
            u["requests"] += requests
            u["turns"] += turns
            u["input_tokens"] += input_tokens
            u["output_tokens"] += output_tokens
            u["estimated_cost_hkd"] += cost_hkd

    def close(self) -> None:
        pass


class FirestoreStore:
    def __init__(self, project: str, database: str = "(default)"):
        from google.cloud import firestore
        from google.cloud.firestore_v1.base_query import FieldFilter

        self._fs = firestore
        self._field_filter = FieldFilter
        self._db = firestore.Client(project=project, database=database)
        self._sessions = self._db.collection("sessions")
        self._usage = self._db.collection("usage_daily")

    def close(self) -> None:
        self._db.close()

    def create(self, user_id: str, state: dict[str, Any], opener: str, opener_reply: str) -> dict[str, Any]:
        sid, doc, opener_log = _new_session_docs(user_id, state, opener, opener_reply)
        sref = self._sessions.document(sid)
        batch = self._db.batch()
        batch.set(sref, doc)
        batch.set(sref.collection("messages").document("000000"), opener_log)
        batch.commit()
        return doc

    def get(self, session_id: str) -> dict[str, Any]:
        snap = self._sessions.document(session_id).get()
        if not snap.exists:
            raise SessionNotFoundError(session_id)
        return snap.to_dict()

    def list_by_user(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        docs = (
            self._sessions
            .where(filter=self._field_filter("user_id", "==", user_id))
            .select(SUMMARY_FIELDS)
            .limit(limit * 2)
            .stream()
        )
        rows = [_summary(d.to_dict()) for d in docs]
        return sorted(rows, key=lambda r: r["updated_at"] or "", reverse=True)[:limit]

    def update(self, session_id: str, **kwargs: Any) -> dict[str, Any]:
        sref = self._sessions.document(session_id)
        txn = self._db.transaction()

        @self._fs.transactional
        def _run(t):
            snap = sref.get(transaction=t)
            if not snap.exists:
                raise SessionNotFoundError(session_id)
            updated, entry = _apply_update(snap.to_dict(), **kwargs)
            t.set(sref, updated)
            if entry is not None:
                t.set(sref.collection("messages").document(f"{entry['seq']:06d}"), entry)
            return updated

        return _run(txn)

    def messages(self, session_id: str) -> list[dict[str, Any]]:
        sref = self._sessions.document(session_id)
        if not sref.get(field_paths=["session_id"]).exists:
            raise SessionNotFoundError(session_id)
        return [d.to_dict() for d in sref.collection("messages").order_by("seq").stream()]

    def daily_usage(self, day: str | None = None) -> dict[str, Any]:
        key = day or _today()
        snap = self._usage.document(key).get()
        return {**_empty_usage(key), **(snap.to_dict() if snap.exists else {})}

    def add_daily_usage(self, *, requests: int = 1, turns: int = 0, input_tokens: int = 0, output_tokens: int = 0, cost_hkd: float = 0.0) -> None:
        key, inc = _today(), self._fs.Increment
        self._usage.document(key).set(
            {
                "day": key,
                "requests": inc(requests),
                "turns": inc(turns),
                "input_tokens": inc(input_tokens),
                "output_tokens": inc(output_tokens),
                "estimated_cost_hkd": inc(cost_hkd),
                "updated_at": _now(),
            },
            merge=True,
        )
