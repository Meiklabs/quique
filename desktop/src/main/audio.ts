import { resolve, sep } from 'node:path'

/**
 * The meeting audio is served over its own scheme rather than `file://`, so the
 * renderer never learns a filesystem path and a crafted URL cannot escape the
 * output root. URLs look like `meik-audio://audio/<dir>/<file>`.
 */
export const AUDIO_SCHEME = 'meik-audio'
export const AUDIO_HOST = 'audio'

/** Only the formats the engine writes; anything else is a bug, not a feature. */
const ALLOWED_EXTENSIONS = ['.mp3', '.wav']

/** MIME types for the two containers the engine produces. */
export function audioContentType(path: string): string {
  return path.toLowerCase().endsWith('.wav') ? 'audio/wav' : 'audio/mpeg'
}

export interface AudioTarget {
  /** Absolute path, already checked to live under the output root. */
  path: string
  dir: string
  file: string
}

/**
 * Resolve a `meik-audio://` URL to a file inside `outputRoot`, or `null`.
 *
 * The check is deliberately paranoid: the scheme is reachable from the renderer,
 * so a bug there must not turn into arbitrary file reads. Segments are compared
 * after decoding, `..` and separators are rejected outright, the extension must
 * be one the engine writes, and the resolved path must still be inside the root.
 */
export function resolveAudioTarget(url: string, outputRoot: string): AudioTarget | null {
  let parsed: URL
  try {
    parsed = new URL(url)
  } catch {
    return null
  }
  if (parsed.protocol !== `${AUDIO_SCHEME}:` || parsed.hostname !== AUDIO_HOST) return null

  const segments = parsed.pathname.split('/').filter((segment) => segment !== '')
  if (segments.length !== 2) return null

  const [rawDir, rawFile] = segments.map((segment) => {
    try {
      return decodeURIComponent(segment)
    } catch {
      return null
    }
  })
  if (!rawDir || !rawFile) return null
  for (const segment of [rawDir, rawFile]) {
    if (segment === '.' || segment === '..') return null
    if (segment.includes('/') || segment.includes('\\') || segment.includes('\0')) return null
  }
  if (!ALLOWED_EXTENSIONS.some((extension) => rawFile.toLowerCase().endsWith(extension))) return null

  const root = resolve(outputRoot)
  const path = resolve(root, rawDir, rawFile)
  if (path !== root && !path.startsWith(root + sep)) return null
  return { path, dir: rawDir, file: rawFile }
}

export interface ByteRange {
  start: number
  end: number
  /** Bytes in the response, `end - start + 1`. */
  length: number
}

/** True when `child` is `parent` itself or lives inside it. */
export function isInside(parent: string, child: string): boolean {
  const root = resolve(parent)
  const target = resolve(child)
  return target === root || target.startsWith(root + sep)
}

/**
 * Parse a single `Range` header against a known size.
 *
 * Returns `null` for "no usable range" — the caller then answers with the whole
 * file. Unsatisfiable ranges come back as `{ unsatisfiable: true }` so the
 * handler can send a 416 instead of silently serving everything.
 */
export function parseRange(header: string | null, size: number): ByteRange | { unsatisfiable: true } | null {
  if (!header) return null
  const match = /^bytes=(\d*)-(\d*)$/.exec(header.trim())
  if (!match) return null

  const [, rawStart, rawEnd] = match
  if (rawStart === '' && rawEnd === '') return null

  let start: number
  let end: number
  if (rawStart === '') {
    // Suffix range: the last N bytes.
    const suffix = Number(rawEnd)
    if (!Number.isFinite(suffix) || suffix <= 0) return { unsatisfiable: true }
    start = Math.max(0, size - suffix)
    end = size - 1
  } else {
    start = Number(rawStart)
    end = rawEnd === '' ? size - 1 : Number(rawEnd)
  }

  if (!Number.isFinite(start) || !Number.isFinite(end)) return null
  if (start >= size) return { unsatisfiable: true }
  end = Math.min(end, size - 1)
  if (end < start) return { unsatisfiable: true }
  return { start, end, length: end - start + 1 }
}
