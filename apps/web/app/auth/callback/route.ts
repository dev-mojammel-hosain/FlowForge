import { NextResponse } from 'next/server'
import type { EmailOtpType } from '@supabase/supabase-js'

import { safeReturnPath } from '@/lib/auth/return-path'
import { ensurePersonalWorkspace, openApplicationSession } from '@/lib/auth/session'
import { createServerSupabase } from '@/lib/supabase/server'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const OTP_TYPES: readonly EmailOtpType[] = ['email', 'email_change', 'magiclink', 'recovery', 'invite']

function isOtpType(value: string): value is EmailOtpType {
  return (OTP_TYPES as readonly string[]).includes(value)
}

function redirectTo(request: Request, path: string, status: 303 | 307): NextResponse {
  const target = new URL(path, request.url)
  return NextResponse.redirect(target, {
    status,
    headers: { 'cache-control': 'no-store, max-age=0', 'referrer-policy': 'no-referrer' },
  })
}

/**
 * Auth callback for email links and PKCE codes.
 *
 * The exchange happens on the server, the destination is allowlisted, and every
 * failure — an expired code, a replayed token hash, a revoked session, an
 * unreachable auth service — lands on the sign-in screen with a neutral notice.
 * Raw provider errors are never echoed into the URL.
 */
export async function GET(request: Request): Promise<NextResponse> {
  const url = new URL(request.url)
  const next = safeReturnPath(url.searchParams.get('next'))
  const code = url.searchParams.get('code')
  const tokenHash = url.searchParams.get('token_hash')
  const type = url.searchParams.get('type')

  const failure = (reason: 'callback_expired' | 'callback_invalid') =>
    redirectTo(request, `/sign-in?error=${reason}&next=${encodeURIComponent(next)}`, 303)

  if (code === null && tokenHash === null) return failure('callback_invalid')

  let accessToken: string | null = null
  try {
    const supabase = await createServerSupabase()
    if (code !== null) {
      const { data, error } = await supabase.auth.exchangeCodeForSession(code)
      if (error === null) accessToken = data.session?.access_token ?? null
    } else if (tokenHash !== null && type !== null && isOtpType(type)) {
      const { data, error } = await supabase.auth.verifyOtp({ type, token_hash: tokenHash })
      if (error === null) accessToken = data.session?.access_token ?? null
    }
  } catch {
    accessToken = null
  }

  if (accessToken === null) return failure('callback_expired')

  const lifecycle = await openApplicationSession(accessToken)
  if (lifecycle === 'revoked') {
    try {
      const supabase = await createServerSupabase()
      await supabase.auth.signOut({ scope: 'local' })
    } catch {
      // The cookie pair is replaced on the next sign-in either way.
    }
    return failure('callback_expired')
  }

  await ensurePersonalWorkspace(accessToken)
  return redirectTo(request, next, 303)
}
