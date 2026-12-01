import { describe, expect, it } from 'vitest'
import { audioContentType, isInside, parseRange, resolveAudioTarget } from '../src/main/audio'

const ROOT = 'C:\\Quique\\outputs'

describe('resolveAudioTarget', () => {
  it('resolves a meeting track inside the output root', () => {
    const target = resolveAudioTarget(
      'meik-audio://audio/20261126_091017/meeting_audio.mp3',
      ROOT,
    )
    expect(target).not.toBeNull()
    expect(target!.dir).toBe('20261126_091017')
    expect(target!.file).toBe('meeting_audio.mp3')
    expect(isInside(ROOT, target!.path)).toBe(true)
  })

  it('decodes the percent-encoding the renderer applies', () => {
    const target = resolveAudioTarget('meik-audio://audio/reuni%C3%B3n/audio.wav', ROOT)
    expect(target?.dir).toBe('reunión')
  })

  it('rejects another scheme or host', () => {
    expect(resolveAudioTarget('file:///C:/Windows/win.ini', ROOT)).toBeNull()
    expect(resolveAudioTarget('meik-audio://otro/20261126_091017/a.mp3', ROOT)).toBeNull()
    expect(resolveAudioTarget('https://audio/20261126_091017/a.mp3', ROOT)).toBeNull()
  })

  it('rejects traversal, separators and missing segments', () => {
    const urls = [
      'meik-audio://audio/..%2F..%2FWindows/win.mp3',
      'meik-audio://audio/%2E%2E/win.mp3',
      'meik-audio://audio/sub/dir/a.mp3',
      'meik-audio://audio/20261126_091017',
      'meik-audio://audio//a.mp3',
      'meik-audio://audio/20261126_091017/a.mp3%00',
    ]
    for (const url of urls) {
      expect(resolveAudioTarget(url, ROOT), url).toBeNull()
    }
  })

  it('rejects extensions the engine never writes', () => {
    expect(resolveAudioTarget('meik-audio://audio/20261126_091017/transcript_raw.md', ROOT)).toBeNull()
    expect(resolveAudioTarget('meik-audio://audio/20261126_091017/meeting.exe', ROOT)).toBeNull()
    expect(resolveAudioTarget('meik-audio://audio/20261126_091017/meeting.MP3', ROOT)).not.toBeNull()
  })

  it('rejects a malformed url instead of throwing', () => {
    expect(resolveAudioTarget('no es una url', ROOT)).toBeNull()
    expect(resolveAudioTarget('meik-audio://audio/%E0%A4%A/a.mp3', ROOT)).toBeNull()
  })
})

describe('parseRange', () => {
  const size = 1000

  it('has nothing to do without a header', () => {
    expect(parseRange(null, size)).toBeNull()
    expect(parseRange('', size)).toBeNull()
    expect(parseRange('items=0-10', size)).toBeNull()
  })

  it('reads an explicit range', () => {
    expect(parseRange('bytes=0-99', size)).toEqual({ start: 0, end: 99, length: 100 })
    expect(parseRange('bytes=100-199', size)).toEqual({ start: 100, end: 199, length: 100 })
  })

  it('clamps an open end to the file size', () => {
    expect(parseRange('bytes=900-', size)).toEqual({ start: 900, end: 999, length: 100 })
    expect(parseRange('bytes=0-5000', size)).toEqual({ start: 0, end: 999, length: 1000 })
  })

  it('reads a suffix range as the last bytes', () => {
    expect(parseRange('bytes=-100', size)).toEqual({ start: 900, end: 999, length: 100 })
    expect(parseRange('bytes=-5000', size)).toEqual({ start: 0, end: 999, length: 1000 })
  })

  it('reports a range that starts past the end as unsatisfiable', () => {
    expect(parseRange('bytes=1000-1200', size)).toEqual({ unsatisfiable: true })
    expect(parseRange('bytes=200-100', size)).toEqual({ unsatisfiable: true })
    expect(parseRange('bytes=-0', size)).toEqual({ unsatisfiable: true })
  })
})

describe('audioContentType', () => {
  it('only distinguishes the two containers the engine writes', () => {
    expect(audioContentType('meeting_audio.mp3')).toBe('audio/mpeg')
    expect(audioContentType('meeting_audio.wav')).toBe('audio/wav')
    expect(audioContentType('MEETING.WAV')).toBe('audio/wav')
  })
})
