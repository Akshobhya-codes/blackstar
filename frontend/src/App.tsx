import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from './lib/api'
import { useAsync, useNow } from './lib/hooks'
import { scopeOf } from './lib/focus'
import type { AgentMessage, BEvent, GeoAsset, OracleRun, StreamEvent, TrackedItem } from './types'
import { CommandLine, type Target, type View } from './components/CommandLine'
import { TickerRibbon } from './components/TickerRibbon'
import { TrackedPanel } from './components/TrackedPanel'
import { WatchPanel } from './components/WatchPanel'
import { MapPanel } from './components/MapPanel'
import { NewsPanel } from './components/NewsPanel'
import { EventsPanel } from './components/EventsPanel'
import { OrbitalView } from './components/OrbitalView'
import { ShockView } from './components/ShockView'
import { AgentDesk } from './components/AgentDesk'
import { AuditTrail } from './components/AuditTrail'
import { ProvidersView } from './components/ProvidersView'
import { ExecutionsView } from './components/ExecutionsView'
import { ChartView } from './components/ChartView'
import { HelpView } from './components/HelpView'
import { OraclePanel } from './components/OraclePanel'
import { TradeThesisPanel } from './components/TradeThesisPanel'
import { Dossier } from './components/Dossier'
import { ChatBox } from './components/ChatBox'
import type { ChatAction } from './lib/api'

// Default ribbon symbols when nothing is tracked (configuration, not data — quotes still come from the API).
const DEFAULT_WATCH = ['CL', 'BZ', 'NG', 'RB', 'BTC', 'ETH', 'XLE', 'USO', 'SPY', 'GC', 'UUP', 'VIX']
const TABS: View[] = ['DOSS', 'MAP', 'ORB', 'SHOCK', 'AUD', 'AGT', 'CHART', 'EXEC', 'PROV', 'HELP']

export default function App() {
  const now = useNow(1000)
  const health = useAsync(() => api.health(), [], 30000)
  const providers = useAsync(() => api.providers(), [], 30000)
  const registry = useAsync(() => api.registry(), [])
  const tracked = useAsync(() => api.tracked(), [])
  const runsList = useAsync(() => api.runs(), [], 60000)

  const [focusId, setFocusId] = useState<string | null>(() => localStorage.getItem('bs.focus'))
  const [view, setView] = useState<View>('DOSS')
  const [pulse, setPulse] = useState<string>('')
  const autoRan = useRef<Set<string>>(new Set())
  const [symbol, setSymbol] = useState<string | null>(null)
  const [selEvent, setSelEvent] = useState<string | null>(null)
  const [run, setRun] = useState<OracleRun | null>(null)
  const [running, setRunning] = useState(false)
  const [runError, setRunError] = useState<string | null>(null)
  const [stages, setStages] = useState<StreamEvent[]>([])
  const [live, setLive] = useState<AgentMessage[]>([])
  const [mutErr, setMutErr] = useState<string | null>(null)
  const [streamUp, setStreamUp] = useState(false)
  const runningRef = useRef(false)
  const runIdRef = useRef<string | null>(null)

  const focus: TrackedItem | null = useMemo(
    () => tracked.data?.find((t) => t.id === focusId) ?? null,
    [tracked.data, focusId],
  )
  useEffect(() => { if (focusId) localStorage.setItem('bs.focus', focusId) }, [focusId])
  // Never open on an empty screen: focus the first tracked item.
  useEffect(() => {
    if (tracked.data?.length && !tracked.data.some((t) => t.id === focusId)) setFocusId(tracked.data[0].id)
  }, [tracked.data, focusId])

  const scope = useMemo(() => scopeOf(focus, registry.data), [focus, registry.data])
  // Satellite view always has something to show: the focus's own tank site, else Cushing (US crude hub) as reference.
  const cushing = useMemo(() => registry.data?.assets.find((a) => a.id === 'cushing_ok') ?? null, [registry.data])
  const satAsset = scope.orbitalAsset ?? cushing
  const satIsReference = !scope.orbitalAsset && !!cushing
  const instSet = useMemo(() => new Set(registry.data?.instruments.map((i) => i.symbol) ?? []), [registry.data])

  const events = useAsync(() => api.events(focus?.id), [focus?.id ?? 'all'], 120000)
  const allEvents = useAsync(() => api.events(), ['all'], 120000)
  const news = useAsync(
    () => api.news(focus?.id, focus?.kind === 'theme' ? focus.ref : undefined),
    [focus?.id ?? 'all'], 300000,
  )

  const trackedSymbols = useMemo(
    () => (tracked.data ?? []).filter((t) => t.kind === 'instrument').map((t) => t.ref),
    [tracked.data],
  )
  const ribbon = useMemo(() => {
    const s = Array.from(new Set([...trackedSymbols, ...scope.instruments]))
    const base = Array.from(new Set([...s, ...DEFAULT_WATCH]))
    return base.filter((x) => !instSet.size || instSet.has(x))
  }, [trackedSymbols, scope.instruments, instSet])
  const watchSymbols = scope.instruments.length ? scope.instruments : ribbon

  useEffect(() => {
    if (!symbol || !watchSymbols.includes(symbol)) setSymbol(watchSymbols[0] ?? null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [watchSymbols.join(',')])

  // --- live pipeline stream (SSE)
  useEffect(() => {
    const es = new EventSource('/api/stream')
    es.onopen = () => setStreamUp(true)
    es.onerror = () => setStreamUp(false)
    es.onmessage = (m) => {
      let ev: StreamEvent
      try { ev = JSON.parse(m.data) } catch { return }
      const txt = ev.type === 'message' && ev.message ? `${ev.message.sender} → ${ev.message.recipient}: ${ev.message.summary}` : ev.text
      if (txt) setPulse(`${new Date().toISOString().slice(11, 19)}Z ${ev.stage ? `[${ev.stage}] ` : ''}${txt}`.slice(0, 220))
      const mine = runningRef.current ? (!runIdRef.current || ev.run_id === runIdRef.current) : ev.run_id === runIdRef.current
      if (!mine) return
      if (runningRef.current && !runIdRef.current && ev.run_id) runIdRef.current = ev.run_id
      setStages((s) => [...s.slice(-200), ev])
      if (ev.type === 'message' && ev.message) setLive((l) => [...l.slice(-300), ev.message!])
    }
    return () => es.close()
  }, [])

  // --- when focus changes, load the latest stored run for that focus (if any)
  useEffect(() => {
    if (running) return
    setRunError(null)
    if (!focus) { setRun(null); return }
    const latest = runsList.data?.find((r) => r.focus === focus.id || r.focus === focus.ref)
    if (!latest) { setRun(null); setStages([]); return }
    if (run?.id === latest.id) return
    api.run(latest.id).then((r) => { setRun(r); runIdRef.current = r.id; setStages([]) }).catch((e: Error) => setRunError(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus?.id, runsList.data])

  const runOracle = useCallback(async (f?: TrackedItem | null) => {
    const target = f ?? focus
    if (!target || runningRef.current) return
    runningRef.current = true
    runIdRef.current = null
    setRunning(true)
    setRunError(null)
    setStages([{ type: 'stage', run_id: '', stage: 'client', text: `POST /api/oracle/run focus=${target.id} (${target.label})` }])
    setLive([])
    try {
      const r = await api.runOracle(target.id)
      runIdRef.current = r.id
      setRun(r)
      runsList.reload()
    } catch (e) {
      setRunError((e as Error).message)
    } finally {
      runningRef.current = false
      setRunning(false)
    }
  }, [focus, runsList])

  // Opening an item with no fresh analysis (< 30 min) starts one automatically, so the dossier fills live.
  useEffect(() => {
    if (!focus || !runsList.data || runningRef.current || autoRan.current.has(focus.id)) return
    const latest = runsList.data.find((r) => r.focus === focus.id || r.focus === focus.ref)
    const fresh = latest && Date.now() - new Date(latest.started_at).getTime() < 30 * 60 * 1000
    autoRan.current.add(focus.id)
    if (!fresh) runOracle(focus)
  }, [focus, runsList.data, runOracle])

  const ensureTracked = useCallback(async (t: Target): Promise<TrackedItem | null> => {
    setMutErr(null)
    const existing = tracked.data?.find((x) => x.kind === t.kind && x.ref === t.ref)
    if (existing) return existing
    try {
      const created = await api.addTracked({ kind: t.kind, ref: t.ref, label: t.label })
      tracked.reload()
      return created
    } catch (e) {
      setMutErr((e as Error).message)
      return null
    }
  }, [tracked])

  const onTarget = useCallback(async (t: Target, then?: string) => {
    const item = await ensureTracked(t)
    if (!item) return
    setFocusId(item.id)
    if (then === 'ORCL') runOracle(item)
    else if (then === 'ORB') setView('ORB')
    else if (then === 'CHART') { if (t.kind === 'instrument') setSymbol(t.ref); setView('CHART') }
    else if (then === 'SHOCK' || then === 'AUD' || then === 'AGT') setView(then as View)
    else setView('DOSS')
  }, [ensureTracked, runOracle, registry.data])

  const onFunction = (code: string, arg?: string) => {
    if (code === 'ORCL') { runOracle(); return }
    if (code === 'NEWS') { document.getElementById('panel-news')?.scrollIntoView({ behavior: 'smooth' }); return }
    if (code === 'TRACK' && arg) { onTarget({ kind: 'theme', ref: arg.toLowerCase(), label: arg }); return }
    if ((TABS as string[]).includes(code)) setView(code as View)
  }

  const onChatActions = async (acts: ChatAction[]) => {
    let target: TrackedItem | null = null
    for (const a of acts) {
      if (a.type === 'track') {
        target = await ensureTracked({ kind: a.kind, ref: a.ref, label: a.label ?? a.ref })
        if (target) { setFocusId(target.id); setView('DOSS') }
      } else if (a.type === 'focus') { setFocusId(a.id); setView('DOSS') }
      else if (a.type === 'view' && (TABS as string[]).includes(a.view)) setView(a.view as View)
      else if (a.type === 'run') runOracle(target ?? focus)
    }
  }

  const onAsset = (a: GeoAsset) => onTarget({ kind: 'asset', ref: a.id, label: a.name })
  const onEvent = (e: BEvent) => setSelEvent(e.id)

  const removeTracked = async (id: string) => {
    setMutErr(null)
    try {
      await api.removeTracked(id)
      if (focusId === id) { setFocusId(null); localStorage.removeItem('bs.focus') }
      tracked.reload()
    } catch (e) { setMutErr((e as Error).message) }
  }

  const scopeLabel = focus ? focus.label : 'NATIONAL'
  const pCounts = useMemo(() => {
    const c: Record<string, number> = {}
    for (const p of providers.data ?? []) c[p.state] = (c[p.state] ?? 0) + 1
    return c
  }, [providers.data])
  const execMode = health.data?.execution_mode ?? '—'
  const mapEvents = focus ? events.data?.events ?? null : allEvents.data?.events ?? null

  return (
    <div className="app">
      <div className="brand">
        <span className="logo">
          <svg width="14" height="14" viewBox="0 0 32 32"><path d="M2 30h8v-8h8v-8h8V2h4v28H2z" fill="#ff9f1c" /></svg>
          BLACKSTAR
        </span>
        <span className="logo-sub">EARTH→MARKET</span>
        <CommandLine registry={registry.data} onTarget={onTarget} onFunction={onFunction} />
        <span className="brand-r">
          <span className={`pill ${execMode}`} title="execution mode reported by backend">EXEC {String(execMode).toUpperCase()}</span>
          <span className="clock">{now.toISOString().slice(0, 19).replace('T', ' ')}Z</span>
        </span>
      </div>

      <TickerRibbon symbols={ribbon} onPick={(s) => { setSymbol(s); setView('CHART') }} />

      <div className={`grid ${view === 'DOSS' ? 'doss-mode' : ''}`}>
        <div className="col">
          <TrackedPanel items={tracked.data} error={tracked.error ?? mutErr} registry={registry.data} focusId={focusId}
            onFocus={(t) => { setFocusId(t.id); setView('DOSS') }} runs={runsList.data} running={running ? focus?.id ?? null : null} onAdd={(t) => onTarget(t)} onRemove={removeTracked} />
          <WatchPanel symbols={watchSymbols} title={`Watch · ${scopeLabel}`} registry={registry.data} selected={symbol}
            onSelect={(s) => { setSymbol(s); setView('CHART') }} />
        </div>

        <div className="col">
          <section className="panel" style={{ flex: '1.7 1 0' }}>
            <div className="tabs">
              {TABS.map((t, i) => <button key={t} className={view === t ? 'on' : ''} onClick={() => setView(t)}><span className="n">{i + 1})</span>{t}</button>)}
              <span style={{ flex: 1, background: 'var(--bg2)' }} />
              <span className="pad tiny acc" style={{ background: 'var(--bg2)' }}>FOCUS · {scopeLabel.toUpperCase()}</span>
            </div>
            <div className="ws-b">
              {registry.error && <div className="state err">REGISTRY · {registry.error}</div>}
              {view === 'DOSS' && (
                <Dossier focus={focus} run={run && focus && (run.focus === focus.id || run.focus === focus.ref) ? run : null} running={running} stages={stages} live={live} news={news}
                  events={events.data?.events ?? null} orbitalAsset={satAsset} satReference={satIsReference} symbol={symbol} onRun={() => runOracle()} />
              )}
              {view === 'MAP' && (
                <MapPanel registry={registry.data} events={mapEvents} focusStates={scope.states} focusAssets={scope.assets}
                  onAsset={onAsset} onEvent={onEvent} />
              )}
              {view === 'ORB' && <OrbitalView asset={satAsset} />}
              {view === 'SHOCK' && <ShockView run={run} />}
              {view === 'AUD' && <AuditTrail run={run} />}
              {view === 'AGT' && <AgentDesk run={run} live={live} />}
              {view === 'CHART' && <ChartView symbol={symbol} />}
              {view === 'EXEC' && <ExecutionsView refreshKey={run?.id ?? ''} />}
              {view === 'PROV' && <ProvidersView />}
              {view === 'HELP' && <HelpView />}
            </div>
          </section>
          {view !== 'DOSS' && <div style={{ flex: '1 1 0', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 1, minHeight: 0 }}>
            <EventsPanel events={events} scopeLabel={scopeLabel} selected={selEvent} onSelect={onEvent} />
            <NewsPanel news={news} scopeLabel={scopeLabel} />
          </div>}
        </div>

        {view !== 'DOSS' && <div className="col">
          <div style={{ flex: '1.6 1 0', minHeight: 0, display: 'flex' }}>
            <OraclePanel focus={focus} run={run} running={running} runError={runError} stages={stages}
              runs={runsList.data} onRun={() => runOracle()}
              onLoadRun={(id) => api.run(id).then((r) => { setRun(r); runIdRef.current = r.id; setStages([]) }).catch((e: Error) => setRunError(e.message))} />
          </div>
          <div style={{ flex: '1 1 0', minHeight: 0, display: 'flex' }}>
            <TradeThesisPanel run={run} />
          </div>
        </div>}
      </div>

      <div className="status">
        <span className={health.data?.ok ? 'up' : 'down'}>
          API {health.data?.ok ? `OK v${health.data.version}` : health.error ? 'UNREACHABLE' : '…'}
        </span>
        <span className={streamUp ? 'up' : 'warn'}>STREAM {streamUp ? 'CONNECTED' : 'DISCONNECTED'}</span>
        <span onClick={() => setView('PROV')} style={{ cursor: 'pointer' }}>
          PROVIDERS <span className="up">{pCounts.ok ?? 0} OK</span> · <span className="warn">{pCounts.degraded ?? 0} DEGR</span> ·{' '}
          <span className="down">{(pCounts.down ?? 0)} DOWN</span> · <span className="down">{pCounts.unconfigured ?? 0} UNCONF</span>
        </span>
        <span>FOCUS {focus ? `${focus.kind.toUpperCase()}:${focus.ref}` : 'NONE'}</span>
        <span className="grow" />
        <span className="dim">TYPE HELP &lt;GO&gt; FOR FUNCTIONS</span>
      </div>
      <ChatBox focusId={focusId} runId={run && focus && (run.focus === focus.id || run.focus === focus.ref) ? run.id : null} view={view} onActions={onChatActions} />
      <div className="fbar">
        {TABS.map((t, i) => <button key={t} onClick={() => setView(t)}>F{i + 1} {t}</button>)}
        <button onClick={() => runOracle()} disabled={!focus || running}>▶ ORCL</button>
        <span className={`live ${running ? '' : 'dim'}`}>{running ? <span className="blink">● </span> : '○ '}{pulse || 'LIVE FEED · waiting for agent activity'}</span>
      </div>
    </div>
  )
}
