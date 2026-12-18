import type { OracleRun, OracleRunSummary, StreamEvent, TrackedItem } from '../types'
import { fmtDateTime, fmtPct, fmtTime, pct01 } from '../lib/format'
import { Empty, ErrorLine, Meter, Panel, Tag } from './common'

const STANCE_CLS: Record<string, string> = { bullish: 'up', bearish: 'down', contrarian: 'warn', neutral: 'dim' }

export function OraclePanel(props: {
  focus: TrackedItem | null
  run: OracleRun | null
  running: boolean
  runError: string | null
  stages: StreamEvent[]
  runs: OracleRunSummary[] | null
  onRun: () => void
  onLoadRun: (id: string) => void
}) {
  const { run } = props
  const risk = run?.decision?.risk
  const riskThesis = run?.theses
  return (
    <Panel
      title="Oracle Decision"
      code="ORCL"
      right={
        <>
          {props.runs && props.runs.length > 0 && (
            <select value={run?.id ?? ''} onChange={(e) => e.target.value && props.onLoadRun(e.target.value)} style={{ maxWidth: 170, fontSize: 10, padding: 0 }}>
              <option value="">runs ({props.runs.length})…</option>
              {props.runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {fmtTime(r.started_at)} {r.focus} {r.decision ? `· ${r.decision.decision.toUpperCase()} ${r.decision.instrument}` : `· ${r.status}`}
                </option>
              ))}
            </select>
          )}
          <button className="primary" disabled={!props.focus || props.running} onClick={props.onRun}
            title={props.focus ? `Run full pipeline on ${props.focus.label}` : 'Track and select an item first'}>
            {props.running ? 'RUNNING…' : '▶ RUN ORACLE'}
          </button>
        </>
      }
    >
      {!props.focus && <Empty>Select a tracked item, then RUN ORACLE: detect → corroborate → map exposure → bull/bear/contrarian → price check → Risk Guardian → decision.</Empty>}
      {props.runError && <ErrorLine error={props.runError} />}
      {props.stages.length > 0 && (
        <div className="stages">
          {props.stages.map((s, i) => (
            <div className="stage" key={i}>
              <span className="st-t">{s.type === 'message' && s.message ? fmtTime(s.message.ts) : ''}</span>
              <span className={s.type === 'error' ? 'down' : s.type === 'done' ? 'up' : s.type === 'stage' ? 'acc' : 'dim'}>
                {s.stage ? `[${s.stage}] ` : ''}{s.text ?? s.message?.summary ?? s.type}
              </span>
            </div>
          ))}
        </div>
      )}
      {props.focus && !run && !props.running && !props.runError && <Empty>No run loaded for this focus yet.</Empty>}
      {run && (
        <>
          <div className="row pad">
            {run.decision ? <span className={`decision ${run.decision.decision}`}>{run.decision.decision.toUpperCase()}</span> : <Tag>NO DECISION</Tag>}
            {run.decision && <b>{run.decision.direction.toUpperCase()} {run.decision.instrument}</b>}
            <span className="grow" />
            <span className="tiny dim">run {run.id} · {fmtDateTime(run.finished_at ?? run.started_at)} · {run.status}</span>
          </div>
          {run.decision && <div className="headline">{run.decision.headline}</div>}
          {run.errors.length > 0 && (
            <div className="perrs">{run.errors.map((e, i) => <div className="perr" key={i}><span className="perr-k">PIPELINE</span><span className="perr-v">{e}</span></div>)}</div>
          )}
          <div className="sec">Theses ({riskThesis?.length ?? 0})</div>
          {run.theses.length === 0 && <Empty>No theses produced.</Empty>}
          {run.theses.map((t, i) => (
            <div key={i} className={`thesis ${t.stance}`}>
              <div className="thesis-h">
                <b className={STANCE_CLS[t.stance]}>{t.stance}</b>
                <span>{t.direction} {t.instrument}</span>
                <Meter v={t.strength} cls={STANCE_CLS[t.stance]} />
                <span className="tiny dim">{pct01(t.strength)}</span>
                <span className="grow" />
                <Tag cls={t.reasoning_mode === 'llm' ? 'lnk' : 'acc'}>{t.reasoning_mode}{t.model ? `:${t.model}` : ''}</Tag>
                <span className="tiny lnk">{t.produced_by}</span>
              </div>
              <p className="small">{t.argument}</p>
              {t.key_points.length > 0 && <ul className="ul small">{t.key_points.map((k, j) => <li key={j}>{k}</li>)}</ul>}
              {t.invalidation.length > 0 && (
                <div className="tiny dim">INVALIDATES IF: {t.invalidation.join(' · ')}</div>
              )}
            </div>
          ))}
          <div className="sec">Risk Guardian</div>
          {!risk && <Empty>Risk Guardian produced no decision.</Empty>}
          {risk && (
            <div className="box">
              <div className="row">
                <span className={`decision ${risk.action}`}>{risk.approved ? 'APPROVED' : 'BLOCKED'}</span>
                <span>action <b>{risk.action.toUpperCase()}</b></span>
                <span className="dim">size × {risk.size_multiplier.toFixed(2)}</span>
              </div>
              <div className="kv">
                <span>Max position</span><span>${risk.max_position_usd.toFixed(0)}</span>
                <span>Max leverage</span><span>{risk.max_leverage.toFixed(1)}x</span>
                <span>Max loss</span><span>${risk.max_loss_usd.toFixed(0)}</span>
              </div>
              <ul className="ul small">{risk.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
              {Object.keys(risk.checks).length > 0 && (
                <table className="t">
                  <tbody>
                    {Object.entries(risk.checks).map(([k, v]) => (
                      <tr key={k}><td className="dim tiny">{k}</td><td className="tiny">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</td></tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
          {run.market.length > 0 && (
            <>
              <div className="sec">Market check · is it priced in?</div>
              <table className="t">
                <thead><tr><th>INSTR</th><th className="num">LAST</th><th className="num">SINCE EVT</th><th className="num">Z</th><th>PRICED IN</th></tr></thead>
                <tbody>
                  {run.market.map((m) => (
                    <tr key={m.instrument} title={m.notes.join('\n')}>
                      <td><b>{m.instrument}</b>{m.quote && <div className="tiny dim">{m.quote.source.provider} · {m.quote.source.mode}</div>}</td>
                      <td className="num">{m.quote ? m.quote.price.toFixed(2) : <span className="down tiny">no quote</span>}</td>
                      <td className="num">{fmtPct(m.move_since_event_pct)}</td>
                      <td className="num">{m.zscore_move == null ? '—' : m.zscore_move.toFixed(2)}</td>
                      <td><Meter v={m.priced_in} /> <span className="tiny">{pct01(m.priced_in)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </>
      )}
    </Panel>
  )
}
