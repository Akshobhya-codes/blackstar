"""Calls to creations bought on the SUBLET marketplace, credited to their creators.

They are advisory. They can add evidence, or make a decision MORE conservative
(FactPulse contradiction → reject, RiskGuard veto → reject). They can never
approve, enlarge or originate a trade. Only entries with status "purchased" in
marketplace.json are ever called. Every call is logged as transport "marketplace"
with the creator's name, and a failure or timeout is recorded and skipped.

Agent calls go out from one of our own uAgents (the entry's "via") using the
vendored agentverse-call-adapter by AVemmos (tasos), so replies come back over
that agent's Agentverse mailbox.
"""

from __future__ import annotations

import json
import re
import time

import httpx

from ..agents.spec import AGENTS
from ..schemas import AgentMessage
from . import registry


def purchased(role: str) -> dict | None:
    return next((e for e in registry.load() if e.get("role") == role and e.get("status") == "purchased"), None)


def _credit(e: dict) -> str:
    return f"{e['name']} by {e['creator']}"


def _log(bus, e: dict, kind: str, summary: str, ms: float | None = None, payload: dict | None = None):
    bus._log(AgentMessage(run_id=bus.run_id, sender="oracle" if kind == "request" else f"mkt:{e['id']}",
                          recipient=f"mkt:{e['id']}" if kind == "request" else "oracle", kind=kind,
                          transport="marketplace", summary=summary[:400], duration_ms=ms,
                          agent_address=e.get("agent_address"),
                          payload={"creator": e["creator"], "listing": e.get("listing_url"), **(payload or {})}))


async def ask_agent(bus, e: dict, text: str, timeout: float = 45) -> dict:
    """Chat-protocol question to a purchased agent, sent from our agent `e['via']`."""
    via = AGENTS[e.get("via", "oracle_analyst")]
    _log(bus, e, "request", f"[{_credit(e)}] {text}", payload={"via": via.id})
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout + 15, connect=2.0)) as c:
            r = await c.post(f"http://127.0.0.1:{via.port}/rest/call", json={
                "role": "ask_external",
                "payload_json": json.dumps({"address": e["agent_address"], "text": text, "timeout": timeout})})
        body = r.json()
        res = json.loads(body["result_json"]) if body.get("ok") else {"ok": False, "error": body.get("error")}
    except httpx.HTTPError as ex:
        res = {"ok": False, "error": f"{via.name} not reachable ({type(ex).__name__}); marketplace call skipped"}
    ms = (time.perf_counter() - t0) * 1000
    if res.get("ok"):
        _log(bus, e, "response", f"[{_credit(e)}] {res['reply']}", ms)
    else:
        _log(bus, e, "error", f"[{_credit(e)}] {res.get('error')}", ms)
    return res


async def factpulse(bus, claim: str) -> dict:
    """Agent-to-agent first (our Cross-Asset uAgent → FactPulse uAgent, via the call adapter);
    FactPulse's own JSON API is the fallback if the chat route does not answer."""
    e = purchased("claim_check")
    if not e:
        return {"ok": False, "skipped": True}
    if e.get("agent_address"):
        r = await ask_agent(bus, {**e, "via": e.get("via", "cross_asset")}, claim, timeout=30)
        m = re.search(r"Verdict:\s*([A-Z_]+)\s*\(confidence\s*(\d+)%\)", r.get("reply") or "")
        if r.get("ok") and m:
            summ = re.search(r"Summary:\s*(.+)", r["reply"])
            src = re.findall(r"https?://\S+", r["reply"])
            return {"ok": True, "entry": e, "verdict": m.group(1), "confidence": int(m.group(2)) / 100,
                    "summary": summ.group(1).strip() if summ else r["reply"][:300],
                    "sources": [{"url": u} for u in src], "verification_mode": "uagents_chat"}
    _log(bus, e, "request", f"[{_credit(e)}] verify (HTTP API): {claim}")
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.post(e["endpoint"], json={"claim": claim})
            r.raise_for_status()
            data = r.json()
    except (httpx.HTTPError, ValueError) as ex:
        _log(bus, e, "error", f"[{_credit(e)}] {type(ex).__name__}: {ex}", (time.perf_counter() - t0) * 1000)
        return {"ok": False, "error": str(ex)}
    ms = (time.perf_counter() - t0) * 1000
    _log(bus, e, "response", f"[{_credit(e)}] {data.get('verdict')} ({data.get('confidence')}): {data.get('summary')}",
         ms, payload={"verdict": data.get("verdict")})
    return {"ok": True, "entry": e, **data}


# A firewall verdict that blocks the trade. Matched on the reply text; anything that does not
# clearly block leaves our own Risk Guardian's decision as it was.
_VETO = re.compile(r"\b(REJECT(ED)?|BLOCK(ED)?|DENIED|DO NOT (TRADE|ENTER|TAKE)|KILL[- ]?SWITCH (TRIGGERED|ACTIVATED|ENGAGED)"
                   r"|NOT APPROVED|UNSAFE|FAIL(ED)?)\b", re.I)


def firewall_vetoes(reply: str | None) -> bool:
    return bool(reply and _VETO.search(reply))
