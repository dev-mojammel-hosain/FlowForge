/**
 * Explicit return-path allowlist.
 *
 * A `next` value arrives in a URL, so it is untrusted input. Only the
 * destinations this batch actually implements are accepted, and anything that
 * could become an absolute URL, a scheme, a protocol-relative hop, userinfo or a
 * traversal segment falls back to the default. The result is always a local
 * path this application renders.
 */

export const DEFAULT_RETURN_PATH = '/workspace'

const ALLOWED_PREFIXES = ['/workspace'] as const

const FORBIDDEN = /[\u0000-\u001f\u007f\s\\]/u
const ENCODED_TRAP = /%(2f|5c|2e|25|00|0a|0d)/iu

function pathOnlyOf(candidate: string): string {
  const hash = candidate.indexOf('#')
  const withoutHash = hash === -1 ? candidate : candidate.slice(0, hash)
  const query = withoutHash.indexOf('?')
  return query === -1 ? withoutHash : withoutHash.slice(0, query)
}

function isAllowedPath(pathname: string): boolean {
  if (!pathname.startsWith('/')) return false
  const segments = pathname.split('/')
  if (segments.some((segment) => segment === '..' || segment === '.')) return false
  const normalised = pathname.length > 1 && pathname.endsWith('/') ? pathname.slice(0, -1) : pathname
  return ALLOWED_PREFIXES.some(
    (prefix) => normalised === prefix || normalised.startsWith(`${prefix}/`),
  )
}

/** Return a safe local path, or the default destination. Never throws. */
export function safeReturnPath(raw: string | null | undefined): string {
  if (typeof raw !== 'string') return DEFAULT_RETURN_PATH
  const candidate = raw.trim()
  if (candidate === '' || candidate.length > 200) return DEFAULT_RETURN_PATH
  if (FORBIDDEN.test(candidate) || ENCODED_TRAP.test(candidate)) return DEFAULT_RETURN_PATH
  // A colon or `@` can begin a scheme or userinfo; a second leading slash is a
  // protocol-relative host. All three leave the application.
  if (candidate.includes(':') || candidate.includes('@')) return DEFAULT_RETURN_PATH
  if (candidate.startsWith('//')) return DEFAULT_RETURN_PATH
  if (!isAllowedPath(pathOnlyOf(candidate))) return DEFAULT_RETURN_PATH
  return candidate
}
