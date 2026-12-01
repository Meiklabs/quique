import { contextBridge, ipcRenderer, webUtils } from 'electron'
import { COMMAND_NAMES, EVENT_NAMES, isCommandName, isEventName } from '../shared/protocol'
import type { MeikApi } from '../shared/api'
import type { AutoStartMode, CalendarStarting } from '../shared/calendar'
import type { ConfigPatch } from '../shared/config'
import type { CommandName, CommandPayloads, EngineEvent, EngineStatus } from '../shared/protocol'

/**
 * Every channel the renderer may use. Anything else stays in the main process.
 */
const api: MeikApi = {
  platform: process.platform,
  commands: COMMAND_NAMES,
  events: EVENT_NAMES,
  app: {
    info: () => ipcRenderer.invoke('app:info'),
    openPath: (path: string) => ipcRenderer.invoke('app:open-path', path),
    showMain: () => ipcRenderer.invoke('app:show-main'),
    completeOnboarding: () => ipcRenderer.invoke('app:complete-onboarding'),
    openFile: () => ipcRenderer.invoke('app:open-file'),
    pickFolder: () => ipcRenderer.invoke('app:pick-folder'),
    pathForFile: (file: File) => {
      try {
        return webUtils.getPathForFile(file)
      } catch {
        // A File that never came from the OS (a synthesised drop) has no path.
        return ''
      }
    },
  },
  config: {
    read: () => ipcRenderer.invoke('config:read'),
    save: (patch: ConfigPatch) => ipcRenderer.invoke('config:save', patch),
  },
  models: {
    list: (options?: { refresh?: boolean }) => ipcRenderer.invoke('models:list', options ?? {}),
  },
  calendar: {
    status: () => ipcRenderer.invoke('calendar:status'),
    saveClient: (clientId: string, clientSecret?: string) =>
      ipcRenderer.invoke('calendar:save-client', { clientId, clientSecret }),
    setAutoStart: (mode: AutoStartMode) => ipcRenderer.invoke('calendar:set-auto-start', mode),
    connect: () => ipcRenderer.invoke('calendar:connect'),
    disconnect: () => ipcRenderer.invoke('calendar:disconnect'),
    events: (from: string, to: string) => ipcRenderer.invoke('calendar:events', { from, to }),
    lastStarting: () => ipcRenderer.invoke('calendar:last-starting'),
    onStarting: (callback: (starting: CalendarStarting) => void) => {
      const listener = (_event: unknown, starting: CalendarStarting) => callback(starting)
      ipcRenderer.on('calendar:starting', listener)
      return () => ipcRenderer.removeListener('calendar:starting', listener)
    },
  },
  engine: {
    status: () => ipcRenderer.invoke('engine:status'),
    start: () => ipcRenderer.invoke('engine:start'),
    restart: () => ipcRenderer.invoke('engine:restart'),
    send: <K extends CommandName>(cmd: K, payload?: CommandPayloads[K]) => {
      if (!isCommandName(cmd)) return Promise.resolve(false)
      return ipcRenderer.invoke('engine:send', cmd, payload)
    },
    onStatus: (callback: (status: EngineStatus) => void) => {
      const listener = (_event: unknown, status: EngineStatus) => callback(status)
      ipcRenderer.on('engine:status-changed', listener)
      return () => ipcRenderer.removeListener('engine:status-changed', listener)
    },
    onEvent: (callback: (frame: EngineEvent) => void) => {
      const listener = (_event: unknown, frame: { event?: unknown; payload?: unknown }) => {
        if (!isEventName(frame.event)) return
        callback({ event: frame.event, payload: frame.payload ?? {} } as EngineEvent)
      }
      ipcRenderer.on('engine:event', listener)
      return () => ipcRenderer.removeListener('engine:event', listener)
    },
  },
}

contextBridge.exposeInMainWorld('meik', api)
