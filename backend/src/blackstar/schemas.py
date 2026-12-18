"""Typed data contracts for Blackstar.

Every value that reaches the UI travels inside one of these models, and every
model that carries observed data carries provenance (`SourceRef`): which
provider produced it, when it was observed, when we fetched it, and whether it
is live, delayed, a cached copy, or a test fixture.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def stable_id(*parts: Any) -> str:
    h = hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()
    return h[:16]


# ---------------------------------------------------------------------------
# Provenance
# ---------------------------------------------------------------------------


class DataMode(str, Enum):
    live = "live"  # fetched from the provider just now
    delayed = "delayed"  # provider data is inherently delayed (e.g. 15-min quotes, weekly reports)
    cached = "cached"  # served from our cache after a failed refresh
    fixture = "fixture"  # test/dev fixture; must never be shown as live


class ProviderState(str, Enum):
    ok = "ok"
    degraded = "degraded"  # responding but with errors / partial data / rate limited
    down = "down"  # request failed
    unconfigured = "unconfigured"  # missing API key / credentials
    disabled = "disabled"  # turned off in config


class SourceRef(BaseModel):
    provider: str  # adapter id, e.g. "usgs", "eia", "gdelt"
    name: str  # human label, e.g. "USGS Earthquake Hazards Program"
    url: str | None = None
    observed_at: datetime | None = None  # when the underlying fact happened / was published
    fetched_at: datetime = Field(default_factory=utcnow)
    mode: DataMode = DataMode.live
    quality: float = Field(0.5, ge=0, le=1)  # source-tier quality prior (official=0.95 ... unknown blog=0.3)
    license_note: str | None = None


class ProviderStatus(BaseModel):
    id: str
    name: str
    category: str  # news | physical | market | satellite | execution | reasoning | marketplace
    state: ProviderState
    detail: str | None = None
    last_success: datetime | None = None
    last_error: str | None = None
    latency_ms: float | None = None
    requires: list[str] = []  # env vars required
    docs_url: str | None = None


# ---------------------------------------------------------------------------
# Geography & infrastructure
# ---------------------------------------------------------------------------


class AssetType(str, Enum):
    oil_storage = "oil_storage"
    refinery = "refinery"
    port = "port"
    lng_terminal = "lng_terminal"
    pipeline_hub = "pipeline_hub"
    gas_hub = "gas_hub"
    power_plant = "power_plant"
    grid_region = "grid_region"
    mine = "mine"
    agriculture = "agriculture"
    renewable = "renewable"
    rail_hub = "rail_hub"
    data_center = "data_center"


class GeoPoint(BaseModel):
    lat: float
    lon: float


class GeoAsset(BaseModel):
    id: str
    name: str
    type: AssetType
    location: GeoPoint
    state: str  # 2-letter
    region: str  # Blackstar region id
    operator: str | None = None
    capacity: str | None = None  # human-readable e.g. "~94 mmbbl working storage"
    commodities: list[str] = []  # commodity ids exposed
    tickers: list[str] = []  # listed equities with material exposure
    notes: str | None = None
    source: SourceRef  # where the asset metadata came from
    bbox: tuple[float, float, float, float] | None = None  # minlon, minlat, maxlon, maxlat for imagery


class Region(BaseModel):
    id: str
    name: str
    states: list[str]
    padd: str | None = None  # EIA Petroleum Administration for Defense District
    iso: str | None = None  # power ISO/RTO


# ---------------------------------------------------------------------------
# Events (physical + news)
# ---------------------------------------------------------------------------


class EventCategory(str, Enum):
    earthquake = "earthquake"
    severe_weather = "severe_weather"
    hurricane = "hurricane"
    flood = "flood"
    wildfire = "wildfire"
    winter_storm = "winter_storm"
    heat = "heat"
    inventory_report = "inventory_report"
    infrastructure_outage = "infrastructure_outage"
    supply_disruption = "supply_disruption"
    policy = "policy"
    corporate = "corporate"
    macro = "macro"
    geopolitical = "geopolitical"
    market_move = "market_move"
    satellite_observation = "satellite_observation"
    other = "other"


class Event(BaseModel):
    """A normalized signal: something happened, somewhere, with some severity."""

    id: str
    category: EventCategory
    title: str
    summary: str | None = None
    occurred_at: datetime
    location: GeoPoint | None = None
    area_desc: str | None = None
    states: list[str] = []
    regions: list[str] = []
    severity: float = Field(0, ge=0, le=1)  # provider-derived severity, normalized
    novelty: float = Field(1, ge=0, le=1)  # 1 = first time seen, 0 = duplicate of known event
    entities: list[str] = []
    commodities: list[str] = []
    tickers: list[str] = []
    source: SourceRef
    raw: dict[str, Any] = {}  # minimal raw fields kept for audit (never full copyrighted bodies)


class NewsItem(BaseModel):
    id: str
    headline: str
    url: str
    outlet: str
    published_at: datetime
    language: str | None = None
    country: str | None = None
    tags: list[EventCategory] = []
    entities: list[str] = []
    commodities: list[str] = []
    tickers: list[str] = []
    states: list[str] = []
    sentiment: float | None = None  # -1..1, None if not computed
    novelty: float = 1.0
    impact: float = 0.0  # 0..1 estimated market-impact score
    cluster_id: str | None = None
    source: SourceRef


class NewsCluster(BaseModel):
    id: str
    lead_headline: str
    items: list[str]  # NewsItem ids
    outlets: list[str]
    first_seen: datetime
    last_seen: datetime
    velocity_per_hour: float
    tags: list[EventCategory]
    commodities: list[str]
    tickers: list[str]


# ---------------------------------------------------------------------------
# Satellite
# ---------------------------------------------------------------------------


class ImageryScene(BaseModel):
    id: str
    collection: str  # e.g. sentinel-2-l2a
    acquired_at: datetime
    bbox: tuple[float, float, float, float]
    cloud_cover: float | None = None  # 0..100 scene-level
    gsd_m: float  # ground sample distance in metres
    sun_elevation_deg: float | None = None
    sun_azimuth_deg: float | None = None
    image_url: str | None = None  # Blackstar-served URL (proxied, secrets stay server side)
    source: SourceRef


class TankMeasurement(BaseModel):
    tank_id: str
    center_px: tuple[float, float]
    radius_px: float
    diameter_m: float
    inner_shadow_px: float | None = None
    outer_shadow_px: float | None = None
    fill_fraction: float | None = None  # 0..1, None when unmeasurable
    lat: float | None = None  # geo-referenced tank centre (when the image bbox is known)
    lon: float | None = None
    measurable: bool
    reason: str | None = None  # why not measurable


class SatelliteObservation(BaseModel):
    id: str
    asset_id: str
    scene_ids: list[str]
    method: Literal["floating_roof_shadow", "subpixel_unmixing", "detection_only", "availability_only"]
    observed_at: datetime
    compared_to: datetime | None = None
    tanks_detected: int
    tanks_measured: int
    measurements: list[TankMeasurement] = []
    est_fill_fraction: float | None = None
    est_fill_change: float | None = None  # delta fill fraction vs comparison scene
    est_volume_change_bbl: float | None = None
    image_quality: float = Field(ge=0, le=1)
    cloud_cover: float | None = None
    visibility_note: str
    confidence: float = Field(ge=0, le=1)
    status: Literal["observed", "inconclusive", "unavailable"]
    caveats: list[str] = []
    evidence_urls: list[str] = []
    source: SourceRef


# ---------------------------------------------------------------------------
# Markets
# ---------------------------------------------------------------------------


class AssetClass(str, Enum):
    commodity = "commodity"
    equity = "equity"
    etf = "etf"
    crypto = "crypto"
    fx = "fx"
    rates = "rates"
    volatility = "volatility"
    prediction = "prediction"
    index = "index"


class Instrument(BaseModel):
    symbol: str  # Blackstar canonical symbol, e.g. "CL", "BTC", "XLE"
    name: str
    asset_class: AssetClass
    provider_symbols: dict[str, str] = {}  # provider id -> provider-specific symbol
    proxy_for: str | None = None  # e.g. USO proxies WTI crude
    commodities: list[str] = []


class Quote(BaseModel):
    symbol: str
    price: float
    change_pct_1d: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    volume: float | None = None
    bid: float | None = None
    ask: float | None = None
    as_of: datetime
    source: SourceRef


class Bar(BaseModel):
    t: datetime
    o: float
    h: float
    l: float  # noqa: E741
    c: float
    v: float | None = None


class PriceHistory(BaseModel):
    symbol: str
    interval: str
    bars: list[Bar]
    source: SourceRef


# ---------------------------------------------------------------------------
# Agents, evidence, decisions
# ---------------------------------------------------------------------------


class AgentMessage(BaseModel):
    id: str = Field(default_factory=lambda: stable_id(utcnow().isoformat(), id(object())))
    run_id: str
    sender: str
    recipient: str
    kind: Literal["request", "response", "error", "log"]
    transport: Literal["uagents", "in_process", "marketplace", "http"]
    summary: str
    payload: dict[str, Any] = {}
    ts: datetime = Field(default_factory=utcnow)
    duration_ms: float | None = None
    agent_address: str | None = None


class EvidenceKind(str, Enum):
    physical_observation = "physical_observation"
    satellite_observation = "satellite_observation"
    news = "news"
    official_release = "official_release"
    infrastructure = "infrastructure"
    implication = "implication"
    market = "market"
    thesis_bull = "thesis_bull"
    thesis_bear = "thesis_bear"
    thesis_contrarian = "thesis_contrarian"
    disagreement = "disagreement"
    confidence = "confidence"
    risk = "risk"
    decision = "decision"
    execution = "execution"


class EvidenceNode(BaseModel):
    id: str
    kind: EvidenceKind
    label: str
    detail: str | None = None
    produced_by: str  # agent or provider id
    confidence: float | None = None
    sources: list[SourceRef] = []
    data: dict[str, Any] = {}
    ts: datetime = Field(default_factory=utcnow)


class EvidenceEdge(BaseModel):
    src: str
    dst: str
    relation: str  # supports | contradicts | affects | implies | exposes | derived_from | decides


class EvidenceGraph(BaseModel):
    nodes: list[EvidenceNode] = []
    edges: list[EvidenceEdge] = []

    def add(self, node: EvidenceNode, *links: tuple[str, str]) -> EvidenceNode:
        """Add node; links are (other_node_id, relation) meaning other -> node."""
        if not any(n.id == node.id for n in self.nodes):
            self.nodes.append(node)
        for src, rel in links:
            self.edges.append(EvidenceEdge(src=src, dst=node.id, relation=rel))
        return node


class Exposure(BaseModel):
    target: str  # instrument symbol, commodity id, sector, or ticker
    target_type: Literal["commodity", "instrument", "sector", "equity", "crypto", "macro"]
    order: Literal[1, 2]
    direction: Literal["up", "down", "ambiguous"]
    magnitude: float = Field(ge=0, le=1)
    path: list[str]  # human-readable causal chain
    rationale: str


class Thesis(BaseModel):
    stance: Literal["bullish", "bearish", "contrarian", "neutral"]
    instrument: str
    direction: Literal["long", "short", "flat"]
    argument: str
    key_points: list[str] = []
    invalidation: list[str] = []
    strength: float = Field(ge=0, le=1)  # agent's self-assessed argument strength
    produced_by: str
    reasoning_mode: Literal["llm", "heuristic"]
    model: str | None = None


class MarketCheck(BaseModel):
    instrument: str
    quote: Quote | None = None
    move_since_event_pct: float | None = None
    realized_vol_pct: float | None = None
    zscore_move: float | None = None
    priced_in: float | None = Field(None, ge=0, le=1)  # 0 = not priced, 1 = fully priced
    related: dict[str, float] = {}  # symbol -> recent return correlation
    notes: list[str] = []


class RiskDecision(BaseModel):
    approved: bool
    action: Literal["trade", "wait", "hedge", "alert", "reject"]
    max_position_usd: float
    max_leverage: float
    max_loss_usd: float
    size_multiplier: float = Field(ge=0, le=1)
    reasons: list[str]
    checks: dict[str, Any]


class TradeThesis(BaseModel):
    id: str
    run_id: str
    instrument: str
    direction: Literal["long", "short", "flat"]
    expected_impact: str
    expected_move_pct: float | None = None
    current_price: float | None = None
    edge_estimate: float | None = None  # expected move minus what is already priced
    confidence: float = Field(ge=0, le=1)
    confidence_breakdown: dict[str, float] = {}
    downside: str
    position_limit_usd: float
    decision: Literal["trade", "wait", "hedge", "alert", "reject"]
    headline: str  # one-paragraph plain-English decision
    risk: RiskDecision


class ExecutionRecord(BaseModel):
    id: str
    run_id: str
    venue: str  # riverbit | 1024ex | paper
    mode: Literal["paper", "testnet", "production"]
    instrument: str
    venue_symbol: str | None = None
    side: Literal["buy", "sell"]
    notional_usd: float
    leverage: float
    status: Literal["submitted", "filled", "rejected", "error", "skipped", "pending_review"]
    venue_order_id: str | None = None
    detail: str | None = None
    ts: datetime = Field(default_factory=utcnow)
    request: dict[str, Any] = {}
    response: dict[str, Any] = {}


class OracleRun(BaseModel):
    id: str
    trigger: str  # what kicked off the run (event id / tracked item / manual)
    focus: str  # tracked item id (asset, instrument, region, theme)
    started_at: datetime
    finished_at: datetime | None = None
    status: Literal["running", "complete", "error"]
    events: list[Event] = []
    news: list[NewsItem] = []
    observations: list[SatelliteObservation] = []
    exposures: list[Exposure] = []
    market: list[MarketCheck] = []
    theses: list[Thesis] = []
    decision: TradeThesis | None = None
    execution: ExecutionRecord | None = None
    graph: EvidenceGraph = EvidenceGraph()
    messages: list[AgentMessage] = []
    errors: list[str] = []


# ---------------------------------------------------------------------------
# Tracking
# ---------------------------------------------------------------------------


class TrackedItem(BaseModel):
    id: str
    kind: Literal["asset", "instrument", "region", "commodity", "theme"]
    ref: str  # asset id / symbol / region id / commodity id / free-text theme
    label: str
    created_at: datetime = Field(default_factory=utcnow)
