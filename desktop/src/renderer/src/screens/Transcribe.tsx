import { useEffect, useMemo, useRef, useState } from 'react'
import { Button } from '../components/Button'
import { StatusPill } from '../components/Feedback'
import { Select, TextInput } from '../components/Form'
import { IconAlert, IconFolder, IconWave } from '../components/Icons'
import { ProgressIndicator } from '../components/ProgressIndicator'
import { Card, DescriptionRow, EmptyState } from '../components/Surfaces'
import { cx } from '../lib/cx'
import { FILE_INPUT_EXTENSIONS, FILE_OUTPUT_FORMATS, type FileOutputFormat } from '../../../shared/protocol'
import type { EngineSnapshot } from '../state/useEngine'

const MODEL_OPTIONS = ['tiny', 'base', 'small', 'medium', 'large-v3', 'large']
const LANGUAGE_OPTIONS = [
  { value: 'es', label: 'Español' },
  { value: 'en', label: 'Inglés' },
  { value: 'pt', label: 'Portugués' },
  { value: 'fr', label: 'Francés' },
  { value: 'de', label: 'Alemán' },
  { value: 'it', label: 'Italiano' },
]

const FORMAT_HINTS: Record<FileOutputFormat, string> = {
  txt: 'Texto plano, sin tiempos.',
  srt: 'Subtítulos con numeración y milisegundos (coma decimal).',
  vtt: 'Subtítulos WebVTT para la web.',
  json: 'Texto y segmentos con tiempos, para procesarlos.',
}

function baseName(path: string): string {
  const parts = path.split(/[\\/]/).filter(Boolean)
  return parts.at(-1) ?? path
}

function dirName(path: string): string {
  const index = Math.max(path.lastIndexOf('\\'), path.lastIndexOf('/'))
  return index > 0 ? path.slice(0, index) : path
}

/** Transcribe one loose audio or video file with the same engine as meetings. */
export function Transcribe({ engine }: { engine: EngineSnapshot }) {
  const [source, setSource] = useState<string | null>(null)
  const [format, setFormat] = useState<FileOutputFormat>('txt')
  const [model, setModel] = useState('')
  const [language, setLanguage] = useState('es')
  const [outputDir, setOutputDir] = useState('')
  const [dragging, setDragging] = useState(false)
  const [running, setRunning] = useState(false)
  const [rejected, setRejected] = useState<string | null>(null)

  const requested = useRef(false)
  useEffect(() => {
    if (engine.status.kind !== 'ready' || requested.current) return
    requested.current = true
    void engine.send('settings.get')
  }, [engine])

  // The configured values are the defaults until the user picks something else.
  useEffect(() => {
    if (!engine.settings) return
    setModel((current) => current || engine.settings!.whisperModel)
    setLanguage((current) => current || (engine.settings!.language.split('-')[0] ?? 'es'))
  }, [engine.settings])

  useEffect(() => {
    if (engine.fileComplete) setRunning(false)
  }, [engine.fileComplete])

  useEffect(() => {
    if (engine.lastFailure) setRunning(false)
  }, [engine.lastFailure])

  const busy = running || engine.state?.state === 'processing' || engine.state?.state === 'recording'
  const result = engine.fileComplete
  const progress = engine.fileProgress

  const modelOptions = useMemo(() => {
    const configured = engine.settings?.whisperModel
    const values = configured ? [configured, ...MODEL_OPTIONS] : MODEL_OPTIONS
    return [...new Set(values)].map((value) => ({
      value,
      label: value === configured ? `${value} · configurado` : value,
    }))
  }, [engine.settings])

  const accept = (path: string) => {
    if (!path) return
    const lower = path.toLowerCase()
    if (!FILE_INPUT_EXTENSIONS.some((extension) => lower.endsWith(extension))) {
      setSource(null)
      setRejected(path)
      return
    }
    setRejected(null)
    setSource(path)
  }

  const pick = async () => {
    const path = await window.meik.app.openFile()
    if (path) accept(path)
  }

  const chooseFolder = async () => {
    const folder = await window.meik.app.pickFolder()
    if (folder) setOutputDir(folder)
  }

  const start = async () => {
    if (!source || busy) return
    setRunning(true)
    const ok = await engine.send('files.transcribe', {
      path: source,
      format,
      model: model || undefined,
      language: language || undefined,
      outputDir: outputDir.trim() || undefined,
    })
    if (!ok) setRunning(false)
  }

  return (
    <div className="mx-auto w-full max-w-[820px] space-y-4 px-6 py-6">
      <Card title="Archivo" subtitle="Un audio o un vídeo suelto, no una reunión grabada">
        <div
          onDragOver={(event) => {
            event.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault()
            setDragging(false)
            const file = event.dataTransfer.files[0]
            if (file) accept(window.meik.app.pathForFile(file))
          }}
          className={cx(
            'rounded-xl border border-dashed px-4 py-6 text-center transition-colors duration-[var(--dur-base)]',
            dragging ? 'border-accent bg-accent-soft' : 'border-line bg-card',
          )}
        >
          {source ? (
            <>
              <p className="truncate text-[13px] font-medium text-heading">{baseName(source)}</p>
              <p className="mt-1 truncate text-[11.5px] text-muted">{source}</p>
              <div className="mt-3 flex justify-center gap-2">
                <Button size="sm" onClick={() => void pick()} disabled={busy}>
                  Cambiar archivo
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setSource(null)} disabled={busy}>
                  Quitar
                </Button>
              </div>
            </>
          ) : (
            <>
              <p className="text-[13px] font-medium text-heading">Arrastra un archivo aquí</p>
              <p className="mt-1 text-[11.5px] text-muted">
                o elígelo con el explorador · mp4, mov, mp3, wav, m4a, flac…
              </p>
              <Button size="sm" className="mt-3" onClick={() => void pick()} disabled={busy}>
                Elegir archivo
              </Button>
            </>
          )}
        </div>
        {rejected && (
          <p className="mt-2 flex items-center gap-1.5 text-[12px] text-warn">
            <IconAlert size={14} /> No se puede transcribir «{baseName(rejected)}»: formato no compatible.
          </p>
        )}
      </Card>

      <Card title="Salida" subtitle="Dónde y en qué formato se guarda el resultado">
        <div className="grid gap-3 sm:grid-cols-3">
          <Select
            label="Formato"
            value={format}
            onChange={(event) => setFormat(event.target.value as FileOutputFormat)}
            options={FILE_OUTPUT_FORMATS.map((value) => ({ value, label: value.toUpperCase() }))}
            hint={FORMAT_HINTS[format]}
            disabled={busy}
          />
          <Select
            label="Modelo"
            value={model}
            onChange={(event) => setModel(event.target.value)}
            options={modelOptions}
            hint="Un modelo mayor tarda más y confunde menos."
            disabled={busy}
          />
          <Select
            label="Idioma"
            value={language}
            onChange={(event) => setLanguage(event.target.value)}
            options={LANGUAGE_OPTIONS}
            hint="El del audio."
            disabled={busy}
          />
        </div>

        <div className="mt-3 flex items-end gap-2">
          <TextInput
            label="Carpeta de destino"
            value={outputDir}
            onChange={setOutputDir}
            placeholder={source ? dirName(source) : 'La carpeta del archivo'}
            hint={`El archivo se llamará ${source ? baseName(source).replace(/\.[^.]+$/, '') : 'nombre'}_transcription.${format}`}
            disabled={busy}
            className="flex-1"
          />
          <Button onClick={() => void chooseFolder()} disabled={busy}>
            <IconFolder size={14} /> Elegir
          </Button>
          {outputDir && (
            <Button variant="ghost" onClick={() => setOutputDir('')} disabled={busy}>
              Usar la del archivo
            </Button>
          )}
        </div>

        <div className="mt-4 flex items-center gap-3">
          <Button variant="primary" onClick={() => void start()} disabled={!source || busy}>
            <IconWave size={14} /> Transcribir
          </Button>
          {running && <StatusPill tone="live">{engine.state?.title || 'TRANSCRIBIENDO'}</StatusPill>}
        </div>

        {running && (
          <div className="mt-3">
            <ProgressIndicator
              progress={progress}
              label={engine.state?.detail || 'Preparando transcripción…'}
              ariaLabel="Progreso de la transcripción"
              phaseKey="files.transcribe"
            />
          </div>
        )}
      </Card>

      {result ? (
        <Card title="Resultado" subtitle={result.outputDir}>
          <DescriptionRow label="Archivo" mono>
            {result.output}
          </DescriptionRow>
          <DescriptionRow label="Formato">{result.format.toUpperCase()}</DescriptionRow>
          <DescriptionRow label="Palabras">{result.text.trim().split(/\s+/).filter(Boolean).length}</DescriptionRow>
          <div className="mt-3 flex gap-2">
            <Button size="sm" onClick={() => void window.meik.app.openPath(result.output)}>
              Abrir archivo
            </Button>
            <Button size="sm" variant="ghost" onClick={() => void window.meik.app.openPath(result.outputDir)}>
              <IconFolder size={14} /> Mostrar en carpeta
            </Button>
          </div>
          <p className="mt-3 max-h-40 overflow-auto whitespace-pre-wrap rounded-lg border border-line bg-card p-3 text-[12px] text-written">
            {result.text.trim().slice(0, 1200) || 'La transcripción salió vacía.'}
          </p>
        </Card>
      ) : (
        !running &&
        engine.lastFailure && (
          <Card>
            <EmptyState
              icon={<IconAlert />}
              title="No se pudo transcribir el archivo"
              description={engine.lastFailure.message}
            />
          </Card>
        )
      )}
    </div>
  )
}
