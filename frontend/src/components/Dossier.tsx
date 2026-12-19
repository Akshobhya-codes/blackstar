import { useMemo, useState } from 'react'
import type { AgentMessage, BEvent, GeoAsset, NewsResponse, OracleRun, StreamEvent, TrackedItem } from '../types'
import type { Async } from '../lib/hooks'
import { ago, fmtPct, fmtPrice, fmtTime, pct01 } from '../lib/format'
import { Empty, Meter, ModeBadge, Src, Tag } from './common'
import { OrbitalView } from './OrbitalView'
import { ChartView } from './ChartView'

/**
 * The tracked-item dossier: everything Blackstar knows about one focus, in one screen.
 * 1 CALL (what to do, by how much) · 2 SOURCES · 3 SATELLITE · 4 MARKET · 5 AGENTS · 6 CAUSAL CHAIN
 * Every number shown comes from the Oracle run or a live endpoint; nothing is invented client-side.
 */
export function Dossier(props: {
  focus: TrackedItem | null
  run: OracleRun | null
  running: boolean
  stages: StreamEvent[]
  live: AgentMessage[]
  news: Async<NewsResponse>
  events: BEvent[] | null
  orbitalAsset: GeoAsset | null
  satReference?: boolean
  symbol: string | null
  onRun: () => void
}) {
  const { focus, run } = props
  const [srcTab, setSrcTab] = useState<'all' | 'news' | 'physical' | 'market' | 'agents'>('all')
  if (!focus) {
    return (
      <div className="doss-empty">
        <div className="big acc">SELECT A TRACKED ITEM</div>
        <div className="dim">Pick anything on the left (or type it in the command line, e.g. <b className="warn">CUSHING &lt;GO&gt;</b>, <b className="warn">BTC &lt;GO&gt;</b>, <b className="warn">GULF COAST &lt;GO&gt;</b>).</div>
        <div className="dim">The dossier shows the call, every source, satellite imagery, market reaction and the live agent desk.</div>
      </div>
    )
  }
  const d = run?.decision
  const bull = run?.theses.find((t) => t.stance === 'bullish')
  const bear = run?.theses.find((t) => t.stance === 'bearish')
  const con = run?.theses.find((t) => t.stance === 'contrarian')
  const split = bull && bear && bull.strength + bear.strength > 0 ? bull.strength / (bull.strength + bear.strength) : null
  const stance = d ? (d.direction === 'long' ? 'BULLISH' : d.direction === 'short' ? 'BEARISH' : 'NEUTRAL') : null
  const stanceCls = stance === 'BULLISH' ? 'up' : stance === 'BEARISH' ? 'down' : 'warn'
  const instrument = d?.instrument ?? props.symbol
  const mk = run?.market.find((m) => m.instrument === instrument)

  return (
    <div className="doss">
      {/* ---------------- header strip ---------------- */}
      <div className="doss-h">
        <span className="doss-name">{focus.label.toUpperCase()}</span>
        <span className="tag acc">{focus.kind}</span>
        {instrument && <span className="doss-px"><b>{instrument}</b> {mk?.quote ? <>{fmtPrice(mk.quote.price)} <span className={(mk.quote.change_pct_1d ?? 0) >= 0 ? 'up' : 'down'}>{fmtPct(mk.quote.change_pct_1d)}</span> <ModeBadge mode={mk.quote.source.mode} /></> : <span className="dim">—</span>}</span>}
        <span className="grow" />
        {run && <span className="tiny dim">LAST RUN {fmtTime(run.finished_at ?? run.started_at)} · {ago(run.finished_at ?? run.started_at)}</span>}
        <button className="primary" disabled={props.running} onClick={props.onRun}>{props.running ? <>RUNNING<span className="blink">_</span></> : '▶ RUN ANALYSIS <GO>'}</button>
      </div>

      <div className="plain">{plainEnglish(focus, run, props.running, stance, split)}</div>
      <div className="doss-g">
        {/* ---------------- 1 CALL ---------------- */}
        <section className="dp dp-call">
          <header><span className="fk">1</span> THE CALL <span className="hint">what our AI team would do, and how sure it is</span></header>
          {!d && !props.running && <Empty>No analysis yet for this item. Press <b className="warn">RUN ANALYSIS</b>; the agents will build the call live.</Empty>}
          {!d && props.running && <div className="pad warn">Agents working… watch section 5 for live messages.<span className="blink">_</span></div>}
          {d && (
            <>
              <div className="call-row">
                <div className={`call-stance ${stanceCls}`}>{stance}</div>
                <div className="call-metrics">
                  <div><span className="lbl" title="TRADE = act now · WAIT = promising but not confirmed · REJECT = no edge">ADVICE</span><span className={`decision ${d.decision}`}>{d.decision.toUpperCase()}</span></div>
                  <div><span className="lbl" title="Combined score from source quality, corroboration, freshness, agreement and market check">HOW SURE</span><b className="lnk">{pct01(d.confidence)}</b></div>
                  <div><span className="lbl" title="Model estimate: exposure strength × recent volatility">LIKELY MOVE · 5 DAYS</span><b className={stanceCls}>{d.expected_move_pct == null ? 'n/a' : `${d.direction === 'short' ? '−' : d.direction === 'long' ? '+' : '±'}${d.expected_move_pct.toFixed(2)}%`}</b></div>
                  <div><span className="lbl" title="Part of the expected move the market has NOT already reacted to">ROOM LEFT TO RUN</span><b>{d.edge_estimate == null ? 'n/a' : `${d.edge_estimate.toFixed(2)}%`}</b></div>
                  <div><span className="lbl" title="Max position the Risk Guardian allows (paper/testnet only)">MAX BET</span><b>${d.position_limit_usd.toFixed(0)}</b>{d.risk.approved && <span className="dim"> @ {d.risk.max_leverage.toFixed(1)}x</span>}</div>
                </div>
              </div>
              {split != null && (
                <div className="split">
                  <span className="up">BULL {pct01(split)}</span>
                  <span className="split-bar"><i className="b" style={{ width: `${split * 100}%` }} /><i className="s" style={{ width: `${(1 - split) * 100}%` }} /></span>
                  <span className="down">BEAR {pct01(1 - split)}</span>
                  {con && <span className="warn tiny">· CONTRARIAN {pct01(con.strength)}</span>}
                </div>
              )}
              <div className="call-what">{whatToDo(d)}</div>
              <div className="headline">{d.headline}</div>
              <div className="theses3">
                {[bull, bear, con].filter(Boolean).map((t) => (
                  <div key={t!.stance} className={`thesis ${t!.stance}`}>
                    <div className="thesis-h"><b className={t!.stance === 'bullish' ? 'up' : t!.stance === 'bearish' ? 'down' : 'warn'}>{t!.stance}</b><Meter v={t!.strength} cls={t!.stance === 'bullish' ? 'up' : t!.stance === 'bearish' ? 'down' : ''} /><span className="tiny">{pct01(t!.strength)}</span><span className="grow" /><Tag cls="lnk">{t!.reasoning_mode}</Tag></div>
                    <p className="small">{t!.argument}</p>
                    {t!.invalidation.length > 0 && <div className="tiny dim">INVALIDATES IF: {t!.invalidation.join(' · ')}</div>}
                  </div>
                ))}
              </div>
              <div className="sec">Risk Guardian</div>
              <ul className="ul small pad">{d.risk.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
            </>
          )}
        </section>

        {/* ---------------- 3 SATELLITE ---------------- */}
        <section className="dp dp-sat">
          <header><span className="fk">3</span> SATELLITE <span className="hint">{props.satReference
            ? `reference view: ${props.orbitalAsset?.name} (America's main oil storage hub); this item has no tank site of its own`
            : `aerial photos of ${props.orbitalAsset?.name}: green rings = tanks we measured, number = % full`}</span></header>
          {props.orbitalAsset ? <div className="dp-scroll"><OrbitalView asset={props.orbitalAsset} /></div> : (
            run?.observations.length ? <ObsList run={run} /> : <Empty>No satellite site available.</Empty>
          )}
        </section>

        {/* ---------------- 2 SOURCES ---------------- */}
        <section className="dp dp-src">
          <header>
            <span className="fk">2</span> SOURCES <span className="hint">every fact we used, with a link</span>
            <span className="grow" />
            {(['all', 'news', 'physical', 'market', 'agents'] as const).map((k) => (
              <button key={k} className={`mini ${srcTab === k ? 'acc' : ''}`} onClick={() => setSrcTab(k)}>{k}</button>
            ))}
          </header>
          <div className="dp-scroll"><SourceTable tab={srcTab} run={run} news={props.news.data} events={props.events} /></div>
        </section>

        {/* ---------------- 4 MARKET ---------------- */}
        <section className="dp dp-mkt">
          <header><span className="fk">4</span> MARKET · {instrument ?? '—'} <span className="hint">has the price already moved on this news?</span></header>
          <div className="dp-scroll">
            <div className="dchart"><ChartView symbol={instrument ?? null} /></div>
            {run && run.market.length > 0 && (
              <table className="t">
                <thead><tr><th>INSTR</th><th className="num">LAST</th><th className="num">1D</th><th className="num">SINCE EVT</th><th className="num">Z</th><th>PRICED IN</th></tr></thead>
                <tbody>
                  {run.market.map((m) => (
                    <tr key={m.instrument} title={m.notes.join('\n')}>
                      <td><b className="acc">{m.instrument}</b></td>
                      <td className="num">{m.quote ? fmtPrice(m.quote.price) : <span className="dim">n/a</span>}</td>
                      <td className={`num ${(m.quote?.change_pct_1d ?? 0) >= 0 ? 'up' : 'down'}`}>{fmtPct(m.quote?.change_pct_1d)}</td>
                      <td className="num">{fmtPct(m.move_since_event_pct)}</td>
                      <td className="num">{m.zscore_move == null ? '—' : m.zscore_move.toFixed(2)}</td>
                      <td><Meter v={m.priced_in} /> <span className="tiny">{pct01(m.priced_in)}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </section>

        {/* ---------------- 5 AGENTS ---------------- */}
        <section className="dp dp-agt">
          <header><span className="fk">5</span> AI TEAM · LIVE <span className="hint">our 8 agents (+ bought ones) talking to each other</span> {props.running && <span className="blink up">●</span>}</header>
          <div className="dp-scroll"><AgentFeed run={run} live={props.live} stages={props.stages} running={props.running} /></div>
        </section>

        {/* ---------------- 6 CHAIN ---------------- */}
        <section className="dp dp-chain">
          <header><span className="fk">6</span> WHY IT MATTERS <span className="hint">event → what it hits → which price moves (▲ up / ▼ down)</span></header>
          <div className="dp-scroll">
            {!run?.exposures.length && <Empty>No mapped exposures yet.</Empty>}
            {uniqPaths(run?.exposures ?? []).slice(0, 12).map((x, i) => (
              <div key={i} className="chain-row">
                <span className={x.direction === 'up' ? 'up' : x.direction === 'down' ? 'down' : 'warn'}>{x.direction === 'up' ? '▲' : x.direction === 'down' ? '▼' : '◆'}</span>
                <span className="chain">{x.path.map((p, j) => <span key={j} style={{ display: 'contents' }}>{j > 0 && <span className="a">→</span>}<span className="n">{p}</span></span>)}</span>
                <Meter v={x.magnitude} /> <span className="tiny dim">o{x.order}</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  )
}

function plainEnglish(focus: TrackedItem, run: OracleRun | null, running: boolean, stance: string | null, split: number | null): string {
  if (running) return `🛰  Our AI agents are analysing ${focus.label} right now: scanning disasters & weather, reading the news, checking satellite photos and prices. Results appear below as they arrive.`
  if (!run?.decision) return `Nothing analysed yet for ${focus.label}. Press RUN ANALYSIS (or ask the assistant at the bottom right) and the agents will build a view in about a minute.`
  const d = run.decision
  const tanks = run.observations.find((o) => o.status === 'observed')
  const bits = [`${run.news.length} news stories`, `${run.events.length} real-world events`]
  if (tanks) bits.push(`satellite photos of ${tanks.tanks_measured} oil tanks`)
  const lean = stance === 'BULLISH' ? 'price is more likely to go UP' : stance === 'BEARISH' ? 'price is more likely to go DOWN' : 'there is no clear direction'
  const advice = { trade: 'so it would place a small, capped trade (paper money)', wait: "so the advice is to WAIT for more confirmation", hedge: 'so the advice is to HEDGE', alert: 'so it raises an ALERT to watch', reject: 'so the advice is to STAY OUT for now' }[d.decision]
  return `In plain English: after checking ${bits.join(', ')}, the agents think the ${d.instrument} ${lean}` +
    `${split != null ? ` (${Math.round(split * 100)}% of the argument weight is bullish vs ${Math.round((1 - split) * 100)}% bearish)` : ''}` +
    `. They're ${Math.round(d.confidence * 100)}% sure, ${advice}.`
}

function uniqPaths(xs: OracleRun['exposures']) {
  const seen = new Set<string>()
  return xs.filter((x) => { const k = x.path.join('>'); if (seen.has(k)) return false; seen.add(k); return true })
}

function whatToDo(d: NonNullable<OracleRun['decision']>): string {
  if (d.decision === 'trade' && d.risk.approved) {
    return `GO ${d.direction === 'long' ? 'LONG' : 'SHORT'} ${d.instrument}: up to $${d.position_limit_usd.toFixed(0)} at ${d.risk.max_leverage.toFixed(1)}x, max loss $${d.risk.max_loss_usd.toFixed(0)}. Order is staged for your approval (paper/testnet).`
  }
  if (d.decision === 'hedge') return `HEDGE existing ${d.instrument} exposure; evidence is real but direction is not strong enough to press.`
  if (d.decision === 'alert') return `WATCH ${d.instrument}: something material is happening, but the edge isn't tradable yet.`
  if (d.decision === 'wait') return `WAIT on ${d.instrument}: the signal needs more confirmation before any position.`
  return `STAY FLAT on ${d.instrument}: ${d.risk.reasons[0] ?? 'no edge survived the checks.'}`
}

function ObsList({ run }: { run: OracleRun }) {
  return (
    <table className="t">
      <tbody>
        {run.observations.map((o) => (
          <tr key={o.id}><td className="acc">{o.method}</td><td>{o.status}</td><td className="num">{o.tanks_measured}/{o.tanks_detected} tanks</td><td className="num">{pct01(o.est_fill_fraction)}</td><td><Src s={o.source} compact /></td></tr>
        ))}
      </tbody>
    </table>
  )
}

type Row = { t: string; kind: string; title: string; url?: string | null; who: string; s?: OracleRun['news'][number]['source']; q?: number }

function SourceTable({ tab, run, news, events }: { tab: string; run: OracleRun | null; news: NewsResponse | null; events: BEvent[] | null }) {
  const rows = useMemo(() => {
    const out: Row[] = []
    const seen = new Set<string>()
    for (const n of [...(run?.news ?? []), ...(news?.items ?? [])]) {
      if (seen.has(n.url)) continue
      seen.add(n.url)
      out.push({ t: n.published_at, kind: n.source.provider === 'sec' ? 'filing' : 'news', title: n.headline, url: n.url, who: n.outlet, s: n.source, q: n.impact })
    }
    for (const e of [...(run?.events ?? []), ...(events ?? [])]) {
      if (seen.has(e.id)) continue
      seen.add(e.id)
      out.push({ t: e.occurred_at, kind: e.category === 'inventory_report' ? 'official' : 'physical', title: e.title, url: e.source.url, who: e.source.name, s: e.source, q: e.severity })
    }
    for (const m of run?.market ?? []) if (m.quote) out.push({ t: m.quote.source.fetched_at, kind: 'market', title: `${m.instrument} ${m.quote.price}`, url: m.quote.source.url, who: m.quote.source.name, s: m.quote.source })
    for (const n of run?.graph.nodes ?? []) if (n.id.startsWith('venue:')) out.push({ t: n.ts, kind: 'market', title: n.label, url: n.sources[0]?.url, who: n.sources[0]?.name ?? n.produced_by, s: n.sources[0] })
    for (const n of run?.graph.nodes ?? []) if (n.produced_by.startsWith('mkt:')) out.push({ t: n.ts, kind: 'agent', title: `${n.label}: ${(n.detail ?? '').slice(0, 160)}`, who: n.produced_by.replace('mkt:', '') + ' (marketplace)', s: n.sources[0] })
    return out.sort((a, b) => (b.t ?? '').localeCompare(a.t ?? ''))
  }, [run, news, events])
  const f = rows.filter((r) => tab === 'all' || (tab === 'news' && (r.kind === 'news' || r.kind === 'filing')) || (tab === 'physical' && (r.kind === 'physical' || r.kind === 'official')) || (tab === 'market' && r.kind === 'market') || (tab === 'agents' && r.kind === 'agent'))
  if (!f.length) return <Empty>No sources in this category yet.</Empty>
  return (
    <table className="t">
      <thead><tr><th>TIME</th><th>TYPE</th><th>ITEM</th><th>SOURCE</th><th>IMPACT</th></tr></thead>
      <tbody>
        {f.slice(0, 120).map((r, i) => (
          <tr key={i}>
            <td className="nowrap dim">{fmtTime(r.t)}<div className="tiny">{ago(r.t)}</div></td>
            <td><span className={`tag k-${r.kind}`}>{r.kind}</span></td>
            <td>{r.url ? <a href={r.url} target="_blank" rel="noreferrer" className="wht">{r.title}</a> : <span className="wht">{r.title}</span>}</td>
            <td className="nowrap">{r.s ? <Src s={r.s} compact /> : <span className="dim tiny">{r.who}</span>}<div className="tiny dim">{r.who.slice(0, 28)}</div></td>
            <td>{r.q != null ? <Meter v={r.q} /> : null}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function AgentFeed({ run, live, stages, running }: { run: OracleRun | null; live: AgentMessage[]; stages: StreamEvent[]; running: boolean }) {
  const msgs = running ? live : run?.messages ?? []
  const st = stages.filter((s) => s.type === 'stage')
  return (
    <>
      {running && st.length > 0 && <div className="pad acc small">STAGE ▸ {st[st.length - 1].text}<span className="blink">_</span></div>}
      {!msgs.length && <Empty>{running ? 'Waiting for the first agent message…' : 'No agent messages yet.'}</Empty>}
      <table className="t">
        <tbody>
          {[...msgs].reverse().slice(0, 80).map((m) => (
            <tr key={m.id} className={m.kind === 'error' ? 'down' : ''}>
              <td className="nowrap dim tiny">{fmtTime(m.ts)}</td>
              <td className="nowrap"><span className={m.transport === 'marketplace' ? 'vio' : 'acc'}>{m.sender}</span><span className="dim"> → </span>{m.recipient}</td>
              <td><span className={`tag ${m.transport === 'uagents' ? 'up' : m.transport === 'marketplace' ? 'lnk' : 'acc'}`}>{m.transport}</span></td>
              <td className="small">{m.summary.slice(0, 220)}</td>
              <td className="num tiny dim">{m.duration_ms != null ? `${(m.duration_ms / 1000).toFixed(1)}s` : ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
