import { useEffect, useState } from 'react'
import { Button } from '../components/Button'
import { Select, TextInput } from '../components/Form'
import { IconAlert, IconCheck, IconMicrophone, IconSettings, IconWave } from '../components/Icons'
import { Card } from '../components/Surfaces'
import type { ConfigSnapshot } from '../../../shared/config'
import type { EngineSnapshot } from '../state/useEngine'

interface ProviderOption {
  value: string
  label: string
  /** Secret the provider needs, or null when it runs on the machine. */
  secret: string | null
  hint: string
}

const PROVIDERS: ProviderOption[] = [
  {
    value: 'openrouter',
    label: 'OpenRouter',
    secret: 'openrouterApiKey',
    hint: 'Un catálogo con cientos de modelos de muchos proveedores; pagas por uso.',
  },
  {
    value: 'anthropic',
    label: 'Anthropic',
    secret: 'anthropicApiKey',
    hint: 'Claude, con tu propia clave.',
  },
  {
    value: 'google',
    label: 'Google',
    secret: 'googleApiKey',
    hint: 'Gemini, con tu propia clave. Sin paso de limpieza de la transcripción.',
  },
  {
    value: 'lmstudio',
    label: 'LM Studio (local)',
    secret: null,
    hint: 'Sin claves y sin internet: usa el modelo que tengas cargado en LM Studio.',
  },
]

const STEPS = ['Motor', 'Resumen', 'Listo'] as const

export interface OnboardingProps {
  engine: EngineSnapshot
  /** Section to open once the welcome is finished. */
  onFinish: (section?: string) => void
}

/**
 * The welcome, three steps long.
 *
 * It only asks for what the engine cannot guess: which provider writes the
 * summary and its key. The rest is a report of what the first step already
 * checked, so the user sees FFmpeg missing here instead of discovering it when
 * a video fails to convert.
 */
export function Onboarding({ engine, onFinish }: OnboardingProps) {
  const settings = engine.settings
  const [step, setStep] = useState(0)
  const [provider, setProvider] = useState('openrouter')
  const [key, setKey] = useState('')
  const [config, setConfig] = useState<ConfigSnapshot | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    // The welcome is the only screen on a first run, so it has to ask for the
    // settings itself: without them FFmpeg and the folder row would show nothing.
    if (engine.status.kind === 'ready' && !engine.settings) void engine.send('settings.get')
    void window.meik.config.read().then(setConfig)
  }, [engine.status.kind, engine.settings, engine])

  useEffect(() => {
    if (settings) setProvider(settings.provider)
  }, [settings?.provider])

  const chosen = PROVIDERS.find((entry) => entry.value === provider) ?? PROVIDERS[0]!
  const keyState = chosen.secret ? config?.secrets.find((entry) => entry.key === chosen.secret) : undefined

  const saveProvider = async (): Promise<boolean> => {
    const values: Record<string, string> = {}
    if (settings && provider !== settings.provider) values.provider = provider
    const secrets: Record<string, string> = {}
    if (chosen.secret && key.trim()) secrets[chosen.secret] = key.trim()
    if (Object.keys(values).length === 0 && Object.keys(secrets).length === 0) return true

    const result = await window.meik.config.save({
      values,
      ...(Object.keys(secrets).length > 0 ? { secrets } : {}),
    })
    if (!result.ok) {
      setError(result.message)
      return false
    }
    setConfig(result.snapshot)
    setSaved(true)
    setKey('')
    return true
  }

  const finish = async (section?: string) => {
    setBusy(true)
    setError(null)
    // The engine reads its environment on start, so the choice only counts once
    // it has been restarted; doing it here keeps the first meeting working.
    if (saved) await engine.restart()
    await window.meik.app.completeOnboarding()
    setBusy(false)
    onFinish(section)
  }

  const next = async () => {
    if (step === 1) {
      setBusy(true)
      const ok = await saveProvider()
      setBusy(false)
      if (ok) setStep(2)
      return
    }
    setStep((current) => Math.min(STEPS.length - 1, current + 1))
  }

  return (
    <div className="mx-auto w-full max-w-[700px] px-6 py-8">
      <header className="mb-5">
        <p className="text-[11px] font-medium uppercase tracking-wide text-muted">Bienvenido a Quique</p>
        <h2 className="mt-1 text-[20px] font-semibold text-heading">Tres pasos y grabas tu primera reunión</h2>
        <p className="mt-1 text-[12.5px] text-muted">
          El audio y la transcripción se quedan en tu equipo. Sólo el texto que se resume sale a internet, y sólo si
          eliges un proveedor de nube.
        </p>
      </header>

      <ol className="mb-4 flex items-center gap-2" aria-label="Pasos">
        {STEPS.map((label, index) => (
          <li key={label} className="flex items-center gap-2">
            <span
              aria-current={index === step ? 'step' : undefined}
              className={
                index === step
                  ? 'flex size-[22px] items-center justify-center rounded-full bg-accent text-[11.5px] font-semibold text-white'
                  : index < step
                    ? 'flex size-[22px] items-center justify-center rounded-full bg-accent-soft text-[11.5px] font-semibold text-accent'
                    : 'flex size-[22px] items-center justify-center rounded-full border border-line text-[11.5px] text-muted'
              }
            >
              {index < step ? <IconCheck size={12} /> : index + 1}
            </span>
            <span className={index === step ? 'text-[12px] font-medium text-ink' : 'text-[12px] text-muted'}>
              {label}
            </span>
            {index < STEPS.length - 1 && <span aria-hidden="true" className="mx-1 h-px w-6 bg-line" />}
          </li>
        ))}
      </ol>

      {error && (
        <div
          role="alert"
          className="mb-3 flex items-center gap-1.5 rounded-lg border border-line bg-danger-soft px-3 py-2 text-[12px] text-danger"
        >
          <IconAlert size={13} />
          <span className="min-w-0 flex-1">{error}</span>
        </div>
      )}

      {step === 0 && (
        <Card title="El motor" subtitle="Lo que Quique encontró en este equipo">
          <dl className="space-y-2 text-[12.5px]">
            <Row label="Motor">
              {engine.ready ? (
                <span className="flex items-center gap-1.5 text-ok">
                  <IconCheck size={13} /> listo · Python {engine.ready.python}
                </span>
              ) : (
                'arrancando…'
              )}
            </Row>
            <Row label="FFmpeg">
              {settings === null ? (
                'comprobando…'
              ) : settings.ffmpeg ? (
                <span className="flex items-center gap-1.5 text-ok">
                  <IconCheck size={13} /> disponible
                </span>
              ) : (
                <span className="flex items-center gap-1.5 text-warn">
                  <IconAlert size={13} /> no encontrado
                </span>
              )}
            </Row>
            <Row label="Reuniones" mono>
              {settings?.outputRoot ?? '—'}
            </Row>
          </dl>

          {settings && !settings.ffmpeg && (
            <p className="mt-3 flex gap-1.5 rounded-lg border border-line bg-warn-soft px-3 py-2 text-[11.5px] text-warn">
              <IconAlert size={13} className="mt-0.5 shrink-0" />
              <span>
                Sin FFmpeg se graba y se transcribe igual, pero no habrá MP3 ni transcripción de vídeo. Instálalo y
                añade `libmp3lame` al PATH cuando puedas.
              </span>
            </p>
          )}

          <p className="mt-3 text-[11.5px] text-muted">
            La transcripción corre en tu equipo con faster-whisper; por eso la primera vez tarda en cargar el modelo.
          </p>
        </Card>
      )}

      {step === 1 && (
        <Card title="Resumen" subtitle="Quién escribe el informe y el análisis">
          <Select
            className="sm:max-w-[320px]"
            label="Proveedor"
            value={provider}
            onChange={(event) => {
              setProvider(event.target.value)
              setKey('')
              setError(null)
            }}
            options={PROVIDERS.map((entry) => ({ value: entry.value, label: entry.label }))}
            hint={chosen.hint}
          />

          {chosen.secret ? (
            <TextInput
              className="mt-3 sm:max-w-[420px]"
              label="Clave"
              type="password"
              autoComplete="off"
              spellCheck={false}
              value={key}
              onChange={setKey}
              placeholder={keyState?.set ? 'Guardada' : 'Pega la clave del proveedor'}
              disabled={config !== null && !config.secretsAvailable}
              hint={
                config !== null && !config.secretsAvailable
                  ? 'El sistema no ofrece almacén cifrado: ponla en `.env` desde Ajustes.'
                  : 'Se guarda cifrada con el llavero del sistema, nunca en texto plano.'
              }
            />
          ) : null}

          <p className="mt-2 text-[11.5px] text-muted">
            {chosen.secret === null
              ? 'No hace falta clave: el modelo corre en tu equipo.'
              : keyState?.set
                ? `Ya hay una clave guardada ${keyState.hint ?? ''}. Puedes cambiarla aquí o dejarla como está.`
                : 'Puedes dejarlo para después: grabar y transcribir funcionan sin clave, y el resumen se puede pedir a mano.'}
          </p>
        </Card>
      )}

      {step === 2 && (
        <Card title="Listo" subtitle="Esto es lo que queda configurado">
          <dl className="space-y-2 text-[12.5px]">
            <Row label="Proveedor">{PROVIDERS.find((entry) => entry.value === provider)?.label ?? provider}</Row>
            <Row label="Clave">
              {chosen.secret === null
                ? 'no hace falta'
                : keyState?.set
                  ? `guardada ${keyState.hint ?? ''}`.trim()
                  : 'sin clave · podrás resumir a mano'}
            </Row>
            <Row label="Transcripción">local · faster-whisper</Row>
            <Row label="Reuniones" mono>
              {settings?.outputRoot ?? '—'}
            </Row>
          </dl>

          <p className="mt-3 flex gap-1.5 text-[11.5px] text-muted">
            <IconSettings size={13} className="mt-0.5 shrink-0" />
            Todo esto se cambia luego en Ajustes, incluido el modelo y los umbrales de la captura.
          </p>
        </Card>
      )}

      <div className="mt-4 flex flex-wrap items-center gap-2">
        {step > 0 && (
          <Button size="sm" variant="ghost" onClick={() => setStep((current) => current - 1)} disabled={busy}>
            Atrás
          </Button>
        )}
        <div className="flex-1" />
        {step < 2 && (
          <button
            type="button"
            onClick={() => void finish()}
            disabled={busy}
            className="rounded px-1 text-[11.5px] text-muted underline decoration-dotted hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent disabled:opacity-45"
          >
            Saltar
          </button>
        )}
        {step < 2 ? (
          <Button size="sm" variant="primary" onClick={() => void next()} disabled={busy}>
            {busy ? 'Guardando…' : 'Siguiente'}
          </Button>
        ) : (
          <>
            <Button size="sm" variant="secondary" onClick={() => void finish()} disabled={busy}>
              Terminar
            </Button>
            <Button size="sm" variant="primary" onClick={() => void finish('capture')} disabled={busy}>
              {busy ? 'Aplicando…' : <><IconMicrophone size={13} /> Grabar mi primera reunión</>}
            </Button>
          </>
        )}
      </div>

      {step === 2 && (
        <p className="mt-2 flex items-center gap-1.5 px-1 text-[11.5px] text-muted">
          <IconWave size={13} /> También puedes empezar por Transcribir y mandar un audio suelto.
        </p>
      )}
    </div>
  )
}

function Row({ label, children, mono = false }: { label: string; children: React.ReactNode; mono?: boolean }) {
  return (
    <div className="flex items-baseline gap-3">
      <dt className="w-[130px] shrink-0 text-[11.5px] uppercase tracking-wide text-muted">{label}</dt>
      <dd className={mono ? 'min-w-0 flex-1 break-all font-mono text-[11.5px] text-ink' : 'min-w-0 flex-1 text-ink'}>
        {children}
      </dd>
    </div>
  )
}
