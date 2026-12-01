import { app, BrowserWindow, dialog, ipcMain, Notification, protocol, safeStorage, screen, shell } from 'electron'
import type { OpenDialogOptions } from 'electron'
import { createReadStream, readFileSync, writeFileSync } from 'node:fs'
import { stat } from 'node:fs/promises'
import { isAbsolute, join, resolve } from 'node:path'
import { Readable } from 'node:stream'
import { EngineBackend } from './backend'
import { AUDIO_SCHEME, audioContentType, isInside, parseRange, resolveAudioTarget } from './audio'
import { CalendarService, StartingWatcher } from './calendar'
import { loadCatalog } from './modelCatalog'
import { engineFake, engineLogPath, ensureUserPaths, markOnboardingDone, projectRoot, readOnboardingDone } from './paths'
import {
  engineEnv,
  readOverrides,
  readSecrets,
  saveOverrides,
  saveSecrets,
  secretHint,
  type Sealer,
} from './settingsStore'
import { TITLE_BAR_HEIGHT, windowChrome } from './window'
import type {
  AutoStartMode,
  CalendarActionResult,
  CalendarEventInfo,
  CalendarStarting,
  CalendarStatus,
} from '../shared/calendar'
import { SECRET_FIELDS, SETTING_FIELDS, type ConfigSaveResult, type ConfigSnapshot } from '../shared/config'
import {
  FILE_INPUT_EXTENSIONS,
  isCommandName,
  PROTOCOL_VERSION,
  type CommandName,
  type EngineStatus,
  type StatePayload,
} from '../shared/protocol'

/** Keep the taskbar entry grouped with the Tkinter app that came before. */
const APP_ID = 'MeikLabs.Transcriptor'

const COMPACT_WIDTH = 320
const COMPACT_HEIGHT = 116

interface WindowState {
  width: number
  height: number
  x?: number
  y?: number
  maximized?: boolean
}

let mainWindow: BrowserWindow | null = null
let compactWindow: BrowserWindow | null = null
let backend: EngineBackend | null = null
let calendarWatcher: StartingWatcher | null = null
/** The last event announced as starting, for a window that was not listening yet. */
let lastStarting: CalendarStarting | null = null
let allowQuit = false
/** Latest state the engine published; the compact window depends on it. */
let captureState: StatePayload | null = null
/** Where the engine writes meetings; `meik-audio://` and `open-path` respect it. */
let engineOutputRoot: string | null = null
/**
 * Files and folders the user picked through a native dialog. Opening them is
 * what the button says it does; a path the renderer invented is not.
 */
const pickedPaths = new Set<string>()

/**
 * The keys are sealed with the OS keyring (DPAPI on Windows, the Keychain on a
 * Mac) so `secrets.json` is useless off this machine.
 */
const sealer: Sealer = {
  available: () => safeStorage.isEncryptionAvailable(),
  seal: (text) => safeStorage.encryptString(text).toString('base64'),
  open: (sealed) => safeStorage.decryptString(Buffer.from(sealed, 'base64')),
}

function configPaths(): { settings: string; secrets: string } {
  const profile = app.getPath('userData')
  return { settings: join(profile, 'settings.json'), secrets: join(profile, 'secrets.json') }
}

function configSnapshot(): ConfigSnapshot {
  const paths = configPaths()
  const secrets = readSecrets(paths.secrets, sealer)
  return {
    fields: SETTING_FIELDS,
    overrides: readOverrides(paths.settings),
    secrets: SECRET_FIELDS.map((field) => ({
      key: field.key,
      set: field.key in secrets,
      hint: secrets[field.key] ? secretHint(secrets[field.key]!) : null,
    })),
    secretsAvailable: sealer.available(),
  }
}

function rememberPicked(target: string): void {
  pickedPaths.add(resolve(target))
  pickedPaths.add(resolve(target, '..'))
}

/** Whether `open-path` may hand this path to the OS. */
function isOpenable(target: string): boolean {
  const resolved = resolve(target)
  if (isInside(projectRoot(), resolved)) return true
  if (engineOutputRoot !== null && isInside(engineOutputRoot, resolved)) return true
  for (const picked of pickedPaths) {
    if (picked === resolved || isInside(picked, resolved)) return true
  }
  return false
}

// The audio scheme must be declared before the app is ready, and it has to be
// "standard" for the host/path split the resolver relies on.
protocol.registerSchemesAsPrivileged([
  {
    scheme: AUDIO_SCHEME,
    privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true },
  },
])

const stateFile = () => join(app.getPath('userData'), 'window-state.json')

function readWindowState(): WindowState {
  try {
    const parsed = JSON.parse(readFileSync(stateFile(), 'utf8')) as Partial<WindowState>
    if (typeof parsed.width === 'number' && typeof parsed.height === 'number') {
      return {
        width: parsed.width,
        height: parsed.height,
        x: typeof parsed.x === 'number' ? parsed.x : undefined,
        y: typeof parsed.y === 'number' ? parsed.y : undefined,
        maximized: parsed.maximized === true,
      }
    }
  } catch {
    // First run, or a corrupted file: fall back to the defaults.
  }
  return { width: 1080, height: 760 }
}

function saveWindowState(target: BrowserWindow): void {
  if (target.isDestroyed() || target.isFullScreen()) return
  try {
    const bounds = target.getNormalBounds()
    const state: WindowState = { ...bounds, maximized: target.isMaximized() }
    writeFileSync(stateFile(), JSON.stringify(state), 'utf8')
  } catch {
    // A read-only profile directory must not stop the app from closing.
  }
}

/** Every window hears the engine: the capture screen and the compact pill. */
function broadcast(channel: string, ...args: unknown[]): void {
  for (const target of BrowserWindow.getAllWindows()) {
    if (!target.isDestroyed()) target.webContents.send(channel, ...args)
  }
}

function createEngine(): EngineBackend {
  const engine = new EngineBackend({
    root: projectRoot(),
    fake: engineFake(),
    log: (line) => console.error(`[motor] ${line}`),
    // Read on every start, not once: saving in the window and restarting the
    // engine is what applies a change.
    env: () => {
      const paths = configPaths()
      return engineEnv(readOverrides(paths.settings), readSecrets(paths.secrets, sealer))
    },
  })
  engine.onStatus((status: EngineStatus) => {
    // The window is the only UI; this is how a headless run and the log tell
    // whether the engine came up.
    const detail = status.kind === 'ready' ? ` (Python ${status.ready.python})` : ''
    console.error(`[motor] ${status.kind}${detail}`)
    broadcast('engine:status-changed', status)
  })
  engine.onEvent((frame) => {
    if (frame.event === 'state') {
      captureState = frame.payload
      if (frame.payload.state !== 'recording') hideCompact()
    }
  // The engine sends the root as it sees it, which is absolute; a relative one
  // would be resolved against whatever directory Electron was started in.
  if (frame.event === 'ready') {
    engineOutputRoot = isAbsolute(frame.payload.outputRoot)
      ? frame.payload.outputRoot
      : resolve(projectRoot(), frame.payload.outputRoot)
  }
    broadcast('engine:event', frame)
  })
  return engine
}

/**
 * Serve the meeting audio to the `<audio>` element without handing the renderer
 * a filesystem path. Range requests are what make seeking usable on a 20-40 MB
 * MP3, so a partial request gets a 206 with the slice it asked for.
 */
function registerAudioProtocol(): void {
  protocol.handle(AUDIO_SCHEME, async (request) => {
    const root = engineOutputRoot
    if (!root) return new Response('El motor todavía no está listo.', { status: 503 })

    const target = resolveAudioTarget(request.url, root)
    if (!target) return new Response('Ruta de audio no permitida.', { status: 403 })

    let size: number
    try {
      const info = await stat(target.path)
      if (!info.isFile()) return new Response('No es un archivo.', { status: 404 })
      size = info.size
    } catch {
      console.error(`[audio] no se encontró ${target.path}`)
      return new Response('Audio no encontrado.', { status: 404 })
    }

    const type = audioContentType(target.path)
    const range = parseRange(request.headers.get('range'), size)
    if (range && 'unsatisfiable' in range) {
      return new Response(null, { status: 416, headers: { 'content-range': `bytes */${size}` } })
    }
    if (range) {
      return new Response(streamFile(target.path, range.start, range.end), {
        status: 206,
        headers: {
          'content-type': type,
          'content-length': String(range.length),
          'content-range': `bytes ${range.start}-${range.end}/${size}`,
          'accept-ranges': 'bytes',
        },
      })
    }
    return new Response(streamFile(target.path), {
      headers: { 'content-type': type, 'content-length': String(size), 'accept-ranges': 'bytes' },
    })
  })
}

function streamFile(path: string, start?: number, end?: number): ReadableStream {
  const options = start === undefined || end === undefined ? {} : { start, end }
  return Readable.toWeb(createReadStream(path, options)) as unknown as ReadableStream
}

function rendererQuery(): { search: string; hash: string } {
  return { search: process.env.MEIK_PAGE === 'dev' ? 'dev=1' : '', hash: '' }
}

function loadRenderer(target: BrowserWindow, page: 'index' | 'compact'): void {
  const devServer = process.env.ELECTRON_RENDERER_URL
  const { search } = rendererQuery()
  if (devServer) {
    const suffix = page === 'compact' ? '#compact' : search ? `?${search}` : ''
    void target.loadURL(`${devServer}/${page === 'compact' ? 'compact.html' : ''}${suffix}`)
    return
  }
  const file = join(__dirname, `../renderer/${page === 'compact' ? 'compact.html' : 'index.html'}`)
  if (page === 'compact') void target.loadFile(file)
  else if (search) void target.loadFile(file, { query: { dev: '1' } })
  else void target.loadFile(file)
}

/**
 * The small always-on-top pill shown while the meeting keeps recording and the
 * main window is minimised. It never takes focus: `showInactive` keeps the app
 * the user is working in on top.
 */
function showCompact(): void {
  if (compactWindow && !compactWindow.isDestroyed()) {
    compactWindow.showInactive()
    return
  }

  const { workArea } = screen.getPrimaryDisplay()
  const created = new BrowserWindow({
    width: COMPACT_WIDTH,
    height: COMPACT_HEIGHT,
    x: workArea.x + workArea.width - COMPACT_WIDTH - 24,
    y: workArea.y + workArea.height - COMPACT_HEIGHT - 24,
    frame: false,
    resizable: false,
    maximizable: false,
    minimizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    show: false,
    backgroundColor: '#1b1b1d',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      contextIsolation: true,
      nodeIntegration: false,
    },
  })

  compactWindow = created
  created.setAlwaysOnTop(true, 'screen-saver')
  created.once('ready-to-show', () => {
    if (!created.isDestroyed()) created.showInactive()
  })
  created.on('closed', () => {
    compactWindow = null
  })
  created.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  loadRenderer(created, 'compact')
}

function hideCompact(): void {
  if (compactWindow && !compactWindow.isDestroyed()) compactWindow.destroy()
  compactWindow = null
}

function createMainWindow(): BrowserWindow {
  const state = readWindowState()
  const isMac = process.platform === 'darwin'

  const created = new BrowserWindow({
    width: state.width,
    height: state.height,
    x: state.x,
    y: state.y,
    minWidth: 720,
    minHeight: 560,
    title: 'Quique',
    show: false,
    icon: join(__dirname, '../../build/icon.ico'),
    ...windowChrome(process.platform),
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      sandbox: false,
      contextIsolation: true,
      nodeIntegration: false,
    },
  })

  if (state.maximized) created.maximize()
  if (!isMac) created.setMenuBarVisibility(false)

  created.once('ready-to-show', () => created.show())
  created.on('close', () => saveWindowState(created))
  created.on('closed', () => {
    mainWindow = null
    hideCompact()
  })

  // Minimising during a capture keeps the elapsed time and levels reachable.
  created.on('minimize', () => {
    if (captureState?.state === 'recording') showCompact()
  })
  const restore = () => hideCompact()
  created.on('restore', restore)
  created.on('show', restore)
  created.on('focus', restore)

  created.webContents.setWindowOpenHandler(({ url }) => {
    void shell.openExternal(url)
    return { action: 'deny' }
  })
  created.webContents.on('will-navigate', (event, url) => {
    const devServer = process.env.ELECTRON_RENDERER_URL
    const isOwnPage = devServer ? url.startsWith(devServer) : url.startsWith('file://')
    if (!isOwnPage) {
      event.preventDefault()
      void shell.openExternal(url)
    }
  })

  loadRenderer(created, 'index')
  return created
}

function showMainWindow(): void {
  if (!mainWindow || mainWindow.isDestroyed()) return
  if (mainWindow.isMinimized()) mainWindow.restore()
  mainWindow.show()
  mainWindow.focus()
}

function registerIpc(engine: () => EngineBackend | null): void {
  ipcMain.handle('app:info', () => ({
    version: app.getVersion(),
    protocol: PROTOCOL_VERSION,
    root: projectRoot(),
    envPath: join(projectRoot(), '.env'),
    fake: engineFake(),
    titleBarHeight: TITLE_BAR_HEIGHT,
    logPath: engineLogPath(),
    onboardingDone: readOnboardingDone(),
  }))

  ipcMain.handle('app:complete-onboarding', () => {
    markOnboardingDone()
    return true
  })

  ipcMain.handle('app:show-main', () => {
    showMainWindow()
    return true
  })

  ipcMain.handle('app:open-file', async () => {
    const target = BrowserWindow.getFocusedWindow() ?? mainWindow
    const options: OpenDialogOptions = {
      title: 'Elegir un audio o un vídeo',
      properties: ['openFile'],
      filters: [
        { name: 'Audio y vídeo', extensions: FILE_INPUT_EXTENSIONS.map((extension) => extension.slice(1)) },
        { name: 'Todos los archivos', extensions: ['*'] },
      ],
    }
    const result = target ? await dialog.showOpenDialog(target, options) : await dialog.showOpenDialog(options)
    if (result.canceled || !result.filePaths[0]) return null
    rememberPicked(result.filePaths[0])
    return result.filePaths[0]
  })

  ipcMain.handle('app:pick-folder', async () => {
    const target = BrowserWindow.getFocusedWindow() ?? mainWindow
    const options: OpenDialogOptions = {
      title: 'Elegir la carpeta de destino',
      properties: ['openDirectory', 'createDirectory'],
    }
    const result = target ? await dialog.showOpenDialog(target, options) : await dialog.showOpenDialog(options)
    if (result.canceled || !result.filePaths[0]) return null
    rememberPicked(result.filePaths[0])
    return result.filePaths[0]
  })

  ipcMain.handle('app:open-path', async (_event, target: unknown) => {
    if (typeof target !== 'string' || !target) return false
    if (!isOpenable(target)) {
      console.error(`[shell] ruta fuera del ámbito de la app: ${target}`)
      return false
    }
    const failure = await shell.openPath(target)
    if (failure) console.error(`[shell] no se pudo abrir ${target}: ${failure}`)
    return failure === ''
  })

  ipcMain.handle('engine:status', () => engine()?.currentStatus ?? { kind: 'stopped' })

  ipcMain.handle('engine:start', async () => {
    const current = engine()
    if (!current) return { kind: 'failed', message: 'El motor no esta inicializado.', command: '' }
    await current.start()
    return current.currentStatus
  })

  ipcMain.handle('engine:restart', async () => {
    const current = engine()
    if (!current) return { kind: 'failed', message: 'El motor no esta inicializado.', command: '' }
    await current.stop()
    await current.start()
    return current.currentStatus
  })

  ipcMain.handle('engine:send', (_event, cmd: unknown, payload: unknown) => {
    if (!isCommandName(cmd)) return false
    return engine()?.send(cmd as CommandName, payload as never) ?? false
  })

  ipcMain.handle('config:read', () => configSnapshot())

  // The catalog is UI metadata, so it is fetched here and not inside the engine's
  // JSON-line loop; the tests point MEIK_MODELS_FILE at a fixture instead.
  ipcMain.handle('models:list', (_event, options: unknown) => {
    const refresh = (options as { refresh?: boolean } | null)?.refresh === true
    return loadCatalog({
      file: join(app.getPath('userData'), 'models-openrouter.json'),
      source: process.env.MEIK_MODELS_FILE || undefined,
      refresh,
    })
  })

  // A save is all or nothing: the values are validated first, then the file is
  // replaced, so a rejected field never leaves half a form on disk.
  ipcMain.handle('config:save', (_event, patch: unknown): ConfigSaveResult => {
    const paths = configPaths()
    const request = (patch ?? {}) as { values?: unknown; secrets?: unknown }
    try {
      if (request.values) {
        if (typeof request.values !== 'object') throw new Error('Los valores deben ser un objeto.')
        saveOverrides(paths.settings, request.values as Record<string, unknown>)
      }
      if (request.secrets) {
        if (typeof request.secrets !== 'object') throw new Error('Las claves deben ser un objeto.')
        saveSecrets(paths.secrets, sealer, request.secrets as Record<string, string | null>)
      }
    } catch (error) {
      return { ok: false, message: error instanceof Error ? error.message : String(error) }
    }
    return { ok: true, snapshot: configSnapshot() }
  })
}

/** Every calendar action answers with the new status or with what went wrong. */
async function calendarAction(action: () => CalendarStatus | Promise<CalendarStatus>): Promise<CalendarActionResult> {
  try {
    const status = await action()
    calendarWatcher?.invalidate()
    return { ok: true, status }
  } catch (error) {
    return { ok: false, message: error instanceof Error ? error.message : String(error) }
  }
}

function registerCalendarIpc(service: CalendarService): void {
  ipcMain.handle('calendar:status', () => service.status())
  ipcMain.handle('calendar:save-client', (_event, request: unknown) => {
    const { clientId, clientSecret } = (request ?? {}) as { clientId?: unknown; clientSecret?: unknown }
    return calendarAction(() => {
      if (typeof clientId !== 'string') throw new Error('Falta el Client ID.')
      return service.saveClient(clientId, typeof clientSecret === 'string' ? clientSecret : null)
    })
  })
  ipcMain.handle('calendar:set-auto-start', (_event, mode: unknown) => calendarAction(() => service.setAutoStart(mode)))
  ipcMain.handle('calendar:connect', () =>
    calendarAction(async () => {
      const status = await service.connect()
      // The browser took the focus; the answer is here.
      showMainWindow()
      return status
    }),
  )
  ipcMain.handle('calendar:disconnect', () => calendarAction(() => service.disconnect()))
  ipcMain.handle('calendar:last-starting', () => {
    // Only while it is still starting: an old announcement is not news.
    if (!lastStarting || Date.now() > Date.parse(lastStarting.event.start) + 10 * 60 * 1000) return null
    return lastStarting
  })
  ipcMain.handle('calendar:events', (_event, request: unknown) => {
    const { from, to } = (request ?? {}) as { from?: unknown; to?: unknown }
    if (typeof from !== 'string' || typeof to !== 'string') {
      return { ok: false, message: 'El intervalo de fechas no es válido.' }
    }
    return service.events(from, to)
  })
}

/**
 * An event with a call link is starting. The window decides what to do with it
 * (it owns the chosen devices); the notification is for when it is not in view.
 */
function announceStarting(event: CalendarEventInfo, mode: AutoStartMode): void {
  const starting: CalendarStarting = { event, mode }
  // A window that is still loading asks for it once it listens.
  lastStarting = starting
  broadcast('calendar:starting', starting)
  const inView = mainWindow !== null && !mainWindow.isDestroyed() && mainWindow.isFocused()
  if (inView || !Notification.isSupported()) return
  const notification = new Notification({
    title: mode === 'record' ? `Grabando «${event.title}»` : `Empieza «${event.title}»`,
    body: mode === 'record' ? 'Quique empezó a grabar la reunión.' : 'Abre Quique para grabarla.',
  })
  notification.on('click', showMainWindow)
  notification.show()
}

const singleInstance = app.requestSingleInstanceLock()
if (!singleInstance) {
  app.quit()
} else {
  app.setAppUserModelId(APP_ID)

  app.on('second-instance', showMainWindow)

  app.whenReady().then(async () => {
    ensureUserPaths()
    backend = createEngine()
    registerIpc(() => backend)
    const calendar = new CalendarService({
      file: join(app.getPath('userData'), 'calendar.json'),
      sealer,
      openExternal: (url) => shell.openExternal(url),
      fixture: process.env.MEIK_CALENDAR_FILE || undefined,
      defaultClient: {
        clientId: process.env.MEIK_GOOGLE_CLIENT_ID || undefined,
        clientSecret: process.env.MEIK_GOOGLE_CLIENT_SECRET || undefined,
      },
    })
    registerCalendarIpc(calendar)
    calendarWatcher = new StartingWatcher(calendar, announceStarting)
    calendarWatcher.start()
    registerAudioProtocol()
    mainWindow = createMainWindow()
    await backend.start()
  })

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) mainWindow = createMainWindow()
  })

  app.on('window-all-closed', () => {
    if (process.platform !== 'darwin') app.quit()
  })

  app.on('before-quit', (event) => {
    if (allowQuit) return
    event.preventDefault()
    hideCompact()
    calendarWatcher?.stop()
    void (async () => {
      await backend?.stop()
      allowQuit = true
      app.quit()
    })()
  })
}
