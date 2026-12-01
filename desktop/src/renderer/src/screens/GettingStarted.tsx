import { useEffect, useState } from 'react'
import { Button } from '../components/Button'
import { IconCopy, IconFolder, IconRefresh } from '../components/Icons'
import { Card, DescriptionRow } from '../components/Surfaces'
import { copyText } from '../lib/clipboard'
import type { AppInfo } from '../../../shared/protocol'

const VENV_COMMAND = 'python -m venv .venv'
const INSTALL_COMMAND = '.venv\\Scripts\\python.exe -m pip install -r requirements.txt'

/**
 * Shown when the engine cannot start. The window cannot install Python for the
 * user, so it says exactly what to run, where the log is and how to point the
 * app at a different interpreter.
 */
export function GettingStarted({ message, onRetry }: { message: string; onRetry: () => void }) {
  const [info, setInfo] = useState<AppInfo | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  useEffect(() => {
    void window.meik.app.info().then(setInfo)
  }, [])

  const copy = async (label: string, text: string) => {
    if (await copyText(text)) {
      setCopied(label)
      setTimeout(() => setCopied(null), 2000)
    }
  }

  return (
    <div className="mx-auto w-full max-w-[720px] space-y-4 px-6 py-8">
      <div>
        <h2 className="text-[15px] font-semibold text-heading">Falta preparar el motor</h2>
        <p className="mt-1 text-[12.5px] text-muted">
          Quique es la interfaz; la captura, la transcripción y los resúmenes los hace el motor de Python que vive
          en este repositorio.
        </p>
      </div>

      <Card title="Lo que dijo el motor">
        <p className="whitespace-pre-wrap break-words font-mono text-[11.5px] text-written">{message}</p>
      </Card>

      <Card title="Preparar el entorno" subtitle="Una sola vez, desde la carpeta del proyecto">
        <ol className="space-y-3 text-[12.5px] text-written">
          <li>
            <p className="mb-1">1. Crea el entorno virtual:</p>
            <Command text={VENV_COMMAND} copied={copied === 'venv'} onCopy={() => void copy('venv', VENV_COMMAND)} />
          </li>
          <li>
            <p className="mb-1">2. Instala las dependencias (tarda un rato: son torch y faster-whisper):</p>
            <Command
              text={INSTALL_COMMAND}
              copied={copied === 'install'}
              onCopy={() => void copy('install', INSTALL_COMMAND)}
            />
          </li>
          <li>
            <p className="mb-1">
              3. Comprueba que FFmpeg está en el PATH: se usa para los MP3 y para transcribir vídeo.
            </p>
          </li>
          <li>
            <p>
              4. Vuelve aquí y pulsa <span className="font-medium text-ink">Reintentar</span>. Si el entorno está en
              otra carpeta, apunta a él con la variable <code className="rounded bg-control px-1 py-0.5 font-mono text-[11px]">MEIK_PYTHON</code>.
            </p>
          </li>
        </ol>

        <div className="mt-4 flex flex-wrap gap-2">
          <Button variant="primary" onClick={onRetry}>
            <IconRefresh size={14} /> Reintentar
          </Button>
          <Button
            variant="ghost"
            onClick={() => void window.meik.app.openPath(info?.root ?? '')}
            disabled={!info}
          >
            <IconFolder size={14} /> Abrir carpeta del proyecto
          </Button>
          <Button
            variant="ghost"
            onClick={() => void window.meik.app.openPath(info?.logPath ?? '')}
            disabled={!info}
          >
            <IconFolder size={14} /> Abrir log
          </Button>
        </div>
      </Card>

      {info && (
        <Card title="Dónde está cada cosa">
          <DescriptionRow label="Proyecto" mono>
            {info.root}
          </DescriptionRow>
          <DescriptionRow label="Registro" mono>
            {info.logPath}
          </DescriptionRow>
          <DescriptionRow label="Configuración" mono>
            {info.envPath}
          </DescriptionRow>
        </Card>
      )}
    </div>
  )
}

function Command({ text, copied, onCopy }: { text: string; copied: boolean; onCopy: () => void }) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-line bg-card px-2.5 py-1.5">
      <code className="min-w-0 flex-1 truncate font-mono text-[11.5px] text-ink">{text}</code>
      <Button size="sm" variant="ghost" onClick={onCopy}>
        <IconCopy size={13} /> {copied ? 'Copiado' : 'Copiar'}
      </Button>
    </div>
  )
}
