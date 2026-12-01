/**
 * The `meik/1` wire protocol, mirrored from `meik_daemon.py`.
 *
 * One JSON object per line each way: commands carry `{cmd, payload}` and events
 * carry `{event, payload}`. Everything the front end knows about the engine
 * passes through these types, so a change in the daemon shows up here first.
 */
export const PROTOCOL_VERSION = 1

/**
 * A calendar event as the engine stores it with a meeting. The engine answers
 * with naive local times; the window sends Google's, with their offset.
 */
export interface MeetingCalendarEvent {
  id: string
  title: string
  start: string
  end: string
  link: string | null
}

export type EngineState =
  | 'idle'
  | 'starting'
  | 'recording'
  | 'stopping'
  | 'processing'
  | 'complete'
  | 'error'

export type EnginePhase = 'saving' | 'transcribing' | 'summarizing' | 'optimizing' | 'uploading' | null

export interface DeviceInfo {
  index: number
  name: string
  isDefault: boolean
}

export interface OptimizationReport {
  converted: string[]
  warnings: string[]
}

export interface Capabilities {
  loopback: string
  diarization: boolean
  cleanup: boolean
  fake: boolean
}

export interface ReadyPayload {
  protocol: number
  appVersion: string
  python: string
  outputRoot: string
  capabilities: Capabilities
}

export interface StatePayload {
  state: EngineState
  phase: EnginePhase
  title: string
  detail: string
}

export interface DevicesPayload {
  loopback: DeviceInfo[]
  microphones: DeviceInfo[]
  errors: string[]
}

export interface CaptureStartedPayload {
  systemName: string
  outputDir: string
}

export interface CaptureLevelsPayload {
  elapsed: number
  system: number
  microphone: number
  peaks: { system: number; microphone: number }
  silenceSeconds: number
  stalledSeconds: number
  voiceSilenceSeconds: number
  freeDiskGb: number | null
}

export interface CaptureNoticesPayload {
  notice: string | null
  popup: string | null
}

export interface CaptureSavedPayload {
  audioPath: string
  warnings: string[]
}

export interface ProgressPayload {
  processedSeconds?: number
  totalSeconds?: number
  /** Progress from completed stages when the operation has no measurable duration. */
  percent?: number
  detail?: string
}

export interface VoicePromptPayload {
  silenceSeconds: number
}

export interface MeetingCompletePayload {
  outputDir: string
  transcript: string
  report: string | null
  analysis: string | null
  optimization: OptimizationReport
  autoStopNotice: string | null
}

export interface FailedPayload {
  message: string
  optimization?: OptimizationReport
}

/** Outcome of writing the meeting to the client's Supabase registry. */
export interface CloudSyncedPayload {
  outputDir: string
  ok: boolean
  detail: string
  id: string | null
}

export interface MeetingSummary {
  dir: string
  /** Absolute folder, so the renderer never joins paths itself. */
  path: string
  title: string
  date: string
  durationSeconds: number | null
  hasTranscript: boolean
  hasReport: boolean
  hasImproved: boolean
  hasAnalysis: boolean
  audio: string | null
  tracks: string[]
  /** Parallel to `tracks`: "Yo", "Participantes". */
  trackLabels: string[]
  /** What the capture reported: a silent channel, a stream that failed to close. */
  warnings: string[]
  /** What the user decided about it: client, project, kind of meeting. */
  tags: string[]
  /** True when the meeting has notes; the text is read on demand. */
  hasNotes: boolean
  /** The names the user gave the voices of the meeting. */
  participants: string[]
  /** The calendar event it belongs to; its title is the meeting's unless renamed by hand. */
  calendarEvent: MeetingCalendarEvent | null
  /** The client glossaries this meeting inherits through its tags. */
  glossaries: string[]
}

/** One voice of a meeting, as the transcriber heard it and as the user named it. */
export interface Speaker {
  /** What the rename is keyed by: pyannote's label, or the track. */
  id: string
  /** The label it was transcribed with: "Participante 1", "Yo". */
  label: string
  /** The name the user gave it, or "" while it has none. */
  name: string
  segments: number
  /** Speaking time; null when the transcript carries no timing. */
  seconds: number | null
}

export interface ParticipantsPayload {
  dir: string
  speakers: Speaker[]
  /** Documents a model wrote with the names the transcript no longer has. */
  staleDocuments: Array<'report' | 'analysis'>
}

export interface MeetingsPayload {
  outputRoot: string
  meetings: MeetingSummary[]
  /** Every tag already used anywhere, so the editor can suggest them. */
  knownTags: string[]
}

export type DocumentKind = 'transcript' | 'improved' | 'report' | 'analysis'

export interface DocumentPayload {
  dir: string
  kind: DocumentKind
  path: string
  text: string
}

export interface SearchResult {
  dir: string
  title: string
  date: string
  /** The matching line, with «» around the words that matched, or null. */
  snippet: string | null
  /** Minute of the meeting where the words were said, when the index knows it. */
  startSeconds: number | null
  speaker: string
  /** How many fragments of that meeting matched. */
  matches: number
  /** `transcript` for something that was said, `notes` for something written. */
  kind: 'transcript' | 'notes'
  tags: string[]
}

export interface SearchPayload {
  query: string
  results: SearchResult[]
  /** `index` answers from SQLite; `scan` is the fallback that reads the files. */
  source: 'index' | 'scan'
}

export interface IndexReadyPayload {
  meetings: number
  segments: number
  indexed: number
  removed: number
}

export interface GlossaryEntry {
  term: string
  variants: string[]
}

export interface GlossaryPayload {
  path: string
  entries: GlossaryEntry[]
}

export interface ClientGlossary {
  id: string
  name: string
  /** The meeting tag that activates it; empty means it never applies alone. */
  tag: string
  entries: GlossaryEntry[]
}

export interface GlossariesPayload {
  path: string
  glossaries: ClientGlossary[]
}

export interface SettingsPayload {
  outputRoot: string
  language: string
  whisperModel: string
  device: string
  computeType: string
  diarization: boolean
  provider: string
  anthropicModel: string
  googleModel: string
  openrouterModel: string
  cleanupSupported: boolean
  thresholds: {
    silenceAutostopSeconds: number
    voicePromptSeconds: number
    loopbackStallSeconds: number
    systemVoiceNoticeSeconds: number
    maxRecordingSeconds: number
    minFreeDiskGb: number
    criticalFreeDiskGb: number
  }
  /** Linear amplitudes that decide "silent" and "very quiet" in the meters. */
  levels: { silencePeak: number; veryLowPeak: number }
  logPath: string | null
  ffmpeg: boolean
  /** The client's registry integration; the service key never travels. */
  supabase: SupabaseSettings
}

export interface SupabaseSettings {
  /** URL and service key are both set. */
  configured: boolean
  /** Every finished meeting is uploaded on its own. */
  enabled: boolean
  url: string
  cliente: string
  tipo: string
  fuente: string
  /** What the local "Yo" becomes in the registry. */
  userName: string
}

export interface FileProgressPayload {
  processedSeconds?: number
  totalSeconds?: number
  percent?: number
  detail?: string
}

export interface FileCompletePayload {
  source: string
  output: string
  outputDir: string
  format: FileOutputFormat
  text: string
}

/** Every event the daemon can emit, keyed by name. */
export interface EventPayloads {
  ready: ReadyPayload
  state: StatePayload
  devices: DevicesPayload
  'capture.started': CaptureStartedPayload
  'capture.levels': CaptureLevelsPayload
  'capture.notices': CaptureNoticesPayload
  'capture.saved': CaptureSavedPayload
  progress: ProgressPayload
  'voice.prompt': VoicePromptPayload
  'voice.dismiss': Record<string, never>
  'meeting.complete': MeetingCompletePayload
  'cloud.synced': CloudSyncedPayload
  failed: FailedPayload
  'optimize.complete': { outputDir: string; optimization: OptimizationReport }
  'remix.complete': { outputDir: string; optimization: OptimizationReport }
  'summarize.complete': { outputDir: string; documents: string[] }
  'title.suggested': { dir: string; title: string }
  'tags.updated': { dir: string; tags: string[] }
  notes: { dir: string; text: string }
  'notes.saved': { dir: string; text: string; chars: number }
  participants: ParticipantsPayload
  'participants.saved': ParticipantsPayload
  'calendar.matched': { linked: string[]; events: number }
  'index.ready': IndexReadyPayload
  glossaries: GlossariesPayload
  'transcribe.complete': { outputDir: string; transcript: string }
  meetings: MeetingsPayload
  document: DocumentPayload
  search: SearchPayload
  glossary: GlossaryPayload
  settings: SettingsPayload
  'files.progress': FileProgressPayload
  'files.complete': FileCompletePayload
}

export type EventName = keyof EventPayloads

/**
 * One inbound frame, correlated with its payload. A `switch` on `event`
 * narrows `payload`, which a plain `(event, payload)` pair cannot do.
 */
export type EngineEvent = { [K in EventName]: { event: K; payload: EventPayloads[K] } }[EventName]

/**
 * The preload only forwards these names, so a compromised renderer cannot ask
 * the main process to relay an arbitrary channel.
 */
export const EVENT_NAMES: readonly EventName[] = [
  'ready',
  'state',
  'devices',
  'capture.started',
  'capture.levels',
  'capture.notices',
  'capture.saved',
  'progress',
  'voice.prompt',
  'voice.dismiss',
  'meeting.complete',
  'cloud.synced',
  'failed',
  'optimize.complete',
  'remix.complete',
  'summarize.complete',
  'title.suggested',
  'tags.updated',
  'notes',
  'notes.saved',
  'participants',
  'participants.saved',
  'calendar.matched',
  'index.ready',
  'glossaries',
  'transcribe.complete',
  'meetings',
  'document',
  'search',
  'glossary',
  'settings',
  'files.progress',
  'files.complete',
]

export function isEventName(value: unknown): value is EventName {
  return typeof value === 'string' && (EVENT_NAMES as readonly string[]).includes(value)
}

export interface CaptureOptions {
  summary: boolean
  cleanup: boolean
  silenceStop: boolean
  voicePrompt: boolean
}

export type FileOutputFormat = 'txt' | 'srt' | 'vtt' | 'json'

/** The extensions the engine can transcribe and the formats it can write. */
export const FILE_INPUT_EXTENSIONS: readonly string[] = [
  '.mp4',
  '.mov',
  '.m4v',
  '.avi',
  '.mkv',
  '.flv',
  '.wmv',
  '.webm',
  '.3gp',
  '.mp3',
  '.wav',
  '.m4a',
  '.flac',
  '.ogg',
  '.opus',
  '.wma',
  '.aac',
  '.alac',
]

export const FILE_OUTPUT_FORMATS: readonly FileOutputFormat[] = ['txt', 'srt', 'vtt', 'json']

/** Payload accepted by each command; `undefined` when the command takes none. */
export interface CommandPayloads {
  hello: undefined
  'state.get': undefined
  'devices.list': undefined
  'capture.start': {
    loopbackIndex: number
    loopbackName?: string
    micIndex: number
    options?: Partial<CaptureOptions>
    /** The calendar event being recorded; it names the meeting. */
    calendarEvent?: MeetingCalendarEvent
  }
  'capture.stop': undefined
  'capture.voiceAnswer': { continue: boolean }
  'meetings.list': undefined
  'meetings.read': { dir: string; kind: DocumentKind }
  'meetings.rename': { dir: string; title: string }
  'meetings.delete': { dir: string }
  'meetings.transcribe': { dir: string }
  'meetings.optimize': { dir: string }
  'meetings.remix': { dir: string }
  /** `regenerate` rewrites both, keeping the previous ones as `*.anterior.md`. */
  'meetings.summarize': { dir: string; regenerate?: boolean }
  'meetings.suggestTitle': { dir: string }
  'meetings.setTags': { dir: string; tags: string[] }
  'meetings.notes': { dir: string }
  'meetings.saveNotes': { dir: string; text: string }
  'meetings.participants': { dir: string }
  /** Speaker id → name; an empty name gives the voice its label back. */
  'meetings.saveParticipants': { dir: string; names: Record<string, string> }
  /** `event: null` unlinks the meeting from its calendar event. */
  'meetings.setCalendarEvent': { dir: string; event: MeetingCalendarEvent | null }
  /** Links every meeting without an event to the one it was recorded in. */
  'meetings.matchCalendar': { events: MeetingCalendarEvent[] }
  'meetings.upload': { dir: string }
  'meetings.search': { query: string }
  'search.query': { query: string; tags?: string[] }
  'index.rebuild': undefined
  'glossary.list': undefined
  'glossary.save': { entries: GlossaryEntry[] }
  'glossaries.list': undefined
  'glossaries.save': { glossaries: ClientGlossary[] }
  'settings.get': undefined
  'files.transcribe': {
    path: string
    format: FileOutputFormat
    outputDir?: string
    /** Model size override; the engine's configured one when omitted. */
    model?: string
    language?: string
  }
  'app.quit': undefined
}

export type CommandName = keyof CommandPayloads

export const COMMAND_NAMES: readonly CommandName[] = [
  'hello',
  'state.get',
  'devices.list',
  'capture.start',
  'capture.stop',
  'capture.voiceAnswer',
  'meetings.list',
  'meetings.read',
  'meetings.rename',
  'meetings.delete',
  'meetings.transcribe',
  'meetings.optimize',
  'meetings.remix',
  'meetings.summarize',
  'meetings.suggestTitle',
  'meetings.setTags',
  'meetings.notes',
  'meetings.saveNotes',
  'meetings.participants',
  'meetings.saveParticipants',
  'meetings.setCalendarEvent',
  'meetings.matchCalendar',
  'meetings.upload',
  'meetings.search',
  'search.query',
  'index.rebuild',
  'glossary.list',
  'glossary.save',
  'glossaries.list',
  'glossaries.save',
  'settings.get',
  'files.transcribe',
  'app.quit',
]

export function isCommandName(value: unknown): value is CommandName {
  return typeof value === 'string' && (COMMAND_NAMES as readonly string[]).includes(value)
}

/** Lifecycle of the `meik_daemon.py` child process, as the window sees it. */
export type EngineStatus =
  | { kind: 'starting'; command: string }
  | { kind: 'ready'; ready: ReadyPayload; command: string }
  | { kind: 'stopped' }
  | { kind: 'failed'; message: string; command: string }

export interface AppInfo {
  version: string
  protocol: number
  root: string
  /** Absolute path of `.env`, so the window never joins paths itself. */
  envPath: string
  fake: boolean
  titleBarHeight: number
  logPath: string
  /** False until the window has walked through the welcome for the first time. */
  onboardingDone: boolean
}
