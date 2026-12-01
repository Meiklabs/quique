import { cx } from '../lib/cx'
import { channelStatus, formatDbfs, meterPercent, toDbfs, type ChannelStatus } from '../lib/levels'

const BAR_TONE: Record<ChannelStatus, string> = {
  silent: 'bg-danger',
  low: 'bg-warn',
  ok: 'bg-accent',
}

/** The dBFS floor of the bar; below it the channel is drawn as empty. */
const FLOOR_DBFS = -60

export interface MeterProps {
  label: string
  description: string
  /** Peak amplitude of the last block, 0..1. */
  amplitude: number
  /** Linear thresholds, straight from the engine's settings. */
  silencePeak: number
  veryLowPeak: number
  /** Session peak, kept on screen as a marker. */
  sessionPeak?: number
  active: boolean
}

/**
 * One channel of the capture. The bar is a smooth width transition instead of a
 * per-frame animation: the engine publishes four times a second and the CSS
 * transition fills the gaps, so 60 fps React renders buy nothing here.
 */
export function Meter({ label, description, amplitude, silencePeak, veryLowPeak, sessionPeak = 0, active }: MeterProps) {
  const status = channelStatus(amplitude, silencePeak, veryLowPeak)
  const percent = active ? meterPercent(amplitude, FLOOR_DBFS) : 0
  const sessionPercent = active ? meterPercent(sessionPeak, FLOOR_DBFS) : 0

  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted">{label}</p>
        <p className={cx('font-mono text-[11.5px] tabular-nums', status === 'ok' ? 'text-written' : status === 'low' ? 'text-warn' : 'text-danger')}>
          {active ? formatDbfs(amplitude) : '—'}
        </p>
      </div>
      <p className="mb-1.5 text-[11.5px] text-muted">{description}</p>

      <div
        role="meter"
        aria-label={label}
        aria-valuemin={FLOOR_DBFS}
        aria-valuemax={0}
        aria-valuenow={Number.isFinite(toDbfs(amplitude)) ? Math.round(toDbfs(amplitude)) : FLOOR_DBFS}
        className="relative h-2.5 overflow-hidden rounded-full bg-control"
      >
        <div
          className={cx('h-full rounded-full transition-[width] duration-[220ms] ease-out', BAR_TONE[status])}
          style={{ width: `${percent}%` }}
        />
        {sessionPercent > 0 && (
          <span
            aria-hidden="true"
            className="absolute top-0 h-full w-px bg-ink/40"
            style={{ left: `${sessionPercent}%` }}
          />
        )}
      </div>

      <p className="mt-1 text-[11px] text-muted">
        {!active ? 'En espera' : status === 'ok' ? 'Señal correcta' : status === 'low' ? 'Señal muy baja' : 'Sin señal'}
        {active && sessionPeak > 0 && ` · pico ${formatDbfs(sessionPeak)}`}
      </p>
    </div>
  )
}
