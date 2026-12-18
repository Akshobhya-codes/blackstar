import { useCallback, useEffect, useRef, useState } from 'react'

export interface Async<T> {
  data: T | null
  error: string | null
  loading: boolean
  updatedAt: Date | null
  reload: () => void
}

/** Fetch with optional polling. Keeps last good data on refresh errors (and surfaces the error). */
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[], pollMs?: number, enabled = true): Async<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null)
  const [tick, setTick] = useState(0)
  const fnRef = useRef(fn)
  fnRef.current = fn

  // Reset when the dependency key changes so stale data for another focus is never shown.
  const depKey = JSON.stringify(deps)
  const lastKey = useRef(depKey)
  if (lastKey.current !== depKey) {
    lastKey.current = depKey
    setData(null)
    setError(null)
    setUpdatedAt(null)
  }

  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    setLoading(true)
    fnRef.current()
      .then((d) => {
        if (cancelled) return
        setData(d)
        setError(null)
        setUpdatedAt(new Date())
      })
      .catch((e: Error) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false))
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [depKey, tick, enabled])

  useEffect(() => {
    if (!pollMs || !enabled) return
    const id = setInterval(() => setTick((t) => t + 1), pollMs)
    return () => clearInterval(id)
  }, [pollMs, enabled])

  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data, error, loading, updatedAt, reload }
}

export function useNow(ms = 1000): Date {
  const [now, setNow] = useState(new Date())
  useEffect(() => {
    const id = setInterval(() => setNow(new Date()), ms)
    return () => clearInterval(id)
  }, [ms])
  return now
}
