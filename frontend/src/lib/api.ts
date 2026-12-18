import type {
  AgentInfo, EventsResponse, ExecutionRecord, Health, NewsResponse, OracleRun, OracleRunSummary,
  OrbitalResponse, PriceHistory, ProviderStatus, QuotesResponse, Registry, TrackedItem,
} from '../types'

export type ChatAction =
  | { type: 'track'; kind: TrackedItem['kind']; ref: string; label?: string }
  | { type: 'focus'; id: string }
  | { type: 'run' }
  | { type: 'view'; view: string }

const TOKEN = import.meta.env.VITE_API_TOKEN as string | undefined

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET' && TOKEN) headers['Authorization'] = `Bearer ${TOKEN}`
  let r: Response
  try {
    r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch (e) {
    throw new ApiError(0, `Backend unreachable (${(e as Error).message}). Is the API running on :8800?`)
  }
  if (!r.ok) {
    let detail = r.statusText
    try {
      const j = await r.json()
      detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j)
    } catch { /* non-JSON error body */ }
    throw new ApiError(r.status, `HTTP ${r.status}: ${detail}`)
  }
  if (r.status === 204) return undefined as T
  return r.json() as Promise<T>
}

const q = (params: Record<string, string | undefined>) => {
  const s = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v) s.set(k, v)
  const str = s.toString()
  return str ? `?${str}` : ''
}

export const api = {
  health: () => req<Health>('GET', '/api/health'),
  providers: () => req<ProviderStatus[]>('GET', '/api/providers'),
  registry: () => req<Registry>('GET', '/api/registry'),
  tracked: () => req<TrackedItem[]>('GET', '/api/tracked'),
  addTracked: (t: { kind: TrackedItem['kind']; ref: string; label: string }) =>
    req<TrackedItem>('POST', '/api/tracked', t),
  removeTracked: (id: string) => req<void>('DELETE', `/api/tracked/${encodeURIComponent(id)}`),
  quotes: (symbols: string[]) => req<QuotesResponse>('GET', `/api/quotes${q({ symbols: symbols.join(',') })}`),
  history: (symbol: string) => req<PriceHistory>('GET', `/api/history/${encodeURIComponent(symbol)}`),
  events: (focus?: string) => req<EventsResponse>('GET', `/api/events${q({ focus })}`),
  news: (focus?: string, query?: string) => req<NewsResponse>('GET', `/api/news${q({ focus, q: query })}`),
  orbital: (assetId: string) => req<OrbitalResponse>('GET', `/api/orbital/${encodeURIComponent(assetId)}`),
  runOracle: (focusId: string) => req<OracleRun>('POST', '/api/oracle/run', { focus_id: focusId }),
  runs: () => req<OracleRunSummary[]>('GET', '/api/oracle/runs'),
  run: (id: string) => req<OracleRun>('GET', `/api/oracle/runs/${encodeURIComponent(id)}`),
  agents: () => req<AgentInfo[]>('GET', '/api/agents'),
  executions: () => req<ExecutionRecord[]>('GET', '/api/executions'),
  chat: (b: { message: string; history: { role: string; content: string }[]; focus_id: string | null; run_id: string | null; view: string }) =>
    req<{ reply: string; actions: ChatAction[]; model?: string }>('POST', '/api/chat', b),
}
