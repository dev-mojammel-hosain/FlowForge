'use server'

import { redirect } from 'next/navigation'

import { safeReturnPath } from '@/lib/auth/return-path'
import { ensurePersonalWorkspace, openApplicationSession } from '@/lib/auth/session'
import { createServerSupabase } from '@/lib/supabase/server'
import { isEmailShaped, signInFailureMessage, type SignInState } from './form-state'

/**
 * Sign in with a local Supabase account, then move the FastAPI session through
 * its lifecycle before rendering anything authenticated. The redirect target is
 * always allowlisted, and the password never leaves this server action.
 */
export async function signInAction(
  _previous: SignInState,
  formData: FormData,
): Promise<SignInState> {
  const email = String(formData.get('email') ?? '')
    .trim()
    .slice(0, 254)
  const password = String(formData.get('password') ?? '')
  const next = safeReturnPath(String(formData.get('next') ?? ''))

  if (email === '') return { email, message: 'Enter your email address.' }
  if (!isEmailShaped(email)) return { email, message: 'Enter a valid email address.' }
  if (password === '') return { email, message: 'Enter your password.' }

  const supabase = await createServerSupabase()
  const { data, error } = await supabase.auth.signInWithPassword({ email, password })
  if (error !== null) {
    return { email, message: signInFailureMessage(error.code, error.status) }
  }

  const accessToken = data.session?.access_token
  if (typeof accessToken !== 'string' || accessToken === '') {
    return { email, message: 'Sign-in returned no session. Try again.' }
  }

  const lifecycle = await openApplicationSession(accessToken)
  if (lifecycle === 'revoked') {
    await supabase.auth.signOut({ scope: 'local' }).catch(() => undefined)
    return { email, message: 'This session was signed out elsewhere. Sign in again.' }
  }

  // First sign-in opens the personal workspace through the authorized API. A
  // failure is not fatal: the shell shows its real empty or unavailable state.
  await ensurePersonalWorkspace(accessToken)

  redirect(next)
}
