import { Button } from '../components/Button'
import { formatDbfs, formatClock, meterPercent } from '../lib/levels'
import { cx } from '../lib/cx'
import { useEngine } from '../state/useEngine'

const FLOOR_DBFS = -60

/**
 * The always-on-top pill shown while the main window is minimised and a meeting
 * keeps recording. It never takes focus (`showInactive` in the main process), so
 * everything here must work without the window being active: a click lands on
 * the button, and the drag region moves the pill.
 */
export function CompactRecording() {
  const engine = useEngine()
  const elapsed = engine.levels?.elapsed ?? 0
  const prompting = engine.voicePrompt !== null

  const answer = (keepGoing: boolean) => {
    void engine.send('capture.voiceAnswer', { continue: keepGoing })
    engine.dismissVoicePrompt()
  }

  return (
    <div className="drag flex h-screen select-none flex-col justify-center gap-2 overflow-hidden border border-line bg-chrome px-3 py-2">
      <div className="flex items-center justify-between gap-2">
        <span
          className={cx(
            'flex items-center gap-1.5 text-[10.5px] font-semibold uppercase tracking-wide',
            prompting ? 'text-warn' : 'text-accent',
          )}
        >
          <span
            aria-hidden="true"
            className={cx('size-1.5 rounded-full bg-current', !prompting && 'animate-pulse')}
          />
          {prompting ? '¿Continúa la reunión?' : 'Grabando'}
        </span>

        {prompting ? (
          <span className="no-drag flex gap-1">
            <Button size="sm" variant="primary" onClick={() => answer(true)}>
              Sigue
            </Button>
            <Button size="sm" onClick={() => answer(false)}>
              Detener
            </Button>
          </span>
        ) : (
          <button
            type="button"
            onClick={() => void window.meik.app.showMain()}
            className="no-drag -mr-1 rounded px-1 text-[11px] text-muted hover:text-ink hover:underline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-accent"
          >
            Volver
          </button>
        )}
      </div>

      <div className="flex items-center gap-3">
        <p
          role="timer"
          aria-label="Tiempo de grabación"
          className="font-mono text-[24px] font-semibold leading-none tabular-nums text-heading"
        >
          {formatClock(elapsed)}
        </p>
        <div className="min-w-0 flex-1 space-y-1.5">
          <MiniBar label="Sistema" amplitude={engine.levels?.system ?? 0} />
          <MiniBar label="Micrófono" amplitude={engine.levels?.microphone ?? 0} />
        </div>
      </div>
    </div>
  )
}

function MiniBar({ label, amplitude }: { label: string; amplitude: number }) {
  return (
    <div className="flex items-center gap-1.5">
      <span className="w-[46px] shrink-0 truncate text-[10px] text-muted">{label}</span>
      <span
        role="meter"
        aria-label={label}
        aria-valuemin={FLOOR_DBFS}
        aria-valuemax={0}
        aria-valuenow={amplitude > 0 ? Math.round(20 * Math.log10(amplitude)) : FLOOR_DBFS}
        title={formatDbfs(amplitude)}
        className="h-[5px] flex-1 overflow-hidden rounded-full bg-control"
      >
        <span
          className="block h-full rounded-full bg-accent transition-[width] duration-[220ms] ease-out"
          style={{ width: `${meterPercent(amplitude, FLOOR_DBFS)}%` }}
        />
      </span>
    </div>
  )
}
