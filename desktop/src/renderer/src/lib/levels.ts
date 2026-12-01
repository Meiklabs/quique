/** Amplitude and clock formatting for the capture meters. */

/** Linear amplitude to dBFS; silence is -Infinity, as the engine reports it. */
export function toDbfs(amplitude: number): number {
  return amplitude > 0 ? 20 * Math.log10(amplitude) : Number.NEGATIVE_INFINITY
}

export function formatDbfs(amplitude: number): string {
  const dbfs = toDbfs(amplitude)
  if (!Number.isFinite(dbfs)) return '-inf dBFS'
  return `${dbfs.toFixed(1)} dBFS`
}

/**
 * Metres read on a dB scale, not linear: half the bar is not half the loudness.
 * Anything below the floor is an empty bar.
 */
export function meterPercent(amplitude: number, floorDbfs = -60): number {
  const dbfs = toDbfs(amplitude)
  if (!Number.isFinite(dbfs)) return 0
  if (dbfs <= floorDbfs) return 0
  if (dbfs >= 0) return 100
  return ((dbfs - floorDbfs) / -floorDbfs) * 100
}

export type ChannelStatus = 'silent' | 'low' | 'ok'

/** Same thresholds the engine uses, so a meter never disagrees with a warning. */
export function channelStatus(amplitude: number, silencePeak: number, veryLowPeak: number): ChannelStatus {
  if (amplitude < silencePeak) return 'silent'
  if (amplitude < veryLowPeak) return 'low'
  return 'ok'
}

/** Hours-aware meeting clock: 00:00:00 while idle, 01:02:03 after an hour. */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const rest = total % 60
  return [hours, minutes, rest].map((part) => String(part).padStart(2, '0')).join(':')
}

/** Percentage for a transcription whose total may still be unknown. */
export function progressPercent(processed: number, total: number): number {
  if (!Number.isFinite(total) || total <= 0) return 0
  return Math.min(100, Math.max(0, (processed / total) * 100))
}
