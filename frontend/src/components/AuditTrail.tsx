import type { EvidenceKind, OracleRun } from '../types'
import { fmtDateTime, pct01 } from '../lib/format'
import { Empty, Src, Tag } from './common'

// Canonical order of the evidence chain: physical observation → … → decision → execution.
const ORDER: EvidenceKind[] = [
  'physical_observation', 'satellite_observation', 'official_release', 'news', 'infrastructure', 'implication',
  'market', 'thesis_bull', 'thesis_bear', 'thesis_contrarian', 'disagreement', 'confidence', 'risk', 'decision',
  'execution',
]

export function AuditTrail({ run }: { run: OracleRun | null }) {
  if (!run) return <Empty>No Oracle run loaded. The audit trail shows exactly which sources and agents produced every conclusion.</Empty>
  const nodes = [...run.graph.nodes].sort(
    (a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind) || a.ts.localeCompare(b.ts),
  )
  const byId = new Map(nodes.map((n) => [n.id, n]))
  const inEdges = (id: string) => run.graph.edges.filter((e) => e.dst === id)
  return (
    <div>
      <div className="sec row">
        <span>Run {run.id}</span><span className="grow" />
        <span className="dim">{run.trigger} · focus {run.focus} · {fmtDateTime(run.started_at)} → {fmtDateTime(run.finished_at)} · {run.status.toUpperCase()}</span>
      </div>
      {run.errors.length > 0 && (
        <div className="perrs">{run.errors.map((e, i) => <div className="perr" key={i}><span className="perr-k">RUN ERROR</span><span className="perr-v">{e}</span></div>)}</div>
      )}
      <div className="pad tiny dim">{nodes.length} evidence nodes · {run.graph.edges.length} edges</div>
      {nodes.length === 0 && <Empty>Evidence graph is empty for this run.</Empty>}
      {nodes.map((n) => (
        <div key={n.id} className={`ev-node k-${n.kind}`}>
          <div className="row wrap">
            <span className="ev-kind">{n.kind.replace(/_/g, ' ')}</span>
            <b>{n.label}</b>
            {n.confidence != null && <Tag cls="lnk">conf {pct01(n.confidence)}</Tag>}
            <span className="grow" />
            <span className="tiny dim">by <span className="lnk">{n.produced_by}</span> · {fmtDateTime(n.ts)}</span>
          </div>
          {n.detail && <div className="small" style={{ margin: '2px 0' }}>{n.detail}</div>}
          {n.sources.length > 0 && (
            <div className="row wrap">{n.sources.map((s, i) => <Src key={i} s={s} />)}</div>
          )}
          {inEdges(n.id).length > 0 && (
            <div className="ev-edges">
              {inEdges(n.id).map((e, i) => (
                <span key={i}>{i > 0 && ' · '}<span className="acc">{e.relation}</span> ← {byId.get(e.src)?.label ?? e.src}</span>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}
