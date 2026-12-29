import { readIdentity, workspaceContext } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const NO_STORE = {
  'cache-control': 'no-store, max-age=0',
  'content-type': 'application/json; charset=utf-8',
  'x-content-type-options': 'nosniff',
} as const

/**
 * Same-origin status read for the shell island.
 *
 * This is a read-only projection of the authorized FastAPI answer: no domain
 * rule, no write and no service-role key lives here. It exists so the browser can
 * re-check a slow or recovered connection without trusting a client claim, and so
 * the shell can show a real retry state.
 */
export async function GET(): Promise<Response> {
  const identity = await readIdentity()
  if (identity === null) {
    return new Response(JSON.stringify({ state: 'signed_out' }), { status: 401, headers: NO_STORE })
  }
  const context = await workspaceContext(identity.accessToken)
  const status = context.state === 'denied' ? 401 : 200
  const body =
    context.state === 'ready'
      ? {
          state: 'ready',
          workspace: {
            name: context.workspace.name,
            role: context.workspace.role,
            version: context.workspace.version,
          },
        }
      : context.state === 'unavailable'
        ? { state: 'unavailable', reason: context.reason }
        : { state: context.state }
  return new Response(JSON.stringify(body), { status, headers: NO_STORE })
}
