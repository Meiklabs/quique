import { useCallback, useEffect, useRef, useState } from 'react'
import type { CaptureOptions, DeviceInfo, MeetingCalendarEvent } from '../../../shared/protocol'
import type { EngineSnapshot } from '../state/useEngine'

export interface CaptureController {
  loopback: DeviceInfo[]
  microphones: DeviceInfo[]
  errors: string[]
  loopbackIndex: number | null
  microphoneIndex: number | null
  selectLoopback: (index: number) => void
  selectMicrophone: (index: number) => void
  options: CaptureOptions
  setOption: (key: keyof CaptureOptions, value: boolean) => void
  /** False when the configured provider has no cleanup pass to offer. */
  cleanupAvailable: boolean
  busy: boolean
  canStart: boolean
  canStop: boolean
  refreshDevices: () => Promise<void>
  /** Starts recording; the calendar event, when given, names the meeting. */
  start: (calendarEvent?: MeetingCalendarEvent | null) => Promise<void>
  stop: () => Promise<void>
  answerVoice: (keepGoing: boolean) => Promise<void>
  openResults: () => Promise<void>
}

const DEFAULT_OPTIONS: CaptureOptions = {
  summary: true,
  cleanup: true,
  silenceStop: true,
  voicePrompt: true,
}

/** Stable identities so the effects below do not re-run on every render. */
const NO_DEVICES: DeviceInfo[] = []
const NO_ERRORS: string[] = []

function pickDefault(devices: DeviceInfo[], current: number | null): number | null {
  if (current !== null && devices.some((device) => device.index === current)) return current
  const preferred = devices.find((device) => device.isDefault) ?? devices[0]
  return preferred ? preferred.index : null
}

/**
 * Device selection and session options for the capture screen.
 *
 * The engine is the source of truth for everything that happens *during* a
 * capture (levels, notices, progress); this only tracks what the user picks
 * before pressing start. The guards mirror the daemon's own, so a disabled
 * button and a rejected command never disagree.
 */
export function useCapture(engine: EngineSnapshot): CaptureController {
  const { send, status, devices, settings, dismissVoicePrompt } = engine
  const [loopbackIndex, setLoopbackIndex] = useState<number | null>(null)
  const [microphoneIndex, setMicrophoneIndex] = useState<number | null>(null)
  const [options, setOptions] = useState<CaptureOptions>(DEFAULT_OPTIONS)

  const loopback = devices?.loopback ?? NO_DEVICES
  const microphones = devices?.microphones ?? NO_DEVICES
  const errors = devices?.errors ?? NO_ERRORS

  const ready = status.kind === 'ready'
  const requested = useRef(false)

  // Ask once per engine lifetime: after a restart the devices may differ.
  useEffect(() => {
    if (!ready) {
      requested.current = false
      return
    }
    if (requested.current) return
    requested.current = true
    void send('devices.list')
    void send('settings.get')
  }, [ready, send])

  // Follow the engine's defaults until the user picks something else.
  useEffect(() => {
    setLoopbackIndex((current) => pickDefault(loopback, current))
  }, [loopback])

  useEffect(() => {
    setMicrophoneIndex((current) => pickDefault(microphones, current))
  }, [microphones])

  const cleanupAvailable = settings?.cleanupSupported ?? true

  // Requesting a cleanup pass the provider cannot run would fail silently.
  useEffect(() => {
    if (cleanupAvailable) return
    setOptions((current) => (current.cleanup ? { ...current, cleanup: false } : current))
  }, [cleanupAvailable])

  const state = engine.state?.state ?? 'idle'
  const busy = state === 'starting' || state === 'recording' || state === 'stopping' || state === 'processing'
  const canStart = !busy && ready && loopbackIndex !== null && microphoneIndex !== null
  const canStop = state === 'recording'

  const refreshDevices = useCallback(async () => {
    await send('devices.list')
  }, [send])

  const start = useCallback(
    async (calendarEvent?: MeetingCalendarEvent | null) => {
      if (loopbackIndex === null || microphoneIndex === null) return
      const chosen = loopback.find((device) => device.index === loopbackIndex)
      await send('capture.start', {
        loopbackIndex,
        loopbackName: chosen?.name,
        micIndex: microphoneIndex,
        options,
        ...(calendarEvent ? { calendarEvent } : {}),
      })
    },
    [send, loopback, loopbackIndex, microphoneIndex, options],
  )

  const stop = useCallback(async () => {
    await send('capture.stop')
  }, [send])

  const answerVoice = useCallback(
    async (keepGoing: boolean) => {
      await send('capture.voiceAnswer', { continue: keepGoing })
      dismissVoicePrompt()
    },
    [send, dismissVoicePrompt],
  )

  const openResults = useCallback(async () => {
    const target = engine.complete?.outputDir ?? engine.ready?.outputRoot
    if (target) await window.meik.app.openPath(target)
  }, [engine.complete, engine.ready])

  const setOption = useCallback((key: keyof CaptureOptions, value: boolean) => {
    setOptions((current) => ({ ...current, [key]: value }))
  }, [])

  return {
    loopback,
    microphones,
    errors,
    loopbackIndex,
    microphoneIndex,
    selectLoopback: setLoopbackIndex,
    selectMicrophone: setMicrophoneIndex,
    options,
    setOption,
    cleanupAvailable,
    busy,
    canStart,
    canStop,
    refreshDevices,
    start,
    stop,
    answerVoice,
    openResults,
  }
}
