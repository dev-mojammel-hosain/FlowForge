/**
 * Public versus server-only client configuration.
 *
 * The public reader may only ever see a loopback base URL and a timeout; the
 * server-only reader and bearer helper live here so the split is explicit, and
 * nothing in this module stores or logs a credential.
 */

/** Browser-safe configuration. Contains no credential by construction. */
export interface PublicApiConfig {
  readonly baseUrl: string
  readonly timeoutMs: number
}

/** Server-only credential bag. Never serialized into a public config. */
export interface ServerApiCredentials {
  readonly bearerToken: string
}

const DEFAULT_BASE_URL = 'http://127.0.0.1:8000'
const DEFAULT_TIMEOUT_MS = 15000
const MIN_TIMEOUT_MS = 100
const MAX_TIMEOUT_MS = 120000

/** Only a bare http(s) URL on 127.0.0.1 is acceptable for this service. */
export function assertLoopbackBaseUrl(value: string): string {
  let url: URL
  try {
    url = new URL(value)
  } catch {
    throw new Error(`API base URL must be an absolute http(s) loopback URL, received "${value}"`)
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error('API base URL must use http or https')
  }
  if (url.hostname !== '127.0.0.1') {
    throw new Error('API base URL must be a 127.0.0.1 loopback address')
  }
  if (url.username !== '' || url.password !== '') {
    throw new Error('API base URL must not embed credentials')
  }
  if (url.pathname !== '/' || url.search !== '' || url.hash !== '') {
    throw new Error('API base URL must not include a path, query or fragment')
  }
  return url.origin
}

/** Read only NEXT_PUBLIC_* values; server-only variables are ignored here. */
export function publicApiConfig(env: Readonly<Record<string, string | undefined>>): PublicApiConfig {
  const baseUrl = assertLoopbackBaseUrl(env.NEXT_PUBLIC_API_BASE_URL ?? DEFAULT_BASE_URL)
  const rawTimeout = env.NEXT_PUBLIC_API_TIMEOUT_MS
  const timeoutMs = rawTimeout === undefined ? DEFAULT_TIMEOUT_MS : Number(rawTimeout)
  if (!Number.isInteger(timeoutMs) || timeoutMs < MIN_TIMEOUT_MS || timeoutMs > MAX_TIMEOUT_MS) {
    throw new Error(`NEXT_PUBLIC_API_TIMEOUT_MS must be an integer between ${MIN_TIMEOUT_MS} and ${MAX_TIMEOUT_MS}`)
  }
  return Object.freeze({ baseUrl, timeoutMs })
}

/** Server-only base URL reader. Never import this from a client component. */
export function serverApiBaseUrl(env: Readonly<Record<string, string | undefined>>): string {
  return assertLoopbackBaseUrl(env.FF_API_BASE_URL ?? DEFAULT_BASE_URL)
}

/** Build the Authorization header on the server side only. */
export function serverAuthorizationHeaders(credentials: ServerApiCredentials): Record<string, string> {
  const token = credentials.bearerToken.trim()
  if (token === '') {
    throw new Error('A bearer token is required on the server boundary')
  }
  return { authorization: `Bearer ${token}` }
}
