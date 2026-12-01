import { useEffect, useMemo, useState } from 'react'
import { Button } from '../components/Button'
import { StatusPill } from '../components/Feedback'
import { Select, Switch, TextInput } from '../components/Form'
import { IconAlert, IconCheck } from '../components/Icons'
import { Card, Skeleton } from '../components/Surfaces'
import type { EngineSnapshot } from '../state/useEngine'
import type { ConfigSnapshot } from '../../../shared/config'
import type { SupabaseSettings as SupabaseValues } from '../../../shared/protocol'

const TIPOS = [
  { value: 'gerencia', label: 'Gerencia' },
  { value: 'equipo', label: 'Equipo' },
  { value: 'otra', label: 'Otra' },
]

const FUENTES = [
  { value: 'manual', label: 'Manual' },
  { value: 'teams', label: 'Teams' },
  { value: 'meet', label: 'Meet' },
  { value: 'zoom', label: 'Zoom' },
  { value: 'otra', label: 'Otra' },
]

type Draft = Record<'supabaseUrl' | 'supabaseCliente' | 'supabaseTipo' | 'supabaseFuente' | 'supabaseEnabled' | 'userName', string>

function draftFrom(values: SupabaseValues, overrides: Record<string, string>): Draft {
  return {
    supabaseUrl: overrides.supabaseUrl ?? values.url,
    supabaseCliente: overrides.supabaseCliente ?? values.cliente,
    supabaseTipo: overrides.supabaseTipo ?? values.tipo,
    supabaseFuente: overrides.supabaseFuente ?? values.fuente,
    supabaseEnabled: overrides.supabaseEnabled ?? String(values.enabled),
    userName: overrides.userName ?? values.userName,
  }
}

/** True when the engine uploads every finished meeting on its own. */
export function supabaseConnected(values: SupabaseValues | undefined): boolean {
  return Boolean(values?.configured && values.enabled)
}

/**
 * The client's Supabase registry. Same storage as Ajustes: the values go to
 * `settings.json`, the service key is sealed with the OS keyring, and the engine
 * reads both when it restarts — which this page does after saving.
 */
export function SupabaseSettings({ engine }: { engine: EngineSnapshot }) {
  const values = engine.settings?.supabase
  const [config, setConfig] = useState<ConfigSnapshot | null>(null)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [baseline, setBaseline] = useState<Draft | null>(null)
  const [serviceKey, setServiceKey] = useState('')
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  useEffect(() => {
    void window.meik.config.read().then(setConfig)
  }, [])

  useEffect(() => {
    if (!engine.settings && engine.status.kind === 'ready') void engine.send('settings.get')
  }, [engine.settings, engine.status.kind])

  useEffect(() => {
    if (!values || !config) return
    const seeded = draftFrom(values, config.overrides)
    setDraft(seeded)
    setBaseline(seeded)
  }, [values, config])

  const changed = useMemo(() => {
    if (!draft || !baseline) return {}
    return Object.fromEntries(Object.entries(draft).filter(([key, value]) => value !== baseline[key as keyof Draft]))
  }, [draft, baseline])

  if (!values || !config || !draft) {
    return (
      <Card title="Registro de reuniones">
        <Skeleton lines={5} />
      </Card>
    )
  }

  const keyState = config.secrets.find((secret) => secret.key === 'supabaseServiceKey')
  const dirty = Object.keys(changed).length > 0 || serviceKey.trim() !== ''
  const set = (key: keyof Draft) => (value: string) => setDraft((current) => (current ? { ...current, [key]: value } : current))

  const save = async () => {
    setSaving(true)
    setMessage(null)
    const result = await window.meik.config.save({
      values: changed,
      ...(serviceKey.trim() ? { secrets: { supabaseServiceKey: serviceKey.trim() } } : {}),
    })
    if (!result.ok) {
      setSaving(false)
      setMessage({ ok: false, text: result.message })
      return
    }
    setConfig(result.snapshot)
    setServiceKey('')
    // The engine reads its environment when it starts: restart so it uploads
    // with what was just saved, and ask again for what it is really using.
    await engine.restart()
    await engine.send('settings.get')
    setSaving(false)
    setMessage({ ok: true, text: 'Guardado. El motor ya usa esta configuración.' })
  }

  return (
    <Card
      title="Registro de reuniones"
      subtitle="Cada reunión terminada se escribe en la tabla consultoria_reuniones del cliente"
      actions={
        supabaseConnected(values) ? (
          <StatusPill tone="ok">Conectado</StatusPill>
        ) : values.configured ? (
          <StatusPill tone="idle">Pausado</StatusPill>
        ) : (
          <StatusPill tone="idle">Sin configurar</StatusPill>
        )
      }
    >
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault()
          void save()
        }}
      >
        {message && (
          <p role="status" className={message.ok ? 'flex gap-1.5 text-[12px] text-ok' : 'flex gap-1.5 text-[12px] text-danger'}>
            {message.ok ? <IconCheck size={13} className="mt-0.5" /> : <IconAlert size={13} className="mt-0.5" />}
            {message.text}
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <TextInput
            label="URL del proyecto"
            value={draft.supabaseUrl}
            onChange={set('supabaseUrl')}
            placeholder="https://xxxx.supabase.co"
            spellCheck={false}
          />
          <TextInput
            label="Service role key"
            type="password"
            value={serviceKey}
            onChange={setServiceKey}
            placeholder={keyState?.set ? `Guardada ${keyState.hint ?? ''}`.trim() : 'Sin clave'}
            autoComplete="off"
            disabled={!config.secretsAvailable}
            hint="Se guarda cifrada con el llavero del sistema."
          />
          <TextInput label="Cliente" value={draft.supabaseCliente} onChange={set('supabaseCliente')} />
          <TextInput
            label="Tu nombre en el registro"
            value={draft.userName}
            onChange={set('userName')}
            placeholder="Reemplaza a «Yo»"
          />
          <Select
            label="Tipo de reunión"
            value={draft.supabaseTipo}
            options={TIPOS}
            onChange={(event) => set('supabaseTipo')(event.target.value)}
          />
          <Select
            label="Fuente"
            value={draft.supabaseFuente}
            options={FUENTES}
            onChange={(event) => set('supabaseFuente')(event.target.value)}
          />
        </div>
        <Switch
          checked={draft.supabaseEnabled === 'true'}
          onChange={(checked) => set('supabaseEnabled')(String(checked))}
          label="Subir cada reunión al terminar"
          description="Al apagarlo, las reuniones se siguen guardando en este equipo y no se suben."
        />
        <Button type="submit" variant="primary" size="sm" disabled={!dirty || saving}>
          {saving ? 'Guardando y reiniciando el motor…' : 'Guardar y aplicar'}
        </Button>
      </form>
    </Card>
  )
}
