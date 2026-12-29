/**
 * Typed client for the FlowForge API, generated shapes only.
 *
 * The client never invents a result: transport failures, timeouts and non-2xx
 * responses become a typed ApiClientError carrying the server's envelope code,
 * message, request id and field issues. A caller's abort signal propagates
 * unchanged so cancellation stays the caller's decision.
 */
import type { paths } from './generated/openapi.ts'

type ApiPaths = paths

export type LiveStatus = ApiPaths['/internal/health/live']['get']['responses']['200']['content']['application/json']
export type ReadyStatus = ApiPaths['/internal/health/ready']['get']['responses']['200']['content']['application/json']

export interface FieldIssue {
  readonly field: string
  readonly code: string
  readonly message: string
}

export interface ApiClientErrorInit {
  readonly code: string
  readonly message: string
  readonly status: number
  readonly requestId: string | null
  readonly fieldIssues: readonly FieldIssue[]
}

/** One normalized failure, from the envelope or from the transport. */
export class ApiClientError extends Error {
  readonly code: string
  readonly status: number
  readonly requestId: string | null
  readonly fieldIssues: readonly FieldIssue[]

  constructor(init: ApiClientErrorInit) {
    super(init.message)
    this.name = 'ApiClientError'
    this.code = init.code
    this.status = init.status
    this.requestId = init.requestId
    this.fieldIssues = init.fieldIssues
  }
}

export interface RequestOptions {
  readonly signal?: AbortSignal
}

export interface RequestInitLike extends RequestOptions {
  readonly method?: string
  readonly body?: unknown
}

export interface ApiClientOptions {
  readonly baseUrl: string
  readonly timeoutMs?: number
  readonly fetchImpl?: typeof fetch
}

export interface ApiClient {
  readonly baseUrl: string
  readonly timeoutMs: number
  live(options?: RequestOptions): Promise<LiveStatus>
  ready(options?: RequestOptions): Promise<ReadyStatus>
  request<T>(path: string, init?: RequestInitLike): Promise<T>
}

function readFieldIssues(raw: unknown): FieldIssue[] {
  if (!Array.isArray(raw)) return []
  const issues: FieldIssue[] = []
  for (const entry of raw) {
    if (entry === null || typeof entry !== 'object') continue
    const record = entry as Record<string, unknown>
    const { field, code, message } = record
    if (typeof field === 'string' && typeof code === 'string' && typeof message === 'string') {
      issues.push({ field, code, message })
    }
  }
  return issues
}

interface ParsedEnvelope {
  readonly code: string
  readonly message: string
  readonly requestId: string | null
  readonly fieldIssues: FieldIssue[]
}

function parseEnvelope(raw: unknown): ParsedEnvelope | null {
  if (raw === null || typeof raw !== 'object') return null
  const envelope = raw as { error?: unknown; request_id?: unknown }
  if (envelope.error === null || typeof envelope.error !== 'object') return null
  const error = envelope.error as Record<string, unknown>
  if (typeof error.code !== 'string' || typeof error.message !== 'string') return null
  return {
    code: error.code,
    message: error.message,
    requestId: typeof envelope.request_id === 'string' ? envelope.request_id : null,
    fieldIssues: readFieldIssues(error.field_issues),
  }
}

const MAX_TIMEOUT_MS = 120000

export function createApiClient(options: ApiClientOptions): ApiClient {
  const baseUrl = options.baseUrl.replace(/\/+$/, '')
  const timeoutMs = options.timeoutMs ?? 15000
  if (!Number.isInteger(timeoutMs) || timeoutMs < 1 || timeoutMs > MAX_TIMEOUT_MS) {
    throw new Error(`timeoutMs must be an integer between 1 and ${MAX_TIMEOUT_MS}`)
  }
  const fetchImpl = options.fetchImpl ?? fetch

  async function request<T>(path: string, init: RequestInitLike = {}): Promise<T> {
    if (!path.startsWith('/')) {
      throw new Error(`API path must start with "/", received "${path}"`)
    }
    const url = `${baseUrl}${path}`
    const timeoutSignal = AbortSignal.timeout(timeoutMs)
    const signal = init.signal === undefined ? timeoutSignal : AbortSignal.any([timeoutSignal, init.signal])
    const headers: Record<string, string> = { accept: 'application/json' }
    let body: string | undefined
    if (init.body !== undefined) {
      headers['content-type'] = 'application/json'
      body = JSON.stringify(init.body)
    }
    let response: Response
    try {
      response = await fetchImpl(url, {
        method: init.method ?? 'GET',
        headers,
        signal,
        ...(body === undefined ? {} : { body }),
      })
    } catch (error) {
      if (init.signal?.aborted === true) throw error
      if (timeoutSignal.aborted) {
        throw new ApiClientError({
          code: 'timeout',
          message: `Request to ${url} timed out after ${timeoutMs} ms`,
          status: 0,
          requestId: null,
          fieldIssues: [],
        })
      }
      throw new ApiClientError({
        code: 'network_error',
        message: error instanceof Error ? error.message : 'Network request failed',
        status: 0,
        requestId: null,
        fieldIssues: [],
      })
    }

    const text = await response.text()
    let parsed: unknown = null
    let jsonOk = false
    if (text !== '') {
      try {
        parsed = JSON.parse(text)
        jsonOk = true
      } catch {
        jsonOk = false
      }
    }
    if (!response.ok) {
      const envelope = jsonOk ? parseEnvelope(parsed) : null
      if (envelope !== null) {
        throw new ApiClientError({
          code: envelope.code,
          message: envelope.message,
          status: response.status,
          requestId: envelope.requestId,
          fieldIssues: envelope.fieldIssues,
        })
      }
      throw new ApiClientError({
        code: 'http_error',
        message: `HTTP ${response.status}`,
        status: response.status,
        requestId: response.headers.get('x-request-id'),
        fieldIssues: [],
      })
    }
    if (!jsonOk) {
      throw new ApiClientError({
        code: 'invalid_response',
        message: 'Response was not valid JSON',
        status: response.status,
        requestId: response.headers.get('x-request-id'),
        fieldIssues: [],
      })
    }
    return parsed as T
  }

  const client: ApiClient = {
    baseUrl,
    timeoutMs,
    live: (requestOptions) => request<LiveStatus>('/internal/health/live', requestOptions ?? {}),
    ready: (requestOptions) => request<ReadyStatus>('/internal/health/ready', requestOptions ?? {}),
    request,
  }
  return Object.freeze(client)
}
