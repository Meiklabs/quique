import { existsSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import {
  buildAuthUrl,
  CalendarService,
  createPkce,
  meetingLink,
  parseGoogleEvents,
  StartingWatcher,
  startingEvents,
  TOKEN_URL,
} from '../src/main/calendar'
import type { Sealer } from '../src/main/settingsStore'
import { currentEvent, type CalendarEventInfo } from '../src/shared/calendar'

const CLIENT_ID = '1234-abc.apps.googleusercontent.com'

function fakeSealer(): Sealer {
  return {
    available: () => true,
    seal: (text) => `sealed:${[...text].reverse().join('')}`,
    open: (sealed) => [...sealed.slice('sealed:'.length)].reverse().join(''),
  }
}

const calendarFile = () => join(mkdtempSync(join(tmpdir(), 'quique-calendar-')), 'calendar.json')

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } })
}

function googleEvent(id: string, summary: string, start: string, end: string, extra: Record<string, unknown> = {}) {
  return { id, summary, status: 'confirmed', start: { dateTime: start }, end: { dateTime: end }, ...extra }
}

describe('PKCE and the consent URL', () => {
  it('derives an S256 challenge that differs from the verifier', () => {
    const { verifier, challenge } = createPkce()
    expect(verifier).toMatch(/^[A-Za-z0-9_-]{43,128}$/)
    expect(challenge).toMatch(/^[A-Za-z0-9_-]{43}$/)
    expect(challenge).not.toBe(verifier)
  })

  it('asks for read-only events, offline access and the loopback redirect', () => {
    const url = new URL(buildAuthUrl({ clientId: CLIENT_ID, redirectUri: 'http://127.0.0.1:5000', challenge: 'c', state: 's' }))
    expect(url.searchParams.get('scope')).toBe('https://www.googleapis.com/auth/calendar.events.readonly')
    expect(url.searchParams.get('access_type')).toBe('offline')
    expect(url.searchParams.get('code_challenge_method')).toBe('S256')
    expect(url.searchParams.get('redirect_uri')).toBe('http://127.0.0.1:5000')
  })
})

describe('parseGoogleEvents', () => {
  it('keeps timed events in order and drops all-day, cancelled and declined ones', () => {
    const events = parseGoogleEvents({
      items: [
        googleEvent('b', 'Comité', '2026-12-01T11:00:00-03:00', '2026-12-01T12:00:00-03:00'),
        googleEvent('a', 'Daily', '2026-12-01T09:00:00-03:00', '2026-12-01T09:15:00-03:00'),
        { id: 'c', summary: 'Feriado', start: { date: '2026-12-01' }, end: { date: '2026-12-02' } },
        googleEvent('d', 'Cancelada', '2026-12-01T13:00:00-03:00', '2026-12-01T14:00:00-03:00', { status: 'cancelled' }),
        googleEvent('e', 'Rechazada', '2026-12-01T15:00:00-03:00', '2026-12-01T16:00:00-03:00', {
          attendees: [{ self: true, responseStatus: 'declined' }],
        }),
      ],
    })
    expect(events.map((event) => event.id)).toEqual(['a', 'b'])
  })

  it('finds the call link in Meet, in the conference data or in the description', () => {
    expect(meetingLink({ hangoutLink: 'https://meet.google.com/abc-defg-hij' })).toBe('https://meet.google.com/abc-defg-hij')
    expect(
      meetingLink({ conferenceData: { entryPoints: [{ entryPointType: 'video', uri: 'https://zoom.us/j/123' }] } }),
    ).toBe('https://zoom.us/j/123')
    expect(
      meetingLink({ description: 'Unirse: https://teams.microsoft.com/l/meetup-join/19%3ameeting_x/0?context=1 gracias' }),
    ).toBe('https://teams.microsoft.com/l/meetup-join/19%3ameeting_x/0?context=1')
    expect(meetingLink({ location: 'Sala 3' })).toBeNull()
  })
})

describe('which event is starting or on', () => {
  const at = (iso: string) => Date.parse(iso)
  const call: CalendarEventInfo = {
    id: 'call',
    title: 'Comité',
    start: '2026-12-01T10:00:00-03:00',
    end: '2026-12-01T11:00:00-03:00',
    link: 'https://meet.google.com/x',
  }
  const block: CalendarEventInfo = { ...call, id: 'block', title: 'Foco', start: '2026-12-01T09:00:00-03:00', end: '2026-12-01T12:00:00-03:00', link: null }

  it('announces an event with a link once, around its start', () => {
    expect(startingEvents([call, block], at('2026-12-01T09:59:30-03:00'), new Set())).toEqual([call])
    expect(startingEvents([call], at('2026-12-01T10:05:00-03:00'), new Set())).toEqual([])
    expect(startingEvents([call], at('2026-12-01T10:00:00-03:00'), new Set(['call']))).toEqual([])
  })

  it('takes the event that starts closest to now among those that are on', () => {
    expect(currentEvent([block, call], at('2026-12-01T09:55:00-03:00'))?.id).toBe('call')
    expect(currentEvent([block, call], at('2026-12-01T09:10:00-03:00'))?.id).toBe('block')
    expect(currentEvent([block, call], at('2026-12-01T13:00:00-03:00'))).toBeNull()
  })
})

describe('CalendarService', () => {
  it('refuses a Client ID that is not Google’s and seals the secret', () => {
    const file = calendarFile()
    const service = new CalendarService({ file, sealer: fakeSealer(), openExternal: () => {} })

    expect(() => service.saveClient('not-a-client', null)).toThrow(/googleusercontent/)
    const status = service.saveClient(CLIENT_ID, 'GOCSPX-secret')

    expect(status).toMatchObject({ configured: true, connected: false, clientId: CLIENT_ID })
    expect(readFileSync(file, 'utf8')).not.toContain('GOCSPX-secret')
  })

  it('connects through the loopback redirect and stores only a sealed refresh token', async () => {
    const file = calendarFile()
    const requests: Array<{ url: string; body: string }> = []
    const fetchImpl = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const url = String(input)
      requests.push({ url, body: String(init?.body ?? '') })
      if (url === TOKEN_URL) return json({ access_token: 'access-1', refresh_token: 'refresh-1', expires_in: 3600 })
      return json({ summary: 'ana@example.com', items: [] })
    }) as unknown as typeof fetch
    // The "browser": follows the consent URL straight back to the loopback server.
    const openExternal = async (authUrl: string) => {
      const consent = new URL(authUrl)
      const back = new URL(consent.searchParams.get('redirect_uri')!)
      back.searchParams.set('code', 'the-code')
      back.searchParams.set('state', consent.searchParams.get('state')!)
      await fetch(back)
    }
    const service = new CalendarService({ file, sealer: fakeSealer(), openExternal, fetchImpl })
    service.saveClient(CLIENT_ID, 'GOCSPX-secret')

    const status = await service.connect()

    expect(status).toMatchObject({ connected: true, account: 'ana@example.com' })
    const exchange = new URLSearchParams(requests[0]!.body)
    expect(exchange.get('code')).toBe('the-code')
    expect(exchange.get('code_verifier')).toBeTruthy()
    expect(exchange.get('client_secret')).toBe('GOCSPX-secret')
    expect(readFileSync(file, 'utf8')).not.toContain('refresh-1')
  })

  it('refreshes the access token and forgets a revoked link', async () => {
    const file = calendarFile()
    writeFileSync(file, JSON.stringify({ clientId: CLIENT_ID, refreshToken: 'sealed:dekover' }))
    const fetchImpl = vi.fn(async (input: string | URL | Request) =>
      String(input) === TOKEN_URL ? json({ error: 'invalid_grant' }, 400) : json({ items: [] }),
    ) as unknown as typeof fetch
    const service = new CalendarService({ file, sealer: fakeSealer(), openExternal: () => {}, fetchImpl })
    expect(service.status().connected).toBe(true)

    const result = await service.events('2026-12-01T00:00:00Z', '2026-12-02T00:00:00Z')

    expect(result).toEqual({ ok: false, message: 'Google retiró el permiso; vuelve a conectar el calendario.' })
    expect(service.status().connected).toBe(false)
  })

  it('reads the events of a period, following the pages', async () => {
    const file = calendarFile()
    writeFileSync(file, JSON.stringify({ clientId: CLIENT_ID, refreshToken: 'sealed:hserfer' }))
    const pages = [
      { items: [googleEvent('a', 'Uno', '2026-12-01T09:00:00Z', '2026-12-01T10:00:00Z')], nextPageToken: 'p2' },
      { items: [googleEvent('b', 'Dos', '2026-12-01T11:00:00Z', '2026-12-01T12:00:00Z')] },
    ]
    const fetchImpl = vi.fn(async (input: string | URL | Request) => {
      if (String(input) === TOKEN_URL) return json({ access_token: 'a', expires_in: 3600 })
      return json(pages.shift())
    }) as unknown as typeof fetch
    const service = new CalendarService({ file, sealer: fakeSealer(), openExternal: () => {}, fetchImpl })

    const result = await service.events('2026-12-01T00:00:00Z', '2026-12-02T00:00:00Z')

    expect(result.ok && result.events.map((event) => event.title)).toEqual(['Uno', 'Dos'])
  })

  it('serves a fixture without network, as the e2e needs', async () => {
    const fixture = join(mkdtempSync(join(tmpdir(), 'quique-fixture-')), 'events.json')
    writeFileSync(fixture, JSON.stringify({ items: [googleEvent('a', 'Comité', '2026-12-01T10:00:00Z', '2026-12-01T11:00:00Z')] }))
    const service = new CalendarService({ file: calendarFile(), sealer: fakeSealer(), openExternal: () => {}, fixture })

    expect(service.status().connected).toBe(true)
    const inside = await service.events('2026-12-01T00:00:00Z', '2026-12-02T00:00:00Z')
    const outside = await service.events('2026-12-03T00:00:00Z', '2026-12-04T00:00:00Z')
    expect(inside.ok && inside.events).toHaveLength(1)
    expect(outside.ok && outside.events).toHaveLength(0)
  })

  it('disconnecting removes the token from disk', async () => {
    const file = calendarFile()
    writeFileSync(file, JSON.stringify({ clientId: CLIENT_ID, refreshToken: 'sealed:x', account: 'a@b.c' }))
    const fetchImpl = vi.fn(async () => new Response(null, { status: 200 })) as unknown as typeof fetch
    const service = new CalendarService({ file, sealer: fakeSealer(), openExternal: () => {}, fetchImpl })

    const status = await service.disconnect()

    expect(status.connected).toBe(false)
    expect(existsSync(file) && readFileSync(file, 'utf8')).not.toContain('refreshToken')
  })
})

describe('StartingWatcher', () => {
  it('announces a starting call once and stays quiet when the mode is off', async () => {
    const fixture = join(mkdtempSync(join(tmpdir(), 'quique-fixture-')), 'events.json')
    writeFileSync(
      fixture,
      JSON.stringify({
        items: [googleEvent('a', 'Comité', '2026-12-01T10:00:00Z', '2026-12-01T11:00:00Z', { hangoutLink: 'https://meet.google.com/x' })],
      }),
    )
    const service = new CalendarService({ file: calendarFile(), sealer: fakeSealer(), openExternal: () => {}, fixture })
    const announced: string[] = []
    const watcher = new StartingWatcher(service, (event, mode) => announced.push(`${event.title}:${mode}`))

    await watcher.tick(Date.parse('2026-12-01T10:00:30Z'))
    await watcher.tick(Date.parse('2026-12-01T10:01:00Z'))
    expect(announced).toEqual(['Comité:notify'])

    service.setAutoStart('off')
    const quiet = new StartingWatcher(service, (event) => announced.push(event.title))
    await quiet.tick(Date.parse('2026-12-01T10:00:30Z'))
    expect(announced).toEqual(['Comité:notify'])
  })
})
