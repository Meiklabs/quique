/**
 * Google Calendar as the window sees it. The connection and the network live in
 * the main process; the renderer gets the status and the events, never a token.
 */

/** What happens when an event with a call link starts. */
export type AutoStartMode = 'off' | 'notify' | 'record'

export interface CalendarEventInfo {
  id: string
  title: string
  /** RFC 3339 with offset, as Google sends it. */
  start: string
  end: string
  /** The Meet, Teams or Zoom link, when the event has one. */
  link: string | null
}

export interface CalendarStatus {
  /** A Client ID is stored, so connecting is possible. */
  configured: boolean
  connected: boolean
  /** The address of the linked calendar, when Google said it. */
  account: string | null
  /** Public by design; shown so the user knows which client is in use. */
  clientId: string | null
  autoStart: AutoStartMode
  /** False when the platform has no keyring: the token cannot be stored. */
  available: boolean
  /** The last thing that went wrong, for the settings screen to show. */
  error?: string
}

export type CalendarEventsResult = { ok: true; events: CalendarEventInfo[] } | { ok: false; message: string }

export type CalendarActionResult = { ok: true; status: CalendarStatus } | { ok: false; message: string }

/** Pushed by the main process when an event with a call link starts. */
export interface CalendarStarting {
  event: CalendarEventInfo
  mode: AutoStartMode
}

/** A recording that starts this long before an event still belongs to it. */
const EARLY_MS = 15 * 60 * 1000

/** The event a recording starting at `now` belongs to: the closest start among those on. */
export function currentEvent(events: CalendarEventInfo[], now: number): CalendarEventInfo | null {
  let best: CalendarEventInfo | null = null
  for (const event of events) {
    const start = Date.parse(event.start)
    if (start - EARLY_MS > now || now > Date.parse(event.end)) continue
    if (!best || Math.abs(start - now) < Math.abs(Date.parse(best.start) - now)) best = event
  }
  return best
}
