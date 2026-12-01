import { useEffect, useState } from 'react'
import { Button, IconButton } from '../components/Button'
import { StatusPill, ToastHost, toast } from '../components/Feedback'
import { Select, Switch } from '../components/Form'
import {
  IconAlert,
  IconClose,
  IconFolder,
  IconPlus,
  IconSearch,
} from '../components/Icons'
import { ConfirmDialog, Dialog } from '../components/Overlay'
import { SearchDialog } from '../components/SearchDialog'
import { Card, DescriptionRow, EmptyState, Skeleton } from '../components/Surfaces'
import { TabPanel, Tabs } from '../components/Tabs'
import { useEngine } from '../state/useEngine'

type ThemeChoice = 'system' | 'light' | 'dark'

const SEARCH_ITEMS = [
  { id: 'capture', label: 'Captura', hint: 'Sección' },
  { id: 'meetings', label: 'Reuniones', hint: 'Sección' },
  { id: 'glossary', label: 'Glosario', hint: 'Sección' },
  { id: 'settings', label: 'Ajustes', hint: 'Sección' },
  { id: 'rename', label: 'Cambiar nombre de la reunión', hint: 'Acción' },
]

/**
 * Component page: every primitive in both themes, plus the engine diagnostics
 * that used to live in the app shell. Reachable with `?dev=1`; it reads nothing
 * the main window would not, so shipping it does no harm until the screens
 * replace it.
 */
export function DevPage() {
  const engine = useEngine()
  const [theme, setTheme] = useState<ThemeChoice>('system')
  const [dialogOpen, setDialogOpen] = useState(false)
  const [confirmOpen, setConfirmOpen] = useState(false)
  const [searchOpen, setSearchOpen] = useState(false)
  const [tab, setTab] = useState('transcript')
  const [switchOn, setSwitchOn] = useState(true)
  const [model, setModel] = useState('large-v3')

  useEffect(() => {
    if (theme === 'system') delete document.documentElement.dataset.theme
    else document.documentElement.dataset.theme = theme
  }, [theme])

  const goBack = () => {
    window.location.search = ''
  }

  return (
    <div className="flex h-full flex-col">
      <header className="drag flex h-[var(--titlebar-height)] shrink-0 items-center gap-3 border-b border-line bg-chrome px-4">
        <img src="./favicon.png" alt="" className="size-6 rounded-[6px]" />
        <div>
          <h1 className="text-[13px] font-semibold text-heading">Componentes</h1>
          <p className="text-[11.5px] text-muted">Diseño de Quique, en claro y oscuro</p>
        </div>
        <div className="no-drag ml-auto flex items-center gap-1.5" style={{ marginRight: 140 }}>
          <ThemeButton current={theme} value="system" onSelect={setTheme} label="Sistema" />
          <ThemeButton current={theme} value="light" onSelect={setTheme} label="Claro" />
          <ThemeButton current={theme} value="dark" onSelect={setTheme} label="Oscuro" />
          <Button variant="ghost" onClick={goBack}>
            Volver a la app
          </Button>
        </div>
      </header>

      <main className="min-h-0 flex-1 overflow-auto p-5">
        <div className="mx-auto grid max-w-[1100px] gap-4 lg:grid-cols-2">
          <Card title="Botones" subtitle="primary · secondary · ghost · danger">
            <div className="flex flex-wrap items-center gap-2">
              <Button variant="primary" data-testid="btn-primary">
                Iniciar grabación
              </Button>
              <Button>Detener y procesar</Button>
              <Button variant="ghost">Cancelar</Button>
              <Button variant="danger">Eliminar</Button>
              <Button disabled>Deshabilitado</Button>
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Button size="sm" variant="primary">
                Pequeño
              </Button>
              <IconButton label="Buscar">
                <IconSearch />
              </IconButton>
              <IconButton label="Añadir">
                <IconPlus />
              </IconButton>
              <IconButton label="Abrir carpeta">
                <IconFolder />
              </IconButton>
              <IconButton label="Cerrar" disabled>
                <IconClose />
              </IconButton>
            </div>
          </Card>

          <Card title="Estados" subtitle="StatusPill y notificaciones">
            <div className="flex flex-wrap items-center gap-2">
              <StatusPill tone="idle">Motor parado</StatusPill>
              <StatusPill tone="ok">Motor listo</StatusPill>
              <StatusPill tone="live">Grabando</StatusPill>
              <StatusPill tone="warn">Sin audio</StatusPill>
              <StatusPill tone="danger">Error</StatusPill>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button onClick={() => toast('Reunión guardada', { tone: 'success' })}>Toast normal</Button>
              <Button
                variant="danger"
                onClick={() => toast('No se pudo guardar', { tone: 'danger', description: 'Revisa el log del motor.' })}
              >
                Toast de error
              </Button>
            </div>
          </Card>

          <Card title="Formularios" subtitle="Select y Switch nativos">
            <Select
              label="Modelo de Whisper"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              options={[
                { value: 'large-v3', label: 'large-v3' },
                { value: 'medium', label: 'medium' },
                { value: 'small', label: 'small' },
              ]}
              hint="El modelo se carga en la primera transcripción."
            />
            <div className="mt-3 space-y-1">
              <Switch
                checked={switchOn}
                onChange={setSwitchOn}
                label="Generar resumen al terminar"
                description="Envía la transcripción al proveedor configurado."
              />
              <Switch checked={false} onChange={() => undefined} label="Opción deshabilitada" disabled />
            </div>
          </Card>

          <Card title="Pestañas" subtitle="Con teclado: flechas, Inicio y Fin" bodyClassName="p-0">
            <Tabs
              label="Documentos de la reunión"
              value={tab}
              onChange={setTab}
              items={[
                { id: 'transcript', label: 'Transcripción' },
                { id: 'improved', label: 'Mejorada' },
                { id: 'report', label: 'Informe' },
                { id: 'analysis', label: 'Análisis', badge: 0 },
              ]}
            />
            <div className="p-4">
              <TabPanel id="transcript" value={tab}>
                <p className="text-[12.5px] text-written">Contenido de la transcripción.</p>
              </TabPanel>
              <TabPanel id="improved" value={tab}>
                <p className="text-[12.5px] text-written">Transcripción mejorada con el glosario.</p>
              </TabPanel>
              <TabPanel id="report" value={tab}>
                <p className="text-[12.5px] text-written">Informe de la reunión.</p>
              </TabPanel>
              <TabPanel id="analysis" value={tab}>
                <p className="text-[12.5px] text-written">Análisis y próximos pasos.</p>
              </TabPanel>
            </div>
          </Card>

          <Card title="Superficies" subtitle="Card, EmptyState y Skeleton">
            <DescriptionRow label="Raíz de resultados" mono>
              C:\Quique\outputs
            </DescriptionRow>
            <DescriptionRow label="Última reunión">Se revisaron las ventas del trimestre y el plan de lanzamiento</DescriptionRow>
            <div className="mt-3 rounded-lg border border-dashed border-line p-3">
              <EmptyState title="Sin reuniones todavía" description="Cuando grabes la primera, aparecerá aquí." />
            </div>
            <div className="mt-3 space-y-2">
              <p className="text-[11px] uppercase tracking-wide text-muted">Cargando</p>
              <Skeleton lines={3} />
            </div>
          </Card>

          <Card title="Superposiciones" subtitle="Dialog, ConfirmDialog y búsqueda">
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => setDialogOpen(true)}>Abrir diálogo</Button>
              <Button variant="danger" onClick={() => setConfirmOpen(true)}>
                Confirmar acción
              </Button>
              <Button variant="ghost" onClick={() => setSearchOpen(true)}>
                Abrir búsqueda
              </Button>
            </div>
            <p className="mt-3 flex items-center gap-1.5 text-[11.5px] text-muted">
              <IconAlert size={14} /> El foco queda atrapado; Escape y el fondo cierran.
            </p>
          </Card>

          <Card
            className="lg:col-span-2"
            title="Motor"
            subtitle={engine.ready ? `Python ${engine.ready.python} · protocolo ${engine.ready.protocol}` : 'Sin conexión'}
            actions={
              <>
                <Button size="sm" onClick={() => void engine.restart()}>
                  Reiniciar
                </Button>
                <Button size="sm" onClick={() => void engine.send('devices.list')}>
                  Dispositivos
                </Button>
                <Button size="sm" onClick={() => void engine.send('settings.get')}>
                  Ajustes
                </Button>
                <Button size="sm" onClick={() => void engine.send('state.get')}>
                  Estado
                </Button>
              </>
            }
          >
            <div className="grid gap-4 md:grid-cols-2">
              <div>
                <DescriptionRow label="Estado del proceso" mono>
                  {engine.status.kind}
                </DescriptionRow>
                <DescriptionRow label="Resultados" mono>
                  {engine.ready?.outputRoot ?? '—'}
                </DescriptionRow>
                <DescriptionRow label="Sesión" mono>
                  {engine.state ? `${engine.state.state}${engine.state.phase ? ` · ${engine.state.phase}` : ''}` : '—'}
                </DescriptionRow>
                <DescriptionRow label="Ajustes" mono>
                  {engine.settings ? `${engine.settings.provider} · ${engine.settings.whisperModel}` : '—'}
                </DescriptionRow>
                <DescriptionRow label="Niveles" mono>
                  {engine.levels
                    ? `${engine.levels.system.toFixed(3)} / ${engine.levels.microphone.toFixed(3)}`
                    : '—'}
                </DescriptionRow>
              </div>
              <div>
                <p className="mb-1 text-[11px] uppercase tracking-wide text-muted">Dispositivos</p>
                <ul className="space-y-0.5 text-[12px] text-written">
                  {(engine.devices?.loopback ?? []).map((device) => (
                    <li key={`loop-${device.index}`} className="truncate">
                      <span className="font-mono text-muted">[{device.index}]</span> {device.name}
                      {device.isDefault ? ' · predeterminado' : ''}
                    </li>
                  ))}
                  {(engine.devices?.microphones ?? []).map((device) => (
                    <li key={`mic-${device.index}`} className="truncate">
                      <span className="font-mono text-muted">[{device.index}]</span> {device.name}
                      {device.isDefault ? ' · predeterminado' : ''}
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="mt-4">
              <p className="mb-1 text-[11px] uppercase tracking-wide text-muted">Eventos ({engine.log.length})</p>
              {engine.log.length === 0 ? (
                <p className="text-[12px] text-muted">Sin eventos.</p>
              ) : (
                <ul className="divide-y divide-line">
                  {engine.log.map((entry) => (
                    <li key={entry.id} className="flex gap-3 py-1 text-[12px]">
                      <span className="w-40 shrink-0 font-mono text-accent">{entry.name}</span>
                      <span className="min-w-0 truncate text-muted">{entry.text}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </Card>
        </div>
      </main>

      <Dialog
        open={dialogOpen}
        onClose={() => setDialogOpen(false)}
        title="Cambiar nombre de la reunión"
        description="El nombre se guarda junto a la transcripción."
        footer={
          <>
            <Button variant="ghost" onClick={() => setDialogOpen(false)}>
              Cancelar
            </Button>
            <Button variant="primary" onClick={() => setDialogOpen(false)}>
              Guardar
            </Button>
          </>
        }
      >
        <input
          defaultValue="Reunión de lanzamiento"
          aria-label="Nuevo nombre"
          className="h-[30px] w-full rounded-lg border border-line bg-bg px-2.5 text-[12.5px] text-ink focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
        />
      </Dialog>

      <ConfirmDialog
        open={confirmOpen}
        danger
        title="¿Eliminar la reunión?"
        description="Se borrarán la transcripción, el informe y el audio."
        confirmLabel="Eliminar"
        onConfirm={() => {
          setConfirmOpen(false)
          toast('Reunión eliminada', { tone: 'success' })
        }}
        onCancel={() => setConfirmOpen(false)}
      />

      <SearchDialog
        open={searchOpen}
        onClose={() => setSearchOpen(false)}
        items={SEARCH_ITEMS}
        onSelect={(id) => toast(`Seleccionado: ${id}`)}
      />

      <ToastHost />
    </div>
  )
}

function ThemeButton({
  current,
  value,
  onSelect,
  label,
}: {
  current: ThemeChoice
  value: ThemeChoice
  onSelect: (value: ThemeChoice) => void
  label: string
}) {
  return (
    <Button
      size="sm"
      variant={current === value ? 'primary' : 'ghost'}
      aria-pressed={current === value}
      onClick={() => onSelect(value)}
    >
      {label}
    </Button>
  )
}
