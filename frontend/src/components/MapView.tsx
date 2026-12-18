import { useMemo, useRef, useState } from 'react'
import { geoAlbersUsa, geoPath } from 'd3-geo'
import { feature } from 'topojson-client'
import type { Feature, FeatureCollection, Geometry } from 'geojson'
import type { Topology, GeometryCollection } from 'topojson-specification'
import statesTopo from 'us-atlas/states-10m.json'
import type { BEvent, GeoAsset, Registry } from '../types'
import { ASSET_COLORS, STATE_NAME_TO_CODE } from '../lib/focus'
import { fmtDateTime, pct01 } from '../lib/format'

const W = 975
const H = 610

type StateFeature = Feature<Geometry, { name: string }>

const topo = statesTopo as unknown as Topology<{ states: GeometryCollection<{ name: string }> }>
const STATES = (feature(topo, topo.objects.states) as unknown as FeatureCollection<Geometry, { name: string }>).features as StateFeature[]

const projection = geoAlbersUsa().scale(1300).translate([W / 2, H / 2])
const pathGen = geoPath(projection)

interface Tip { x: number; y: number; lines: string[] }

export function MapView(props: {
  registry: Registry | null
  events: BEvent[] | null
  focusStates: string[]
  focusAssets: string[]
  onAsset: (a: GeoAsset) => void
  onEvent: (e: BEvent) => void
}) {
  const [tip, setTip] = useState<Tip | null>(null)
  const wrap = useRef<HTMLDivElement>(null)

  // Region risk: max event severity among events touching the region's states (derived from live events only).
  const stateRisk = useMemo(() => {
    const m = new Map<string, number>()
    for (const e of props.events ?? []) {
      for (const s of e.states) m.set(s, Math.max(m.get(s) ?? 0, e.severity))
    }
    return m
  }, [props.events])

  const focusSet = new Set(props.focusStates)
  const focusAssetSet = new Set(props.focusAssets)

  const show = (ev: React.MouseEvent, lines: string[]) => {
    const r = wrap.current?.getBoundingClientRect()
    if (!r) return
    setTip({ x: ev.clientX - r.left + 12, y: ev.clientY - r.top + 12, lines })
  }

  const statePaths = useMemo(() => STATES.map((f) => ({ f, d: pathGen(f) ?? '' })), [])

  return (
    <div className="map-wrap" ref={wrap}>
      <svg className="map-svg" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet" onMouseLeave={() => setTip(null)}>
        <g>
          {statePaths.map(({ f, d }) => {
            const code = STATE_NAME_TO_CODE[f.properties.name] ?? ''
            const risk = stateRisk.get(code) ?? 0
            const fill = risk > 0 ? `rgba(255, 92, 92, ${0.08 + risk * 0.45})` : undefined
            return (
              <path key={f.properties.name} d={d} className={`map-state ${focusSet.has(code) ? 'focus' : ''}`}
                style={fill ? { fill } : undefined}
                onMouseMove={(e) => show(e, [`${f.properties.name} (${code})`, risk > 0 ? `max live event severity ${pct01(risk)}` : 'no live events'])}
              />
            )
          })}
        </g>
        <g>
          {(props.events ?? []).filter((e) => e.location).map((e) => {
            const p = projection([e.location!.lon, e.location!.lat])
            if (!p) return null
            const r = 3 + e.severity * 10
            return (
              <circle key={e.id} cx={p[0]} cy={p[1]} r={r} className={`map-ev ${e.severity > 0.6 ? 'pulse' : ''}`}
                onClick={() => props.onEvent(e)}
                onMouseMove={(ev) => show(ev, [e.title, `${e.category} · severity ${pct01(e.severity)}`, `${e.source.name} · ${e.source.mode.toUpperCase()}`, fmtDateTime(e.occurred_at)])}
              />
            )
          })}
        </g>
        <g>
          {(props.registry?.assets ?? []).map((a) => {
            const p = projection([a.location.lon, a.location.lat])
            if (!p) return null
            const c = ASSET_COLORS[a.type] ?? '#ccc'
            const focused = focusAssetSet.has(a.id)
            const s = focused ? 6 : 3.5
            return (
              <g key={a.id} className="map-asset" onClick={() => props.onAsset(a)}
                onMouseMove={(ev) => show(ev, [a.name, `${a.type} · ${a.state} · ${a.region}`, a.capacity ?? '', a.operator ?? '', `commodities: ${a.commodities.join(', ')}`].filter(Boolean))}>
                {focused && <circle cx={p[0]} cy={p[1]} r={11} fill="none" stroke="#ff9f1c" strokeWidth={1} strokeDasharray="2 2" />}
                <rect x={p[0] - s / 2} y={p[1] - s / 2} width={s} height={s} fill={c} stroke="#000" strokeWidth={0.6}
                  transform={a.type === 'oil_storage' ? `rotate(45 ${p[0]} ${p[1]})` : undefined} />
              </g>
            )
          })}
        </g>
      </svg>
      {tip && (
        <div className="map-tip" style={{ left: tip.x, top: tip.y }}>
          {tip.lines.map((l, i) => <div key={i} className={i === 0 ? 'acc' : 'dim'}>{l}</div>)}
        </div>
      )}
      <div className="map-legend">
        {Object.entries(ASSET_COLORS).filter(([k]) => props.registry?.assets.some((a) => a.type === k)).map(([k, c]) => (
          <span key={k}><i style={{ background: c }} />{k.replace('_', ' ')}</span>
        ))}
        <span><i style={{ background: 'rgba(255,92,92,.5)', borderRadius: '50%' }} />live event (size = severity)</span>
        <span><i style={{ background: 'rgba(255,92,92,.3)' }} />state shading = max live event severity</span>
        <span className="dim">registry: {props.registry?.assets[0]?.source.name ?? '—'}</span>
      </div>
    </div>
  )
}
