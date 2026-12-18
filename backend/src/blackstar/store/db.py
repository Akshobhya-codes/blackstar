"""SQLite persistence: tracked items, oracle runs, executions, agent messages (audit)."""

from __future__ import annotations

import json
import sqlite3
import threading

from ..config import get_settings
from ..schemas import AgentMessage, ExecutionRecord, OracleRun, TrackedItem

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(get_settings().data_dir / "blackstar.db", check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript("""
        CREATE TABLE IF NOT EXISTS tracked (id TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, focus TEXT, started_at TEXT, status TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS executions (id TEXT PRIMARY KEY, run_id TEXT, ts TEXT, status TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, run_id TEXT, ts TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS audit (seq INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT, body TEXT);
        """)
    return _conn


def _x(sql: str, args=()):
    with _lock:
        c = conn()
        cur = c.execute(sql, args)
        c.commit()
        return cur


def put_tracked(t: TrackedItem):
    _x("INSERT OR REPLACE INTO tracked VALUES (?,?)", (t.id, t.model_dump_json()))


def list_tracked() -> list[TrackedItem]:
    return [TrackedItem.model_validate_json(r[0]) for r in _x("SELECT body FROM tracked").fetchall()]


def get_tracked(i: str) -> TrackedItem | None:
    r = _x("SELECT body FROM tracked WHERE id=?", (i,)).fetchone()
    return TrackedItem.model_validate_json(r[0]) if r else None


def del_tracked(i: str):
    _x("DELETE FROM tracked WHERE id=?", (i,))


def put_run(r: OracleRun):
    _x("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?)",
       (r.id, r.focus, r.started_at.isoformat(), r.status, r.model_dump_json()))


def get_run(i: str) -> OracleRun | None:
    r = _x("SELECT body FROM runs WHERE id=?", (i,)).fetchone()
    return OracleRun.model_validate_json(r[0]) if r else None


def list_runs(limit: int = 50) -> list[dict]:
    out = []
    for (body,) in _x("SELECT body FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall():
        d = json.loads(body)
        dec = d.get("decision")
        out.append({"id": d["id"], "focus": d["focus"], "started_at": d["started_at"], "status": d["status"],
                    "decision": {"decision": dec["decision"], "instrument": dec["instrument"],
                                 "confidence": dec["confidence"], "direction": dec.get("direction"),
                                 "expected_move_pct": dec.get("expected_move_pct")} if dec else None})
    return out


def put_execution(e: ExecutionRecord):
    _x("INSERT OR REPLACE INTO executions VALUES (?,?,?,?,?)",
       (e.id, e.run_id, e.ts.isoformat(), e.status, e.model_dump_json()))


def get_execution(i: str) -> ExecutionRecord | None:
    r = _x("SELECT body FROM executions WHERE id=?", (i,)).fetchone()
    return ExecutionRecord.model_validate_json(r[0]) if r else None


def list_executions(limit: int = 100) -> list[ExecutionRecord]:
    return [ExecutionRecord.model_validate_json(r[0])
            for r in _x("SELECT body FROM executions ORDER BY ts DESC LIMIT ?", (limit,)).fetchall()]


def put_message(m: AgentMessage):
    _x("INSERT OR REPLACE INTO messages VALUES (?,?,?,?)", (m.id, m.run_id, m.ts.isoformat(), m.model_dump_json()))


def audit(actor: str, action: str, body: dict):
    from ..schemas import utcnow
    _x("INSERT INTO audit (ts, actor, action, body) VALUES (?,?,?,?)",
       (utcnow().isoformat(), actor, action, json.dumps(body, default=str)))


def list_audit(limit: int = 200) -> list[dict]:
    return [{"seq": s, "ts": t, "actor": a, "action": ac, "body": json.loads(b)}
            for s, t, a, ac, b in _x("SELECT * FROM audit ORDER BY seq DESC LIMIT ?", (limit,)).fetchall()]
