/**
 * Pure rules for the evidence review surface (B16).
 *
 * Timecodes are whole seconds in tabular mono, a seek is always clamped to the
 * real source duration, the boundary table changes only its equality row when
 * the operator changes, status snapshots apply in order and never regress to an
 * older one, and the virtual timeline renders a bounded window of fixed-height
 * rows. Nothing here invents a value or a percentage.
 */

export interface BoundaryInput {
  readonly position: 'below' | 'at' | 'above'
  readonly amountMinor: number
  readonly amountDisplay: string
  readonly triggers: boolean
}

export interface StatusSnapshot {
  readonly state: string
  readonly progress: Readonly<Record<string, unknown>>
  readonly errorCode: string | null
  readonly receivedAt: number
}

const TERMINAL = new Set(['completed', 'partial', 'failed', 'unavailable'])

/** `MM:SS` from milliseconds; minutes continue past 59 without wrapping to hours. */
export function formatTimecode(ms: number): string {
  const safe = Number.isFinite(ms) ? Math.max(0, Math.round(ms)) : 0
  const totalSeconds = Math.floor(safe / 1000)
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

/** Tenths form used by the caption and aria labels: `1:53.0`. */
export function formatTimecodeExact(ms: number): string {
  const safe = Number.isFinite(ms) ? Math.max(0, Math.round(ms)) : 0
  const minutes = Math.floor(safe / 60000)
  const seconds = Math.floor((safe % 60000) / 1000)
  const tenths = Math.floor((safe % 1000) / 100)
  return `${minutes}:${String(seconds).padStart(2, '0')}.${tenths}`
}

/** Clamp any seek target to the measured duration; never past the end. */
export function clampSeek(targetMs: number, durationMs: number): number {
  const duration = Number.isFinite(durationMs) ? Math.max(0, Math.round(durationMs)) : 0
  const target = Number.isFinite(targetMs) ? Math.round(targetMs) : 0
  return Math.min(Math.max(0, target), duration)
}

/** Seek rule: a citation opens at its recorded start; an expired one never seeks. */
export function citationSeek(
  citation: { readonly absStartMs: number; readonly status: string },
  durationMs: number,
): number | null {
  if (citation.status !== 'available') return null
  return clampSeek(citation.absStartMs, durationMs)
}

/** `1,000.00` with a fixed two-decimal group so places align in the mono column. */
export function formatAmount(minor: number): string {
  const sign = minor < 0 ? '-' : ''
  const value = Math.abs(Math.trunc(minor))
  const whole = Math.floor(value / 100)
  const cents = value % 100
  return `${sign}${whole.toLocaleString('en-US')}.${String(cents).padStart(2, '0')}`
}

/** Below, at and above a confirmed threshold. Only equality depends on the operator. */
export function boundaryRows(thresholdMinor: number, operator: 'gt' | 'gte' | null): readonly BoundaryInput[] {
  return ([-1, 0, 1] as const).map((delta) => {
    const amount = thresholdMinor + delta
    const triggers =
      operator === 'gte' ? amount >= thresholdMinor : operator === 'gt' ? amount > thresholdMinor : false
    return {
      position: delta < 0 ? 'below' : delta > 0 ? 'above' : 'at',
      amountMinor: amount,
      amountDisplay: formatAmount(amount),
      triggers,
    }
  })
}

export function isTerminalState(state: string): boolean {
  return TERMINAL.has(state)
}

/**
 * Apply one ordered snapshot. A terminal snapshot is final, an identical repeat
 * is ignored and an older one never regresses the view. The playhead is not part
 * of this state, so seeking survives every status change.
 */
export function applySnapshot(previous: StatusSnapshot | null, incoming: StatusSnapshot): StatusSnapshot {
  if (previous === null) return incoming
  if (previous.state === incoming.state && previous.errorCode === incoming.errorCode) return previous
  if (isTerminalState(previous.state)) return previous
  if (incoming.receivedAt < previous.receivedAt) return previous
  return incoming
}

export interface VirtualWindow {
  readonly start: number
  readonly end: number
  readonly offsetY: number
  readonly totalHeight: number
}

/** Fixed-row virtual window: only the visible rows plus overscan are mounted. */
export function virtualWindow(
  totalRows: number,
  scrollTop: number,
  viewportHeight: number,
  rowHeight: number,
  overscan = 4,
): VirtualWindow {
  const rows = Math.max(0, Math.trunc(totalRows))
  const height = Math.max(1, Math.trunc(rowHeight))
  const totalHeight = rows * height
  if (rows === 0) return { start: 0, end: 0, offsetY: 0, totalHeight: 0 }
  const visible = Math.max(1, Math.ceil(Math.max(0, viewportHeight) / height))
  const first = Math.min(rows - 1, Math.max(0, Math.floor(Math.max(0, scrollTop) / height)))
  const start = Math.max(0, first - overscan)
  const end = Math.min(rows, first + visible + overscan)
  return { start, end, offsetY: start * height, totalHeight }
}

export interface SseFrame {
  readonly event: string
  readonly data: string
}

/** Parse one SSE chunk into ordered frames; a partial frame stays in the buffer. */
export function parseSseChunk(
  buffer: string,
  chunk: string,
): { readonly frames: readonly SseFrame[]; readonly rest: string } {
  const combined = buffer + chunk
  const parts = combined.split('\n\n')
  const rest = parts.pop() ?? ''
  const frames: SseFrame[] = []
  for (const part of parts) {
    let event = 'message'
    const data: string[] = []
    for (const line of part.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim()
      else if (line.startsWith('data:')) data.push(line.slice(5).trim())
    }
    if (data.length > 0) frames.push({ event, data: data.join('\n') })
  }
  return { frames, rest }
}
