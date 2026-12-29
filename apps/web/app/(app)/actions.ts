'use server'

import { redirect } from 'next/navigation'

import { readIdentity, revokeApplicationSession } from '@/lib/auth/session'
import { createServerSupabase } from '@/lib/supabase/server'

/**
 * Sign out on the server: persist the FastAPI replay fence, then clear the
 * HttpOnly cookie pair. A failed revoke still clears the browser session and is
 * reported in the handoff rather than leaving a signed-in screen behind.
 */
export async function signOutAction(): Promise<void> {
  const identity = await readIdentity()
  if (identity !== null) await revokeApplicationSession(identity.accessToken)
  try {
    const supabase = await createServerSupabase()
    await supabase.auth.signOut()
  } catch {
    // The cookies are dropped on the next sign-in request either way.
  }
  redirect('/sign-in?reason=signed_out')
}
