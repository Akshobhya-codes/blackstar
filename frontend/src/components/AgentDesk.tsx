import { api } from '../lib/api'
import { useAsync } from '../lib/hooks'
import { fmtTime, shortAddr } from '../lib/format'
import type { AgentMessage, OracleRun } from '../types'
import { Empty, ErrorLine, Loading, Tag, Updated } from './common'

const TRANSPORT_CLS: Record<string, string> = { uagents: 'up', in_process: 'warn', marketplace: 'lnk', http: '' }

export function AgentDesk({ run, live }: { run: OracleRun | null; live: AgentMessage[] }) {
  const agents = useAsync(() => api.agents(), [], 20000)
  const seen = new Set<string>()
  const msgs = [...(run?.messages ?? []), ...live].filter((m) => {
    if (seen.has(m.id)) return false
    seen.add(m.id)
    return true
  })
  msgs.sort((a, b) => a.ts.localeCompare(b.ts))
  return (
    <div>
      <div className="sec row"><span>Agents</span><span className="grow" /><Updated at={agents.updatedAt} loading={agents.loading} onReload={agents.reload} /></div>
      {agents.error && <ErrorLine error={agents.error} />}
      {!agents.data && !agents.error && <Loading what="agents" />}
      {agents.data && agents.data.length === 0 && <Empty>No agents registered with the backend.</Empty>}
      {agents.data && agents.data.length > 0 && (
        <table className="t">
          <thead><tr><th>AGENT</th><th>ROLE</th><th>ADDRESS</th><th>TRANSPORT</th><th>STATUS</th></tr></thead>
          <tbody>
            {agents.data.map((a) => (
              <tr key={a.id} title={a.description ?? ''}>
                <td><b className="lnk">{a.name}</b><div className="tiny dim">{a.id}{a.port ? ` · :${a.port}` : ''}</div></td>
                <td className="small">{a.role}</td>
                <td className="tiny" title={a.address ?? ''}>{shortAddr(a.address)}</td>
                <td><Tag cls={TRANSPORT_CLS[a.transport]}>{a.transport}</Tag></td>
                <td className={/ok|online|running|ready/i.test(a.status) ? 'st-ok' : /down|error|offline/i.test(a.status) ? 'st-bad' : 'st-warn'}>{a.status}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="sec">Messages {run ? `· run ${run.id}` : ''} ({msgs.length})</div>
      {msgs.length === 0 && <Empty>No agent messages yet. Run the Oracle to see delegated work, returned evidence and errors.</Empty>}
      {msgs.length > 0 && (
        <table className="t">
          <thead><tr><th>TIME</th><th>FROM → TO</th><th>KIND</th><th>VIA</th><th>SUMMARY</th><th className="num">MS</th></tr></thead>
          <tbody>
            {msgs.map((m) => (
              <tr key={m.id} title={JSON.stringify(m.payload, null, 1).slice(0, 1500)}>
                <td className="dim nowrap">{fmtTime(m.ts)}</td>
                <td className="nowrap"><span className="lnk">{m.sender}</span> <span className="dim">→</span> <span className="lnk">{m.recipient}</span>
                  {m.agent_address && <div className="tiny dim">{shortAddr(m.agent_address)}</div>}</td>
                <td className={m.kind === 'error' ? 'down' : m.kind === 'response' ? 'up' : 'dim'}>{m.kind}</td>
                <td><Tag cls={TRANSPORT_CLS[m.transport]}>{m.transport}</Tag></td>
                <td className={m.kind === 'error' ? 'down small' : 'small'}>{m.summary}</td>
                <td className="num dim">{m.duration_ms == null ? '—' : m.duration_ms.toFixed(0)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <div className="tiny dim pad">VIA: uagents = real Fetch.ai uAgent message · in_process = local fallback (agent not reachable) · marketplace = purchased external agent/skill.</div>
    </div>
  )
}
