"""Purchased marketplace creations, plugged in as real external providers.

Edit `marketplace.json` at the repo root ONLY after a real purchase on
https://hackathons.crewbasecollective.com/marketplace. Each entry is credited to
its creator in the terminal and in the audit trail. Nothing is listed by default.

Entry shape:
{"id": "weather_skill", "name": "...", "creator": "...", "listing_url": "...",
 "purchased_at": "2026-12-18T14:20:00Z", "price_credits": 5, "kind": "agent" | "api",
 "agent_address": "agent1q...",           # for Agentverse chat-protocol agents
 "endpoint": "https://...", "auth_env": "SOME_ENV_VAR",   # for HTTP skills
 "role": "weather" | "shipping" | "sentiment" | "port_activity" | "financial_data" | "execution" | ...,
 "test_prompt": "..."}
"""

from __future__ import annotations

import json

from ..config import ROOT
from ..schemas import ProviderState, ProviderStatus

PATH = ROOT / "marketplace.json"


def load() -> list[dict]:
    if not PATH.exists():
        return []
    return json.loads(PATH.read_text() or "[]")


def external_agents() -> list[dict]:
    return [{"id": f"mkt:{e['id']}", "name": e["name"], "role": e.get("role", "external"),
             "description": f"{'Purchased' if e.get('status') == 'purchased' else 'Requested'} from {e['creator']} "
                            f"({e.get('price_credits', 0)} credits) · {e.get('used_in', '')}",
             "address": e.get("agent_address"), "port": None, "transport": "marketplace",
             "status": e.get("status", "requested"), "creator": e["creator"], "listing_url": e.get("listing_url")}
            for e in load() if e.get("kind") in ("agent", "api")]


def marketplace_statuses() -> list[ProviderStatus]:
    items = load()
    if not items:
        return [ProviderStatus(id="marketplace", name="Marketplace creations", category="marketplace",
                               state=ProviderState.unconfigured,
                               detail="no purchases recorded in marketplace.json yet")]
    return [ProviderStatus(id=f"mkt:{e['id']}", name=f"{e['name']} — by {e['creator']}", category="marketplace",
                           state=ProviderState.ok if e.get("status") == "purchased" else ProviderState.unconfigured,
                           detail=(f"{e.get('role')} · purchased {e.get('price_credits', 0)} cr" if e.get("status") == "purchased"
                                   else f"{e.get('role')} · access requested, not called until approved"),
                           docs_url=e.get("listing_url")) for e in items]
