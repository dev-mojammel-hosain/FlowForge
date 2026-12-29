import { apiBaseUrl } from '@/lib/env'
import { readIdentity } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

function json(status: number, code: string, message: string): Response {
  return new Response(JSON.stringify({ error: { code, message } }), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
  })
}

/**
 * Review refresh read.
 *
 * The browser never holds a FastAPI token. This route verifies the cookie
 * session and forwards the authorized review read unchanged, so the client can
 * recover after a dropped stream or a backgrounded tab by polling this same
 * origin. Nothing is cached and no value is invented here.
 */
export async function GET(
  _request: Request,
  context: { params: Promise<{ workspaceId?: string; analysisId?: string }> },
): Promise<Response> {
  const { workspaceId, analysisId } = await context.params
  if (!workspaceId || !analysisId || !UUID.test(workspaceId) || !UUID.test(analysisId)) {
    return json(404, 'not_found', 'Not found.')
  }
  const identity = await readIdentity()
  if (identity === null) return json(401, 'signed_out', 'Sign in again.')

  const target = `${apiBaseUrl()}/api/v1/workspaces/${workspaceId}/analyses/${analysisId}/review`
  let upstream: Response
  try {
    upstream = await fetch(target, {
      headers: { accept: 'application/json', authorization: `Bearer ${identity.accessToken}` },
      cache: 'no-store',
      redirect: 'error',
    })
  } catch {
    return json(502, 'proxy_unavailable', 'The local workspace service did not answer.')
  }
  const responseHeaders = new Headers({
    'content-type': 'application/json; charset=utf-8',
    'cache-control': 'private, no-store, max-age=0',
    'x-content-type-options': 'nosniff',
  })
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders })
}
