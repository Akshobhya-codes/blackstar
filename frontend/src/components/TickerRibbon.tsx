import { api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import { fmtPct, fmtPrice, signClass } from '../lib/format'

export function TickerRibbon({ symbols, onPick }: { symbols: string[]; onPick: (s: string) => void }) {
  const q = useAsync(() => api.quotes(symbols), [symbols.join(',')], 15000, symbols.length > 0)
  if (!symbols.length) return <div className="ticker"><span className="tk-na pad">NO SYMBOLS ON WATCH</span></div>
  if (!q.data) {
    return (
      <div className="ticker">
        <span className={q.error ? 'down pad' : 'warn pad'}>
          {q.error ? `TICKER · ${q.error}` : 'TICKER · LOADING QUOTES…'}
        </span>
      </div>
    )
  }
  const bySym = new Map(q.data.quotes.map((x) => [x.symbol, x]))
  const items = symbols.map((s) => {
    const x = bySym.get(s)
    if (!x) {
      return (
        <span className="tk" key={s} title={q.data!.errors[s] ?? 'no quote returned'} onClick={() => onPick(s)}>
          <span className="tk-s">{s}</span>
          <span className="tk-na">N/A</span>
        </span>
      )
    }
    return (
      <span
        className="tk"
        key={s}
        onClick={() => onPick(s)}
        title={`${x.source.name}\nas of ${x.as_of}\nmode ${x.source.mode}`}
      >
        <span className="tk-s">{s}</span>
        <span className="num">{fmtPrice(x.price)}</span>
        <span className={signClass(x.change_pct_1d)}>{fmtPct(x.change_pct_1d)}</span>
        <span className="tk-m">{x.source.provider.toUpperCase()}·{x.source.mode.toUpperCase()}</span>
      </span>
    )
  })
  return (
    <div className="ticker">
      <div className="ticker-track">
        {items}
        {items.map((el, i) => <span key={`dup-${i}`}>{el}</span>)}
      </div>
    </div>
  )
}
