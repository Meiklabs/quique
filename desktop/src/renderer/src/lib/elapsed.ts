import { useEffect, useRef, useState } from 'react'

/**
 * "hace 34 s" — how long the current step has been running.
 *
 * It is the only honest signal when the wait is a third party's: the summarizer
 * can take ninety seconds and reports nothing, so a moving bar would be a lie and
 * a frozen one looks like a hang.
 */
export function formatSince(startedAt: number, now: number): string {
  const seconds = Math.max(0, Math.round((now - startedAt) / 1000))
  if (seconds < 5) return 'empezando…'
  if (seconds < 60) return `hace ${seconds} s`
  const minutes = Math.floor(seconds / 60)
  const rest = seconds % 60
  return rest === 0 ? `hace ${minutes} min` : `hace ${minutes} min ${rest} s`
}

/**
 * The elapsed text for whatever `key` identifies, resetting when it changes.
 *
 * Keyed on a primitive on purpose: the engine snapshot is a new object on every
 * level frame, and depending on it would restart the clock four times a second.
 */
export function useSince(key: string | null | undefined): string | null {
  const [startedAt, setStartedAt] = useState<number | null>(null)
  const [text, setText] = useState<string | null>(null)
  const tracked = useRef<string | null | undefined>(undefined)

  useEffect(() => {
    if (key === tracked.current) return
    tracked.current = key
    setStartedAt(key ? Date.now() : null)
  }, [key])

  useEffect(() => {
    if (startedAt === null) {
      setText(null)
      return
    }
    const tick = () => setText(formatSince(startedAt, Date.now()))
    tick()
    const timer = setInterval(tick, 1000)
    return () => clearInterval(timer)
  }, [startedAt])

  return text
}
