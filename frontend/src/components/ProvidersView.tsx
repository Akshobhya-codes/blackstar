import { api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import { ago } from '../lib/format'
import type { ProviderStatus } from '../types'
import { Empty, ErrorLine, Loading, Updated } from './common'

const ST: Record<string, string> = { ok: 'st-ok', degraded: 'st-warn', down: 'st-bad', unconfigured: 'st-bad', disabled: 'dim' }

export function ProvidersView() {
  const p = useAsync(() => api.providers(), [], 15000)
  const groups = new Map<string, ProviderStatus[]>()
  for (const x of p.data ?? []) groups.set(x.category, [...(groups.get(x.category) ?? []), x])
  return (
    <div>
      <div className="sec row"><span>Provider status</span><span className="grow" /><Updated at={p.updatedAt} loading={p.loading} onReload={p.reload} /></div>
      {p.error && <ErrorLine error={p.error} />}
      {!p.data && !p.error && <Loading what="providers" />}
      {p.data && p.data.length === 0 && <Empty>Backend reported no providers.</Empty>}
      {[...groups.entries()].map(([cat, xs]) => (
        <div key={cat}>
          <div className="sec">{cat}</div>
          <table className="t">
            <thead><tr><th>PROVIDER</th><th>STATE</th><th>DETAIL</th><th>NEEDS</th><th className="num">LAT</th><th>LAST OK</th></tr></thead>
            <tbody>
              {xs.map((x) => (
                <tr key={x.id}>
                  <td>{x.docs_url ? <a href={x.docs_url} target="_blank" rel="noreferrer">{x.name}</a> : x.name}<div className="tiny dim">{x.id}</div></td>
                  <td className={`nowrap ${ST[x.state] ?? ''}`}><b>{x.state.toUpperCase()}</b></td>
                  <td className="small">{x.detail ?? (x.last_error ? <span className="down">{x.last_error}</span> : '—')}</td>
                  <td className="tiny">{x.requires.length ? x.requires.join(', ') : <span className="dim">keyless</span>}</td>
                  <td className="num dim">{x.latency_ms == null ? '—' : `${x.latency_ms.toFixed(0)}ms`}</td>
                  <td className="dim nowrap">{x.last_success ? ago(x.last_success) + ' ago' : 'never'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  )
}
