import type { Exposure, OracleRun } from '../types'
import { fmtDateTime, pct01 } from '../lib/format'
import { Empty, Meter, Src, Tag } from './common'

const DIR: Record<string, { s: string; cls: string }> = {
  up: { s: '▲ UP', cls: 'up' }, down: { s: '▼ DOWN', cls: 'down' }, ambiguous: { s: '◆ AMBIG', cls: 'warn' },
}

function ExposureTable({ title, xs }: { title: string; xs: Exposure[] }) {
  return (
    <div>
      <div className="sec">{title} ({xs.length})</div>
      {xs.length === 0 && <Empty>None mapped.</Empty>}
      {xs.length > 0 && (
        <table className="t">
          <thead><tr><th>TARGET</th><th>DIR</th><th>MAG</th><th>CAUSAL PATH</th></tr></thead>
          <tbody>
            {xs.map((x, i) => (
              <tr key={x.target + i}>
                <td className="nowrap"><b>{x.target}</b><div className="tiny dim">{x.target_type}</div></td>
                <td className={`nowrap ${DIR[x.direction]?.cls}`}>{DIR[x.direction]?.s ?? x.direction}</td>
                <td className="nowrap"><Meter v={x.magnitude} /> <span className="tiny">{pct01(x.magnitude)}</span></td>
                <td>
                  <div className="chain">
                    {x.path.map((p, j) => (
                      <span key={j} style={{ display: 'contents' }}>
                        {j > 0 && <span className="a">→</span>}
                        <span className="n">{p}</span>
                      </span>
                    ))}
                  </div>
                  <div className="tiny dim" style={{ marginTop: 2 }}>{x.rationale}</div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}

export function ShockView({ run }: { run: OracleRun | null }) {
  if (!run) return <Empty>No Oracle run loaded. Run the Oracle on a tracked item to map how events propagate across infrastructure, supply chains, sectors and markets.</Empty>
  return (
    <div>
      <div className="sec">Triggering events ({run.events.length})</div>
      {run.events.length === 0 && <Empty>The run used no physical/official events.</Empty>}
      {run.events.length > 0 && (
        <table className="t">
          <tbody>
            {run.events.map((e) => (
              <tr key={e.id}>
                <td><Tag cls="acc">{e.category}</Tag></td>
                <td>{e.title}{e.area_desc && <div className="tiny dim">{e.area_desc}</div>}</td>
                <td><Meter v={e.severity} /></td>
                <td className="dim nowrap">{fmtDateTime(e.occurred_at)}</td>
                <td><Src s={e.source} compact /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ExposureTable title="First-order exposures" xs={run.exposures.filter((x) => x.order === 1)} />
      <ExposureTable title="Second-order exposures" xs={run.exposures.filter((x) => x.order === 2)} />
    </div>
  )
}
