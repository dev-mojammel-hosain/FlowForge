/** Shared sign-in form state and the one place auth failures become copy. */

export interface SignInState {
  readonly email: string
  readonly message: string | null
}

export const EMPTY_SIGN_IN_STATE: SignInState = { email: '', message: null }

const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

export function isEmailShaped(value: string): boolean {
  return value.length <= 254 && EMAIL_SHAPE.test(value)
}

/**
 * Supabase and transport failures map to a small, non-enumerating set of
 * messages. An invalid password and an unknown account share one response, so
 * the form never confirms which local account exists.
 */
export function signInFailureMessage(code: string | undefined, status: number | undefined): string {
  if (code === 'invalid_credentials' || code === 'user_not_found') {
    return 'Email or password is incorrect.'
  }
  if (code === 'email_not_confirmed') return 'This local account is not confirmed yet.'
  if (code === 'user_banned') return 'This account is disabled.'
  if (code === 'over_request_rate_limit' || code === 'over_email_send_rate_limit') {
    return 'Too many attempts. Wait a moment, then try again.'
  }
  if (status === 0 || status === 502 || status === 503 || status === 504) {
    return 'The local sign-in service is unavailable. Start the local stack, then try again.'
  }
  return 'Sign-in did not complete. Try again.'
}
