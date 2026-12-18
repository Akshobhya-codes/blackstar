import { useMemo, useRef, useState } from 'react'
import type { Registry, TrackedItem } from '../types'

export type View = 'DOSS' | 'MAP' | 'ORB' | 'SHOCK' | 'AUD' | 'AGT' | 'PROV' | 'EXEC' | 'CHART' | 'HELP'

export const FUNCTIONS: { code: string; view?: View; desc: string }[] = [
  { code: 'DOSS', view: 'DOSS', desc: 'Dossier: the call, sources, satellite, market, agents for the focus' },
  { code: 'MAP', view: 'MAP', desc: 'National map: infrastructure, events, regional risk' },
  { code: 'ORB', view: 'ORB', desc: 'Orbital intelligence workspace for focused asset' },
  { code: 'SHOCK', view: 'SHOCK', desc: 'Shock propagation: event → infrastructure → markets' },
  { code: 'AUD', view: 'AUD', desc: 'Audit trail / evidence graph of current Oracle run' },
  { code: 'AGT', view: 'AGT', desc: 'Agent desk: agents, messages, delegated work' },
  { code: 'PROV', view: 'PROV', desc: 'Provider status: configured / down / missing keys' },
  { code: 'EXEC', view: 'EXEC', desc: 'Execution log (paper / testnet), manual review' },
  { code: 'CHART', view: 'CHART', desc: 'Price history for focused instrument' },
  { code: 'NEWS', desc: 'Focus news intelligence feed' },
  { code: 'ORCL', desc: 'Run Oracle pipeline on current focus' },
  { code: 'TRACK', desc: 'TRACK <text> — track a free-text theme' },
  { code: 'HELP', view: 'HELP', desc: 'List functions' },
]

export interface Target {
  kind: TrackedItem['kind']
  ref: string
  label: string
}

interface Suggestion {
  key: string
  kind: string
  label: string
  apply: () => void
}

export function CommandLine(props: {
  registry: Registry | null
  onTarget: (t: Target, then?: string) => void
  onFunction: (code: string, arg?: string) => void
}) {
  const [val, setVal] = useState('')
  const [open, setOpen] = useState(false)
  const [sel, setSel] = useState(0)
  const inp = useRef<HTMLInputElement>(null)

  const targets: (Target & { key: string })[] = useMemo(() => {
    const r = props.registry
    if (!r) return []
    return [
      ...r.assets.map((a) => ({ key: a.id.toUpperCase(), kind: 'asset' as const, ref: a.id, label: a.name })),
      ...r.instruments.map((i) => ({ key: i.symbol, kind: 'instrument' as const, ref: i.symbol, label: `${i.symbol} · ${i.name}` })),
      ...r.regions.map((g) => ({ key: g.id.toUpperCase(), kind: 'region' as const, ref: g.id, label: g.name })),
      ...Object.entries(r.commodities).map(([id, c]) => ({ key: id.toUpperCase(), kind: 'commodity' as const, ref: id, label: c.name })),
    ]
  }, [props.registry])

  const parse = (raw: string) => {
    const s = raw.replace(/<GO>/gi, '').trim().toUpperCase()
    const parts = s.split(/\s+/).filter(Boolean)
    return parts
  }

  const execute = (raw: string) => {
    const parts = parse(raw)
    if (!parts.length) return
    const fn = FUNCTIONS.find((f) => f.code === parts[0])
    if (fn) {
      props.onFunction(fn.code, parts.slice(1).join(' ') || undefined)
      reset()
      return
    }
    // "<TARGET> [FUNC]" e.g. "CUSHING_OK ORCL", "CL CHART"
    const last = parts[parts.length - 1]
    const trailingFn = FUNCTIONS.find((f) => f.code === last && parts.length > 1)
    const head = trailingFn ? parts.slice(0, -1).join(' ') : parts.join(' ')
    const t =
      targets.find((x) => x.key === head) ??
      targets.find((x) => x.key.startsWith(head.replace(/\s+/g, '_'))) ??
      targets.find((x) => x.label.toUpperCase().includes(head))
    if (t) {
      props.onTarget(t, trailingFn?.code)
    } else {
      props.onTarget({ kind: 'theme', ref: head.toLowerCase(), label: head }, trailingFn?.code)
    }
    reset()
  }

  const reset = () => {
    setVal('')
    setOpen(false)
    setSel(0)
  }

  const suggestions: Suggestion[] = useMemo(() => {
    const s = parse(val).join(' ')
    if (!s) return FUNCTIONS.map((f) => ({ key: f.code, kind: 'function', label: f.desc, apply: () => execute(f.code) }))
    const fnHits = FUNCTIONS.filter((f) => f.code.startsWith(s)).map((f) => ({
      key: f.code, kind: 'function', label: f.desc, apply: () => execute(f.code),
    }))
    const tHits = targets
      .filter((t) => t.key.includes(s.replace(/\s+/g, '_')) || t.label.toUpperCase().includes(s))
      .slice(0, 12)
      .map((t) => ({ key: t.key, kind: t.kind, label: t.label, apply: () => { props.onTarget(t); reset() } }))
    return [...fnHits, ...tHits]
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [val, targets])

  return (
    <div className="cmd">
      <span className="cmd-prompt">&gt;</span>
      <input
        ref={inp}
        value={val}
        spellCheck={false}
        placeholder="TYPE A TARGET OR FUNCTION · e.g. CUSHING_OK <GO>  ·  CL ORCL  ·  NEWS  ·  HELP"
        onChange={(e) => { setVal(e.target.value); setOpen(true); setSel(0) }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { setSel((x) => Math.min(x + 1, suggestions.length - 1)); e.preventDefault() }
          else if (e.key === 'ArrowUp') { setSel((x) => Math.max(x - 1, 0)); e.preventDefault() }
          else if (e.key === 'Escape') { reset(); inp.current?.blur() }
          else if (e.key === 'Tab' && suggestions[sel]) { setVal(suggestions[sel].key + ' '); e.preventDefault() }
          else if (e.key === 'Enter') {
            if (open && val.trim() && suggestions[sel] && !/\s/.test(val.trim()) && !/<GO>/i.test(val)) suggestions[sel].apply()
            else execute(val)
          }
        }}
      />
      {open && suggestions.length > 0 && (
        <div className="cmd-ac">
          {suggestions.map((s, i) => (
            <div key={s.kind + s.key} className={i === sel ? 'on' : ''} onMouseDown={s.apply}>
              <span className="k">{s.kind}</span>
              <span className="acc" style={{ minWidth: 150 }}>{s.key}</span>
              <span className="dim">{s.label}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
