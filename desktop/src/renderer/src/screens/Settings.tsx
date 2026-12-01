import { useEffect, useMemo, useRef, useState } from 'react'
import { Button, IconButton } from '../components/Button'
import { StatusPill } from '../components/Feedback'
import { Select, Switch, TextInput } from '../components/Form'
import { IconAlert, IconCheck, IconClose, IconFolder, IconRefresh, IconSettings } from '../components/Icons'
import { Card, DescriptionRow, Skeleton } from '../components/Surfaces'
import { SECRET_FIELDS, SETTING_FIELDS, type ConfigSnapshot, type SettingField } from '../../../shared/config'
import { describeAge, describeModel, type ModelCatalog } from '../../../shared/models'
import type { AppInfo, SettingsPayload } from '../../../shared/protocol'
import type { EngineSnapshot } from '../state/useEngine'

/** Human labels for the fields the main process allows writing. */
const LABELS: Record<string, { label: string; hint?: string }> = {
  language: { label: 'Idioma', hint: 'Código ISO: es, en, pt…' },
  whisperModel: { label: 'Modelo', hint: 'tiny, base, small, medium, large' },
  device: { label: 'Dispositivo', hint: 'cuda usa la GPU; cpu siempre funciona' },
  computeType: { label: 'Cómputo', hint: 'Menos precisión es más rápido' },
  diarization: { label: 'Identificar hablantes', hint: 'WhisperX separa las voces de la reunión' },
  provider: { label: 'Proveedor', hint: 'A dónde va el texto que se resume' },
  anthropicModel: { label: 'Modelo de Anthropic' },
  googleModel: { label: 'Modelo de Google' },
  openrouterModel: { label: 'Modelo de OpenRouter' },
  silenceAutostopMinutes: { label: 'Silencio (min)', hint: 'Sin voz ni audio, se detiene' },
  voicePromptMinutes: { label: 'Pregunta de voz (min)', hint: 'Antes de preguntar si continúa' },
  maxRecordingHours: { label: 'Duración máxima (h)', hint: '0 la deja sin tope' },
  minFreeDiskGb: { label: 'Disco mínimo (GB)', hint: 'Por debajo avisa y deja de grabar' },
}

const SECRET_LABELS: Record<string, string> = {
  openrouterApiKey: 'Clave de OpenRouter',
  anthropicApiKey: 'Clave de Anthropic',
  googleApiKey: 'Clave de Google',
}

const CHOICE_LABELS: Record<string, string> = {
  cuda: 'GPU (cuda)',
  cpu: 'CPU',
  float16: 'float16 · rápida',
  int8_float16: 'int8_float16 · equilibrada',
  int8: 'int8 · menor memoria',
  float32: 'float32 · precisa',
  openrouter: 'OpenRouter',
  anthropic: 'Anthropic',
  google: 'Google',
  lmstudio: 'LM Studio (local)',
}

/** Minutes as the form shows them; seconds to minutes without trailing zeros. */
function asMinutes(seconds: number): string {
  const value = seconds / 60
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

/** The value the engine is using right now, as the form shows it. */
function effectiveValue(settings: SettingsPayload, key: string): string {
  switch (key) {
    case 'language':
      return settings.language
    case 'whisperModel':
      return settings.whisperModel
    case 'device':
      return settings.device
    case 'computeType':
      return settings.computeType
    case 'diarization':
      return String(settings.diarization)
    case 'provider':
      return settings.provider
    case 'anthropicModel':
      return settings.anthropicModel
    case 'googleModel':
      return settings.googleModel
    case 'openrouterModel':
      return settings.openrouterModel
    case 'silenceAutostopMinutes':
      return asMinutes(settings.thresholds.silenceAutostopSeconds)
    case 'voicePromptMinutes':
      return asMinutes(settings.thresholds.voicePromptSeconds)
    case 'maxRecordingHours':
      return asMinutes(settings.thresholds.maxRecordingSeconds * 60)
    case 'minFreeDiskGb':
      return String(settings.thresholds.minFreeDiskGb)
    default:
      return ''
  }
}

function valuesFrom(config: ConfigSnapshot, settings: SettingsPayload): Record<string, string> {
  const values: Record<string, string> = {}
  for (const field of SETTING_FIELDS) {
    // An override is what the window wrote; otherwise the engine's own value,
    // which already includes `.env` and the defaults.
    values[field.key] = config.overrides[field.key] ?? effectiveValue(settings, field.key)
  }
  return values
}

/**
 * The effective configuration and the form that edits it.
 *
 * The window writes `settings.json` in the profile, not `.env`: a packaged app
 * lives in a read-only install directory, and the engine reads its environment
 * before the dotenv, so an injected value wins. Secrets take a separate path,
 * sealed by the OS keyring, and never travel back to the window.
 */
export function Settings({ engine }: { engine: EngineSnapshot }) {
  const [info, setInfo] = useState<AppInfo | null>(null)
  const [config, setConfig] = useState<ConfigSnapshot | null>(null)
  const [draft, setDraft] = useState<Record<string, string>>({})
  const [baseline, setBaseline] = useState<Record<string, string>>({})
  const [typedSecrets, setTypedSecrets] = useState<Record<string, string>>({})
  const [clearedSecrets, setClearedSecrets] = useState<string[]>([])
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<{ tone: 'ok' | 'danger'; text: string } | null>(null)
  const [needsRestart, setNeedsRestart] = useState(false)
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null)
  const [catalogError, setCatalogError] = useState<string | null>(null)
  const [catalogAge, setCatalogAge] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const seeded = useRef(false)

  const settings = engine.settings

  const loadCatalog = async (refresh: boolean) => {
    if (refresh) setRefreshing(true)
    const result = await window.meik.models.list({ refresh })
    if (refresh) setRefreshing(false)
    if (!result.ok) {
      setCatalogError(result.message)
      return
    }
    setCatalogError(null)
    setCatalog(result.catalog)
    setCatalogAge(describeAge(result.catalog.fetchedAt, Date.now()))
  }

  useEffect(() => {
    if (engine.status.kind !== 'ready') return
    if (!settings) void engine.send('settings.get')
    void window.meik.app.info().then(setInfo)
  }, [engine.status.kind, settings, engine])

  useEffect(() => {
    void window.meik.config.read().then(setConfig)
    void loadCatalog(false)
  }, [])

  // The form starts from what the engine is using, so a field the window never
  // touched shows the real value instead of an empty box.
  useEffect(() => {
    if (!config || !settings || seeded.current) return
    seeded.current = true
    const values = valuesFrom(config, settings)
    setDraft(values)
    setBaseline(values)
  }, [config, settings])

  const changedValues = useMemo(() => {
    const changed: Record<string, string> = {}
    for (const [key, value] of Object.entries(draft)) {
      if (value !== baseline[key]) changed[key] = value
    }
    return changed
  }, [draft, baseline])

  const changedSecretCount =
    clearedSecrets.length + Object.values(typedSecrets).filter((value) => value.trim()).length
  const dirty = Object.keys(changedValues).length + changedSecretCount > 0

  const set = (key: string, value: string) => setDraft((current) => ({ ...current, [key]: value }))

  const discard = () => {
    setDraft(baseline)
    setTypedSecrets({})
    setClearedSecrets([])
    setMessage(null)
  }

  const save = async () => {
    setSaving(true)
    setMessage(null)
    const secrets: Record<string, string | null> = {}
    for (const [key, value] of Object.entries(typedSecrets)) {
      if (value.trim()) secrets[key] = value.trim()
    }
    for (const key of clearedSecrets) secrets[key] = null

    const result = await window.meik.config.save({
      values: changedValues,
      ...(Object.keys(secrets).length > 0 ? { secrets } : {}),
    })
    setSaving(false)
    if (!result.ok) {
      setMessage({ tone: 'danger', text: result.message })
      return
    }
    setConfig(result.snapshot)
    setBaseline(draft)
    setTypedSecrets({})
    setClearedSecrets([])
    setNeedsRestart(true)
    setMessage({ tone: 'ok', text: 'Guardado. El motor lo aplica al reiniciarse.' })
  }

  const restart = async () => {
    setNeedsRestart(false)
    // The engine republishes `ready` but not the settings, so ask again once it
    // is back; the form then follows the values it is really using.
    await engine.restart()
    seeded.current = false
    await engine.send('settings.get')
  }

  const reload = async () => {
    seeded.current = false
    setConfig(await window.meik.config.read())
    await engine.send('settings.get')
  }

  return (
    <div className="mx-auto w-full max-w-[820px] space-y-4 px-6 py-6">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="primary" onClick={() => void save()} disabled={!dirty || saving || !config}>
          <IconCheck size={13} /> {saving ? 'Guardando…' : 'Guardar'}
        </Button>
        <Button size="sm" variant="ghost" onClick={discard} disabled={!dirty || saving}>
          Descartar
        </Button>
        <Button size="sm" onClick={() => void reload()}>
          <IconRefresh size={13} /> Recargar
        </Button>
        <Button size="sm" variant="ghost" onClick={() => void restart()}>
          <IconRefresh size={13} /> Reiniciar el motor
        </Button>
        <div className="flex-1" />
        <Button
          size="sm"
          variant="ghost"
          onClick={() => void window.meik.app.openPath(info?.envPath ?? '')}
          disabled={!info}
        >
          <IconFolder size={13} /> Abrir .env
        </Button>
      </div>

      {message && (
        <div
          role="status"
          className={
            message.tone === 'ok'
              ? 'flex items-center gap-1.5 rounded-lg border border-line bg-ok-soft px-3 py-2 text-[12px] text-ok'
              : 'flex items-center gap-1.5 rounded-lg border border-line bg-danger-soft px-3 py-2 text-[12px] text-danger'
          }
        >
          {message.tone === 'ok' ? <IconCheck size={13} /> : <IconAlert size={13} />}
          <span className="min-w-0 flex-1">{message.text}</span>
          <IconButton label="Descartar el aviso" onClick={() => setMessage(null)}>
            <IconClose size={12} />
          </IconButton>
        </div>
      )}

      {needsRestart && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-warn-soft px-3 py-2 text-[12px] text-warn">
          <IconAlert size={13} />
          <span className="min-w-0 flex-1">
            Hay cambios guardados que el motor todavía no usa: reinícialo para aplicarlos.
          </span>
          <Button size="sm" onClick={() => void restart()}>
            Reiniciar ahora
          </Button>
        </div>
      )}

      {!settings || !config ? (
        <Card title="Ajustes">
          <Skeleton lines={8} />
        </Card>
      ) : (
        <>
          <Card title="Motor de voz" subtitle="Cómo se transcribe el audio">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field field={field('whisperModel')} value={draft.whisperModel ?? ''} onChange={set} />
              <Field field={field('language')} value={draft.language ?? ''} onChange={set} />
              <Field field={field('device')} value={draft.device ?? ''} onChange={set} />
              <Field field={field('computeType')} value={draft.computeType ?? ''} onChange={set} />
            </div>
            <div className="mt-3">
              <Switch
                label={LABELS.diarization!.label}
                description={LABELS.diarization!.hint}
                checked={draft.diarization === 'true'}
                onChange={(checked) => set('diarization', String(checked))}
              />
            </div>
          </Card>

          <Card title="Resumen" subtitle="A dónde va el texto de la transcripción">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field className="sm:col-span-2" field={field('provider')} value={draft.provider ?? ''} onChange={set} />
              <div className="sm:col-span-2">
                <OpenRouterModel
                  value={draft.openrouterModel ?? ''}
                  onChange={set}
                  catalog={catalog}
                  error={catalogError}
                  age={catalogAge}
                  refreshing={refreshing}
                  onRefresh={() => void loadCatalog(true)}
                />
              </div>
              <Field field={field('anthropicModel')} value={draft.anthropicModel ?? ''} onChange={set} />
              <Field field={field('googleModel')} value={draft.googleModel ?? ''} onChange={set} />
            </div>

            <div className="mt-4 space-y-2 border-t border-line pt-3">
              <p className="text-[11px] font-medium uppercase tracking-wide text-muted">Claves</p>
              {!config.secretsAvailable && (
                <p className="flex gap-1.5 text-[11.5px] text-warn">
                  <IconAlert size={13} className="mt-0.5 shrink-0" />
                  El sistema no ofrece almacén cifrado, así que las claves sólo se pueden poner en `.env`.
                </p>
              )}
              {SECRET_FIELDS.filter((secret) => secret.group === 'provider').map((secret) => {
                const state = config.secrets.find((entry) => entry.key === secret.key)
                const removed = clearedSecrets.includes(secret.key)
                return (
                  <div key={secret.key} className="flex items-end gap-2">
                    <TextInput
                      className="flex-1"
                      label={SECRET_LABELS[secret.key] ?? secret.key}
                      type="password"
                      autoComplete="off"
                      spellCheck={false}
                      value={typedSecrets[secret.key] ?? ''}
                      onChange={(value) => setTypedSecrets((current) => ({ ...current, [secret.key]: value }))}
                      placeholder={removed || !state?.set ? 'Sin clave' : `Guardada ${state.hint ?? ''}`.trim()}
                      disabled={!config.secretsAvailable || removed}
                      hint={
                        removed
                          ? 'Se borrará al guardar'
                          : state?.set
                            ? undefined
                            : 'Sin clave: este proveedor no podrá resumir'
                      }
                    />
                    {state?.set && !removed ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setClearedSecrets((current) => [...current, secret.key])}
                      >
                        <IconClose size={12} /> Borrar
                      </Button>
                    ) : removed ? (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setClearedSecrets((current) => current.filter((key) => key !== secret.key))}
                      >
                        Deshacer
                      </Button>
                    ) : null}
                  </div>
                )
              })}
              <p className="text-[11.5px] text-muted">
                Las claves se guardan cifradas con el llavero del sistema, no en `.env` ni en el registro de la app.
              </p>
            </div>

            <p className="mt-3 flex gap-1.5 text-[11.5px] text-muted">
              <IconAlert size={14} className="mt-0.5 shrink-0" />
              La transcripción es local. Sólo el resumen envía texto al proveedor.
            </p>
          </Card>

          <Card title="Captura" subtitle="Cuándo avisar y cuándo detenerse">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field field={field('silenceAutostopMinutes')} value={draft.silenceAutostopMinutes ?? ''} onChange={set} />
              <Field field={field('voicePromptMinutes')} value={draft.voicePromptMinutes ?? ''} onChange={set} />
              <Field field={field('maxRecordingHours')} value={draft.maxRecordingHours ?? ''} onChange={set} />
              <Field field={field('minFreeDiskGb')} value={draft.minFreeDiskGb ?? ''} onChange={set} />
            </div>
            <div className="mt-3 space-y-1 border-t border-line pt-2">
              <DescriptionRow label="Disco crítico" mono>
                {settings.thresholds.criticalFreeDiskGb} GB
              </DescriptionRow>
              <DescriptionRow label="Umbral de silencio" mono>
                {settings.levels.silencePeak} ({Math.round(20 * Math.log10(settings.levels.silencePeak))} dBFS)
              </DescriptionRow>
              <DescriptionRow label="Umbral de señal baja" mono>
                {settings.levels.veryLowPeak} ({Math.round(20 * Math.log10(settings.levels.veryLowPeak))} dBFS)
              </DescriptionRow>
            </div>
          </Card>

          <Card title="Entorno" subtitle="Lo que la app necesita del sistema">
            <DescriptionRow label="Carpeta de reuniones" mono>
              {settings.outputRoot}
            </DescriptionRow>
            <DescriptionRow label="Transcripción mejorada">
              {settings.cleanupSupported ? 'Disponible' : 'No disponible con este proveedor'}
            </DescriptionRow>
            <DescriptionRow label="Buscador">
              <span className="flex flex-wrap items-center gap-2">
                <span>
                  {engine.indexReady
                    ? `${engine.indexReady.meetings} ${
                        engine.indexReady.meetings === 1 ? 'reunión' : 'reuniones'
                      } · ${engine.indexReady.segments.toLocaleString('es')} ${
                        engine.indexReady.segments === 1 ? 'fragmento' : 'fragmentos'
                      }`
                    : 'Se prepara solo al buscar'}
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => void engine.send('index.rebuild')}
                  disabled={engine.state?.state === 'processing'}
                >
                  <IconRefresh size={12} /> Reindexar
                </Button>
              </span>
            </DescriptionRow>
            <DescriptionRow label="FFmpeg">
              {settings.ffmpeg ? (
                <StatusPill tone="ok">Disponible</StatusPill>
              ) : (
                <StatusPill tone="warn">No encontrado en PATH</StatusPill>
              )}
            </DescriptionRow>
            <DescriptionRow label="Registro" mono>
              {settings.logPath ?? '—'}
            </DescriptionRow>
            {info && (
              <>
                <DescriptionRow label="Versión">{info.version}</DescriptionRow>
                <DescriptionRow label="Protocolo">{`meik/${info.protocol}`}</DescriptionRow>
                <DescriptionRow label="Raíz" mono>
                  {info.root}
                </DescriptionRow>
                <DescriptionRow label="Python">{engine.ready?.python ?? '—'}</DescriptionRow>
                <DescriptionRow label="Modo">{info.fake ? 'Motor simulado (MEIK_FAKE)' : 'Motor real'}</DescriptionRow>
              </>
            )}
            {!settings.ffmpeg && (
              <p className="mt-2 flex gap-1.5 text-[11.5px] text-warn">
                <IconAlert size={14} className="mt-0.5 shrink-0" />
                Sin FFmpeg no se pueden generar MP3 ni transcribir vídeo. Instálalo y añade `libmp3lame` al PATH.
              </p>
            )}
          </Card>

          <p className="flex items-center gap-1.5 px-1 text-[11.5px] text-muted">
            <IconSettings size={13} /> Lo que guardes aquí manda sobre `.env` y viaja al motor como variable de
            entorno. Los valores que no toques siguen viniendo del archivo.
          </p>
        </>
      )}
    </div>
  )
}

function field(key: string): SettingField {
  const found = SETTING_FIELDS.find((entry) => entry.key === key)
  if (!found) throw new Error(`Ajuste no declarado: ${key}`)
  return found
}

interface FieldProps {
  field: SettingField
  value: string
  onChange: (key: string, value: string) => void
  className?: string
}

/** Renders one editable field according to the kind the main process declared. */
function Field({ field: setting, value, onChange, className }: FieldProps) {
  const label = LABELS[setting.key]?.label ?? setting.key
  const hint = LABELS[setting.key]?.hint

  if (setting.kind === 'choice') {
    return (
      <Select
        className={className}
        label={label}
        hint={hint}
        value={value}
        onChange={(event) => onChange(setting.key, event.target.value)}
        options={(setting.choices ?? []).map((choice) => ({
          value: choice,
          label: CHOICE_LABELS[choice] ?? choice,
        }))}
      />
    )
  }

  return (
    <TextInput
      className={className}
      label={label}
      hint={hint}
      value={value}
      type={setting.kind === 'number' ? 'number' : 'text'}
      min={setting.min}
      step="any"
      spellCheck={false}
      onChange={(next) => onChange(setting.key, next)}
    />
  )
}

interface OpenRouterModelProps {
  value: string
  onChange: (key: string, value: string) => void
  catalog: ModelCatalog | null
  error: string | null
  age: string | null
  refreshing: boolean
  onRefresh: () => void
}

/**
 * The OpenRouter model, as a text field with the catalog behind it.
 *
 * A native datalist keeps the keyboard behaviour and filters as you type, and it
 * still accepts an identifier the catalog does not know yet, which happens the
 * day a model launches.
 */
function OpenRouterModel({ value, onChange, catalog, error, age, refreshing, onRefresh }: OpenRouterModelProps) {
  const selected = catalog?.models.find((model) => model.id === value)
  const detail = selected ? describeModel(selected) : ''

  return (
    <div>
      <TextInput
        label="Modelo de OpenRouter"
        value={value}
        list="openrouter-modelos"
        spellCheck={false}
        onChange={(next) => onChange('openrouterModel', next)}
        hint={
          selected
            ? detail
              ? `${selected.name} · ${detail}`
              : selected.name
            : 'Escribe el identificador o elige uno de la lista'
        }
      />
      <datalist id="openrouter-modelos">
        {catalog?.models.map((model) => (
          <option key={model.id} value={model.id} label={`${model.name} · ${describeModel(model)}`} />
        ))}
      </datalist>
      <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[11.5px] text-muted">
        {catalog ? (
          <>
            <span>
              {catalog.models.length} modelos · {age ?? 'sin fecha'}
            </span>
            <button
              type="button"
              onClick={onRefresh}
              disabled={refreshing}
              className="rounded px-1 underline decoration-dotted hover:text-accent focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-45"
            >
              {refreshing ? 'Actualizando…' : 'Actualizar el catálogo'}
            </button>
          </>
        ) : (
          <span>
            {error
              ? `Sin catálogo (${error}): el campo acepta cualquier identificador.`
              : 'Leyendo el catálogo…'}
          </span>
        )}
      </p>
    </div>
  )
}
