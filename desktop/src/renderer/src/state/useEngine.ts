import { useCallback, useEffect, useRef, useState } from 'react'
import type {
  CaptureLevelsPayload,
  CaptureNoticesPayload,
  CaptureSavedPayload,
  CommandName,
  CommandPayloads,
  DevicesPayload,
  DocumentPayload,
  EngineStatus,
  EventName,
  FailedPayload,
  FileCompletePayload,
  FileProgressPayload,
  GlossaryPayload,
  GlossariesPayload,
  MeetingCompletePayload,
  MeetingsPayload,
  OptimizationReport,
  ProgressPayload,
  ReadyPayload,
  SearchPayload,
  SettingsPayload,
  StatePayload,
  IndexReadyPayload,
  ParticipantsPayload,
  VoicePromptPayload,
} from '../../../shared/protocol'

export interface EngineLogEntry {
  id: number
  name: EventName
  text: string
}

export interface EngineSnapshot {
  status: EngineStatus
  ready: ReadyPayload | null
  state: StatePayload | null
  devices: DevicesPayload | null
  settings: SettingsPayload | null
  levels: CaptureLevelsPayload | null
  notices: CaptureNoticesPayload | null
  saved: CaptureSavedPayload | null
  progress: ProgressPayload | null
  complete: MeetingCompletePayload | null
  lastFailure: FailedPayload | null
  voicePrompt: VoicePromptPayload | null
  meetings: MeetingsPayload | null
  document: DocumentPayload | null
  search: SearchPayload | null
  /** What the last full reindex left in the search database. */
  indexReady: IndexReadyPayload | null
  /** The notes the engine just answered with, for the selected meeting. */
  notes: { dir: string; text: string } | null
  /** What the engine stored when the notes were saved. */
  notesSaved: { dir: string; text: string; chars: number } | null
  /** The voices of a meeting, as the engine last answered or saved them. */
  participants: ParticipantsPayload | null
  /** Only the answers to a rename: the transcripts on disk just changed. */
  participantsSaved: ParticipantsPayload | null
  /** What the last batch of calendar links did. */
  calendarMatched: { linked: string[]; events: number } | null
  /** The documents the last report request wrote, so their cache can be dropped. */
  summarizeComplete: { outputDir: string; documents: string[] } | null
  transcribeComplete: { outputDir: string; transcript: string } | null
  optimizeComplete: { outputDir: string; optimization: OptimizationReport } | null
  fileProgress: FileProgressPayload | null
  fileComplete: FileCompletePayload | null
  glossary: GlossaryPayload | null
  /** The client glossaries, and the general one is edited apart. */
  glossaries: GlossariesPayload | null
  log: EngineLogEntry[]
  restart: () => Promise<void>
  dismissVoicePrompt: () => void
  send: <K extends CommandName>(cmd: K, payload?: CommandPayloads[K]) => Promise<boolean>
}

const MAX_LOG = 40

/**
 * One subscription to the engine for the whole app. The main process owns the
 * child process; this only mirrors what it publishes so several screens can read
 * the same status without re-subscribing.
 */
export function useEngine(): EngineSnapshot {
  const [status, setStatus] = useState<EngineStatus>({ kind: 'stopped' })
  const [ready, setReady] = useState<ReadyPayload | null>(null)
  const [state, setState] = useState<StatePayload | null>(null)
  const [devices, setDevices] = useState<DevicesPayload | null>(null)
  const [settings, setSettings] = useState<SettingsPayload | null>(null)
  const [levels, setLevels] = useState<CaptureLevelsPayload | null>(null)
  const [notices, setNotices] = useState<CaptureNoticesPayload | null>(null)
  const [saved, setSaved] = useState<CaptureSavedPayload | null>(null)
  const [progress, setProgress] = useState<ProgressPayload | null>(null)
  const [complete, setComplete] = useState<MeetingCompletePayload | null>(null)
  const [lastFailure, setLastFailure] = useState<FailedPayload | null>(null)
  const [voicePrompt, setVoicePrompt] = useState<VoicePromptPayload | null>(null)
  const [meetings, setMeetings] = useState<MeetingsPayload | null>(null)
  const [document, setDocument] = useState<DocumentPayload | null>(null)
  const [search, setSearch] = useState<SearchPayload | null>(null)
  const [indexReady, setIndexReady] = useState<IndexReadyPayload | null>(null)
  const [notes, setNotes] = useState<{ dir: string; text: string } | null>(null)
  const [notesSaved, setNotesSaved] = useState<{ dir: string; text: string; chars: number } | null>(null)
  const [participants, setParticipants] = useState<ParticipantsPayload | null>(null)
  const [participantsSaved, setParticipantsSaved] = useState<ParticipantsPayload | null>(null)
  const [calendarMatched, setCalendarMatched] = useState<{ linked: string[]; events: number } | null>(null)
  const [summarizeComplete, setSummarizeComplete] = useState<{ outputDir: string; documents: string[] } | null>(null)
  const [transcribeComplete, setTranscribeComplete] = useState<{ outputDir: string; transcript: string } | null>(null)
  const [optimizeComplete, setOptimizeComplete] = useState<{
    outputDir: string
    optimization: OptimizationReport
  } | null>(null)
  const [fileProgress, setFileProgress] = useState<FileProgressPayload | null>(null)
  const [fileComplete, setFileComplete] = useState<FileCompletePayload | null>(null)
  const [glossary, setGlossary] = useState<GlossaryPayload | null>(null)
  const [glossaries, setGlossaries] = useState<GlossariesPayload | null>(null)
  const [log, setLog] = useState<EngineLogEntry[]>([])
  const nextId = useRef(0)

  const append = useCallback((name: EventName, text: string) => {
    nextId.current += 1
    setLog((current) => [{ id: nextId.current, name, text }, ...current].slice(0, MAX_LOG))
  }, [])

  useEffect(() => {
    void window.meik.engine.status().then(setStatus)

    const offStatus = window.meik.engine.onStatus(setStatus)
    const offEvent = window.meik.engine.onEvent((frame) => {
      switch (frame.event) {
        case 'ready':
          setReady(frame.payload)
          append(frame.event, `motor ${frame.payload.appVersion} · Python ${frame.payload.python}`)
          return
        case 'state':
          setState(frame.payload)
          setProgress(null)
          setFileProgress(null)
          append(frame.event, `${frame.payload.state}${frame.payload.phase ? ` · ${frame.payload.phase}` : ''}`)
          return
        case 'devices':
          setDevices(frame.payload)
          append(frame.event, `${frame.payload.loopback.length} salidas · ${frame.payload.microphones.length} micrófonos`)
          return
        case 'glossary':
          setGlossary(frame.payload)
          append(frame.event, `${frame.payload.entries.length} términos`)
          return
            case 'glossaries':
          setGlossaries(frame.payload)
          append(frame.event, `${frame.payload.glossaries.length} glosarios de cliente`)
          return
        case 'settings':
          setSettings(frame.payload)
          append(frame.event, `${frame.payload.provider} · ${frame.payload.whisperModel}`)
          return
        case 'capture.levels':
          setLevels(frame.payload)
          return
        case 'capture.notices':
          setNotices(frame.payload)
          return
        case 'capture.saved':
          setSaved(frame.payload)
          setNotices(null)
          append(frame.event, frame.payload.warnings.length === 0 ? 'sin avisos' : frame.payload.warnings[0]!)
          return
        case 'progress':
          setProgress(frame.payload)
          return
        case 'meeting.complete':
          setComplete(frame.payload)
          setProgress(null)
          append(frame.event, frame.payload.outputDir)
          return
        case 'voice.prompt':
          setVoicePrompt(frame.payload)
          return
        case 'voice.dismiss':
          setVoicePrompt(null)
          return
        case 'meetings':
          setMeetings(frame.payload)
          append(frame.event, `${frame.payload.meetings.length} reuniones`)
          return
        case 'document':
          setDocument(frame.payload)
          append(frame.event, `${frame.payload.kind} · ${frame.payload.dir}`)
          return
        case 'search':
          setSearch(frame.payload)
          append(frame.event, `${frame.payload.results.length} coincidencias`)
          return
            case 'index.ready':
          setIndexReady(frame.payload)
          append(frame.event, `${frame.payload.meetings} reuniones, ${frame.payload.segments} fragmentos`)
          return
            case 'notes':
          setNotes(frame.payload)
          return
            case 'notes.saved':
          // A new object every time, so the editor sees a save of the same
          // text twice as two answers.
          setNotesSaved({ ...frame.payload })
          append(frame.event, `${frame.payload.dir} Â· ${frame.payload.chars} caracteres`)
          return
        case 'participants':
          setParticipants(frame.payload)
          return
        case 'calendar.matched':
          setCalendarMatched({ ...frame.payload })
          append(frame.event, `${frame.payload.linked.length} reuniones vinculadas`)
          return
        case 'participants.saved':
          setParticipants(frame.payload)
          setParticipantsSaved({ ...frame.payload })
          append(frame.event, `${frame.payload.dir}: ${frame.payload.speakers.length} hablantes`)
          return
        case 'transcribe.complete':
          setTranscribeComplete(frame.payload)
          append(frame.event, frame.payload.outputDir)
          return
        case 'optimize.complete':
          setOptimizeComplete(frame.payload)
          append(frame.event, frame.payload.outputDir)
          return
        case 'remix.complete':
          // Same shape as an optimization: the folder's audio is now compressed.
          setOptimizeComplete(frame.payload)
          append(frame.event, frame.payload.outputDir)
          return
        case 'summarize.complete':
          // A new object every time: regenerating twice is two answers.
          setSummarizeComplete({ ...frame.payload })
          append(frame.event, frame.payload.documents.join(', '))
          return
        case 'title.suggested':
          append(frame.event, frame.payload.title)
          return
        case 'files.progress':
          setFileProgress(frame.payload)
          return
        case 'files.complete':
          setFileComplete(frame.payload)
          setFileProgress(null)
          append(frame.event, frame.payload.output)
          return
        case 'failed':
          setProgress(null)
          setFileProgress(null)
          setLastFailure(frame.payload)
          append(frame.event, frame.payload.message)
          return
        default:
          append(frame.event, '')
      }
    })

    // The main process starts the engine right after creating the window; this
    // covers a renderer that mounts late and is a no-op when it is already up.
    void window.meik.engine.start().then(setStatus)

    return () => {
      offStatus()
      offEvent()
    }
  }, [append])

  const restart = useCallback(async () => {
    setReady(null)
    setState(null)
    setDevices(null)
    setSettings(null)
    setLevels(null)
    setNotices(null)
    setSaved(null)
    setProgress(null)
    setComplete(null)
    setLastFailure(null)
    setVoicePrompt(null)
    setMeetings(null)
    setDocument(null)
    setSearch(null)
    setTranscribeComplete(null)
    setOptimizeComplete(null)
    setFileProgress(null)
    setFileComplete(null)
    setGlossary(null)
    setStatus(await window.meik.engine.restart())
  }, [])

  const dismissVoicePrompt = useCallback(() => setVoicePrompt(null), [])

  const send = useCallback(
    <K extends CommandName>(cmd: K, payload?: CommandPayloads[K]) => window.meik.engine.send(cmd, payload),
    [],
  )

  return {
    status,
    ready,
    state,
    devices,
    settings,
    levels,
    notices,
    saved,
    progress,
    complete,
    lastFailure,
    voicePrompt,
    meetings,
    document,
    search,
    indexReady,
    notes,
    notesSaved,
    participants,
    participantsSaved,
    calendarMatched,
    summarizeComplete,
    transcribeComplete,
    optimizeComplete,
    fileProgress,
    fileComplete,
    glossary,
    glossaries,
    log,
    restart,
    dismissVoicePrompt,
    send,
  }
}
