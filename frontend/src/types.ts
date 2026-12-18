// Mirrors backend/src/blackstar/schemas.py (Pydantic models). Datetimes are ISO strings.

export type DataMode = 'live' | 'delayed' | 'cached' | 'fixture'
export type ProviderState = 'ok' | 'degraded' | 'down' | 'unconfigured' | 'disabled'

export interface SourceRef {
  provider: string
  name: string
  url?: string | null
  observed_at?: string | null
  fetched_at: string
  mode: DataMode
  quality: number
  license_note?: string | null
}

export interface ProviderStatus {
  id: string
  name: string
  category: string
  state: ProviderState
  detail?: string | null
  last_success?: string | null
  last_error?: string | null
  latency_ms?: number | null
  requires: string[]
  docs_url?: string | null
}

export type AssetType =
  | 'oil_storage' | 'refinery' | 'port' | 'lng_terminal' | 'pipeline_hub' | 'gas_hub' | 'power_plant'
  | 'grid_region' | 'mine' | 'agriculture' | 'renewable' | 'rail_hub' | 'data_center'

export interface GeoPoint { lat: number; lon: number }

export interface GeoAsset {
  id: string
  name: string
  type: AssetType
  location: GeoPoint
  state: string
  region: string
  operator?: string | null
  capacity?: string | null
  commodities: string[]
  tickers: string[]
  notes?: string | null
  source: SourceRef
  bbox?: [number, number, number, number] | null
}

export interface Region {
  id: string
  name: string
  states: string[]
  padd?: string | null
  iso?: string | null
}

export type EventCategory =
  | 'earthquake' | 'severe_weather' | 'hurricane' | 'flood' | 'wildfire' | 'winter_storm' | 'heat'
  | 'inventory_report' | 'infrastructure_outage' | 'supply_disruption' | 'policy' | 'corporate' | 'macro'
  | 'geopolitical' | 'market_move' | 'satellite_observation' | 'other'

export interface BEvent {
  id: string
  category: EventCategory
  title: string
  summary?: string | null
  occurred_at: string
  location?: GeoPoint | null
  area_desc?: string | null
  states: string[]
  regions: string[]
  severity: number
  novelty: number
  entities: string[]
  commodities: string[]
  tickers: string[]
  source: SourceRef
  raw: Record<string, unknown>
}

export interface NewsItem {
  id: string
  headline: string
  url: string
  outlet: string
  published_at: string
  language?: string | null
  country?: string | null
  tags: EventCategory[]
  entities: string[]
  commodities: string[]
  tickers: string[]
  states: string[]
  sentiment?: number | null
  novelty: number
  impact: number
  cluster_id?: string | null
  source: SourceRef
}

export interface NewsCluster {
  id: string
  lead_headline: string
  items: string[]
  outlets: string[]
  first_seen: string
  last_seen: string
  velocity_per_hour: number
  tags: EventCategory[]
  commodities: string[]
  tickers: string[]
}

export interface ImageryScene {
  id: string
  collection: string
  acquired_at: string
  bbox: [number, number, number, number]
  cloud_cover?: number | null
  gsd_m: number
  sun_elevation_deg?: number | null
  sun_azimuth_deg?: number | null
  image_url?: string | null
  source: SourceRef
}

export interface TankMeasurement {
  tank_id: string
  center_px: [number, number]
  radius_px: number
  diameter_m: number
  inner_shadow_px?: number | null
  outer_shadow_px?: number | null
  fill_fraction?: number | null
  measurable: boolean
  reason?: string | null
}

export interface SatelliteObservation {
  id: string
  asset_id: string
  scene_ids: string[]
  method: 'floating_roof_shadow' | 'detection_only' | 'availability_only' | string
  observed_at: string
  compared_to?: string | null
  tanks_detected: number
  tanks_measured: number
  measurements: TankMeasurement[]
  est_fill_fraction?: number | null
  est_fill_change?: number | null
  est_volume_change_bbl?: number | null
  image_quality: number
  cloud_cover?: number | null
  visibility_note: string
  confidence: number
  status: 'observed' | 'inconclusive' | 'unavailable'
  caveats: string[]
  evidence_urls: string[]
  source: SourceRef
}

export type AssetClass =
  | 'commodity' | 'equity' | 'etf' | 'crypto' | 'fx' | 'rates' | 'volatility' | 'prediction' | 'index'

export interface Instrument {
  symbol: string
  name: string
  asset_class: AssetClass
  provider_symbols: Record<string, string>
  proxy_for?: string | null
  commodities: string[]
}

export interface Quote {
  symbol: string
  price: number
  change_pct_1d?: number | null
  open?: number | null
  high?: number | null
  low?: number | null
  volume?: number | null
  bid?: number | null
  ask?: number | null
  as_of: string
  source: SourceRef
}

export interface Bar { t: string; o: number; h: number; l: number; c: number; v?: number | null }

export interface PriceHistory {
  symbol: string
  interval: string
  bars: Bar[]
  source: SourceRef
}

export interface AgentMessage {
  id: string
  run_id: string
  sender: string
  recipient: string
  kind: 'request' | 'response' | 'error' | 'log'
  transport: 'uagents' | 'in_process' | 'marketplace' | 'http'
  summary: string
  payload: Record<string, unknown>
  ts: string
  duration_ms?: number | null
  agent_address?: string | null
}

export type EvidenceKind =
  | 'physical_observation' | 'satellite_observation' | 'news' | 'official_release' | 'infrastructure'
  | 'implication' | 'market' | 'thesis_bull' | 'thesis_bear' | 'thesis_contrarian' | 'disagreement'
  | 'confidence' | 'risk' | 'decision' | 'execution'

export interface EvidenceNode {
  id: string
  kind: EvidenceKind
  label: string
  detail?: string | null
  produced_by: string
  confidence?: number | null
  sources: SourceRef[]
  data: Record<string, unknown>
  ts: string
}

export interface EvidenceEdge { src: string; dst: string; relation: string }

export interface EvidenceGraph { nodes: EvidenceNode[]; edges: EvidenceEdge[] }

export interface Exposure {
  target: string
  target_type: 'commodity' | 'instrument' | 'sector' | 'equity' | 'crypto' | 'macro'
  order: 1 | 2
  direction: 'up' | 'down' | 'ambiguous'
  magnitude: number
  path: string[]
  rationale: string
}

export interface Thesis {
  stance: 'bullish' | 'bearish' | 'contrarian' | 'neutral'
  instrument: string
  direction: 'long' | 'short' | 'flat'
  argument: string
  key_points: string[]
  invalidation: string[]
  strength: number
  produced_by: string
  reasoning_mode: 'llm' | 'heuristic'
  model?: string | null
}

export interface MarketCheck {
  instrument: string
  quote?: Quote | null
  move_since_event_pct?: number | null
  realized_vol_pct?: number | null
  zscore_move?: number | null
  priced_in?: number | null
  related: Record<string, number>
  notes: string[]
}

export type Decision = 'trade' | 'wait' | 'hedge' | 'alert' | 'reject'

export interface RiskDecision {
  approved: boolean
  action: Decision
  max_position_usd: number
  max_leverage: number
  max_loss_usd: number
  size_multiplier: number
  reasons: string[]
  checks: Record<string, unknown>
}

export interface TradeThesis {
  id: string
  run_id: string
  instrument: string
  direction: 'long' | 'short' | 'flat'
  expected_impact: string
  expected_move_pct?: number | null
  current_price?: number | null
  edge_estimate?: number | null
  confidence: number
  confidence_breakdown: Record<string, number>
  downside: string
  position_limit_usd: number
  decision: Decision
  headline: string
  risk: RiskDecision
}

export interface ExecutionRecord {
  id: string
  run_id: string
  venue: string
  mode: 'paper' | 'testnet' | 'production'
  instrument: string
  venue_symbol?: string | null
  side: 'buy' | 'sell'
  notional_usd: number
  leverage: number
  status: 'submitted' | 'filled' | 'rejected' | 'error' | 'skipped' | 'pending_review'
  venue_order_id?: string | null
  detail?: string | null
  ts: string
  request: Record<string, unknown>
  response: Record<string, unknown>
}

export interface OracleRun {
  id: string
  trigger: string
  focus: string
  started_at: string
  finished_at?: string | null
  status: 'running' | 'complete' | 'error'
  events: BEvent[]
  news: NewsItem[]
  observations: SatelliteObservation[]
  exposures: Exposure[]
  market: MarketCheck[]
  theses: Thesis[]
  decision?: TradeThesis | null
  execution?: ExecutionRecord | null
  graph: EvidenceGraph
  messages: AgentMessage[]
  errors: string[]
}

export interface OracleRunSummary {
  id: string
  focus: string
  started_at: string
  status: string
  decision?: { decision: Decision; instrument: string; confidence: number; direction?: 'long' | 'short' | 'flat'; expected_move_pct?: number | null } | null
}

export interface TrackedItem {
  id: string
  kind: 'asset' | 'instrument' | 'region' | 'commodity' | 'theme'
  ref: string
  label: string
  created_at: string
}

// --- Endpoint response envelopes -------------------------------------------------

export interface Health { ok: boolean; version: string; execution_mode: string }

export interface Registry {
  regions: Region[]
  assets: GeoAsset[]
  instruments: Instrument[]
  commodities: Record<string, { name: string; instruments: string[] }>
}

export type Errors = Record<string, string>

export interface QuotesResponse { quotes: Quote[]; errors: Errors }
export interface EventsResponse { events: BEvent[]; errors: Errors }
export interface NewsResponse { items: NewsItem[]; clusters: NewsCluster[]; errors: Errors }

export interface LadderTier {
  tier: string
  provider: string
  gsd_m: number | null
  status: string
  detail?: string | null
}

export interface OrbitalResponse {
  asset: GeoAsset
  scenes: ImageryScene[]
  observations: SatelliteObservation[]
  ladder: LadderTier[]
  errors: Errors
}

export interface AgentInfo {
  id: string
  name: string
  role: string
  address?: string | null
  transport: string
  status: string
  port?: number | null
  description?: string | null
}

export interface StreamEvent {
  type: 'stage' | 'message' | 'error' | 'done'
  run_id: string
  stage?: string
  text?: string
  message?: AgentMessage
}
