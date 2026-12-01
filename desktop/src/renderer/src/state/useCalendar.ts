import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  currentEvent,
  type AutoStartMode,
  type CalendarActionResult,
  type CalendarEventInfo,
  type CalendarStarting,
  type CalendarStatus,
} from '../../../shared/calendar'

/** How far ahead "Próximas reuniones" looks. */
const UPCOMING_HOURS = 12
/** The calendar is read again this often while the app is open. */
const REFRESH_MS = 5 * 60 * 1000
/** "Now" moves on its own: the current event changes without a new read. */
const CLOCK_MS = 30 * 1000

export interface CalendarController {
  status: CalendarStatus | null
  connected: boolean
  /** Events from a few minutes ago to the next hours, in order. */
  upcoming: CalendarEventInfo[]
  /** The event a recording started now would belong to. */
  current: CalendarEventInfo | null
  /** The last error of a read or an action, for the screen that triggered it. */
  error: string | null
  busy: boolean
  refresh: () => Promise<void>
  saveClient: (clientId: string, clientSecret?: string) => Promise<boolean>
  setAutoStart: (mode: AutoStartMode) => Promise<boolean>
  connect: () => Promise<boolean>
  disconnect: () => Promise<boolean>
  events: (from: Date, to: Date) => Promise<CalendarEventInfo[] | null>
  /** The last "an event is starting" the main process announced. */
  starting: (CalendarStarting & { token: number }) | null
  dismissStarting: () => void
}

/**
 * Google Calendar for the window: the status, the next meetings and the
 * announcements of the one that is starting. Every call goes to the main
 * process; no token ever reaches this side.
 */
export function useCalendar(): CalendarController {
  const [status, setStatus] = useState<CalendarStatus | null>(null)
  const [upcoming, setUpcoming] = useState<CalendarEventInfo[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const [starting, setStarting] = useState<(CalendarStarting & { token: number }) | null>(null)

  const connected = status?.connected === true

  useEffect(() => {
    void window.meik.calendar.status().then(setStatus)
  }, [])

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), CLOCK_MS)
    return () => clearInterval(timer)
  }, [])

  // Each event is announced once per window, whether it arrived live or was
  // asked for after loading: a second "record" would start a second capture.
  const seen = useRef(new Set<string>())
  useEffect(() => {
    const accept = (announced: CalendarStarting | null) => {
      if (!announced || seen.current.has(announced.event.id)) return
      seen.current.add(announced.event.id)
      setStarting((previous) => ({ ...announced, token: (previous?.token ?? 0) + 1 }))
    }
    const unsubscribe = window.meik.calendar.onStarting(accept)
    void window.meik.calendar.lastStarting().then(accept)
    return unsubscribe
  }, [])

  const refresh = useCallback(async () => {
    const from = new Date(Date.now() - 2 * 60 * 60 * 1000)
    const to = new Date(Date.now() + UPCOMING_HOURS * 60 * 60 * 1000)
    const result = await window.meik.calendar.events(from.toISOString(), to.toISOString())
    if (result.ok) {
      setUpcoming(result.events)
      setError(null)
    } else {
      setError(result.message)
      // A revoked link shows up here first: ask the main process what is left.
      void window.meik.calendar.status().then(setStatus)
    }
  }, [])

  useEffect(() => {
    if (!connected) {
      setUpcoming([])
      return
    }
    void refresh()
    const timer = setInterval(() => void refresh(), REFRESH_MS)
    return () => clearInterval(timer)
  }, [connected, refresh])

  const run = useCallback(async (action: () => Promise<CalendarActionResult>) => {
    setBusy(true)
    try {
      const result = await action()
      if (result.ok) {
        setStatus(result.status)
        setError(null)
        return true
      }
      setError(result.message)
      return false
    } finally {
      setBusy(false)
    }
  }, [])

  const events = useCallback(async (from: Date, to: Date) => {
    const result = await window.meik.calendar.events(from.toISOString(), to.toISOString())
    if (result.ok) return result.events
    setError(result.message)
    return null
  }, [])

  // Only what has not ended yet is "upcoming"; what is on stays until it ends.
  const visible = useMemo(() => upcoming.filter((event) => Date.parse(event.end) >= now), [upcoming, now])

  return {
    status,
    connected,
    upcoming: visible,
    current: currentEvent(visible, now),
    error,
    busy,
    refresh,
    saveClient: (clientId, clientSecret) => run(() => window.meik.calendar.saveClient(clientId, clientSecret)),
    setAutoStart: (mode) => run(() => window.meik.calendar.setAutoStart(mode)),
    connect: () => run(() => window.meik.calendar.connect()),
    disconnect: () => run(() => window.meik.calendar.disconnect()),
    events,
    starting,
    dismissStarting: () => setStarting(null),
  }
}
