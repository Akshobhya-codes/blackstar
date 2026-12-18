import type { BEvent, EventsResponse } from '../types'
import type { Async } from '../lib/hooks'
import { ago, fmtDateTime, pct01 } from '../lib/format'
import { Empty, ErrorLine, Loading, Meter, Panel, ProviderErrors, Src, Tag, Updated } from './common'

const CAT_CLS: Record<string, string> = {
  earthquake: 'down', hurricane: 'down', wildfire: 'down', flood: 'lnk', winter_storm: 'lnk', heat: 'acc',
  inventory_report: 'acc', satellite_observation: 'lnk',
}

export function EventsPanel(props: {
  events: Async<EventsResponse>
  scopeLabel: string
  selected: string | null
  onSelect: (e: BEvent) => void
}) {
  const d = props.events.data
  const sorted = d ? [...d.events].sort((a, b) => b.severity - a.severity || b.occurred_at.localeCompare(a.occurred_at)) : []
  return (
    <Panel title={`Physical & Official Events · ${props.scopeLabel}`} code="EVT"
      right={<Updated at={props.events.updatedAt} loading={props.events.loading} onReload={props.events.reload} />}>
      {props.events.error && <ErrorLine error={props.events.error} />}
      {!d && !props.events.error && <Loading what="events" />}
      {d && <ProviderErrors errors={d.errors} />}
      {d && sorted.length === 0 && <Empty>No live events from configured providers for this scope.</Empty>}
      {sorted.length > 0 && (
        <table className="t">
          <thead><tr><th>SEV</th><th>EVENT</th><th>WHERE</th><th>WHEN</th><th>SOURCE</th></tr></thead>
          <tbody>
            {sorted.map((e) => (
              <tr key={e.id} className={`click ${props.selected === e.id ? 'sel' : ''}`} onClick={() => props.onSelect(e)}>
                <td><Meter v={e.severity} cls={e.severity > 0.6 ? 'down' : undefined} /></td>
                <td className="clip" title={`${e.title}\n${e.summary ?? ''}`}>
                  <Tag cls={CAT_CLS[e.category]}>{e.category.replace('_', ' ')}</Tag> {e.title.replace(/ issued .*$/, '')}{e.area_desc ? <span className="dim"> · {e.area_desc}</span> : null}
                </td>
                <td className="small">{e.states.join(',') || (e.location ? `${e.location.lat.toFixed(2)},${e.location.lon.toFixed(2)}` : '—')}</td>
                <td className="nowrap dim" title={fmtDateTime(e.occurred_at)}>{ago(e.occurred_at)}</td>
                <td><Src s={e.source} compact /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {sorted.length > 0 && <div className="tiny dim pad">Severity is provider-derived and normalized 0–100% ({pct01(sorted[0].severity)} max in view).</div>}
    </Panel>
  )
}
