import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type { DocumentPayload, MeetingSummary, ParticipantsPayload } from '../../../shared/protocol'
import { documentKinds, groupByMonth, matchesMeeting, type MeetingGroup, type MeetingTab } from '../lib/meetings'
import { copyText } from '../lib/clipboard'
import type { EngineSnapshot } from '../state/useEngine'

/** Where the notes of the selected meeting stand, for the editor to show it. */
export type NotesState = 'idle' | 'saving' | 'saved'

export interface MeetingsController {
  meetings: MeetingSummary[]
  /** False until the engine has answered the first `meetings.list`. */
  loaded: boolean
  outputRoot: string | null
  filter: string
  setFilter: (value: string) => void
  groups: MeetingGroup[]
  /** Meetings matching the filter, in list order. */
  filtered: MeetingSummary[]
  selected: MeetingSummary | null
  selectedDir: string | null
  select: (dir: string | null) => void
  activeKind: MeetingTab | null
  setActiveKind: (kind: MeetingTab) => void
  document: DocumentPayload | null
  /** Every document read so far, keyed by `dir:kind`. */
  documents: Record<string, DocumentPayload>
  loadingDocument: boolean
  /** The notes of the selected meeting, or null while they are being read. */
  notes: string | null
  notesLoading: boolean
  /** Replaces the notes of the selected meeting; the editor debounces the call. */
  saveNotes: (dir: string, text: string) => Promise<void>
  notesState: NotesState
  /** True while the engine transcribes or optimizes, across the whole app. */
  busy: boolean
  busyLabel: string | null
  refresh: () => void
  rename: (dir: string, title: string) => Promise<void>
  /** Deletes the meeting folder; false when the engine rejected the command. */
  remove: (dir: string) => Promise<boolean>
  transcribe: (dir: string) => Promise<void>
  optimize: (dir: string) => Promise<void>
  /** Rebuilds the mixed track from the tracks a meeting still has. */
  remix: (dir: string) => Promise<void>
  /** Writes the report and the analysis the meeting is missing, or rewrites both. */
  summarize: (dir: string, options?: { regenerate?: boolean }) => Promise<void>
  /** The voices of the selected meeting, or null while they are being read. */
  participants: ParticipantsPayload | null
  /** Names the voices; the engine rewrites the transcripts with them. */
  saveParticipants: (dir: string, names: Record<string, string>) => Promise<void>
  /** The meeting goes back to the name the model or the transcript gives it. */
  unlinkCalendarEvent: (dir: string) => Promise<void>
  /** Asks the provider for a name for the meeting. */
  suggestTitle: (dir: string) => Promise<void>
  /** Replaces the tags of the meeting with `tags`. */
  setTags: (dir: string, tags: string[]) => Promise<void>
  /** Every tag already used in the library, most used first. */
  knownTags: string[]
  openFolder: (meeting: MeetingSummary) => Promise<void>
  copyDocument: () => Promise<boolean>
  /** True for a couple of seconds after a successful copy. */
  copied: boolean
}

function documentKey(dir: string, kind: MeetingTab): string {
  return `${dir}:${kind}`
}

/**
 * The meeting library: the list the engine publishes, the document cache and the
 * actions that change a folder on disk.
 *
 * Documents are cached per `dir:kind` because switching tabs should not ask the
 * engine again, and dropped per folder after a transcribe or an optimize, because
 * those commands rewrite exactly the files the cache holds.
 */
export function useMeetings(engine: EngineSnapshot): MeetingsController {
  const { send, status, state, meetings: payload, document, transcribeComplete, optimizeComplete } = engine
  const [filter, setFilter] = useState('')
  const [selectedDir, setSelectedDir] = useState<string | null>(null)
  const [activeKind, setActiveKindState] = useState<MeetingTab | null>(null)
  const [documents, setDocuments] = useState<Record<string, DocumentPayload>>({})
  const [pending, setPending] = useState<string | null>(null)
  const [notes, setNotes] = useState<Record<string, string>>({})
  const [notesPending, setNotesPending] = useState<string | null>(null)
  const [notesState, setNotesState] = useState<NotesState>('idle')
  const [participants, setParticipants] = useState<Record<string, ParticipantsPayload>>({})
  // Bumped when the open documents changed on disk, so the open tab reads again.
  const [documentsVersion, setDocumentsVersion] = useState(0)
  const [copied, setCopied] = useState(false)

  const ready = status.kind === 'ready'
  const requested = useRef(false)

  useEffect(() => {
    if (!ready) {
      requested.current = false
      return
    }
    if (requested.current) return
    requested.current = true
    void send('meetings.list')
  }, [ready, send])

  const meetings = payload?.meetings ?? []
  const outputRoot = payload?.outputRoot ?? null

  // Keep the previous selection when it still exists; otherwise take the newest.
  const selected = useMemo(() => {
    if (selectedDir) {
      const found = meetings.find((meeting) => meeting.dir === selectedDir)
      if (found) return found
    }
    return null
  }, [meetings, selectedDir])

  const kinds = selected ? documentKinds(selected) : []

  // A tab that no longer exists (or a new meeting) falls back to the first one.
  useEffect(() => {
    if (kinds.length === 0) return
    if (activeKind && kinds.includes(activeKind)) return
    setActiveKindState(kinds[0]!)
  }, [selected?.dir, kinds.join(','), activeKind])

  // A transcript that just appeared is what the user was waiting for: the notes
  // tab was only selected because the meeting had nothing else to show.
  const previousTranscript = useRef<{ dir: string; has: boolean }>({ dir: '', has: false })
  useEffect(() => {
    if (!selected) return
    const before = previousTranscript.current
    previousTranscript.current = { dir: selected.dir, has: selected.hasTranscript }
    if (before.dir === selected.dir && !before.has && selected.hasTranscript && activeKind === 'notes') {
      setActiveKindState('transcript')
    }
  }, [selected?.dir, selected?.hasTranscript, activeKind])

  const currentKey = selected && activeKind ? documentKey(selected.dir, activeKind) : null
  const cached = currentKey ? documents[currentKey] ?? null : null
  const notesText = selected && activeKind === 'notes' ? notes[selected.dir] ?? null : null

  useEffect(() => {
    if (!selected || !activeKind || !currentKey) return
    // The notes are not a file in the folder: they travel inside meeting.json.
    if (activeKind === 'notes') {
      if (notes[selected.dir] !== undefined) return
      setNotesPending(selected.dir)
      void send('meetings.notes', { dir: selected.dir })
      return
    }
    if (documents[currentKey]) return
    setPending(currentKey)
    void send('meetings.read', { dir: selected.dir, kind: activeKind })
    // The cache is read, not depended on: the `document` event fills it.
  }, [selected?.dir, activeKind, currentKey, send, documentsVersion])

  // The voices are read once per meeting that has a transcript to read them from.
  useEffect(() => {
    if (!selected?.hasTranscript || participants[selected.dir]) return
    void send('meetings.participants', { dir: selected.dir })
  }, [selected?.dir, selected?.hasTranscript, send])

  useEffect(() => {
    if (!engine.participants) return
    const answer = engine.participants
    setParticipants((current) => ({ ...current, [answer.dir]: answer }))
  }, [engine.participants])

  // Naming the voices rewrote the transcripts the cache holds.
  useEffect(() => {
    const saved = engine.participantsSaved
    if (!saved) return
    setDocuments((current) => dropDirectory(current, saved.dir))
    setDocumentsVersion((version) => version + 1)
  }, [engine.participantsSaved])

  useEffect(() => {
    const completed = engine.summarizeComplete
    if (!completed) return
    const name = folderName(completed.outputDir)
    setDocuments((current) => dropDirectory(current, name))
    setDocumentsVersion((version) => version + 1)
    // The report is no longer older than the names: ask again whether it is stale.
    void send('meetings.participants', { dir: name })
  }, [engine.summarizeComplete, send])

  // The engine answers one document at a time; keep the last few around.
  useEffect(() => {
    if (!document) return
    setDocuments((current) => ({ ...current, [documentKey(document.dir, document.kind)]: document }))
    setPending((current) => (current === documentKey(document.dir, document.kind) ? null : current))
  }, [document])

  useEffect(() => {
    if (!engine.notes) return
    const { dir, text } = engine.notes
    setNotes((current) => ({ ...current, [dir]: text }))
    setNotesPending((current) => (current === dir ? null : current))
  }, [engine.notes])

  // The engine answers a save with what it stored, which is the truth: it is the
  // one that normalises the line endings and enforces the length.
  useEffect(() => {
    if (!engine.notesSaved) return
    const { dir, text } = engine.notesSaved
    setNotes((current) => ({ ...current, [dir]: text }))
    setNotesState('saved')
  }, [engine.notesSaved])

  // Transcribing and optimizing rewrite documents and flags: refresh both.
  const lastTranscribed = useRef<string | null>(null)
  useEffect(() => {
    if (!transcribeComplete || lastTranscribed.current === transcribeComplete.outputDir) return
    lastTranscribed.current = transcribeComplete.outputDir
    setDocuments((current) => dropDirectory(current, transcribeComplete.outputDir))
    void send('meetings.list')
  }, [transcribeComplete, send])

  const lastOptimized = useRef<string | null>(null)
  useEffect(() => {
    if (!optimizeComplete || lastOptimized.current === optimizeComplete.outputDir) return
    lastOptimized.current = optimizeComplete.outputDir
    void send('meetings.list')
  }, [optimizeComplete, send])

  // A capture that just finished is a meeting that just appeared.
  const lastComplete = useRef<string | null>(null)
  useEffect(() => {
    const completed = engine.complete
    if (!completed || lastComplete.current === completed.outputDir) return
    lastComplete.current = completed.outputDir
    void send('meetings.list')
  }, [engine.complete, send])

  const setActiveKind = useCallback((kind: MeetingTab) => {
    setActiveKindState(kind)
    setNotesState('idle')
  }, [])

  const filtered = useMemo(
    () => (filter.trim() ? meetings.filter((meeting) => matchesMeeting(meeting, filter)) : meetings),
    [meetings, filter],
  )
  const groups = useMemo(() => groupByMonth(filtered), [filtered])

  const busy = state?.state === 'processing' || state?.state === 'recording' || state?.state === 'stopping'
  const busyLabel =
    state?.state === 'recording'
      ? 'Hay una captura en curso'
      : state?.state === 'processing'
        ? state.title
        : null

  const refresh = useCallback(() => {
    void send('meetings.list')
  }, [send])

  const rename = useCallback(
    async (dir: string, title: string) => {
      const trimmed = title.trim()
      if (!trimmed) return
      setDocuments((current) => dropDirectory(current, dir))
      await send('meetings.rename', { dir, title: trimmed })
    },
    [send],
  )

  const transcribe = useCallback(
    async (dir: string) => {
      await send('meetings.transcribe', { dir })
    },
    [send],
  )

  const remove = useCallback(
    async (dir: string) => {
      // The folder may disappear: drop its cached documents. The selection is
      // left alone so a deletion the engine refuses keeps the detail open.
      setDocuments((current) => dropDirectory(current, dir))
      return send('meetings.delete', { dir })
    },
    [send],
  )

  const optimize = useCallback(
    async (dir: string) => {
      await send('meetings.optimize', { dir })
    },
    [send],
  )

  const remix = useCallback(
    async (dir: string) => {
      await send('meetings.remix', { dir })
    },
    [send],
  )

  const summarize = useCallback(
    async (dir: string, options: { regenerate?: boolean } = {}) => {
      await send('meetings.summarize', options.regenerate ? { dir, regenerate: true } : { dir })
    },
    [send],
  )

  const saveParticipants = useCallback(
    async (dir: string, names: Record<string, string>) => {
      await send('meetings.saveParticipants', { dir, names })
    },
    [send],
  )

  const unlinkCalendarEvent = useCallback(
    async (dir: string) => {
      await send('meetings.setCalendarEvent', { dir, event: null })
    },
    [send],
  )

  const suggestTitle = useCallback(
    async (dir: string) => {
      await send('meetings.suggestTitle', { dir })
    },
    [send],
  )

  const setTags = useCallback(
    async (dir: string, tags: string[]) => {
      await send('meetings.setTags', { dir, tags })
    },
    [send],
  )

  const saveNotes = useCallback(
    async (dir: string, text: string) => {
      setNotesState('saving')
      // Show what was typed immediately; the engine's answer confirms it.
      setNotes((current) => ({ ...current, [dir]: text }))
      await send('meetings.saveNotes', { dir, text })
    },
    [send],
  )

  const openFolder = useCallback(async (meeting: MeetingSummary) => {
    await window.meik.app.openPath(meeting.path)
  }, [])

  const copyDocument = useCallback(async () => {
    if (!cached) return false
    const ok = await copyText(cached.text)
    if (ok) {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }
    return ok
  }, [cached])

  return {
    meetings,
    loaded: payload !== null,
    outputRoot,
    filter,
    setFilter,
    groups,
    filtered,
    selected,
    selectedDir: selected?.dir ?? null,
    select: setSelectedDir,
    activeKind,
    setActiveKind,
    document: cached,
    documents,
    loadingDocument: Boolean(pending),
    notes: notesText,
    saveNotes,
    notesState,
    notesLoading: selected !== null && notesPending === selected.dir,
    busy,
    busyLabel,
    refresh,
    rename,
    remove,
    transcribe,
    optimize,
    remix,
    summarize,
    participants: selected ? participants[selected.dir] ?? null : null,
    saveParticipants,
    unlinkCalendarEvent,
    suggestTitle,
    setTags,
    knownTags: payload?.knownTags ?? [],
    openFolder,
    copyDocument,
    copied,
  }
}

/** The folder name of an absolute meeting path, which is how the cache is keyed. */
function folderName(directory: string): string {
  return directory.split(/[\\/]/).filter(Boolean).at(-1) ?? directory
}

/** Forget the cached documents of one folder, whose files just changed. */
function dropDirectory(
  documents: Record<string, DocumentPayload>,
  directory: string,
): Record<string, DocumentPayload> {
  // The engine reports absolute paths for the completed command, while the cache
  // is keyed by folder name.
  const name = folderName(directory)
  const next: Record<string, DocumentPayload> = {}
  for (const [key, value] of Object.entries(documents)) {
    if (!key.startsWith(`${name}:`)) next[key] = value
  }
  return next
}
