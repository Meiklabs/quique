/**
 * Split a byte stream into complete lines.
 *
 * The daemon writes one JSON frame per line, but pipes deliver arbitrary
 * chunks, so the split has to survive a frame arriving in two pieces.
 */
export class LineFramer {
  private buffer = ''

  push(chunk: string): string[] {
    this.buffer += chunk
    const lines: string[] = []
    let newline = this.buffer.indexOf('\n')
    while (newline >= 0) {
      const line = this.buffer.slice(0, newline).replace(/\r$/, '')
      this.buffer = this.buffer.slice(newline + 1)
      if (line.trim()) lines.push(line)
      newline = this.buffer.indexOf('\n')
    }
    return lines
  }

  /** Text left over without a trailing newline; only useful when the pipe closes. */
  pending(): string {
    return this.buffer
  }

  reset(): void {
    this.buffer = ''
  }
}
