"""Multi-user session state and chat history storage (Firestore + In-Memory)."""

from __future__ import annotations

import copy
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol


class SessionNotFoundError(KeyError):
    """Raised when a requested session does not exist."""


class SessionConflictError(RuntimeError):
    """Raised when concurrent updates collide on the same session."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _today_key() -> str:
    return _utc_now().strftime("%Y-%m-%d")


@dataclass
class SessionRecord:
    session_id: str
    user_id: str
    state: dict[str, Any]
    history: list[dict[str, Any]] = field(default_factory=list)
    turn_count: int = 0
    status: str = "active"
    version: int = 1
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    estimated_cost_hkd: float = 0.0
    created_at: str = field(default_factory=lambda: _utc_now().isoformat())
    updated_at: str = field(default_factory=lambda: _utc_now().isoformat())

    def to_summary(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "persona": self.state.get("persona"),
            "persona_label": self.state.get("persona_label"),
            "status": self.status,
            "turn_count": self.turn_count,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class SessionStore(Protocol):
    def create_session(
        self,
        *,
        user_id: str,
        state: dict[str, Any],
        opener: str,
        opener_reply: str,
    ) -> SessionRecord: ...

    def get_session(self, session_id: str) -> SessionRecord: ...

    def list_user_sessions(
        self, user_id: str, limit: int = 20
    ) -> list[dict[str, Any]]: ...

    def commit_turn(
        self,
        *,
        session_id: str,
        expected_version: int,
        new_state: dict[str, Any],
        appended_history: list[dict[str, Any]],
        message_log: dict[str, Any],
        status: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
        increment_turn: bool = True,
    ) -> SessionRecord: ...

    def append_event(
        self,
        *,
        session_id: str,
        event_log: dict[str, Any],
        status: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
    ) -> None: ...

    def get_messages(self, session_id: str) -> list[dict[str, Any]]: ...

    def get_daily_usage(self, day: str | None = None) -> dict[str, Any]: ...

    def record_daily_usage(
        self,
        *,
        requests: int = 1,
        turns: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
    ) -> None: ...


class InMemorySessionStore:
    """Thread-safe in-memory store for local dev and automated testing."""

    def __init__(self):
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionRecord] = {}
        self._messages: dict[str, list[dict[str, Any]]] = {}
        self._usage: dict[str, dict[str, Any]] = {}

    def create_session(
        self,
        *,
        user_id: str,
        state: dict[str, Any],
        opener: str,
        opener_reply: str,
    ) -> SessionRecord:
        sid = uuid.uuid4().hex
        now = _utc_now().isoformat()
        history = [
            {"who": "user", "text": opener},
            {"who": "listener", "text": opener_reply},
        ]
        rec = SessionRecord(
            session_id=sid,
            user_id=user_id,
            state=copy.deepcopy(state),
            history=history,
            turn_count=0,
            status="active",
            version=1,
            created_at=now,
            updated_at=now,
        )
        opener_log = {
            "seq": 0,
            "kind": "opener",
            "user_text": opener,
            "listener_text": opener_reply,
            "persona": state.get("persona"),
            "persona_label": state.get("persona_label"),
            "created_at": now,
        }
        with self._lock:
            self._sessions[sid] = rec
            self._messages[sid] = [opener_log]
            return copy.deepcopy(rec)

    def get_session(self, session_id: str) -> SessionRecord:
        with self._lock:
            rec = self._sessions.get(session_id)
            if not rec:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            return copy.deepcopy(rec)

    def list_user_sessions(
        self, user_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        with self._lock:
            items = [
                r.to_summary()
                for r in self._sessions.values()
                if r.user_id == user_id
            ]
        items.sort(key=lambda x: x["updated_at"], reverse=True)
        return items[:limit]

    def commit_turn(
        self,
        *,
        session_id: str,
        expected_version: int,
        new_state: dict[str, Any],
        appended_history: list[dict[str, Any]],
        message_log: dict[str, Any],
        status: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
        increment_turn: bool = True,
    ) -> SessionRecord:
        now = _utc_now().isoformat()
        with self._lock:
            rec = self._sessions.get(session_id)
            if not rec:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            if rec.version != expected_version:
                raise SessionConflictError(
                    f"Session {session_id} modified concurrently (expected v{expected_version}, found v{rec.version})"
                )
            rec.state = copy.deepcopy(new_state)
            rec.history.extend(copy.deepcopy(appended_history))
            if increment_turn:
                rec.turn_count += 1
            if status:
                rec.status = status
            rec.version += 1
            rec.total_input_tokens += input_tokens
            rec.total_output_tokens += output_tokens
            rec.estimated_cost_hkd += estimated_cost_hkd
            rec.updated_at = now

            msgs = self._messages.setdefault(session_id, [])
            entry = {**copy.deepcopy(message_log), "seq": len(msgs), "created_at": now}
            msgs.append(entry)
            return copy.deepcopy(rec)

    def append_event(
        self,
        *,
        session_id: str,
        event_log: dict[str, Any],
        status: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
    ) -> None:
        now = _utc_now().isoformat()
        with self._lock:
            rec = self._sessions.get(session_id)
            if not rec:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            if status:
                rec.status = status
            rec.total_input_tokens += input_tokens
            rec.total_output_tokens += output_tokens
            rec.estimated_cost_hkd += estimated_cost_hkd
            rec.updated_at = now
            msgs = self._messages.setdefault(session_id, [])
            entry = {**copy.deepcopy(event_log), "seq": len(msgs), "created_at": now}
            msgs.append(entry)

    def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self._lock:
            if session_id not in self._sessions:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            return copy.deepcopy(self._messages.get(session_id, []))

    def get_daily_usage(self, day: str | None = None) -> dict[str, Any]:
        key = day or _today_key()
        with self._lock:
            return copy.deepcopy(
                self._usage.get(
                    key,
                    {
                        "day": key,
                        "requests": 0,
                        "turns": 0,
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "estimated_cost_hkd": 0.0,
                    },
                )
            )

    def record_daily_usage(
        self,
        *,
        requests: int = 1,
        turns: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
    ) -> None:
        key = _today_key()
        with self._lock:
            row = self._usage.setdefault(
                key,
                {
                    "day": key,
                    "requests": 0,
                    "turns": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "estimated_cost_hkd": 0.0,
                },
            )
            row["requests"] += requests
            row["turns"] += turns
            row["input_tokens"] += input_tokens
            row["output_tokens"] += output_tokens
            row["estimated_cost_hkd"] += estimated_cost_hkd


class FirestoreSessionStore:
    """Cloud Firestore Native mode store with transactional turn commits and full chat logs."""

    def __init__(self, project: str, database: str = "(default)"):
        from google.cloud import firestore

        self._firestore = firestore
        self._db = firestore.Client(project=project, database=database)
        self._sessions = self._db.collection("sessions")
        self._usage = self._db.collection("usage_daily")

    @staticmethod
    def _doc_to_record(sid: str, d: dict[str, Any]) -> SessionRecord:
        return SessionRecord(
            session_id=sid,
            user_id=d.get("user_id", "anonymous"),
            state=d["state"],
            history=list(d.get("history", [])),
            turn_count=int(d.get("turn_count", 0)),
            status=d.get("status", "active"),
            version=int(d.get("version", 1)),
            total_input_tokens=int(d.get("total_input_tokens", 0)),
            total_output_tokens=int(d.get("total_output_tokens", 0)),
            estimated_cost_hkd=float(d.get("estimated_cost_hkd", 0.0)),
            created_at=str(d.get("created_at", "")),
            updated_at=str(d.get("updated_at", "")),
        )

    def create_session(
        self,
        *,
        user_id: str,
        state: dict[str, Any],
        opener: str,
        opener_reply: str,
    ) -> SessionRecord:
        sid = uuid.uuid4().hex
        now = _utc_now().isoformat()
        history = [
            {"who": "user", "text": opener},
            {"who": "listener", "text": opener_reply},
        ]
        doc_data = {
            "session_id": sid,
            "user_id": user_id,
            "persona": state.get("persona"),
            "persona_label": state.get("persona_label"),
            "coach_mode": state.get("coach_mode", "auto"),
            "status": "active",
            "state": state,
            "history": history,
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
        sref = self._sessions.document(sid)
        mref = sref.collection("messages").document("000000")
        batch = self._db.batch()
        batch.set(sref, doc_data)
        batch.set(mref, opener_log)
        batch.commit()
        return self._doc_to_record(sid, doc_data)

    def get_session(self, session_id: str) -> SessionRecord:
        snap = self._sessions.document(session_id).get()
        if not snap.exists:
            raise SessionNotFoundError(f"Session not found: {session_id}")
        return self._doc_to_record(session_id, snap.to_dict())

    def list_user_sessions(
        self, user_id: str, limit: int = 20
    ) -> list[dict[str, Any]]:
        query = self._sessions.where("user_id", "==", user_id).limit(limit * 2)
        items = [
            self._doc_to_record(doc.id, doc.to_dict()).to_summary()
            for doc in query.stream()
        ]
        items.sort(key=lambda x: x["updated_at"], reverse=True)
        return items[:limit]

    def commit_turn(
        self,
        *,
        session_id: str,
        expected_version: int,
        new_state: dict[str, Any],
        appended_history: list[dict[str, Any]],
        message_log: dict[str, Any],
        status: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
        increment_turn: bool = True,
    ) -> SessionRecord:
        now = _utc_now().isoformat()
        sref = self._sessions.document(session_id)
        transaction = self._db.transaction()

        @self._firestore.transactional
        def _txn(txn):
            snap = sref.get(transaction=txn)
            if not snap.exists:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            d = snap.to_dict()
            cur_version = int(d.get("version", 1))
            if cur_version != expected_version:
                raise SessionConflictError(
                    f"Session {session_id} modified concurrently (expected v{expected_version}, found v{cur_version})"
                )
            seq = int(d.get("message_seq", 0))
            history = list(d.get("history", []))
            history.extend(appended_history)
            new_doc = {
                **d,
                "state": new_state,
                "coach_mode": new_state.get("coach_mode", d.get("coach_mode", "auto")),
                "history": history,
                "turn_count": int(d.get("turn_count", 0))
                + (1 if increment_turn else 0),
                "message_seq": seq + 1,
                "status": status or d.get("status", "active"),
                "version": cur_version + 1,
                "total_input_tokens": int(d.get("total_input_tokens", 0))
                + input_tokens,
                "total_output_tokens": int(d.get("total_output_tokens", 0))
                + output_tokens,
                "estimated_cost_hkd": float(d.get("estimated_cost_hkd", 0.0))
                + estimated_cost_hkd,
                "updated_at": now,
            }
            mref = sref.collection("messages").document(f"{seq:06d}")
            txn.set(sref, new_doc)
            txn.set(mref, {**message_log, "seq": seq, "created_at": now})
            return new_doc

        updated = _txn(transaction)
        return self._doc_to_record(session_id, updated)

    def append_event(
        self,
        *,
        session_id: str,
        event_log: dict[str, Any],
        status: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
    ) -> None:
        now = _utc_now().isoformat()
        sref = self._sessions.document(session_id)
        transaction = self._db.transaction()

        @self._firestore.transactional
        def _txn(txn):
            snap = sref.get(transaction=txn)
            if not snap.exists:
                raise SessionNotFoundError(f"Session not found: {session_id}")
            d = snap.to_dict()
            seq = int(d.get("message_seq", 0))
            updates = {
                "message_seq": seq + 1,
                "total_input_tokens": int(d.get("total_input_tokens", 0))
                + input_tokens,
                "total_output_tokens": int(d.get("total_output_tokens", 0))
                + output_tokens,
                "estimated_cost_hkd": float(d.get("estimated_cost_hkd", 0.0))
                + estimated_cost_hkd,
                "updated_at": now,
            }
            if status:
                updates["status"] = status
            mref = sref.collection("messages").document(f"{seq:06d}")
            txn.update(sref, updates)
            txn.set(mref, {**event_log, "seq": seq, "created_at": now})

        _txn(transaction)

    def get_messages(self, session_id: str) -> list[dict[str, Any]]:
        sref = self._sessions.document(session_id)
        if not sref.get().exists:
            raise SessionNotFoundError(f"Session not found: {session_id}")
        docs = sref.collection("messages").order_by("seq").stream()
        return [d.to_dict() for d in docs]

    def get_daily_usage(self, day: str | None = None) -> dict[str, Any]:
        key = day or _today_key()
        snap = self._usage.document(key).get()
        if not snap.exists:
            return {
                "day": key,
                "requests": 0,
                "turns": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "estimated_cost_hkd": 0.0,
            }
        d = snap.to_dict()
        return {
            "day": key,
            "requests": int(d.get("requests", 0)),
            "turns": int(d.get("turns", 0)),
            "input_tokens": int(d.get("input_tokens", 0)),
            "output_tokens": int(d.get("output_tokens", 0)),
            "estimated_cost_hkd": float(d.get("estimated_cost_hkd", 0.0)),
        }

    def record_daily_usage(
        self,
        *,
        requests: int = 1,
        turns: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        estimated_cost_hkd: float = 0.0,
    ) -> None:
        key = _today_key()
        self._usage.document(key).set(
            {
                "day": key,
                "requests": self._firestore.Increment(requests),
                "turns": self._firestore.Increment(turns),
                "input_tokens": self._firestore.Increment(input_tokens),
                "output_tokens": self._firestore.Increment(output_tokens),
                "estimated_cost_hkd": self._firestore.Increment(estimated_cost_hkd),
                "updated_at": _utc_now().isoformat(),
            },
            merge=True,
        )
