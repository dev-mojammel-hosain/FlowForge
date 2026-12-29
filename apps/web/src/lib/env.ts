/**
 * Server-side configuration for the signed-in surface.
 *
 * The Supabase URL and publishable (anon) key are the documented public pair of
 * the local stack. They are safe in the browser because RLS and the FastAPI
 * boundary still refuse unscoped reads. The service-role key and the database
 * URL are deliberately never read here, so they cannot be bundled.
 *
 * Nothing throws at import time: a production build without a local stack has to
 * succeed, and a missing value fails at request time with an actionable message.
 */

export class WebConfigError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'WebConfigError'
  }
}

const LOOPBACK = /^http:\/\/(127\.0\.0\.1|localhost):\d{2,5}$/

function read(name: string): string | null {
  const value = process.env[name]
  return typeof value === 'string' && value.trim() !== '' ? value.trim() : null
}

export interface PublicSupabaseConfig {
  readonly url: string
  readonly anonKey: string
}

/** The local Supabase URL and publishable key, loopback only. */
export function supabasePublicConfig(): PublicSupabaseConfig {
  const url = read('NEXT_PUBLIC_SUPABASE_URL') ?? read('FF_WEB_SUPABASE_URL')
  const anonKey = read('NEXT_PUBLIC_SUPABASE_ANON_KEY') ?? read('NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY')
  if (url === null || anonKey === null) {
    throw new WebConfigError(
      'Set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY from `npm run services:status` before starting the web app.',
    )
  }
  if (!LOOPBACK.test(url)) {
    throw new WebConfigError('SUPABASE URL must be the local loopback stack, for example http://127.0.0.1:54321.')
  }
  return { url, anonKey }
}

/**
 * The FastAPI origin the web server calls with the verified session token. It is
 * a server-only variable so the browser never learns an internal address.
 */
export function apiBaseUrl(): string {
  const raw = read('FF_WEB_API_BASE_URL') ?? 'http://127.0.0.1:8000'
  if (!LOOPBACK.test(raw)) {
    throw new WebConfigError('FF_WEB_API_BASE_URL must be the loopback FastAPI host, for example http://127.0.0.1:8000.')
  }
  return raw
}
