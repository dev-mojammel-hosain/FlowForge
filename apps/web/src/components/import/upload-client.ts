'use client'

import { codecForFile, ordinalsForGaps, planParts, retryDelay, type MissingRange } from './upload-queue'

/**
 * Browser upload client.
 *
 * Every request goes through the same-origin media proxy, so no API token is
 * readable here. Slicing is bounded by the agreed part size; each part is hashed
 * and retried a finite number of times; a missing range is re-read and retried
 * within the same import before sealing.
 */

export class UploadError extends Error {
  readonly code: string

  constructor(code: string, message: string) {
    super(message)
    this.name = 'UploadError'
    this.code = code
  }
}

export interface UploadProgress {
  readonly sentBytes: number
  readonly totalBytes: number
  readonly sentParts: number
  readonly totalParts: number
  readonly retries: number
}

export interface UploadResult {
  readonly assetId: string
  readonly sha256: string
  readonly verifiedBytes: number
  readonly parts: number
  readonly receipts: number
}

const PROXY = '/api/media'

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => {
    window.setTimeout(resolve, ms)
  })
}

async function digestHex(blob: Blob): Promise<string> {
  const buffer = await blob.arrayBuffer()
  const digest = await crypto.subtle.digest('SHA-256', buffer)
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
}

async function readError(response: Response): Promise<UploadError> {
  try {
    const body = (await response.json()) as { error?: { code?: unknown; message?: unknown } }
    const code = typeof body.error?.code === 'string' ? body.error.code : `http_${response.status}`
    const message =
      typeof body.error?.message === 'string'
        ? body.error.message
        : `The local service answered HTTP ${response.status}.`
    return new UploadError(code, message)
  } catch {
    return new UploadError(
      `http_${response.status}`,
      `The local service answered HTTP ${response.status}.`,
    )
  }
}

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${PROXY}${path}`, {
    cache: 'no-store',
    headers: { accept: 'application/json' },
  })
  if (!response.ok) throw await readError(response)
  return (await response.json()) as T
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${PROXY}${path}`, {
    method: 'POST',
    cache: 'no-store',
    headers: { 'content-type': 'application/json', accept: 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw await readError(response)
  return (await response.json()) as T
}

export async function uploadRecording(
  file: File,
  workspaceId: string,
  onProgress: (progress: UploadProgress) => void,
): Promise<UploadResult> {
  const base = `/workspaces/${encodeURIComponent(workspaceId)}`
  const limits = await getJson<{ part_size: number; available_bytes: number }>(`${base}/upload-limits`)
  if (file.size > limits.available_bytes) {
    throw new UploadError('insufficient_space', 'The local volume does not have room for this recording.')
  }
  const partSize = limits.part_size
  const admission = await postJson<{ asset_id: string }>(`${base}/assets`, {
    declared_bytes: file.size,
    part_size: partSize,
  })
  const assetId = admission.asset_id
  await postJson(`${base}/assets/${assetId}/epochs`, { codec: codecForFile(file.name, file.type) })

  const planned = planParts(file.size, partSize)
  const sent = new Set<number>()
  const receipts: string[] = []
  let retries = 0

  const report = () => {
    onProgress({
      sentBytes: planned
        .filter((part) => sent.has(part.ordinal))
        .reduce((total, part) => total + part.length, 0),
      totalBytes: file.size,
      sentParts: sent.size,
      totalParts: planned.length,
      retries,
    })
  }

  const sendPart = async (ordinal: number, attempt = 0): Promise<void> => {
    const part = planned[ordinal]
    if (part === undefined) return
    const blob = file.slice(part.offset, part.offset + part.length)
    const sha256 = await digestHex(blob)
    let response: Response
    try {
      response = await fetch(
        `${PROXY}${base}/assets/${assetId}/epochs/1/parts/${part.ordinal}?offset=${part.offset}&length=${part.length}&sha256=${sha256}`,
        { method: 'PUT', body: blob, headers: { 'content-type': 'application/octet-stream' } },
      )
    } catch {
      const delay = retryDelay(attempt + 1)
      if (delay === null) {
        throw new UploadError('network', 'The transfer was interrupted and could not be resumed.')
      }
      retries += 1
      report()
      await sleep(delay)
      return sendPart(ordinal, attempt + 1)
    }
    if (!response.ok) {
      const failure = await readError(response)
      const delay = retryDelay(attempt + 1)
      if (delay !== null) {
        retries += 1
        report()
        await sleep(delay)
        return sendPart(ordinal, attempt + 1)
      }
      throw failure
    }
    const body = (await response.json()) as { receipt: string }
    receipts.push(body.receipt)
    sent.add(ordinal)
    report()
  }

  for (const part of planned) await sendPart(part.ordinal)

  // Missing-part recovery inside this import: re-read the gaps and send them.
  const checklist = await getJson<{ missing: MissingRange[] }>(`${base}/assets/${assetId}/parts?epoch=1`)
  for (const ordinal of ordinalsForGaps(checklist.missing, partSize)) await sendPart(ordinal)

  await postJson(`${base}/assets/${assetId}/epochs/1/close`, {
    total_bytes: file.size,
    part_count: planned.length,
    index_revision: 1,
  })
  const completed = await postJson<{ sha256: string; verified_bytes: number }>(
    `${base}/assets/${assetId}/complete`,
    { epoch: 1 },
  )
  return {
    assetId,
    sha256: completed.sha256,
    verifiedBytes: completed.verified_bytes,
    parts: planned.length,
    receipts: receipts.length,
  }
}

export function approvePreview(workspaceId: string, assetId: string, sha256: string): Promise<unknown> {
  return postJson(`/workspaces/${encodeURIComponent(workspaceId)}/assets/${assetId}/approve-preview`, {
    source_generation: 1,
    plan_revision: 1,
    render_sha256: sha256,
  })
}

export function decideConsent(
  workspaceId: string,
  assetId: string,
  decision: 'grant' | 'withdraw',
): Promise<{ state: string; revision: number }> {
  return postJson(`/workspaces/${encodeURIComponent(workspaceId)}/assets/${assetId}/consents`, {
    decision,
    purpose: 'analysis',
  })
}

export async function discardRecording(
  workspaceId: string,
  assetId: string,
): Promise<{ state: string; bytes_removed: number }> {
  const response = await fetch(
    `${PROXY}/workspaces/${encodeURIComponent(workspaceId)}/assets/${assetId}`,
    { method: 'DELETE', cache: 'no-store', headers: { accept: 'application/json' } },
  )
  if (!response.ok) throw await readError(response)
  return (await response.json()) as { state: string; bytes_removed: number }
}

export function contentUrl(workspaceId: string, assetId: string): string {
  return `${PROXY}/workspaces/${encodeURIComponent(workspaceId)}/assets/${assetId}/content`
}
