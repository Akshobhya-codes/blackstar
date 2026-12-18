import { useMemo, useState } from 'react'
import type { OracleRunSummary, Registry, TrackedItem } from '../types'
import { ago } from '../lib/format'
import { Empty, ErrorLine, Loading, Panel } from './common'

type Kind = TrackedItem['kind']

export function TrackedPanel(props: {
  items: TrackedItem[] | null
  error: string | null
  registry: Registry | null
  focusId: string | null
  onFocus: (t: TrackedItem) => void
  onAdd: (t: { kind: Kind; ref: string; label: string }) => void
  onRemove: (id: string) => void
  runs?: OracleRunSummary[] | null
  running?: string | null
}) {
  const [kind, setKind] = useState<Kind>('asset')
  const [ref, setRef] = useState('')
  const [theme, setTheme] = useState('')

  const options = useMemo(() => {
    const r = props.registry
    if (!r) return []
    switch (kind) {
      case 'asset': return r.assets.map((a) => ({ ref: a.id, label: a.name, grp: a.type }))
      case 'instrument': return r.instruments.map((i) => ({ ref: i.symbol, label: `${i.symbol} — ${i.name}`, grp: i.asset_class }))
      case 'region': return r.regions.map((g) => ({ ref: g.id, label: g.name, grp: 'region' }))
      case 'commodity': return Object.entries(r.commodities).map(([id, c]) => ({ ref: id, label: c.name, grp: 'commodity' }))
      default: return []
    }
  }, [kind, props.registry])

  const submit = () => {
    if (kind === 'theme') {
      const t = theme.trim()
      if (t) props.onAdd({ kind, ref: t.toLowerCase(), label: t })
      setTheme('')
      return
    }
    const o = options.find((x) => x.ref === ref)
    if (o) props.onAdd({ kind, ref: o.ref, label: kind === 'instrument' ? o.ref : o.label })
    setRef('')
  }

  return (
    <Panel title="Tracked" code="TRK" right={<span className="dim tiny">{props.items?.length ?? 0} ITEMS</span>}>
      <div className="addf">
        <select value={kind} onChange={(e) => { setKind(e.target.value as Kind); setRef('') }}>
          <option value="asset">ASSET</option>
          <option value="instrument">INSTR</option>
          <option value="region">REGION</option>
          <option value="commodity">COMMOD</option>
          <option value="theme">THEME</option>
        </select>
        {kind === 'theme' ? (
          <input value={theme} placeholder="free-text theme…" onChange={(e) => setTheme(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && submit()} />
        ) : (
          <select value={ref} onChange={(e) => setRef(e.target.value)} disabled={!props.registry}>
            <option value="">{props.registry ? 'select…' : 'registry loading…'}</option>
            {options.map((o) => <option key={o.ref} value={o.ref}>{o.label}</option>)}
          </select>
        )}
        <button onClick={submit} disabled={kind === 'theme' ? !theme.trim() : !ref}>+ TRACK</button>
      </div>
      {props.error && <ErrorLine error={props.error} />}
      {!props.items && !props.error && <Loading what="tracked items" />}
      {props.items && props.items.length === 0 && (
        <Empty>Nothing tracked yet. Pick an asset, instrument, region, commodity or theme above — or type it in the command line.</Empty>
      )}
      {props.items?.map((t) => (
        <div key={t.id} className={`trk ${props.focusId === t.id ? 'on' : ''}`} onClick={() => props.onFocus(t)}>
          <span className="trk-k">{t.kind}</span>
          <span className="trk-l" title={t.ref}>{t.label}</span>
          <CallBadge run={props.runs?.find((r) => r.focus === t.id || r.focus === t.ref)} running={props.running === t.id} />
          <span className="trk-x" title="untrack" onClick={(e) => { e.stopPropagation(); props.onRemove(t.id) }}>✕</span>
        </div>
      ))}
    </Panel>
  )
}

function CallBadge({ run, running }: { run?: OracleRunSummary; running: boolean }) {
  if (running) return <span className="cb run"><span className="blink">●</span> RUN</span>
  const d = run?.decision
  if (!d) return <span className="cb none">—</span>
  const st = d.direction === 'long' ? 'BULL' : d.direction === 'short' ? 'BEAR' : 'FLAT'
  const cls = d.direction === 'long' ? 'up' : d.direction === 'short' ? 'down' : 'flat'
  return (
    <span className={`cb ${cls}`} title={`${d.decision.toUpperCase()} ${d.instrument} · conviction ${(d.confidence * 100).toFixed(0)}% · ${ago(run!.started_at)}`}>
      {st} {(d.confidence * 100).toFixed(0)}% <i>{d.decision.toUpperCase()}</i>
    </span>
  )
}
