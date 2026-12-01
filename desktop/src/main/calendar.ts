import { createHash, randomBytes } from 'node:crypto'
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs'
import { createServer, type Server } from 'node:http'
import type { AddressInfo } from 'node:net'
import { dirname } from 'node:path'
import type { AutoStartMode, CalendarEventInfo, CalendarEventsResult, CalendarStatus } from '../shared/calendar'
import type { Sealer } from './settingsStore'

/**
 * Google Calendar, read only.
 *
 * The OAuth dance and the API calls live here, in the main process, for the same
 * reason the model catalog does: the engine's JSON-line loop owns the
 * microphones and must not wait on the network. The engine only ever receives
 * the event a meeting belongs to.
 *
 * Desktop OAuth: the system browser opens Google's consent page and comes back to
 * a one-shot server on 127.0.0.1 (the loopback redirect Google allows for
 * installed apps), with PKCE so an intercepted code is useless. The refresh token
 * is sealed with the OS keyring, like the API keys.
 */

export const SCOPE = 'https://www.googleapis.com/auth/calendar.events.readonly'
export const AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
export const TOKEN_URL = 'https://oauth2.googleapis.com/token'
export const REVOKE_URL = 'https://oauth2.googleapis.com/revoke'
export const EVENTS_URL = 'https://www.googleapis.com/calendar/v3/calendars/primary/events'

/** How long the consent page may stay open before the login gives up. */
const CONSENT_TIMEOUT_MS = 5 * 60 * 1000
const MAX_PAGES = 10
/** An event "starts now" from a minute before to two minutes after its start. */
const STARTING_BEFORE_MS = 60 * 1000
const STARTING_AFTER_MS = 2 * 60 * 1000

interface StoredCalendar {
  clientId?: string
  /** Sealed. Google's "Desktop app" clients carry a secret that is not secret, but it is still not printed. */
  clientSecret?: string
  /** Sealed. */
  refreshToken?: string
  account?: string
  autoStart?: AutoStartMode
}

// ---------------------------------------------------------------------------
// Pure pieces, tested on their own.

export function base64Url(buffer: Buffer): string {
  return buffer.toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

export function createPkce(): { verifier: string; challenge: string } {
  const verifier = base64Url(randomBytes(48))
  const challenge = base64Url(createHash('sha256').update(verifier).digest())
  return { verifier, challenge }
}

export function buildAuthUrl(options: {
  clientId: string
  redirectUri: string
  challenge: string
  state: string
}): string {
  const params = new URLSearchParams({
    client_id: options.clientId,
    redirect_uri: options.redirectUri,
    response_type: 'code',
    scope: SCOPE,
    code_challenge: options.challenge,
    code_challenge_method: 'S256',
    state: options.state,
    // A refresh token is only handed out with offline access, and only on the
    // first consent unless the prompt is forced.
    access_type: 'offline',
    prompt: 'consent',
  })
  return `${AUTH_URL}?${params.toString()}`
}

function asObject(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === 'object' ? (value as Record<string, unknown>) : {}
}

function asString(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

const LINK_PATTERNS = [
  /https:\/\/meet\.google\.com\/[a-z0-9-]+/i,
  /https:\/\/teams\.microsoft\.com\/l\/meetup-join\/[^\s"<>]+/i,
  /https:\/\/teams\.live\.com\/meet\/[^\s"<>]+/i,
  /https:\/\/[a-z0-9.-]*zoom\.us\/j\/[^\s"<>]+/i,
]

/** The video call of an event: Meet's own link, else one written in the event. */
export function meetingLink(item: Record<string, unknown>): string | null {
  const hangout = asString(item.hangoutLink)
  if (hangout?.startsWith('https://')) return hangout
  const entryPoints = asObject(item.conferenceData).entryPoints
  if (Array.isArray(entryPoints)) {
    for (const entry of entryPoints) {
      const point = asObject(entry)
      const uri = asString(point.uri)
      if (point.entryPointType === 'video' && uri?.startsWith('https://')) return uri
    }
  }
  const text = [item.location, item.description].filter((value) => typeof value === 'string').join(' ')
  for (const pattern of LINK_PATTERNS) {
    const found = text.match(pattern)
    if (found) return found[0]
  }
  return null
}

/** The events worth showing: timed, not cancelled, not declined by the user. */
export function parseGoogleEvents(payload: unknown): CalendarEventInfo[] {
  const items = asObject(payload).items
  if (!Array.isArray(items)) return []
  const events: CalendarEventInfo[] = []
  for (const raw of items) {
    const item = asObject(raw)
    if (item.status === 'cancelled') continue
    const id = asString(item.id)
    // An all-day event has `date`, not `dateTime`: it is not a meeting to record.
    const start = asString(asObject(item.start).dateTime)
    const end = asString(asObject(item.end).dateTime)
    if (!id || !start || !end) continue
    const attendees = Array.isArray(item.attendees) ? item.attendees.map(asObject) : []
    if (attendees.some((attendee) => attendee.self === true && attendee.responseStatus === 'declined')) continue
    events.push({
      id,
      title: asString(item.summary) ?? '(Sin título)',
      start,
      end,
      link: meetingLink(item),
    })
  }
  return events.sort((left, right) => Date.parse(left.start) - Date.parse(right.start))
}

/** Events with a call link that start right now and were not announced yet. */
export function startingEvents(
  events: CalendarEventInfo[],
  now: number,
  announced: ReadonlySet<string>,
): CalendarEventInfo[] {
  return events.filter((event) => {
    if (!event.link || announced.has(event.id)) return false
    const start = Date.parse(event.start)
    return start - STARTING_BEFORE_MS <= now && now <= start + STARTING_AFTER_MS
  })
}

function isAutoStartMode(value: unknown): value is AutoStartMode {
  return value === 'off' || value === 'notify' || value === 'record'
}

// ---------------------------------------------------------------------------

export interface CalendarServiceOptions {
  file: string
  sealer: Sealer
  openExternal: (url: string) => Promise<void> | void
  fetchImpl?: typeof fetch
  /** A Google events payload on disk that stands in for the account; the e2e uses it. */
  fixture?: string
  /** Credentials shipped with a build win over nothing, and lose to the user's. */
  defaultClient?: { clientId?: string; clientSecret?: string }
}

export class CalendarService {
  private accessToken: { value: string; expiresAt: number } | null = null
  private consent: Server | null = null

  constructor(private readonly options: CalendarServiceOptions) {}

  private get fetch(): typeof fetch {
    return this.options.fetchImpl ?? fetch
  }

  private read(): StoredCalendar {
    try {
      const raw = asObject(JSON.parse(readFileSync(this.options.file, 'utf8').replace(/^\uFEFF/, '')))
      return {
        clientId: asString(raw.clientId) ?? undefined,
        clientSecret: asString(raw.clientSecret) ?? undefined,
        refreshToken: asString(raw.refreshToken) ?? undefined,
        account: asString(raw.account) ?? undefined,
        autoStart: isAutoStartMode(raw.autoStart) ? raw.autoStart : undefined,
      }
    } catch {
      return {}
    }
  }

  private write(stored: StoredCalendar): void {
    mkdirSync(dirname(this.options.file), { recursive: true })
    const temporary = `${this.options.file}.tmp`
    writeFileSync(temporary, `${JSON.stringify(stored, null, 2)}\n`, { encoding: 'utf8', mode: 0o600 })
    renameSync(temporary, this.options.file)
  }

  private open(sealed: string | undefined): string | null {
    if (!sealed) return null
    try {
      return this.options.sealer.open(sealed) || null
    } catch {
      return null
    }
  }

  private client(stored = this.read()): { clientId: string; clientSecret: string | null } | null {
    const clientId = stored.clientId ?? this.options.defaultClient?.clientId
    if (!clientId) return null
    const clientSecret = stored.clientId
      ? this.open(stored.clientSecret)
      : (this.options.defaultClient?.clientSecret ?? null)
    return { clientId, clientSecret }
  }

  status(error?: string): CalendarStatus {
    const stored = this.read()
    if (this.options.fixture) {
      return {
        configured: true,
        connected: true,
        account: 'calendario de prueba',
        clientId: 'fixture',
        autoStart: stored.autoStart ?? 'notify',
        available: true,
      }
    }
    const client = this.client(stored)
    return {
      configured: client !== null,
      connected: client !== null && this.open(stored.refreshToken) !== null,
      account: stored.account ?? null,
      clientId: client?.clientId ?? null,
      autoStart: stored.autoStart ?? 'notify',
      available: this.options.sealer.available(),
      ...(error ? { error } : {}),
    }
  }

  saveClient(clientId: string, clientSecret: string | null): CalendarStatus {
    const id = clientId.trim()
    if (!id.endsWith('.apps.googleusercontent.com')) {
      throw new Error('El Client ID de Google termina en .apps.googleusercontent.com.')
    }
    if (!this.options.sealer.available()) {
      throw new Error('El sistema no ofrece almacén cifrado; las credenciales no se pueden guardar.')
    }
    const stored = this.read()
    const changed = stored.clientId !== id
    const next: StoredCalendar = { ...stored, clientId: id }
    if (clientSecret !== null) {
      next.clientSecret = clientSecret.trim() ? this.options.sealer.seal(clientSecret.trim()) : undefined
    }
    if (changed) {
      // A token belongs to the client that obtained it.
      delete next.refreshToken
      delete next.account
      this.accessToken = null
    }
    this.write(next)
    return this.status()
  }

  setAutoStart(mode: unknown): CalendarStatus {
    if (!isAutoStartMode(mode)) throw new Error('Modo de inicio automático desconocido.')
    this.write({ ...this.read(), autoStart: mode })
    return this.status()
  }

  /** Opens Google's consent page and waits for the browser to come back. */
  async connect(): Promise<CalendarStatus> {
    const client = this.client()
    if (!client) throw new Error('Falta el Client ID de Google: pégalo antes de conectar.')
    this.consent?.close()
    const { verifier, challenge } = createPkce()
    const state = base64Url(randomBytes(16))

    const { code, redirectUri } = await new Promise<{ code: string; redirectUri: string }>((resolve, reject) => {
      const server = createServer((request, response) => {
        const url = new URL(request.url ?? '/', 'http://127.0.0.1')
        if (url.pathname !== '/') {
          response.writeHead(404).end()
          return
        }
        const finish = (ok: boolean, message: string) => {
          response.writeHead(ok ? 200 : 400, { 'content-type': 'text/html; charset=utf-8' })
          response.end(
            `<!doctype html><meta charset="utf-8"><title>Quique</title>` +
              `<body style="font-family:system-ui;padding:40px;color:#1b1b1d">` +
              `<h2 style="color:#6F3000">${ok ? 'Calendario conectado' : 'No se pudo conectar'}</h2>` +
              `<p>${message}</p></body>`,
          )
        }
        if (url.searchParams.get('state') !== state) {
          finish(false, 'La respuesta no corresponde a esta conexión. Vuelve a intentarlo desde Quique.')
          return
        }
        const failure = url.searchParams.get('error')
        const received = url.searchParams.get('code')
        if (failure || !received) {
          finish(false, failure === 'access_denied' ? 'No diste permiso a Quique.' : `Google respondió: ${failure ?? 'sin código'}.`)
          cleanup()
          reject(new Error(failure === 'access_denied' ? 'No diste permiso para leer el calendario.' : 'Google no devolvió un código.'))
          return
        }
        finish(true, 'Ya puedes cerrar esta pestaña y volver a Quique.')
        cleanup()
        resolve({ code: received, redirectUri })
      })
      let redirectUri = ''
      const timer = setTimeout(() => {
        cleanup()
        reject(new Error('La página de Google se quedó abierta más de cinco minutos.'))
      }, CONSENT_TIMEOUT_MS)
      const cleanup = () => {
        clearTimeout(timer)
        server.close()
        if (this.consent === server) this.consent = null
      }
      this.consent = server
      server.on('error', (error) => {
        cleanup()
        reject(error)
      })
      server.listen(0, '127.0.0.1', () => {
        redirectUri = `http://127.0.0.1:${(server.address() as AddressInfo).port}`
        void this.options.openExternal(buildAuthUrl({ clientId: client.clientId, redirectUri, challenge, state }))
      })
    })

    const tokens = await this.tokenRequest({
      grant_type: 'authorization_code',
      code,
      code_verifier: verifier,
      redirect_uri: redirectUri,
      client_id: client.clientId,
      ...(client.clientSecret ? { client_secret: client.clientSecret } : {}),
    })
    const refreshToken = asString(tokens.refresh_token)
    if (!refreshToken) throw new Error('Google no entregó un token de actualización; vuelve a conectar.')
    this.remember(tokens)
    const stored = this.read()
    this.write({ ...stored, refreshToken: this.options.sealer.seal(refreshToken) })
    // The primary calendar's summary is the account's address: say which one is linked.
    try {
      const probe = await this.get(new URLSearchParams({ maxResults: '1', timeMin: new Date().toISOString() }))
      const account = asString(asObject(probe).summary)
      if (account) this.write({ ...this.read(), account })
    } catch {
      // The name of the account is a courtesy.
    }
    return this.status()
  }

  async disconnect(): Promise<CalendarStatus> {
    const stored = this.read()
    const token = this.open(stored.refreshToken)
    this.accessToken = null
    delete stored.refreshToken
    delete stored.account
    this.write(stored)
    if (token) {
      try {
        await this.fetch(`${REVOKE_URL}?token=${encodeURIComponent(token)}`, {
          method: 'POST',
          signal: AbortSignal.timeout(10_000),
        })
      } catch {
        // Revoking is a courtesy to Google; the token is already gone from here.
      }
    }
    return this.status()
  }

  async events(fromIso: string, toIso: string): Promise<CalendarEventsResult> {
    if (Number.isNaN(Date.parse(fromIso)) || Number.isNaN(Date.parse(toIso))) {
      return { ok: false, message: 'El intervalo de fechas no es válido.' }
    }
    try {
      if (this.options.fixture) {
        const payload = JSON.parse(readFileSync(this.options.fixture, 'utf8').replace(/^\uFEFF/, '')) as unknown
        const from = Date.parse(fromIso)
        const to = Date.parse(toIso)
        const events = parseGoogleEvents(payload).filter(
          (event) => Date.parse(event.end) >= from && Date.parse(event.start) <= to,
        )
        return { ok: true, events }
      }
      const items: unknown[] = []
      let pageToken: string | null = null
      for (let page = 0; page < MAX_PAGES; page += 1) {
        const params = new URLSearchParams({
          timeMin: new Date(fromIso).toISOString(),
          timeMax: new Date(toIso).toISOString(),
          singleEvents: 'true',
          orderBy: 'startTime',
          maxResults: '250',
        })
        if (pageToken) params.set('pageToken', pageToken)
        const payload = asObject(await this.get(params))
        if (Array.isArray(payload.items)) items.push(...payload.items)
        pageToken = asString(payload.nextPageToken)
        if (!pageToken) break
      }
      return { ok: true, events: parseGoogleEvents({ items }) }
    } catch (error) {
      return { ok: false, message: error instanceof Error ? error.message : String(error) }
    }
  }

  private async get(params: URLSearchParams): Promise<unknown> {
    const token = await this.token()
    const response = await this.fetch(`${EVENTS_URL}?${params.toString()}`, {
      headers: { authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(15_000),
    })
    if (response.status === 401) {
      this.accessToken = null
      throw new Error('Google rechazó el acceso; vuelve a conectar el calendario.')
    }
    if (!response.ok) throw new Error(`Google Calendar respondió ${response.status}.`)
    return (await response.json()) as unknown
  }

  private async token(): Promise<string> {
    if (this.accessToken && this.accessToken.expiresAt > Date.now() + 60_000) return this.accessToken.value
    const stored = this.read()
    const client = this.client(stored)
    const refreshToken = this.open(stored.refreshToken)
    if (!client || !refreshToken) throw new Error('El calendario no está conectado.')
    try {
      const tokens = await this.tokenRequest({
        grant_type: 'refresh_token',
        refresh_token: refreshToken,
        client_id: client.clientId,
        ...(client.clientSecret ? { client_secret: client.clientSecret } : {}),
      })
      return this.remember(tokens)
    } catch (error) {
      if (error instanceof Error && error.message.includes('invalid_grant')) {
        // Revoked from the Google account, or expired: the link is gone.
        const current = this.read()
        delete current.refreshToken
        this.write(current)
        throw new Error('Google retiró el permiso; vuelve a conectar el calendario.')
      }
      throw error
    }
  }

  private remember(tokens: Record<string, unknown>): string {
    const value = asString(tokens.access_token)
    if (!value) throw new Error('Google no entregó un token de acceso.')
    const seconds = typeof tokens.expires_in === 'number' ? tokens.expires_in : 3600
    this.accessToken = { value, expiresAt: Date.now() + seconds * 1000 }
    return value
  }

  private async tokenRequest(body: Record<string, string>): Promise<Record<string, unknown>> {
    const response = await this.fetch(TOKEN_URL, {
      method: 'POST',
      headers: { 'content-type': 'application/x-www-form-urlencoded' },
      body: new URLSearchParams(body).toString(),
      signal: AbortSignal.timeout(15_000),
    })
    const payload = asObject(await response.json().catch(() => ({})))
    if (!response.ok) {
      const reason = asString(payload.error) ?? String(response.status)
      const detail = asString(payload.error_description)
      throw new Error(`Google rechazó el token (${reason})${detail ? `: ${detail}` : ''}.`)
    }
    return payload
  }
}

/**
 * Watches today's events and says when one with a call link starts. It reads
 * the calendar every few minutes, not every tick: the tick only compares times.
 */
export class StartingWatcher {
  private timer: ReturnType<typeof setInterval> | null = null
  private upcoming: CalendarEventInfo[] = []
  private fetchedAt = 0
  private readonly announced = new Set<string>()

  constructor(
    private readonly service: CalendarService,
    private readonly onStarting: (event: CalendarEventInfo, mode: AutoStartMode) => void,
    private readonly tickMs = 30_000,
    private readonly refreshMs = 5 * 60_000,
  ) {}

  start(): void {
    if (this.timer) return
    this.timer = setInterval(() => void this.tick(), this.tickMs)
    void this.tick()
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer)
    this.timer = null
  }

  /** Forget the cached events, so a reconnect or a mode change is seen at once. */
  invalidate(): void {
    this.fetchedAt = 0
  }

  async tick(now = Date.now()): Promise<void> {
    const status = this.service.status()
    if (!status.connected || status.autoStart === 'off') return
    if (now - this.fetchedAt > this.refreshMs) {
      const result = await this.service.events(
        new Date(now - 10 * 60_000).toISOString(),
        new Date(now + 12 * 60 * 60_000).toISOString(),
      )
      if (result.ok) {
        this.upcoming = result.events
        this.fetchedAt = now
      }
    }
    for (const event of startingEvents(this.upcoming, now, this.announced)) {
      this.announced.add(event.id)
      this.onStarting(event, status.autoStart)
    }
  }
}
