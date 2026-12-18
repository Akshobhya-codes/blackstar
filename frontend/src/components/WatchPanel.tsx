import { api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import { fmtNum, fmtPct, fmtPrice, fmtTime, signClass } from '../lib/format'
import type { Registry } from '../types'
import { Empty, ErrorLine, Loading, ModeBadge, Panel, Updated } from './common'

export function WatchPanel(props: {
  symbols: string[]
  title: string
  registry: Registry | null
  selected: string | null
  onSelect: (s: string) => void
}) {
  const q = useAsync(() => api.quotes(props.symbols), [props.symbols.join(',')], 15000, props.symbols.length > 0)
  const name = (s: string) => props.registry?.instruments.find((i) => i.symbol === s)?.name ?? ''
  return (
    <Panel title={props.title} code="WCH" right={<Updated at={q.updatedAt} loading={q.loading} onReload={q.reload} />}>
      {!props.symbols.length && <Empty>No instruments in scope. Track an instrument or an asset/commodity.</Empty>}
      {q.error && <ErrorLine error={q.error} />}
      {props.symbols.length > 0 && !q.data && !q.error && <Loading what="quotes" />}
      {q.data && (
        <table className="t">
          <thead>
            <tr><th>SYM</th><th className="num">LAST</th><th className="num">1D</th><th>SRC</th><th className="num">AS OF</th></tr>
          </thead>
          <tbody>
            {props.symbols.map((s) => {
              const x = q.data!.quotes.find((y) => y.symbol === s)
              const err = q.data!.errors[s]
              return (
                <tr key={s} className={`click ${props.selected === s ? 'sel' : ''}`} onClick={() => props.onSelect(s)}
                  title={x ? `${name(s)}\n${x.source.name}\nH ${fmtPrice(x.high)} L ${fmtPrice(x.low)} V ${fmtNum(x.volume, 0)}` : `${name(s)}\n${err ?? 'no quote'}`}>
                  <td><b>{s}</b></td>
                  {x ? (
                    <>
                      <td className="num">{fmtPrice(x.price)}</td>
                      <td className={`num ${signClass(x.change_pct_1d)}`}>{fmtPct(x.change_pct_1d)}</td>
                      <td className="nowrap"><ModeBadge mode={x.source.mode} /> <span className="dim tiny">{x.source.provider}</span></td>
                      <td className="num dim">{fmtTime(x.as_of)}</td>
                    </>
                  ) : (
                    <td colSpan={4} className="dimmer tiny" title={err ?? ''}>no live feed (needs market-data key)</td>
                  )}
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </Panel>
  )
}
