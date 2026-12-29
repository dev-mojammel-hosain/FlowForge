/**
 * Cross-tab session signal.
 *
 * Signing out writes one timestamped marker into localStorage. Every other tab
 * sees the `storage` event, drops its cached server render and re-reads the
 * guard, so an authenticated view cannot survive a logout in another tab. The
 * value carries no token, identifier or email.
 */

export const SESSION_CHANNEL_KEY = 'flowforge.session'

export interface SessionSignal {
  readonly type: 'signed-out'
  readonly at: number
}

export function announceSignOut(): void {
  try {
    const signal: SessionSignal = { type: 'signed-out', at: Date.now() }
    window.localStorage.setItem(SESSION_CHANNEL_KEY, JSON.stringify(signal))
  } catch {
    // Storage can be denied. The server guard still protects the next request.
  }
}

export function sessionSignalOf(raw: string | null): SessionSignal | null {
  if (typeof raw !== 'string' || raw === '') return null
  try {
    const parsed: unknown = JSON.parse(raw)
    if (
      typeof parsed === 'object' &&
      parsed !== null &&
      (parsed as { type?: unknown }).type === 'signed-out' &&
      typeof (parsed as { at?: unknown }).at === 'number'
    ) {
      return { type: 'signed-out', at: (parsed as { at: number }).at }
    }
    return null
  } catch {
    return null
  }
}
