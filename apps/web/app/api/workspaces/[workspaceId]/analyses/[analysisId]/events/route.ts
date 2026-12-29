import { apiBaseUrl } from '@/lib/env'
import { readIdentity } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const TERMINAL = new Set(['completed', 'partial', 'failed', 'unavailable'])
const POLL_MS = 1000
const MAX_TICKS = 120

/**
 * Analysis progress stream.
 *
 * The browser never holds a FastAPI token. This route verifies the cookie
 * session and polls the authorized analysis read once a second, emitting only
 * the state and progress snapshot the API returned. It stops at a terminal
 * state or when the browser disconnects, and never invents progress.
 */
export async function GET(
  request: Request,
  context: { params: Promise<{ workspaceId?: string; analysisId?: string }> },
): Promise<Response> {
  const { workspaceId, analysisId } = await context.params
  if (!workspaceId || !analysisId || !UUID.test(workspaceId) || !UUID.test(analysisId)) {
    return new Response(JSON.stringify({ error: { code: 'not_found', message: 'Not found.' } }), {
      status: 404,
      headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
    })
  }
  const identity = await readIdentity()
  if (identity === null) {
    return new Response(JSON.stringify({ error: { code: 'signed_out', message: 'Sign in again.' } }), {
      status: 401,
      headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
    })
  }

  const encoder = new TextEncoder()
  const target = `${apiBaseUrl()}/api/v1/workspaces/${workspaceId}/analyses/${analysisId}`
  let closed = false
  const stream = new ReadableStream<Uint8Array>({
    async start(controller) {
      const send = (event: string, data: unknown): void => {
        if (closed) return
        controller.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`))
      }
      const abort = (): void => {
        closed = true
      }
      request.signal.addEventListener('abort', abort)
      try {
        send('open', { analysis_id: analysisId })
        for (let tick = 0; tick < MAX_TICKS && !closed; tick += 1) {
          const upstream = await fetch(target, {
            headers: { accept: 'application/json', authorization: `Bearer ${identity.accessToken}` },
            cache: 'no-store',
            redirect: 'error',
          })
          if (!upstream.ok) {
            send('error', { status: upstream.status })
            break
          }
          const body = (await upstream.json()) as {
            state?: unknown
            progress?: unknown
            error_code?: unknown
          }
          const state = typeof body.state === 'string' ? body.state : 'unknown'
          send('snapshot', {
            analysis_id: analysisId,
            state,
            progress: body.progress ?? {},
            error_code: body.error_code ?? null,
          })
          if (TERMINAL.has(state)) {
            send('done', { analysis_id: analysisId, state })
            break
          }
          await new Promise((resolve) => setTimeout(resolve, POLL_MS))
        }
      } catch {
        send('error', { code: 'proxy_unavailable' })
      } finally {
        request.signal.removeEventListener('abort', abort)
        if (!closed) {
          closed = true
          controller.close()
        }
      }
    },
    cancel() {
      closed = true
    },
  })

  return new Response(stream, {
    headers: {
      'content-type': 'text/event-stream; charset=utf-8',
      'cache-control': 'private, no-store, max-age=0',
      'x-content-type-options': 'nosniff',
    },
  })
}
