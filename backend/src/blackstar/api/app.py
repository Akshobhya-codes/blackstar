"""Blackstar HTTP API. Secrets never leave this process; the UI only sees normalized, attributed data."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from ..agents.spec import AGENTS
from ..config import get_settings
from ..geo.registry import ASSETS, COMMODITIES, INSTRUMENTS, REGIONS
from ..pipeline import bus
from ..pipeline.focus import resolve
from ..pipeline.oracle import run_oracle
from ..providers import registry as P
from ..providers.base import ProviderUnavailable
from ..reasoning import roles
from ..schemas import TrackedItem
from ..store import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("blackstar.api")
settings = get_settings()
app = FastAPI(title="Blackstar", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])


def require_token(authorization: str | None = Header(default=None)):
    if settings.api_token and authorization != f"Bearer {settings.api_token}":
        raise HTTPException(401, "invalid or missing API token")


@app.on_event("startup")
async def seed_tracking():
    if not db.list_tracked():
        for kind, ref, label in [("asset", "cushing_ok", "Cushing Hub tank farms"), ("instrument", "CL", "WTI crude"),
                                 ("instrument", "NG", "Henry Hub natural gas"), ("instrument", "BTC", "Bitcoin"),
                                 ("region", "gulf_coast", "Gulf Coast (PADD 3)")]:
            db.put_tracked(TrackedItem(id=f"{kind}:{ref}", kind=kind, ref=ref, label=label))
    # Runs left "running" by a previous process were interrupted: record that honestly.
    for r in db.list_runs(200):
        if r["status"] == "running":
            run = db.get_run(r["id"])
            if run:
                run.status = "error"
                run.errors.append("interrupted: API process restarted before the run finished")
                db.put_run(run)
    # Warm the orbital cache for tracked storage assets so the first run doesn't wait on imagery.
    import asyncio
    async def _warm():
        for t in db.list_tracked():
            if t.kind == "asset" and t.ref in ASSETS and ASSETS[t.ref].type == "oil_storage":
                try:
                    await roles.orbital_sentinel(t.ref)
                except Exception:  # noqa: BLE001
                    log.exception("orbital warm-up failed for %s", t.ref)
    asyncio.get_running_loop().create_task(_warm())


@app.get("/api/health")
async def health():
    return {"ok": True, "version": app.version, "execution_mode": settings.execution_mode}


@app.get("/api/providers")
async def providers():
    return [s.model_dump(mode="json") for s in P.all_statuses()]


@app.get("/api/registry")
async def registry():
    return {"regions": [r.model_dump() for r in REGIONS.values()],
            "assets": [a.model_dump(mode="json") for a in ASSETS.values()],
            "instruments": [i.model_dump() for i in INSTRUMENTS.values()], "commodities": COMMODITIES}


# --- tracking -----------------------------------------------------------------
class TrackIn(BaseModel):
    kind: str
    ref: str
    label: str | None = None


@app.get("/api/tracked")
async def tracked():
    return [t.model_dump(mode="json") for t in db.list_tracked()]


@app.post("/api/tracked", dependencies=[Depends(require_token)])
async def add_tracked(t: TrackIn):
    label = t.label or (ASSETS[t.ref].name if t.kind == "asset" and t.ref in ASSETS else
                        INSTRUMENTS[t.ref].name if t.kind == "instrument" and t.ref in INSTRUMENTS else
                        REGIONS[t.ref].name if t.kind == "region" and t.ref in REGIONS else
                        COMMODITIES[t.ref]["name"] if t.kind == "commodity" and t.ref in COMMODITIES else t.ref)
    item = TrackedItem(id=f"{t.kind}:{t.ref}", kind=t.kind, ref=t.ref, label=label)  # type: ignore[arg-type]
    db.put_tracked(item)
    db.audit("terminal", "track", item.model_dump(mode="json"))
    return item.model_dump(mode="json")


@app.delete("/api/tracked/{item_id}", dependencies=[Depends(require_token)])
async def del_tracked(item_id: str):
    db.del_tracked(item_id)
    return {"ok": True}


def _focus(focus: str | None) -> TrackedItem | None:
    if not focus:
        return None
    t = db.get_tracked(focus)
    if not t:
        raise HTTPException(404, f"tracked item {focus} not found")
    return t


# --- data -----------------------------------------------------------------------
@app.get("/api/quotes")
async def quotes(symbols: str = Query("CL,NG,BTC,ETH,SPY,XLE,USO,GC")):
    syms = [s.strip().upper() for s in symbols.split(",") if s.strip()][:30]
    out, errors = [], {}

    async def one(s):
        try:
            out.append((await P.market.quote(s)).model_dump(mode="json"))
        except ProviderUnavailable as e:
            errors[s] = e.detail
        except KeyError:
            errors[s] = "unknown symbol"
    await asyncio.gather(*(one(s) for s in syms))
    order = {s: i for i, s in enumerate(syms)}
    out.sort(key=lambda q: order.get(q["symbol"], 99))
    return {"quotes": out, "errors": errors}


@app.get("/api/history/{symbol}")
async def history(symbol: str):
    try:
        return (await P.market.history(symbol.upper())).model_dump(mode="json")
    except ProviderUnavailable as e:
        raise HTTPException(503, e.detail) from e
    except KeyError as e:
        raise HTTPException(404, "unknown symbol") from e


@app.get("/api/events")
async def events(focus: str | None = None):
    t = _focus(focus)
    if t:
        s = resolve(t)
        return await roles.detect_events(s.states, s.commodities, s.assets)
    return await roles.detect_events([], [], [])


@app.get("/api/news")
async def news(focus: str | None = None, q: str | None = None, summarize: bool = False):
    t = _focus(focus)
    if q:
        return await roles.news_intelligence([q], [], summarize=summarize)
    if t:
        s = resolve(t)
        return await roles.news_intelligence(s.keywords, s.tickers, summarize=summarize)
    return await roles.news_intelligence(["crude oil", "natural gas", "refinery", "LNG"], [], summarize=summarize)


@app.get("/api/orbital/{asset_id}")
async def orbital(asset_id: str):
    if asset_id not in ASSETS:
        raise HTTPException(404, "unknown asset")
    res = await roles.orbital_sentinel(asset_id)
    res["asset"] = ASSETS[asset_id].model_dump(mode="json")
    return res


@app.get("/api/imagery/{image_id}.png")
async def imagery(image_id: str, scale: float = 1.0):
    try:
        from ..orbital.service import image_file
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"orbital service unavailable: {e}") from e
    p = image_file(image_id)
    if not p or not p.exists():
        raise HTTPException(404, "image not cached")
    if scale >= 1:
        return FileResponse(p, media_type="image/png")
    # Browser preview: downscaled JPEG (full-res 2048² RGBA PNGs crash Safari tabs when several load).
    scale = max(0.125, scale)
    q = p.with_name(f"{p.stem}_s{int(scale * 1000)}.jpg")
    if not q.exists():
        from PIL import Image
        with Image.open(p) as im:
            w, h = im.size
            im.convert("RGB").resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS).save(q, quality=85)
    return FileResponse(q, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})


@app.post("/api/orbital/analyze", dependencies=[Depends(require_token)])
async def orbital_upload(file: UploadFile = File(...), gsd_m: float = Form(...), bbox: str = Form(...),
                         acquired_at: str = Form(...), sun_elevation: float | None = Form(None),
                         sun_azimuth: float | None = Form(None), asset_id: str | None = Form(None)):
    from datetime import datetime

    from ..orbital.service import analyze_upload
    data = await file.read()
    obs = await analyze_upload(data, gsd_m, tuple(float(x) for x in bbox.split(",")),
                               datetime.fromisoformat(acquired_at), sun_elevation, sun_azimuth, asset_id)
    db.audit("terminal", "orbital_upload", {"asset_id": asset_id, "gsd_m": gsd_m, "acquired_at": acquired_at})
    return obs.model_dump(mode="json")


# --- oracle -------------------------------------------------------------------------
class RunIn(BaseModel):
    focus_id: str


@app.post("/api/oracle/run", dependencies=[Depends(require_token)])
async def oracle_run(body: RunIn):
    item = _focus(body.focus_id)
    run = await run_oracle(item, "terminal")  # type: ignore[arg-type]
    return run.model_dump(mode="json")


@app.get("/api/oracle/runs")
async def oracle_runs():
    return db.list_runs()


@app.get("/api/oracle/runs/{run_id}")
async def oracle_get(run_id: str):
    r = db.get_run(run_id)
    if not r:
        raise HTTPException(404, "run not found")
    return r.model_dump(mode="json")


@app.get("/api/stream")
async def stream():
    q = bus.subscribe()

    async def gen():
        try:
            yield {"event": "message", "data": json.dumps({"type": "hello"})}
            while True:
                try:
                    evt = await asyncio.wait_for(q.get(), timeout=15)
                    yield {"event": "message", "data": json.dumps(evt, default=str)}
                except asyncio.TimeoutError:
                    yield {"event": "ping", "data": "{}"}
        finally:
            bus.unsubscribe(q)
    return EventSourceResponse(gen())


# --- agents & marketplace ---------------------------------------------------------------
@app.get("/api/agents")
async def agents():
    addrs = bus.agent_addresses()
    alive = await asyncio.gather(*(bus.agent_alive(a) for a in AGENTS))
    out = []
    for (aid, spec), up in zip(AGENTS.items(), alive):
        out.append({"id": aid, "name": spec.name, "role": spec.role, "description": spec.description,
                    "address": addrs.get(aid, {}).get("address"), "port": spec.port,
                    "transport": "uagents" if up else "in_process", "status": "running" if up else "offline",
                    "handle": spec.handle, "starter_prompts": list(spec.starter_prompts)})
    try:
        from ..marketplace.registry import external_agents
        out += external_agents()
    except Exception:  # noqa: BLE001
        pass
    return out


# --- execution ----------------------------------------------------------------------------
@app.get("/api/executions")
async def executions():
    return [e.model_dump(mode="json") for e in db.list_executions()]


@app.post("/api/executions/{exec_id}/approve", dependencies=[Depends(require_token)])
async def approve(exec_id: str):
    from ..execution.venues import approve_and_submit
    rec = db.get_execution(exec_id)
    if not rec:
        raise HTTPException(404, "execution not found")
    quote = None
    try:
        quote = await P.market.quote(rec.instrument)
    except (ProviderUnavailable, KeyError):
        pass
    try:
        rec = await approve_and_submit(rec, quote)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    db.put_execution(rec)
    db.audit("human", "execution_approved", rec.model_dump(mode="json"))
    return rec.model_dump(mode="json")


@app.post("/api/executions/{exec_id}/cancel", dependencies=[Depends(require_token)])
async def cancel(exec_id: str):
    rec = db.get_execution(exec_id)
    if not rec:
        raise HTTPException(404, "execution not found")
    if rec.status == "pending_review":
        rec.status, rec.detail = "skipped", "cancelled by reviewer"
        db.put_execution(rec)
        db.audit("human", "execution_cancelled", {"id": exec_id})
    return rec.model_dump(mode="json")


@app.get("/api/audit")
async def audit(limit: int = 200):
    return db.list_audit(limit)


def main():
    import uvicorn
    uvicorn.run("blackstar.api.app:app", host=settings.api_host, port=settings.api_port, reload=False)


_ = uuid


# --- assistant chat -----------------------------------------------------------------
class ChatIn(BaseModel):
    message: str
    history: list[dict] = []
    focus_id: str | None = None
    run_id: str | None = None
    view: str | None = None


VIEWS = ["DOSS", "MAP", "ORB", "SHOCK", "AUD", "AGT", "CHART", "EXEC", "PROV", "HELP"]

CHAT_SYSTEM = """You are the Blackstar desk assistant inside a Bloomberg-style market-intelligence terminal.
Explain things in plain English that a non-technical person understands (short sentences, no jargon; if you
must use a term, explain it in a few words). Ground every statement ONLY in the CONTEXT JSON provided: it is
exactly what is on the user's screen (tracked items, the current analysis, its sources, satellite readings,
market data, agent messages). Never invent numbers, prices, sources or events. If something isn't in the
context, say you don't have it on screen. This is decision support, not financial advice; never promise returns.

You can also operate the terminal by returning actions:
- {"type":"track","kind":"asset|instrument|region|commodity|theme","ref":"<id from registry>","label":"<name>"}
- {"type":"focus","id":"<tracked id>"}
- {"type":"run"}  (run a fresh analysis on the focused item)
- {"type":"view","view":"DOSS|MAP|ORB|SHOCK|AUD|AGT|CHART|EXEC|PROV|HELP"}
Use ids exactly as listed in CONTEXT.registry. For a request to track something not in the registry, use kind
"theme" with a short lowercase ref. Only act when the user asks you to do something.

Talk about the FOCUSED item first. If it has no analysis yet, say so in one line and offer to run it.
FORMAT the reply exactly like this (plain text, very scannable, <= 120 words unless asked for more):
Bottom line: <one short sentence a beginner understands>

- **<Short label>:** <one sentence>
- **<Short label>:** <one sentence>
- **<Short label>:** <one sentence>

Next step: <one helpful suggestion>
Use 2-4 bullets. Round numbers (e.g. "about 43%", "$77.73"). No tables, no headings, no long paragraphs.

Return JSON: {"reply": "<the formatted text>", "actions": [ ... ]}"""


def _chat_context(body: ChatIn) -> dict:
    tracked = db.list_tracked()
    runs = db.list_runs(50)
    focus = next((t for t in tracked if t.id == body.focus_id), None)
    run = None
    # Always describe the analysis of the item on screen (never a stale run from another item).
    rid = next((r["id"] for r in runs if focus and r["focus"] in (focus.id, focus.ref) and r["decision"]), None)
    if body.run_id and (not focus or any(r["id"] == body.run_id and r["focus"] in (focus.id, focus.ref) for r in runs)):
        rid = body.run_id
    if rid:
        run = db.get_run(rid)
    ctx: dict = {
        "screen": body.view or "DOSS",
        "focus": focus.model_dump(mode="json") if focus else None,
        "tracked": [{"id": t.id, "label": t.label, "kind": t.kind,
                     "last_call": next((r["decision"] for r in runs if r["focus"] in (t.id, t.ref) and r["decision"]), None)}
                    for t in tracked],
        "registry": {"assets": {a.id: a.name for a in ASSETS.values()},
                     "instruments": {k: v.name for k, v in INSTRUMENTS.items()},
                     "regions": {k: v.name for k, v in REGIONS.items()},
                     "commodities": {k: v["name"] if isinstance(v, dict) else getattr(v, "name", k) for k, v in COMMODITIES.items()}},
    }
    if run:
        r = run if isinstance(run, dict) else run.model_dump(mode="json")
        d = r.get("decision") or {}
        ctx["analysis"] = {
            "run_id": r["id"], "finished_at": r.get("finished_at"), "status": r.get("status"),
            "decision": {k: d.get(k) for k in ("instrument", "direction", "decision", "confidence", "expected_move_pct",
                                               "edge_estimate", "current_price", "position_limit_usd", "headline",
                                               "confidence_breakdown")} if d else None,
            "risk_reasons": (d.get("risk") or {}).get("reasons") if d else None,
            "theses": [{k: t.get(k) for k in ("stance", "strength", "argument", "invalidation")} for t in r.get("theses", [])],
            "events": [{"title": e["title"], "when": e["occurred_at"], "source": e["source"]["name"]} for e in r.get("events", [])[:10]],
            "news": [{"headline": n["headline"], "outlet": n["outlet"], "when": n["published_at"]} for n in r.get("news", [])[:12]],
            "satellite": [{k: o.get(k) for k in ("asset_id", "method", "status", "observed_at", "tanks_detected", "tanks_measured",
                                                 "est_fill_fraction", "est_fill_change", "confidence", "caveats")}
                          for o in r.get("observations", [])[:4]],
            "market": [{"instrument": m["instrument"], "price": (m.get("quote") or {}).get("price"),
                        "change_1d_pct": (m.get("quote") or {}).get("change_pct_1d"), "priced_in": m.get("priced_in")}
                       for m in r.get("market", [])],
            "marketplace_checks": [{"by": n["produced_by"], "label": n["label"], "detail": (n.get("detail") or "")[:300]}
                                   for n in r.get("graph", {}).get("nodes", []) if n["produced_by"].startswith("mkt:")],
            "errors": r.get("errors", [])[:6],
        }
    return ctx


def _valid_action(a: dict) -> bool:
    t = a.get("type")
    if t == "run":
        return True
    if t == "view":
        return a.get("view") in VIEWS
    if t == "focus":
        return any(x.id == a.get("id") for x in db.list_tracked())
    if t == "track":
        k, ref = a.get("kind"), a.get("ref")
        ok = {"asset": ASSETS, "instrument": INSTRUMENTS, "region": REGIONS, "commodity": COMMODITIES}
        return bool(ref) and (k == "theme" or (k in ok and ref in ok[k]))
    return False


@app.post("/api/chat", dependencies=[Depends(require_token)])
async def chat(body: ChatIn):
    from ..reasoning.llm import get_llm
    llm = get_llm()
    if not llm.configured:
        raise HTTPException(503, "assistant unavailable: OPENAI_API_KEY not configured")
    ctx = _chat_context(body)
    hist = "\n".join(f"{m.get('role', 'user').upper()}: {str(m.get('content', ''))[:600]}" for m in body.history[-8:])
    res = await llm.json(CHAT_SYSTEM, f"CONTEXT:\n{json.dumps(ctx, default=str)[:24000]}\n\nCONVERSATION SO FAR:\n{hist}\n\nUSER: {body.message}",
                         max_tokens=900)
    if res.error or not res.data:
        raise HTTPException(502, f"assistant error: {res.error}")
    actions = [a for a in (res.data.get("actions") or []) if isinstance(a, dict) and _valid_action(a)]
    db.audit("terminal", "assistant_chat", {"message": body.message[:300], "actions": actions})
    return {"reply": str(res.data.get("reply", "")), "actions": actions, "model": res.model, "ms": round(res.ms)}
