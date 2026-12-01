import type { ConfigPatch, ConfigSaveResult, ConfigSnapshot } from './config'
import type {
  AutoStartMode,
  CalendarActionResult,
  CalendarEventsResult,
  CalendarStarting,
  CalendarStatus,
} from './calendar'
import type { ModelsResult } from './models'
import type {
  AppInfo,
  CommandName,
  CommandPayloads,
  EngineEvent,
  EngineStatus,
  EventName,
} from './protocol'

/**
 * What `contextBridge` exposes as `window.meik`.
 *
 * The preload implements this interface, so a channel that is not declared here
 * cannot reach the renderer, and the renderer sees a typed surface instead of
 * `ipcRenderer`.
 */
export interface MeikApi {
  platform: NodeJS.Platform
  commands: readonly CommandName[]
  events: readonly EventName[]
  app: {
    info(): Promise<AppInfo>
    /** Open a folder or file with the OS handler; false when it failed. */
    openPath(path: string): Promise<boolean>
    /** Bring the main window back, used by the compact recording pill. */
    showMain(): Promise<boolean>
    /** Native "open file" dialog filtered to the formats the engine accepts. */
    openFile(): Promise<string | null>
    /** Native "choose folder" dialog. */
    pickFolder(): Promise<string | null>
    /**
     * The absolute path of a dropped file. Electron removed `File.path`, so the
     * preload resolves it with `webUtils.getPathForFile`.
     */
    /** The absolute path of a dropped file. Electron removed `File.path`, so the
     * preload resolves it with `webUtils.getPathForFile`. */
    pathForFile(file: File): string
    /** Marks the welcome as seen, so it does not come back on the next launch. */
    completeOnboarding(): Promise<boolean>
  }
  engine: {
    status(): Promise<EngineStatus>
    start(): Promise<EngineStatus>
    restart(): Promise<EngineStatus>
    send<K extends CommandName>(cmd: K, payload?: CommandPayloads[K]): Promise<boolean>
    onStatus(callback: (status: EngineStatus) => void): () => void
    onEvent(callback: (frame: EngineEvent) => void): () => void
  }
  config: {
    /** The editable fields plus what the window has already written. */
    read(): Promise<ConfigSnapshot>
    /** All or nothing: a rejected field writes nothing. */
    save(patch: ConfigPatch): Promise<ConfigSaveResult>
  }
  models: {
    /** The OpenRouter catalog, from cache unless a refresh is asked for. */
    list(options?: { refresh?: boolean }): Promise<ModelsResult>
  }
  calendar: {
    status(): Promise<CalendarStatus>
    /** Stores the OAuth client; an omitted secret keeps the one stored. */
    saveClient(clientId: string, clientSecret?: string): Promise<CalendarActionResult>
    setAutoStart(mode: AutoStartMode): Promise<CalendarActionResult>
    /** Opens Google's consent page in the browser and resolves when it comes back. */
    connect(): Promise<CalendarActionResult>
    disconnect(): Promise<CalendarActionResult>
    /** Timed events of the primary calendar between two instants. */
    events(from: string, to: string): Promise<CalendarEventsResult>
    /** The event announced as starting before this window was listening, if any. */
    lastStarting(): Promise<CalendarStarting | null>
    onStarting(callback: (starting: CalendarStarting) => void): () => void
  }
}
