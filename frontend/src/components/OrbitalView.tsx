import { useEffect, useMemo, useState } from 'react'
import { api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import { fmtDate, fmtDateTime, fmtNum, pct01 } from '../lib/format'
import type { GeoAsset, ImageryScene, SatelliteObservation } from '../types'
import { Empty, ErrorLine, Loading, Meter, ModeBadge, ProviderErrors, Src, Tag, Updated } from './common'

// Previews are served downscaled; tank coordinates stay in full-resolution pixel space.
const PREVIEW_SCALE = 0.5

function SceneImage({ scene, obs, label }: { scene: ImageryScene; obs: SatelliteObservation | undefined; label: string }) {
  const [dims, setDims] = useState<{ w: number; h: number } | null>(null)
  const [err, setErr] = useState(false)
  useEffect(() => { setDims(null); setErr(false) }, [scene.image_url])
  if (!scene.image_url) {
    return <div className="img-frame"><Empty>No rendered image for this scene (provider did not return one).</Empty></div>
  }
  return (
    <div className="img-frame">
      {err ? (
        <div className="state err">IMAGE FAILED TO LOAD · {scene.image_url}</div>
      ) : (
        <img src={`${scene.image_url}${scene.image_url.includes('?') ? '&' : '?'}scale=${PREVIEW_SCALE}`} alt={`${scene.collection} ${scene.acquired_at}`}
          onLoad={(e) => setDims({ w: Math.round(e.currentTarget.naturalWidth / PREVIEW_SCALE), h: Math.round(e.currentTarget.naturalHeight / PREVIEW_SCALE) })}
          onError={() => setErr(true)} />
      )}
      {dims && obs && (
        <svg viewBox={`0 0 ${dims.w} ${dims.h}`} preserveAspectRatio="none">
          {obs.measurements.map((m) => (
            <g key={m.tank_id}>
              <circle cx={m.center_px[0]} cy={m.center_px[1]} r={m.radius_px}
                fill={m.measurable ? 'rgba(34,224,122,0.28)' : 'rgba(255,225,77,0.18)'}
                stroke={m.measurable ? '#22e07a' : '#ffe14d'} strokeWidth={Math.max(2, dims.w / 260)}
                strokeDasharray={m.measurable ? undefined : '3 2'}>
                <title>{`${m.tank_id} · Ø ${m.diameter_m} m · ${m.measurable ? `fill ${pct01(m.fill_fraction)} (inner ${m.inner_shadow_px}px / outer ${m.outer_shadow_px}px)` : `not measurable: ${m.reason ?? ''}`}`}</title>
              </circle>
              {m.measurable && m.fill_fraction != null && dims.w > 300 && (
                <text x={m.center_px[0]} y={m.center_px[1]} fill="#3ddc97" fontSize={Math.max(8, m.radius_px * 0.5)} textAnchor="middle" dominantBaseline="middle">
                  {Math.round(m.fill_fraction * 100)}
                </text>
              )}
            </g>
          ))}
        </svg>
      )}
      <div className="img-cap">
        <span className="acc">{label}</span>
        <span>{fmtDateTime(scene.acquired_at)}</span>
        <span>{scene.collection} · GSD {scene.gsd_m} m</span>
        <span><ModeBadge mode={scene.source.mode} /></span>
      </div>
    </div>
  )
}

function ObservationCard({ o }: { o: SatelliteObservation }) {
  const stCls = o.status === 'observed' ? 'up' : o.status === 'inconclusive' ? 'warn' : 'down'
  return (
    <div className="box">
      <div className="row wrap">
        <Tag cls={stCls}>{o.status}</Tag>
        <Tag cls="lnk">{o.method.replace(/_/g, ' ')}</Tag>
        <span className="dim small">obs {fmtDateTime(o.observed_at)}{o.compared_to ? ` vs ${fmtDateTime(o.compared_to)}` : ''}</span>
        <span className="grow" />
        <Src s={o.source} compact />
      </div>
      <div className="kv">
        <span>Tanks detected</span><span>{o.tanks_detected}</span>
        <span>Tanks measured</span><span>{o.tanks_measured}</span>
        <span>Est. fill</span><span>{pct01(o.est_fill_fraction, 1)}</span>
        <span>Est. fill change</span>
        <span className={o.est_fill_change == null ? 'dim' : o.est_fill_change < 0 ? 'down' : 'up'}>
          {o.est_fill_change == null ? '— (not estimable)' : `${(o.est_fill_change * 100).toFixed(1)} pp`}
        </span>
        <span>Est. Δ volume</span>
        <span>{o.est_volume_change_bbl == null ? '— (not estimable)' : `${fmtNum(o.est_volume_change_bbl, 0)} bbl`}</span>
        <span>Image quality</span><span><Meter v={o.image_quality} /> {pct01(o.image_quality)}</span>
        <span>Cloud cover</span><span>{o.cloud_cover == null ? '—' : `${o.cloud_cover.toFixed(1)}%`}</span>
        <span>Visibility</span><span>{o.visibility_note}</span>
        <span>Confidence</span><span><Meter v={o.confidence} cls="lnk" /> {pct01(o.confidence)}</span>
      </div>
      {o.caveats.length > 0 && (
        <ul className="ul small warn">{o.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>
      )}
      {o.evidence_urls.length > 0 && (
        <div className="small">{o.evidence_urls.map((u) => <div key={u}><a href={u} target="_blank" rel="noreferrer">{u}</a></div>)}</div>
      )}
    </div>
  )
}

export function OrbitalView({ asset }: { asset: GeoAsset | null }) {
  const orb = useAsync(() => api.orbital(asset!.id), [asset?.id], undefined, !!asset)
  const [a, setA] = useState<string | null>(null)
  const [b, setB] = useState<string | null>(null)
  const scenes = orb.data?.scenes ?? []
  useEffect(() => {
    setA(scenes[0]?.id ?? null)
    setB(scenes[1]?.id ?? null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orb.data])

  const obsFor = useMemo(() => {
    const m = new Map<string, SatelliteObservation>()
    const obs = orb.data?.observations ?? []
    for (const o of obs) for (const s of o.scene_ids) if (!m.has(s)) m.set(s, o)
    // NAIP mosaics carry their own id; their measurements are linked by acquisition time.
    for (const sc of orb.data?.scenes ?? []) {
      if (m.has(sc.id)) continue
      const o = obs.find((x) => x.observed_at === sc.acquired_at && x.measurements.length > 0)
      if (o) m.set(sc.id, o)
    }
    return m
  }, [orb.data])

  if (!asset) {
    return <Empty>Orbital workspace needs a physical asset in focus. Track an asset (e.g. Cushing Hub tank farms) or a commodity/region containing storage assets.</Empty>
  }
  const sa = scenes.find((s) => s.id === a)
  const sb = scenes.find((s) => s.id === b)
  const compareObs = orb.data?.observations.find((o) => sa && sb && o.scene_ids.includes(sa.id) && o.scene_ids.includes(sb.id))

  return (
    <div className="orb">
      <div className="orb-l">
        <div className="sec row">
          <span>{asset.name}</span><span className="grow" />
          <Updated at={orb.updatedAt} loading={orb.loading} onReload={orb.reload} />
        </div>
        <div className="kv">
          <span>Type</span><span>{asset.type}</span>
          <span>Location</span><span>{asset.location.lat.toFixed(4)}, {asset.location.lon.toFixed(4)} · {asset.state}</span>
          <span>BBox</span><span className="tiny">{asset.bbox?.map((x) => x.toFixed(3)).join(', ') ?? '—'}</span>
          <span>Capacity</span><span>{asset.capacity ?? '—'}</span>
          <span>Operator</span><span>{asset.operator ?? '—'}</span>
        </div>
        {orb.error && <ErrorLine error={orb.error} />}
        {!orb.data && !orb.error && <Loading what="imagery catalog" />}
        {orb.data && <ProviderErrors errors={orb.data.errors} />}
        {orb.data && orb.data.ladder.length > 0 && (
          <>
            <div className="sec">Resolution ladder</div>
            <table className="t ladder">
              <thead><tr><th>TIER</th><th>PROVIDER</th><th className="num">GSD</th><th>STATUS</th></tr></thead>
              <tbody>
                {orb.data.ladder.map((l) => (
                  <tr key={l.tier + l.provider} title={l.detail ?? ''}>
                    <td>{l.tier}</td><td>{l.provider}</td>
                    <td className="num">{l.gsd_m == null ? '—' : `${l.gsd_m} m`}</td>
                    <td className={/ok|avail|ready|live/i.test(l.status) ? 'up' : /unconf|down|unavail|error/i.test(l.status) ? 'down' : 'warn'}>{l.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        <div className="sec">Scenes · A = newer, B = compare</div>
        {orb.data && scenes.length === 0 && <Empty>No scenes returned for this asset's bounding box.</Empty>}
        {scenes.length > 0 && (
          <table className="t">
            <thead><tr><th>A</th><th>B</th><th>DATE</th><th className="num">GSD</th><th className="num">CLD</th><th className="num">SUN°</th></tr></thead>
            <tbody>
              {scenes.map((s) => (
                <tr key={s.id} className={s.id === a ? 'sel' : ''} title={`${s.id}\n${s.source.name}`}>
                  <td><input type="radio" checked={s.id === a} onChange={() => setA(s.id)} /></td>
                  <td><input type="radio" checked={s.id === b} onChange={() => setB(s.id)} /></td>
                  <td className="nowrap">{fmtDate(s.acquired_at)} <span className="tiny dim">{s.collection}</span></td>
                  <td className="num">{s.gsd_m}</td>
                  <td className="num">{s.cloud_cover == null ? '—' : s.cloud_cover.toFixed(0)}</td>
                  <td className="num">{s.sun_elevation_deg == null ? '—' : s.sun_elevation_deg.toFixed(0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="orb-r">
        {(sa || sb) && (
          <div className="img-pair">
            {sa && <SceneImage scene={sa} obs={obsFor.get(sa.id)} label="A" />}
            {sb && sb.id !== sa?.id && <SceneImage scene={sb} obs={obsFor.get(sb.id)} label="B" />}
          </div>
        )}
        {compareObs && <><div className="sec">A vs B comparison</div><ObservationCard o={compareObs} /></>}
        <div className="sec">Observations ({orb.data?.observations.length ?? 0})</div>
        {orb.data && orb.data.observations.length === 0 && (
          <Empty>No satellite observations computed yet for this asset. Observations appear only when imagery was actually analyzed.</Empty>
        )}
        {orb.data?.observations.filter((o) => o !== compareObs).map((o) => <ObservationCard key={o.id} o={o} />)}
        <div className="tiny dim pad">
          Overlay: green solid = tank measured via floating-roof shadow ratio (fill = 1 − inner/outer shadow); amber dashed = detected, not measurable.
          Inventory estimates are never shown as confirmed facts.
        </div>
      </div>
    </div>
  )
}
