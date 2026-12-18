import { api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import { fmtDate, fmtPct, fmtPrice, signClass } from '../lib/format'
import { Empty, ErrorLine, Loading, Src, Updated } from './common'

export function ChartView({ symbol }: { symbol: string | null }) {
  const h = useAsync(() => api.history(symbol!), [symbol], 60000, !!symbol)
  if (!symbol) return <Empty>Select an instrument in the watchlist to chart its history.</Empty>
  const bars = h.data?.bars ?? []
  const W = 900, H = 260, P = 34
  let body = null
  if (h.data && bars.length >= 2) {
    const cs = bars.map((b) => b.c)
    const lo = Math.min(...bars.map((b) => b.l)), hi = Math.max(...bars.map((b) => b.h))
    const x = (i: number) => P + (i / (bars.length - 1)) * (W - P - 8)
    const y = (v: number) => 8 + (1 - (v - lo) / (hi - lo || 1)) * (H - 28)
    const line = cs.map((c, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(c).toFixed(1)}`).join('')
    const area = `${line}L${x(bars.length - 1)},${H - 20}L${x(0)},${H - 20}Z`
    const chg = (cs[cs.length - 1] / cs[0] - 1) * 100
    const ticks = [lo, (lo + hi) / 2, hi]
    body = (
      <>
        <div className="row pad">
          <b className="acc">{symbol}</b>
          <span>{fmtPrice(cs[cs.length - 1])}</span>
          <span className={signClass(chg)}>{fmtPct(chg)} over {bars.length} bars</span>
          <span className="dim">{fmtDate(bars[0].t)} → {fmtDate(bars[bars.length - 1].t)} · {h.data.interval}</span>
          <span className="grow" />
          <Src s={h.data.source} />
        </div>
        <svg className="spark" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" style={{ height: 260 }}>
          {ticks.map((t, i) => (
            <g key={i}>
              <line x1={P} x2={W - 8} y1={y(t)} y2={y(t)} />
              <text x={2} y={y(t) + 3}>{fmtPrice(t)}</text>
            </g>
          ))}
          <path className="a" d={area} />
          <path className="l" d={line} />
        </svg>
      </>
    )
  }
  return (
    <div>
      <div className="sec row"><span>History · {symbol}</span><span className="grow" /><Updated at={h.updatedAt} loading={h.loading} onReload={h.reload} /></div>
      {h.error && <ErrorLine error={h.error} />}
      {!h.data && !h.error && <Loading what={`${symbol} history`} />}
      {h.data && bars.length < 2 && <Empty>Provider returned fewer than 2 bars.</Empty>}
      {body}
    </div>
  )
}
