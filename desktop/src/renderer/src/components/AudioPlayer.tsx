import { useEffect, useRef, useState } from 'react'
import { formatClock } from '../lib/levels'
import { cx } from '../lib/cx'
import { IconPause, IconPlay } from './Icons'

export interface AudioPlayerProps {
  /** A `meik-audio://` URL, served by the main process with range support. */
  src: string
  label?: string
}

/**
 * A minimal player for the meeting audio. Seeking is why the scheme in the main
 * process answers range requests: without them Chromium can only stream from the
 * start, which is unusable on a 40 MB recording.
 */
export function AudioPlayer({ src, label }: AudioPlayerProps) {
  const audio = useRef<HTMLAudioElement>(null)
  const [playing, setPlaying] = useState(false)
  const [current, setCurrent] = useState(0)
  const [duration, setDuration] = useState<number>(Number.NaN)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    setPlaying(false)
    setCurrent(0)
    setDuration(Number.NaN)
    setFailed(false)
  }, [src])

  const toggle = () => {
    const element = audio.current
    if (!element) return
    if (element.paused) void element.play()
    else element.pause()
  }

  const known = Number.isFinite(duration) && duration > 0
  const played = known ? Math.min(100, Math.max(0, (current / duration) * 100)) : 0

  return (
    <div className="flex items-center gap-3">
      <audio
        ref={audio}
        src={src}
        preload="metadata"
        onLoadedMetadata={(event) => setDuration(event.currentTarget.duration)}
        onDurationChange={(event) => setDuration(event.currentTarget.duration)}
        onTimeUpdate={(event) => setCurrent(event.currentTarget.currentTime)}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onEnded={() => {
          setPlaying(false)
          setCurrent(0)
        }}
        onError={() => setFailed(true)}
      />

      <button
        type="button"
        onClick={toggle}
        aria-label={playing ? 'Pausar audio' : 'Reproducir audio'}
        disabled={failed}
        className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-primary-ink transition-colors duration-[var(--dur-micro)] hover:bg-primary-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-45"
      >
        {playing ? <IconPause size={14} /> : <IconPlay size={14} />}
      </button>

      <div className="min-w-0 flex-1">
        <input
          type="range"
          min={0}
          max={known ? duration : 100}
          step={0.1}
          value={known ? Math.min(current, duration) : 0}
          onChange={(event) => {
            const element = audio.current
            const value = Number(event.target.value)
            setCurrent(value)
            if (element) element.currentTime = value
          }}
          aria-label={label ? `Posición de ${label}` : 'Posición del audio'}
          aria-valuetext={`${formatClock(current)} de ${known ? formatClock(duration) : 'duración desconocida'}`}
          disabled={!known || failed}
          style={{
            // `appearance: none` drops the native fill, so the played part is a
            // gradient stop instead of a second element.
            background: `linear-gradient(to right, var(--accent) ${played}%, var(--control) ${played}%)`,
          }}
          className={cx(
            'h-1.5 w-full cursor-pointer appearance-none rounded-full',
            '[&::-webkit-slider-thumb]:size-3 [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-accent',
            'disabled:cursor-default disabled:opacity-45',
          )}
        />
      </div>

      <p className="shrink-0 font-mono text-[11.5px] tabular-nums text-muted">
        {failed
          ? 'No se pudo cargar el audio'
          : `${formatClock(current)} / ${known ? formatClock(duration) : '--:--:--'}`}
      </p>
    </div>
  )
}
