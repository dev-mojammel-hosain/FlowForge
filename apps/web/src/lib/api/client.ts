/**
 * Thin FastAPI client for server-rendered reads.
 *
 * Every call carries the verified Supabase bearer obtained on the server, asks
 * for `no-store`, has a bounded timeout and turns transport problems into a
 * distinct `ApiUnavailable` so the shell can show an honest offline or
 * unavailable state instead of inventing data.
 */

export class ApiUnavailable extends Error {
  constructor(message = 'The workspace service did not answer.') {
    super(message)
    this.name = 'ApiUnavailable'
  }
}

export class ApiRejected extends Error {
  readonly status: number
  readonly code: string
  /** Typed field issues from a 422 envelope; empty for every other failure. */
  readonly fieldIssues: readonly { readonly field: string; readonly code: string; readonly message: string }[]

  constructor(
    status: number,
    code: string,
    message: string,
    fieldIssues: readonly { readonly field: string; readonly code: string; readonly message: string }[] = [],
  ) {
    super(message)
    this.name = 'ApiRejected'
    this.status = status
    this.code = code
    this.fieldIssues = fieldIssues
  }
}

export interface ApiRequestOptions {
  readonly token?: string
  readonly method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'
  readonly body?: unknown
  readonly timeoutMs?: number
  readonly signal?: AbortSignal
  /** Conditional headers such as If-Match or Idempotency-Key. */
  readonly headers?: Readonly<Record<string, string>>
}

interface ErrorBody {
  readonly error?: {
    readonly code?: unknown
    readonly message?: unknown
    readonly field_issues?: readonly { readonly field?: unknown; readonly code?: unknown; readonly message?: unknown }[]
  }
}

export async function apiRequest<T>(
  base: string,
  path: string,
  options: ApiRequestOptions = {},
): Promise<T> {
  if (!path.startsWith('/api/v1/')) throw new Error(`Refusing a non-API path: ${path}`)
  const timeout = AbortSignal.timeout(options.timeoutMs ?? 4000)
  const signal = options.signal === undefined ? timeout : AbortSignal.any([timeout, options.signal])
  const headers: Record<string, string> = {
    accept: 'application/json',
    'cache-control': 'no-store',
    ...(options.headers ?? {}),
  }
  if (options.token !== undefined) headers.authorization = `Bearer ${options.token}`
  if (options.body !== undefined) headers['content-type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(`${base}${path}`, {
      method: options.method ?? 'GET',
      headers,
      cache: 'no-store',
      redirect: 'error',
      signal,
      ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }),
    })
  } catch (error) {
    // A deliberate abort by the caller is not a service failure.
    if (options.signal?.aborted === true) throw error
    throw new ApiUnavailable(
      error instanceof Error && error.name === 'TimeoutError'
        ? 'The workspace service timed out.'
        : 'The workspace service is unreachable.',
    )
  }

  if (!response.ok) {
    let body: ErrorBody | null = null
    try {
      body = (await response.json()) as ErrorBody
    } catch {
      body = null
    }
    const code = typeof body?.error?.code === 'string' ? body.error.code : 'request_failed'
    const message =
      typeof body?.error?.message === 'string' ? body.error.message : `Request failed with HTTP ${response.status}.`
    const fieldIssues = Array.isArray(body?.error?.field_issues)
      ? (body?.error?.field_issues ?? []).map((item) => ({
          field: typeof item.field === 'string' ? item.field : '',
          code: typeof item.code === 'string' ? item.code : 'invalid',
          message: typeof item.message === 'string' ? item.message : 'Invalid value.',
        }))
      : []
    throw new ApiRejected(response.status, code, message, fieldIssues)
  }

  try {
    return (await response.json()) as T
  } catch {
    throw new ApiUnavailable('The workspace service returned an unreadable response.')
  }
}
