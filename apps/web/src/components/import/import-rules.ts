/**
 * Import acceptance rules.
 *
 * These run in the browser before anything is read, so an unsupported file is
 * refused without decoding it, and in tests so the limits stay stated in one
 * place. Nothing here uploads, inspects bytes or derives frames.
 */

export const ACCEPTED_TYPES = ['video/mp4', 'video/webm', 'video/quicktime'] as const
export const ACCEPTED_EXTENSIONS = ['.mp4', '.webm', '.mov'] as const
export const MAX_BYTES = 262_144_000
export const MIN_BYTES = 1

export type FileProblem = 'type' | 'size'

export type FileVerdict =
  | { readonly ok: true }
  | { readonly ok: false; readonly problem: FileProblem; readonly message: string }

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf('.')
  return dot === -1 ? '' : name.slice(dot).toLowerCase()
}

export function classifyFile(file: { readonly name: string; readonly size: number; readonly type: string }): FileVerdict {
  const type = file.type.toLowerCase()
  const typeOk = (ACCEPTED_TYPES as readonly string[]).includes(type)
  const extensionOk = (ACCEPTED_EXTENSIONS as readonly string[]).includes(extensionOf(file.name))
  if (!typeOk && !extensionOk) {
    return {
      ok: false,
      problem: 'type',
      message: 'Choose an MP4, WebM or MOV recording. Nothing was read.',
    }
  }
  if (file.size < MIN_BYTES) {
    return { ok: false, problem: 'size', message: 'That file is empty. Choose a recording.' }
  }
  if (file.size > MAX_BYTES) {
    return {
      ok: false,
      problem: 'size',
      message: 'That recording is larger than the 250 MiB one-file limit for this step.',
    }
  }
  return { ok: true }
}

/** Binary units, one decimal at most, never a fabricated value. */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return 'unknown'
  if (bytes < 1024) return `${Math.round(bytes)} B`
  const units = ['KiB', 'MiB', 'GiB']
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[unit]}`
}

/** Timecode for a real duration; an unknown duration stays unknown. */
export function formatDuration(durationMs: number | null): string {
  if (durationMs === null || !Number.isFinite(durationMs) || durationMs < 0) return 'unknown'
  const totalSeconds = Math.round(durationMs / 1000)
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  const pad = (value: number) => String(value).padStart(2, '0')
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(seconds)}` : `${minutes}:${pad(seconds)}`
}

/** The step a recording is in; submission and analysis are separate decisions. */
export type ImportStage = 'empty' | 'chosen' | 'preview' | 'discarded'

export function stageAfterChosen(verdict: FileVerdict): ImportStage {
  return verdict.ok ? 'chosen' : 'empty'
}
