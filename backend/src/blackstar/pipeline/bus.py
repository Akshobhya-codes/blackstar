"""Agent bus: call a role on its running uAgent (REST) or fall back in-process. Every hop is logged."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable

import httpx

from ..agents.spec import AGENTS, ROLE_AGENT, dispatch
from ..config import get_settings
from ..schemas import AgentMessage
from ..store import db

Listener = Callable[[dict], Awaitable[None] | None]
_listeners: list[asyncio.Queue] = []


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=500)
    _listeners.append(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    if q in _listeners:
        _listeners.remove(q)


def publish(evt: dict) -> None:
    for q in list(_listeners):
        try:
            q.put_nowait(evt)
        except asyncio.QueueFull:
            pass


def agent_addresses() -> dict:
    d = get_settings().data_dir / "agents"
    out = {}
    for f in d.glob("*.json") if d.exists() else []:
        try:
            out[f.stem] = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
    return out


async def agent_alive(agent_id: str) -> bool:
    spec = AGENTS[agent_id]
    try:
        async with httpx.AsyncClient(timeout=1.5) as c:
            r = await c.get(f"http://127.0.0.1:{spec.port}/rest/health")
            return r.status_code == 200
    except httpx.HTTPError:
        return False


class Bus:
    def __init__(self, run_id: str, messages: list[AgentMessage]):
        self.run_id = run_id
        self.messages = messages
        self.s = get_settings()

    def _log(self, m: AgentMessage):
        self.messages.append(m)
        db.put_message(m)
        publish({"type": "message", "run_id": self.run_id, "message": m.model_dump(mode="json")})

    async def call(self, role: str, payload: dict, summary: str, sender: str = "oracle") -> dict:
        agent_id = ROLE_AGENT.get(role, role)
        spec = AGENTS[agent_id]
        addr = agent_addresses().get(agent_id, {}).get("address")
        transport = "in_process"
        t0 = time.perf_counter()
        result: dict | None = None
        error: str | None = None
        if self.s.agents_enabled:
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(400, connect=2.0)) as c:
                    r = await c.post(f"http://127.0.0.1:{spec.port}/rest/call",
                                     json={"role": role, "payload_json": json.dumps(payload, default=str)})
                if r.status_code == 200:
                    body = r.json()
                    transport = "uagents"
                    addr = body.get("agent") or addr
                    if body.get("ok"):
                        result = json.loads(body["result_json"])
                    else:
                        error = body.get("error")
            except (httpx.ConnectError, httpx.ConnectTimeout):
                pass  # agent process not running → in-process fallback (logged as such)
            except httpx.HTTPError as e:
                transport = "uagents"  # agent is up but the call failed/timed out: surface it, don't re-run
                error = f"agent call failed: {type(e).__name__}: {e}"
        self._log(AgentMessage(run_id=self.run_id, sender=sender, recipient=agent_id, kind="request",
                               transport=transport, summary=summary, agent_address=addr,
                               payload={"role": role, "keys": sorted(payload)}))
        if result is None and error is None:
            try:
                result = await dispatch(role, payload)
            except Exception as e:  # noqa: BLE001
                error = f"{type(e).__name__}: {e}"
        ms = (time.perf_counter() - t0) * 1000
        if error:
            self._log(AgentMessage(run_id=self.run_id, sender=agent_id, recipient=sender, kind="error",
                                   transport=transport, summary=error[:300], duration_ms=ms, agent_address=addr))
            raise RuntimeError(f"{spec.name}: {error}")
        self._log(AgentMessage(run_id=self.run_id, sender=agent_id, recipient=sender, kind="response",
                               transport=transport, summary=_summarize(role, result), duration_ms=ms,
                               agent_address=addr, payload={"errors": result.get("errors", {}) if isinstance(result, dict) else {}}))
        return result  # type: ignore[return-value]


def _summarize(role: str, r: dict) -> str:
    try:
        if role == "detect":
            return f"{len(r['events'])} relevant events (scanned {r['scanned']})"
        if role == "news_intel":
            return f"{len(r['items'])} headlines → {len(r['clusters'])} clusters"
        if role == "orbital_sentinel":
            obs = r.get("observations", [])
            return f"{len(r.get('scenes', []))} scenes, {len(obs)} observations " \
                   f"({', '.join(o['status'] for o in obs[:3]) or 'none'})"
        if role == "shock_mapper":
            return f"{len(r['assets'])} assets exposed, {len(r['exposures'])} market exposures"
        if role == "cross_asset":
            return f"{len(r['checks'])} instruments checked"
        if role == "oracle_analyst":
            return " | ".join(f"{t['stance']} {t['strength']:.2f} ({t['reasoning_mode']})" for t in r["theses"])
        if role == "contrarian":
            return f"contrarian strength {r['strength']:.2f} ({r['reasoning_mode']})"
        if role == "risk_guardian":
            return f"{r['action'].upper()} approved={r['approved']} max ${r['max_position_usd']}"
        if role == "execution":
            return f"{r['venue']} {r['side']} {r['instrument']} ${r['notional_usd']} → {r['status']}"
    except Exception:  # noqa: BLE001
        pass
    return "ok"
