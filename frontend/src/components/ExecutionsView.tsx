import { api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import { fmtDateTime, fmtNum } from '../lib/format'
import { Empty, ErrorLine, Loading, Tag, Updated } from './common'

export function ExecutionsView({ refreshKey }: { refreshKey: string }) {
  const ex = useAsync(() => api.executions(), [refreshKey], 20000)
  return (
    <div>
      <div className="sec row"><span>Execution log</span><span className="grow" /><Updated at={ex.updatedAt} loading={ex.loading} onReload={ex.reload} /></div>
      {ex.error && <ErrorLine error={ex.error} />}
      {!ex.data && !ex.error && <Loading what="executions" />}
      {ex.data && ex.data.length === 0 && <Empty>No execution records. Orders are only submitted after Risk Guardian approval, in paper or testnet mode.</Empty>}
      {ex.data && ex.data.length > 0 && (
        <table className="t">
          <thead><tr><th>TIME</th><th>VENUE</th><th>MODE</th><th>INSTR</th><th>SIDE</th><th className="num">NOTIONAL</th><th className="num">LEV</th><th>STATUS</th><th>ORDER / DETAIL</th></tr></thead>
          <tbody>
            {ex.data.map((e) => (
              <tr key={e.id} title={`request: ${JSON.stringify(e.request)}\nresponse: ${JSON.stringify(e.response)}`.slice(0, 2000)}>
                <td className="dim nowrap">{fmtDateTime(e.ts)}</td>
                <td>{e.venue}</td>
                <td><Tag cls={e.mode === 'production' ? 'down' : e.mode === 'testnet' ? 'lnk' : 'acc'}>{e.mode}</Tag></td>
                <td><b>{e.instrument}</b>{e.venue_symbol && <div className="tiny dim">{e.venue_symbol}</div>}</td>
                <td className={e.side === 'buy' ? 'up' : 'down'}>{e.side.toUpperCase()}</td>
                <td className="num">${fmtNum(e.notional_usd)}</td>
                <td className="num">{e.leverage.toFixed(1)}x</td>
                <td className={e.status === 'filled' || e.status === 'submitted' ? 'up' : e.status === 'error' || e.status === 'rejected' ? 'down' : 'warn'}>{e.status}</td>
                <td className="small">{e.venue_order_id && <div className="lnk">{e.venue_order_id}</div>}{e.detail}<div className="tiny dim">run {e.run_id}</div></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
