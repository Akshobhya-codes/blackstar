"""Run one Blackstar uAgent:  `uv run python -m blackstar.agents.run <agent_id>`
or all of them as subprocesses: `uv run blackstar-agents`.

Each agent:
* speaks the Agent Chat Protocol (ASI:One discoverable; manifest published)
* exposes POST /rest/call for structured calls from the Blackstar backend (loopback only)
* registers via Agentverse mailbox (connect once through the Inspector link printed at startup)
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from uagents import Agent, Context, Model, Protocol
from uagents_core.contrib.protocols.chat import (ChatAcknowledgement, ChatMessage, EndSessionContent, TextContent,
                                                 chat_protocol_spec)

from ..analysis.news import STATE_NAMES
from ..config import get_settings
from ..geo.registry import ASSETS, INSTRUMENTS
from .spec import AGENTS, AgentSpec, dispatch

log = logging.getLogger("blackstar.agents")

# Calls to purchased Agentverse agents go through AVemmos' agentverse-call-adapter (vendored).
# Its ChatCaller matches replies by sender, so a bought agent's answer is routed back to the
# waiting call instead of being treated as a new user question (which would loop forever).
from ..marketplace.vendor.agent_call import ChatCaller  # noqa: E402

_caller = ChatCaller()
README_DIR = Path(__file__).parent / "readmes"


class RoleRequest(Model):
    role: str
    payload_json: str


class RoleResponse(Model):
    ok: bool
    result_json: str
    error: str | None = None
    agent: str


# ---------------------------------------------------------------------------
# Chat → role translation (natural language entry point for ASI:One users)
# ---------------------------------------------------------------------------


def _find_asset(text: str, default: str = "cushing_ok") -> str:
    t = text.lower()
    for a in ASSETS.values():
        key = a.name.lower().split(" (")[0]
        if key in t or a.id.split("_")[0] in t:
            return a.id
    return default


def _find_symbols(text: str) -> list[str]:
    t = " " + text.lower() + " "
    out = []
    names = {"crude": "CL", "oil": "CL", "wti": "CL", "brent": "BZ", "natural gas": "NG", "nat gas": "NG",
             "gasoline": "RB", "gold": "GC", "copper": "HG", "bitcoin": "BTC", "ethereum": "ETH", "dollar": "UUP",
             "s&p": "SPY", "nasdaq": "QQQ", "vix": "VIX", "corn": "ZC", "wheat": "ZW"}
    for k, v in names.items():
        if k in t:
            out.append(v)
    for sym in INSTRUMENTS:
        if re.search(rf"\b{re.escape(sym.lower())}\b", t) and len(sym) >= 2:
            out.append(sym)
    return list(dict.fromkeys(out)) or ["CL", "BTC"]


def _states(text: str) -> list[str]:
    t = text.lower()
    st = {code for name, code in STATE_NAMES.items() if name in t}
    st |= set(re.findall(r"\b([A-Z]{2})\b", text)) & {s for a in ASSETS.values() for s in [a.state]}
    return sorted(st)


async def chat_answer(spec: AgentSpec, text: str) -> str:
    try:
        if spec.id == "orbital_sentinel":
            aid = _find_asset(text)
            r = await dispatch("orbital_sentinel", {"asset_id": aid})
            lines = [f"ORBITAL SENTINEL — {ASSETS[aid].name}"]
            for rung in r.get("ladder", []):
                lines.append(f"• Tier {rung.get('tier')} {rung.get('provider')} ({rung.get('gsd_m')} m): "
                             f"{rung.get('status')} — {rung.get('detail')}")
            for o in r.get("observations", [])[:4]:
                lines.append(f"• {o['observed_at'][:10]} {o['method']} status={o['status']} tanks "
                             f"{o['tanks_measured']}/{o['tanks_detected']} fill={o.get('est_fill_fraction')} "
                             f"Δ={o.get('est_fill_change')} conf={o['confidence']:.2f} quality={o['image_quality']:.2f}")
                for c in o.get("caveats", [])[:2]:
                    lines.append(f"   caveat: {c}")
            for k, v in r.get("errors", {}).items():
                lines.append(f"• {k} unavailable: {v}")
            return "\n".join(lines)
        if spec.id == "news_intel":
            r = await dispatch("news_intel", {"keywords": [text[:80]], "tickers": [], "summarize": True})
            lines = ["NEWS INTELLIGENCE — " + text[:80]]
            if r.get("summary") and r["summary"].get("text"):
                lines.append(r["summary"]["text"])
            for c in r.get("clusters", [])[:8]:
                lines.append(f"• [{len(c['items'])}x, {c['velocity_per_hour']}/h] {c['lead_headline']} "
                             f"— {', '.join(c['outlets'][:3])}")
            for k, v in r.get("errors", {}).items():
                lines.append(f"• {k} unavailable: {v}")
            return "\n".join(lines)
        if spec.id == "shock_mapper":
            states = _states(text)
            det = await dispatch("detect", {"states": states, "commodities": [], "assets": []})
            m = await dispatch("shock_mapper", {"events": det["events"][:15]})
            lines = [f"NATIONAL SHOCK MAPPER — scope {states or 'nationwide'}; scanned {det['scanned']}"]
            for e in det["events"][:6]:
                lines.append(f"• {e['category']} sev {e['severity']:.2f}: {e['title']} ({e['source']['name']})")
            for x in m["exposures"][:8]:
                lines.append(f"→ o{x['order']} {x['target']} {x['direction']} ({x['magnitude']:.2f}): "
                             f"{' → '.join(x['path'][1:])}")
            if not m["exposures"]:
                lines.append("No mapped infrastructure exposure for current events in scope.")
            for k, v in det.get("errors", {}).items():
                lines.append(f"• {k} unavailable: {v}")
            return "\n".join(lines)
        if spec.id == "cross_asset":
            syms = _find_symbols(text)
            r = await dispatch("cross_asset", {"symbols": syms, "event_time": None, "expected": {}})
            lines = ["CROSS-ASSET ANALYST"]
            for c in r["checks"]:
                q = c.get("quote") or {}
                lines.append(f"• {c['instrument']}: {q.get('price', 'n/a')} ({q.get('source', {}).get('name', 'no quote')}) "
                             f"vol {c.get('realized_vol_pct')}% corr {c.get('related')}")
            lines += r.get("context", [])
            for k, v in list(r.get("errors", {}).items())[:6]:
                lines.append(f"• {k}: {v}")
            return "\n".join(lines)
        if spec.id in ("oracle_analyst", "contrarian", "risk_guardian"):
            from ..pipeline.oracle import run_oracle_for_text
            run = await run_oracle_for_text(text, requested_by=f"asi1:{spec.id}")
            d = run.decision
            if not d:
                return "Oracle run failed: " + "; ".join(run.errors)
            lines = [f"BLACKSTAR ORACLE — {d.instrument} → {d.decision.upper()} (confidence {d.confidence:.2f})",
                     d.headline]
            for t in run.theses:
                lines.append(f"• {t.stance.upper()} ({t.strength:.2f}, {t.reasoning_mode}): {t.argument[:300]}")
            lines.append("Risk Guardian: " + " ".join(d.risk.reasons))
            return "\n".join(lines)
        if spec.id == "execution":
            from ..store import db
            recs = db.list_executions(10)
            if not recs:
                return "No orders recorded. Orders are created only by approved Oracle runs and need manual review."
            return "\n".join(f"• {r.ts:%Y-%m-%d %H:%M} {r.venue}/{r.mode} {r.side} {r.instrument} ${r.notional_usd} "
                             f"{r.leverage}x — {r.status}" for r in recs)
    except Exception as e:  # noqa: BLE001
        log.exception("chat handler failed")
        return f"{spec.name} error: {type(e).__name__}: {e}"
    return "Unknown agent."


# ---------------------------------------------------------------------------


async def ask_external(ctx: Context, p: dict) -> dict:
    """Ask an external agent one question over the Chat Protocol (via the call adapter)."""
    r = await _caller.ask(p["address"], p["text"], timeout=float(p.get("timeout", 45)),
                          retries=int(p.get("retries", 0)), settle=float(p.get("settle", 0)), ctx=ctx)
    return {"ok": r.ok, "reply": r.text or None, "error": r.error or None, "ms": round(r.seconds * 1000),
            "acked": r.acked, "attempts": r.attempts}


def build_agent(spec: AgentSpec) -> Agent:
    s = get_settings()
    readme = README_DIR / f"{spec.id}.md"
    agent = Agent(name=spec.name, seed=spec.seed, port=spec.port, mailbox=s.agents_mailbox,
                  readme_path=str(readme) if readme.exists() else None, description=spec.description[:200],
                  handle=spec.handle, publish_agent_details=True)
    chat = Protocol(spec=chat_protocol_spec)

    @chat.on_message(ChatMessage)
    async def on_chat(ctx: Context, sender: str, msg: ChatMessage):
        await ctx.send(sender, ChatAcknowledgement(timestamp=datetime.now(timezone.utc), acknowledged_msg_id=msg.msg_id))
        if _caller.feed(sender, msg):  # a reply from an agent WE called: never answer it back
            ctx.logger.info(f"external reply from {sender[:16]}…")
            return
        text = "".join(c.text for c in msg.content if isinstance(c, TextContent)).strip()
        if not text:
            return
        ctx.logger.info(f"chat from {sender[:16]}…: {text[:120]}")
        reply = await chat_answer(spec, text)
        await ctx.send(sender, ChatMessage(timestamp=datetime.now(timezone.utc), msg_id=uuid4(),
                                           content=[TextContent(type="text", text=reply),
                                                    EndSessionContent(type="end-session")]))

    @chat.on_message(ChatAcknowledgement)
    async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
        _caller.feed_ack(sender, msg)

    agent.include(chat, publish_manifest=True)

    @agent.on_rest_post("/rest/call", RoleRequest, RoleResponse)
    async def rest_call(ctx: Context, req: RoleRequest) -> RoleResponse:
        try:
            if req.role == "ask_external":
                res = await ask_external(ctx, json.loads(req.payload_json))
                return RoleResponse(ok=True, result_json=json.dumps(res), agent=agent.address)
            res = await dispatch(req.role, json.loads(req.payload_json))
            return RoleResponse(ok=True, result_json=json.dumps(res, default=str), agent=agent.address)
        except Exception as e:  # noqa: BLE001
            return RoleResponse(ok=False, result_json="{}", error=f"{type(e).__name__}: {e}", agent=agent.address)

    @agent.on_rest_get("/rest/health", RoleResponse)
    async def health(ctx: Context) -> RoleResponse:
        return RoleResponse(ok=True, result_json=json.dumps({"id": spec.id, "name": spec.name}), agent=agent.address)

    @agent.on_event("startup")
    async def started(ctx: Context):
        d = get_settings().data_dir / "agents"
        d.mkdir(exist_ok=True)
        tmp = d / f".{spec.id}.tmp"  # one file per agent + atomic rename: no cross-process races
        tmp.write_text(json.dumps({"address": agent.address, "port": spec.port, "name": spec.name,
                                   "started": time.time()}, indent=2))
        tmp.replace(d / f"{spec.id}.json")
        ctx.logger.info(f"{spec.name} ready at {agent.address} (port {spec.port})")

    return agent


def main_one(agent_id: str) -> None:
    logging.basicConfig(level=logging.INFO)
    build_agent(AGENTS[agent_id]).run()


def main() -> None:
    """Launch every agent as its own process (each gets its own Inspector link / mailbox)."""
    ids = sys.argv[1:] or list(AGENTS)
    procs = [subprocess.Popen([sys.executable, "-m", "blackstar.agents.run", i]) for i in ids]
    try:
        for p in procs:
            p.wait()
    except KeyboardInterrupt:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main_one(sys.argv[1])
