import { apiBaseUrl } from '@/lib/env'
import { readIdentity } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * No-buffer media proxy.
 *
 * The browser never holds a FastAPI token: this route verifies the cookie
 * session, forwards the request (including a single Range header) to the
 * authorized API and streams the upstream body straight back. Nothing is
 * buffered whole, every hop is no-store, and only workspace media paths are
 * reachable. The FastAPI guard re-checks scope on every read.
 */

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const SEGMENT = /^[A-Za-z0-9_-]+$/
const ALLOWED_ROOTS = new Set(['assets', 'upload-limits'])

function allowedPath(segments: readonly string[]): boolean {
  if (segments.length < 3 || segments[0] !== 'workspaces' || !UUID.test(segments[1] ?? '')) return false
  if (!ALLOWED_ROOTS.has(segments[2] ?? '')) return false
  return segments.every((segment) => SEGMENT.test(segment) || UUID.test(segment))
}

const FORWARDED_REQUEST_HEADERS = [
  'range',
  'content-type',
  'content-length',
  'if-match',
  'idempotency-key',
] as const
const FORWARDED_RESPONSE_HEADERS = [
  'content-type',
  'content-length',
  'content-range',
  'accept-ranges',
  'etag',
] as const

function json(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ error: { code, message } }), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
  })
}

async function forward(request: Request, context: { params: Promise<{ path?: string[] }> }): Promise<Response> {
  const { path } = await context.params
  const segments = path ?? []
  if (!allowedPath(segments)) return json(404, 'not_found', 'Not found.')

  const identity = await readIdentity()
  if (identity === null) return json(401, 'signed_out', 'Sign in again to read this recording.')

  const incoming = new URL(request.url)
  const target = `${apiBaseUrl()}/api/v1/${segments.map(encodeURIComponent).join('/')}${incoming.search}`
  const headers = new Headers({ accept: 'application/json', authorization: `Bearer ${identity.accessToken}` })
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(name)
    if (value !== null) headers.set(name, value)
  }

  const init: RequestInit & { duplex?: 'half' } = {
    method: request.method,
    headers,
    cache: 'no-store',
    redirect: 'error',
  }
  if (request.method !== 'GET' && request.method !== 'DELETE' && request.body !== null) {
    init.body = request.body
    init.duplex = 'half'
  }

  let upstream: Response
  try {
    upstream = await fetch(target, init)
  } catch {
    return json(502, 'proxy_unavailable', 'The local workspace service did not answer.')
  }

  const responseHeaders = new Headers()
  for (const name of FORWARDED_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name)
    if (value !== null) responseHeaders.set(name, value)
  }
  responseHeaders.set('cache-control', 'private, no-store, max-age=0')
  responseHeaders.set('x-content-type-options', 'nosniff')
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders })
}

export const GET = forward
export const POST = forward
export const PUT = forward
export const PATCH = forward
export const DELETE = forward
