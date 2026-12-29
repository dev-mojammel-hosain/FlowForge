/**
 * Upload queue rules.
 *
 * Pure helpers: slicing is bounded by the agreed part size, retry delays are
 * finite, a gap maps back to the ordinals that need a retry, and the codec label
 * only describes what the file says it is. Nothing here uploads or reads bytes.
 */

export interface PlannedPart {
  readonly ordinal: number
  readonly offset: number
  readonly length: number
}

export const RETRY_DELAYS_MS = [300, 900, 2000] as const
export const MAX_ATTEMPTS = RETRY_DELAYS_MS.length + 1

/** 8 MiB parts except the final tail, exactly as the API expects. */
export function planParts(sizeBytes: number, partSize: number): PlannedPart[] {
  if (!Number.isInteger(sizeBytes) || sizeBytes <= 0) return []
  if (!Number.isInteger(partSize) || partSize < 1024) return []
  const parts: PlannedPart[] = []
  let offset = 0
  let ordinal = 0
  while (offset < sizeBytes) {
    const length = Math.min(partSize, sizeBytes - offset)
    parts.push({ ordinal, offset, length })
    offset += length
    ordinal += 1
  }
  return parts
}

export function retryDelay(attempt: number): number | null {
  if (attempt < 1) return RETRY_DELAYS_MS[0]
  return RETRY_DELAYS_MS[attempt - 1] ?? null
}

export interface MissingRange {
  readonly start: number
  readonly length: number
}

/** Map each missing byte range to the ordinals that cover it. */
export function ordinalsForGaps(gaps: readonly MissingRange[], partSize: number): number[] {
  const ordinals = new Set<number>()
  for (const gap of gaps) {
    if (gap.length <= 0 || partSize <= 0) continue
    const first = Math.floor(gap.start / partSize)
    const last = Math.floor((gap.start + gap.length - 1) / partSize)
    for (let ordinal = first; ordinal <= last; ordinal += 1) ordinals.add(ordinal)
  }
  return [...ordinals].sort((left, right) => left - right)
}

/** A truthful codec label for the epoch; unknown stays unknown. */
export function codecForFile(name: string, type: string): string {
  const lower = name.toLowerCase()
  if (lower.endsWith('.webm') || type === 'video/webm') return 'vp9'
  if (lower.endsWith('.mp4') || lower.endsWith('.mov') || type === 'video/mp4' || type === 'video/quicktime') {
    return 'h264'
  }
  return 'unknown'
}

/** A short, readable receipt reference; never a fabricated identifier. */
export function shortReceipt(receipt: string): string {
  const cleaned = receipt.replace(/[^0-9a-f]/gi, '')
  return cleaned.length >= 8 ? cleaned.slice(0, 8) : ''
}

export function percentOf(sent: number, total: number): number {
  if (total <= 0) return 0
  return Math.min(100, Math.round((sent / total) * 100))
}
