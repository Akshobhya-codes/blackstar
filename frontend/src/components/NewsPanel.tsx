import { useState } from 'react'
import type { NewsResponse } from '../types'
import type { Async } from '../lib/hooks'
import { ago, fmtTime, pct01, short } from '../lib/format'
import { Empty, ErrorLine, Loading, Meter, ModeBadge, Panel, ProviderErrors, Tag, Updated } from './common'

export function NewsPanel({ news, scopeLabel }: { news: Async<NewsResponse>; scopeLabel: string }) {
  const [mode, setMode] = useState<'items' | 'clusters'>('items')
  const d = news.data
  return (
    <Panel
      title={`News Intelligence · ${scopeLabel}`}
      code="NEWS"
      id="panel-news"
      right={
        <>
          <button className={mode === 'items' ? 'mini acc' : 'mini'} onClick={() => setMode('items')}>ITEMS</button>
          <button className={mode === 'clusters' ? 'mini acc' : 'mini'} onClick={() => setMode('clusters')}>CLUSTERS</button>
          <Updated at={news.updatedAt} loading={news.loading} onReload={news.reload} />
        </>
      }
    >
      {news.error && <ErrorLine error={news.error} />}
      {!d && !news.error && <Loading what="news" />}
      {d && <ProviderErrors errors={d.errors} />}
      {d && mode === 'items' && (d.items.length === 0 ? (
        <Empty>No headlines returned by configured news providers for this scope.</Empty>
      ) : (
        <table className="t">
          <thead>
            <tr><th>TIME</th><th>HEADLINE / TAGS</th><th className="num">IMP</th><th className="num">NOV</th><th className="num">SNT</th></tr>
          </thead>
          <tbody>
            {d.items.map((n) => (
              <tr key={n.id}>
                <td className="nowrap dim" title={n.published_at}>{fmtTime(n.published_at)}<div className="tiny">{ago(n.published_at)}</div></td>
                <td>
                  <a href={n.url} target="_blank" rel="noreferrer">{n.headline}</a>
                  <div className="row wrap tiny" style={{ marginTop: 1 }}>
                    <span className="dim" title={`source quality ${pct01(n.source.quality)}\n${n.source.name}\n${n.source.license_note ?? ''}`}>
                      <ModeBadge mode={n.source.mode} /> {n.outlet} · Q{pct01(n.source.quality)} · via {n.source.provider}
                    </span>
                  </div>
                  <div style={{ marginTop: 1 }}>
                    {n.tags.filter((t) => t !== 'other').map((t) => <Tag key={t} cls="acc">{t.replace('_', ' ')}</Tag>)}
                    {n.commodities.map((c) => <Tag key={c} cls="lnk">{c}</Tag>)}
                    {n.tickers.map((c) => <Tag key={c}>{c}</Tag>)}
                    {n.states.map((c) => <Tag key={c}>{c}</Tag>)}
                    {n.entities.map((c) => <Tag key={c}>{short(c, 24)}</Tag>)}
                  </div>
                </td>
                <td className="num"><Meter v={n.impact} /></td>
                <td className="num">{pct01(n.novelty)}</td>
                <td className={`num ${n.sentiment == null ? 'dim' : n.sentiment > 0 ? 'up' : n.sentiment < 0 ? 'down' : 'flat'}`}
                  title="price-direction lexicon score for referenced commodity (−1..1)">
                  {n.sentiment == null ? '—' : n.sentiment.toFixed(2)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
      {d && mode === 'clusters' && (d.clusters.length === 0 ? <Empty>No clusters.</Empty> : (
        <table className="t">
          <thead><tr><th>STORY</th><th className="num">N</th><th className="num">VEL/H</th><th>LAST</th></tr></thead>
          <tbody>
            {d.clusters.map((c) => (
              <tr key={c.id}>
                <td>
                  {c.lead_headline}
                  <div className="tiny dim">{c.outlets.slice(0, 6).join(' · ')}{c.outlets.length > 6 ? ` +${c.outlets.length - 6}` : ''}</div>
                  <div>{c.tags.filter((t) => t !== 'other').map((t) => <Tag key={t} cls="acc">{t}</Tag>)}{c.commodities.map((x) => <Tag key={x} cls="lnk">{x}</Tag>)}</div>
                </td>
                <td className="num">{c.items.length}</td>
                <td className="num">{c.velocity_per_hour.toFixed(2)}</td>
                <td className="dim nowrap">{ago(c.last_seen)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ))}
    </Panel>
  )
}
