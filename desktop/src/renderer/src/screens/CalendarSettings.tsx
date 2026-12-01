import { useState } from 'react'
import { Button } from '../components/Button'
import { StatusPill } from '../components/Feedback'
import { Select, TextInput } from '../components/Form'
import { IconAlert } from '../components/Icons'
import { Card } from '../components/Surfaces'
import type { CalendarController } from '../state/useCalendar'
import type { AutoStartMode } from '../../../shared/calendar'

const AUTO_START_OPTIONS: Array<{ value: AutoStartMode; label: string }> = [
  { value: 'notify', label: 'Avisar y ofrecer grabar' },
  { value: 'record', label: 'Empezar a grabar sola' },
  { value: 'off', label: 'No hacer nada' },
]

/**
 * The Google Calendar link: the OAuth client, the connection and what to do when
 * a meeting starts. Saved apart from the engine settings — nothing here is an
 * environment variable of the engine.
 */
export function CalendarSettings({ calendar }: { calendar: CalendarController }) {
  const status = calendar.status
  const [clientId, setClientId] = useState('')
  const [clientSecret, setClientSecret] = useState('')
  const [editing, setEditing] = useState(false)

  if (!status) return null
  const showClientForm = !status.configured || editing

  const saveClient = async () => {
    const saved = await calendar.saveClient(clientId.trim(), clientSecret.trim() || undefined)
    if (saved) {
      setEditing(false)
      setClientId('')
      setClientSecret('')
    }
  }

  return (
    <Card
      title="Google Calendar"
      subtitle="Titula las reuniones con su evento y avisa cuando una empieza"
      actions={
        status.connected ? (
          <StatusPill tone="ok">Conectado</StatusPill>
        ) : status.configured ? (
          <StatusPill tone="idle">Sin conectar</StatusPill>
        ) : (
          <StatusPill tone="idle">Sin configurar</StatusPill>
        )
      }
    >
      {calendar.error && (
        <p role="alert" className="mb-3 flex gap-1.5 text-[12px] text-warn">
          <IconAlert size={14} className="mt-0.5 shrink-0" />
          {calendar.error}
        </p>
      )}

      {showClientForm ? (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault()
            void saveClient()
          }}
        >
          <p className="text-[12px] text-muted">
            Quique necesita un cliente OAuth de tipo <span className="font-medium">App de escritorio</span> de un
            proyecto de Google Cloud con la Google Calendar API activada. Solo pide permiso de lectura de eventos.
          </p>
          <div className="grid gap-3 sm:grid-cols-2">
            <TextInput
              label="Client ID"
              value={clientId}
              onChange={setClientId}
              placeholder={status.clientId ?? '1234-abc.apps.googleusercontent.com'}
              autoComplete="off"
              spellCheck={false}
            />
            <TextInput
              label="Client secret"
              type="password"
              value={clientSecret}
              onChange={setClientSecret}
              placeholder={status.configured ? 'Se conserva el guardado' : 'GOCSPX-…'}
              autoComplete="off"
              hint="Se guarda cifrado con el llavero del sistema."
            />
          </div>
          <div className="flex gap-2">
            <Button type="submit" variant="primary" size="sm" disabled={calendar.busy || !clientId.trim()}>
              Usar estas credenciales
            </Button>
            {editing && (
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancelar
              </Button>
            )}
          </div>
        </form>
      ) : (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-[12.5px] text-written">
            <span className="min-w-0 flex-1">
              {status.connected
                ? `Leyendo ${status.account ?? 'tu calendario principal'}.`
                : 'Conecta tu cuenta: se abrirá Google en el navegador para dar permiso de lectura.'}
            </span>
            {status.connected ? (
              <Button size="sm" variant="ghost" onClick={() => void calendar.disconnect()} disabled={calendar.busy}>
                Desconectar
              </Button>
            ) : (
              <Button
                size="sm"
                variant="primary"
                onClick={() => void calendar.connect()}
                disabled={calendar.busy || !status.available}
              >
                {calendar.busy ? 'Esperando a Google…' : 'Conectar con Google'}
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={() => setEditing(true)} disabled={calendar.busy}>
              Cambiar credenciales
            </Button>
          </div>

          <Select
            label="Cuando empieza una reunión con enlace"
            value={status.autoStart}
            options={AUTO_START_OPTIONS}
            onChange={(event) => void calendar.setAutoStart(event.target.value as AutoStartMode)}
            disabled={calendar.busy}
            hint="Solo eventos con enlace de Meet, Teams o Zoom. Grabar sola usa las fuentes elegidas en Captura."
          />
        </div>
      )}
    </Card>
  )
}
