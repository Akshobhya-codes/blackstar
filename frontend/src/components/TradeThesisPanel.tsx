import type { OracleRun } from '../types'
import { fmtDateTime, fmtNum, fmtPct, fmtPrice, pct01 } from '../lib/format'
import { Empty, Meter, Panel, Tag } from './common'

export function TradeThesisPanel({ run }: { run: OracleRun | null }) {
  const d = run?.decision
  const ex = run?.execution
  return (
    <Panel title="Trade Thesis" code="THS" right={d ? <span className={`decision ${d.decision}`}>{d.decision.toUpperCase()}</span> : null}>
      {!d && <Empty>No thesis yet. A trade thesis is produced only at the end of an Oracle run.</Empty>}
      {d && (
        <>
          <div className="kv">
            <span>Instrument</span><span><b>{d.instrument}</b> · {d.direction.toUpperCase()}</span>
            <span>Expected impact</span><span>{d.expected_impact}</span>
            <span>Expected move</span><span>{fmtPct(d.expected_move_pct)}</span>
            <span>Current price</span><span>{fmtPrice(d.current_price)}</span>
            <span>Edge estimate</span><span className={d.edge_estimate == null ? 'dim' : d.edge_estimate > 0 ? 'up' : 'down'}>{d.edge_estimate == null ? '— (not estimable)' : fmtPct(d.edge_estimate)}</span>
            <span>Confidence</span><span><Meter v={d.confidence} cls="lnk" /> {pct01(d.confidence)}</span>
            <span>Downside</span><span>{d.downside}</span>
            <span>Position limit</span><span>${fmtNum(d.position_limit_usd, 0)}</span>
          </div>
          {Object.keys(d.confidence_breakdown).length > 0 && (
            <>
              <div className="sec">Confidence breakdown</div>
              <div className="bd">
                {Object.entries(d.confidence_breakdown).map(([k, v]) => (
                  <span key={k} style={{ display: 'contents' }}>
                    <span className="dim">{k.replace(/_/g, ' ')}</span>
                    <Meter v={v} cls="lnk" />
                    <span className="num">{pct01(v)}</span>
                  </span>
                ))}
              </div>
            </>
          )}
          <div className="sec">Execution</div>
          {!ex && <Empty>No order. Execution happens only after Risk Guardian approval (paper/testnet).</Empty>}
          {ex && (
            <div className="kv">
              <span>Venue</span><span>{ex.venue} <Tag cls={ex.mode === 'testnet' ? 'lnk' : ex.mode === 'production' ? 'down' : 'acc'}>{ex.mode}</Tag></span>
              <span>Order</span><span className={ex.side === 'buy' ? 'up' : 'down'}>{ex.side.toUpperCase()} ${fmtNum(ex.notional_usd)} @ {ex.leverage.toFixed(1)}x {ex.venue_symbol ?? ex.instrument}</span>
              <span>Status</span><span className={ex.status === 'error' || ex.status === 'rejected' ? 'down' : 'warn'}>{ex.status}</span>
              <span>Venue order id</span><span>{ex.venue_order_id ?? '—'}</span>
              <span>Detail</span><span className="small">{ex.detail ?? '—'}</span>
              <span>Time</span><span>{fmtDateTime(ex.ts)}</span>
            </div>
          )}
        </>
      )}
    </Panel>
  )
}
