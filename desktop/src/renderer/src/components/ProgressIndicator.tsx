import type { ProgressPayload } from '../../../shared/protocol'
import { useSince } from '../lib/elapsed'
import { formatClock, progressPercent } from '../lib/levels'

export interface ProgressIndicatorProps {
  progress: ProgressPayload | null
  label: string
  ariaLabel: string
  /**
   * Identifies the step being measured. The elapsed clock restarts when it
   * changes, so "generando informes" does not inherit the time of the
   * transcription that came before.
   */
  phaseKey?: string | null
}

export interface ProgressState {
  /** True when there is a real number to show; false means "working, unknown". */
  measurable: boolean
  percent: number
}

/**
 * What the bar can honestly say about a step.
 *
 * The rule that matters: without a number the bar must not be drawn full. A
 * full bar at low opacity reads as "finished" or "stuck", which is the report
 * this indicator exists to avoid.
 */
export function describeProgress(progress: ProgressPayload | null): ProgressState {
  if (!progress) return { measurable: false, percent: 0 }
  const percent = progress.percent ?? progressPercent(progress.processedSeconds ?? 0, progress.totalSeconds ?? 0)
  return { measurable: true, percent: Math.max(0, Math.min(100, percent)) }
}

/**
 * One bar for every long step.
 *
 * With a number it fills; without one it slides, because a step that cannot be
 * measured (an LLM call) must still look alive. Either way the elapsed time is
 * shown, which is what tells "working" apart from "hung".
 */
export function ProgressIndicator({ progress, label, ariaLabel, phaseKey = null }: ProgressIndicatorProps) {
  const since = useSince(progress ? null : phaseKey)
  const { measurable, percent } = describeProgress(progress)
  const hasDuration = (progress?.totalSeconds ?? 0) > 0

  return (
    <div>
      <div
        role="progressbar"
        aria-label={ariaLabel}
        aria-valuemin={0}
        aria-valuemax={100}
        // An indeterminate bar has no value: announcing 0% would be a claim.
        aria-valuenow={measurable ? Math.round(percent) : undefined}
        aria-busy={!measurable}
        className="h-1.5 overflow-hidden rounded-full bg-control"
      >
        <div
          className={
            measurable
              ? 'h-full rounded-full bg-accent transition-[width] duration-[var(--dur-surface)] ease-out'
              : 'progress-indeterminate h-full rounded-full bg-accent'
          }
          style={measurable ? { width: `${percent}%` } : undefined}
        />
      </div>
      <p className="mt-1 flex items-center justify-between gap-3 text-[11.5px] text-muted tabular-nums">
        <span className="min-w-0 truncate">{progress?.detail || label}</span>
        <span className="shrink-0">{measurable ? `${Math.round(percent)}%` : (since ?? 'trabajando…')}</span>
      </p>
      {hasDuration && (
        <p className="text-[11.5px] text-muted tabular-nums">
          {formatClock(progress?.processedSeconds ?? 0)} de {formatClock(progress?.totalSeconds ?? 0)}
        </p>
      )}
    </div>
  )
}
