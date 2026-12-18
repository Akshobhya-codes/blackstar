export function fmtTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return '—'
  return d.toISOString().slice(11, 16) + 'Z'
}

export function fmtDateTime(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return '—'
  return d.toISOString().slice(0, 16).replace('T', ' ') + 'Z'
}

export function fmtDate(iso?: string | null): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (isNaN(d.getTime())) return '—'
  return d.toISOString().slice(0, 10)
}

export function ago(iso?: string | null, now = new Date()): string {
  if (!iso) return '—'
  const s = (now.getTime() - new Date(iso).getTime()) / 1000
  if (isNaN(s)) return '—'
  if (s < 0) return 'in ' + ago(now.toISOString(), new Date(iso))
  if (s < 60) return `${Math.floor(s)}s`
  if (s < 3600) return `${Math.floor(s / 60)}m`
  if (s < 86400) return `${Math.floor(s / 3600)}h`
  return `${Math.floor(s / 86400)}d`
}

export function fmtNum(v?: number | null, digits = 2): string {
  if (v === null || v === undefined || isNaN(v)) return '—'
  const abs = Math.abs(v)
  if (abs >= 1e9) return (v / 1e9).toFixed(2) + 'B'
  if (abs >= 1e6) return (v / 1e6).toFixed(2) + 'M'
  if (abs >= 1e4) return v.toLocaleString('en-US', { maximumFractionDigits: 0 })
  return v.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

export function fmtPrice(v?: number | null): string {
  if (v === null || v === undefined) return '—'
  if (Math.abs(v) >= 1000) return v.toLocaleString('en-US', { maximumFractionDigits: 2, minimumFractionDigits: 2 })
  if (Math.abs(v) >= 1) return v.toFixed(2)
  return v.toPrecision(4)
}

export function fmtPct(v?: number | null, digits = 2): string {
  if (v === null || v === undefined || isNaN(v)) return '—'
  return (v > 0 ? '+' : '') + v.toFixed(digits) + '%'
}

export function pct01(v?: number | null, digits = 0): string {
  if (v === null || v === undefined || isNaN(v)) return '—'
  return (v * 100).toFixed(digits) + '%'
}

export function signClass(v?: number | null): string {
  if (v === null || v === undefined || v === 0) return 'flat'
  return v > 0 ? 'up' : 'down'
}

export function short(s: string, n: number): string {
  return s.length > n ? s.slice(0, n - 1) + '…' : s
}

export function shortAddr(a?: string | null): string {
  if (!a) return '—'
  return a.length > 18 ? `${a.slice(0, 10)}…${a.slice(-6)}` : a
}
