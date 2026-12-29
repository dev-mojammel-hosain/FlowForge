import 'server-only'

import { createServerClient } from '@supabase/ssr'
import { cookies } from 'next/headers'

import { supabasePublicConfig } from '../env'

/**
 * Local Supabase server-side session pattern.
 *
 * The browser gets an HttpOnly, SameSite=Lax cookie pair managed by the server;
 * no access or refresh token is reachable from client JavaScript. Cookies are
 * written only from Server Functions and Route Handlers, so a render-time
 * refresh simply defers to the next mutating request instead of failing.
 */
export const SESSION_COOKIE_OPTIONS = {
  path: '/',
  sameSite: 'lax',
  httpOnly: true,
  secure: false,
} as const

export async function createServerSupabase() {
  const cookieStore = await cookies()
  const { url, anonKey } = supabasePublicConfig()
  return createServerClient(url, anonKey, {
    cookieOptions: { ...SESSION_COOKIE_OPTIONS },
    cookies: {
      getAll() {
        return cookieStore.getAll()
      },
      setAll(updates) {
        try {
          for (const { name, value, options } of updates) {
            cookieStore.set(name, value, { ...options, ...SESSION_COOKIE_OPTIONS })
          }
        } catch {
          // Server Components cannot mutate cookies. The guard re-reads on the
          // next request and the next Server Function writes the refreshed pair.
        }
      },
    },
  })
}
