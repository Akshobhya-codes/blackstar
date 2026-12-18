import type { ReactNode } from 'react'
import type { DataMode, Errors, SourceRef } from '../types'
import { ago, fmtDateTime } from '../lib/format'

export function Panel(props: {
  title: string
  code?: string
  right?: ReactNode
  children: ReactNode
  className?: string
  id?: string
}) {
  return (
    <section className={`panel ${props.className ?? ''}`} id={props.id}>
      <header className="panel-h">
        {props.code && <span className="fn">{props.code}</span>}
        <span className="ttl">{props.title}</span>
        <span className="sp" />
        {props.right}
      </header>
      <div className="panel-b">{props.children}</div>
    </section>
  )
}

export function ModeBadge({ mode }: { mode: DataMode | string }) {
  return <span className={`mode mode-${mode}`}>{String(mode).toUpperCase()}</span>
}

/** Compact provenance line: MODE · provider · observed/fetched time. Hover shows full detail. */
export function Src({ s, compact }: { s: SourceRef; compact?: boolean }) {
  const title = [
    s.name,
    s.url ?? '',
    `observed ${fmtDateTime(s.observed_at)}`,
    `fetched ${fmtDateTime(s.fetched_at)}`,
    `source quality ${(s.quality * 100).toFixed(0)}%`,
    s.license_note ?? '',
  ].filter(Boolean).join('\n')
  const body = (
    <>
      <ModeBadge mode={s.mode} />
      <span className="src-p">{compact ? s.provider : s.name}</span>
      <span className="src-t">{ago(s.observed_at ?? s.fetched_at)}</span>
    </>
  )
  return s.url ? (
    <a className="src" href={s.url} target="_blank" rel="noreferrer" title={title}>{body}</a>
  ) : (
    <span className="src" title={title}>{body}</span>
  )
}

export function Loading({ what }: { what: string }) {
  return <div className="state loading">LOADING {what.toUpperCase()}<span className="blink">_</span></div>
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="state empty">{children}</div>
}

export function ErrorLine({ error }: { error: string }) {
  return <div className="state err">ERR · {error}</div>
}

/** Provider-level errors from an API envelope rendered as explicit unavailability notices. */
export function ProviderErrors({ errors }: { errors?: Errors | null }) {
  if (!errors) return null
  const entries = Object.entries(errors)
  if (!entries.length) return null
  return (
    <div className="perrs">
      {entries.map(([k, v]) => (
        <div key={k} className="perr">
          <span className="perr-k">PROVIDER UNAVAILABLE · {k.toUpperCase()}</span>
          <span className="perr-v">{v}</span>
        </div>
      ))}
    </div>
  )
}

export function Meter({ v, cls }: { v?: number | null; cls?: string }) {
  if (v === null || v === undefined) return <span className="meter na">n/a</span>
  const w = Math.max(0, Math.min(1, v)) * 100
  return (
    <span className={`meter ${cls ?? ''}`} title={`${w.toFixed(0)}%`}>
      <span className="meter-f" style={{ width: `${w}%` }} />
    </span>
  )
}

export function Updated({ at, loading, onReload }: { at: Date | null; loading: boolean; onReload?: () => void }) {
  return (
    <span className="upd">
      {loading ? <span className="blink">●</span> : <span className="dot-ok">●</span>}
      {at ? at.toISOString().slice(11, 19) + 'Z' : '—'}
      {onReload && (
        <button className="mini" onClick={onReload} title="refresh">↻</button>
      )}
    </span>
  )
}

export function Tag({ children, cls }: { children: ReactNode; cls?: string }) {
  return <span className={`tag ${cls ?? ''}`}>{children}</span>
}
