/**
 * Live Auth proof for the project-scoped stack (R01 · A4-01).
 *
 * Proves the chain an application actually uses: the gateway routes Auth, a user
 * can be created and signed in, the token is ES256 and its public key is
 * published as JWKS, and PostgREST accepts both the anon key and that user token
 * against the preserved database.
 *
 * Only HTTP status codes, the algorithm and the key count are recorded. No
 * token, key or header value is ever written, and the account is disposable.
 */
import fs from 'node:fs'
import path from 'node:path'
import { randomBytes } from 'node:crypto'
import { fileURLToPath } from 'node:url'
import { readEnvFile } from './supabase-env.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const api = `http://127.0.0.1:54321`
const env = readEnvFile(path.join(root, 'supabase', '.env.local'))
if (!env?.ANON_KEY) {
  console.error('AUTH FAIL: supabase/.env.local has no ANON_KEY; run npm run services:start first')
  process.exit(1)
}

const email = `r01-${randomBytes(6).toString('hex')}@example.test`
const password = `Probe-${randomBytes(9).toString('hex')}Aa1!`

async function post(pathname, body) {
  const response = await fetch(`${api}${pathname}`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', apikey: env.ANON_KEY },
    body: JSON.stringify(body),
  })
  return { status: response.status, body: await response.json().catch(() => null) }
}

const lines = [`R01 auth smoke ${new Date().toISOString()}`]
const signup = await post('/auth/v1/signup', { email, password })
lines.push(`signup: HTTP ${signup.status}`)
const grant = await post('/auth/v1/token?grant_type=password', { email, password })
lines.push(`password grant: HTTP ${grant.status}`)
const jwt = grant.body?.access_token ?? ''
const algorithm = jwt ? JSON.parse(Buffer.from(jwt.split('.')[0], 'base64url').toString()).alg : 'none'
lines.push(`access token issued: ${Boolean(jwt)}; alg=${algorithm}`)
const jwks = await fetch(`${api}/auth/v1/.well-known/jwks.json`)
const set = await jwks.json().catch(() => null)
lines.push(`jwks: HTTP ${jwks.status}; keys=${Array.isArray(set?.keys) ? set.keys.length : 0}`)
const rest = await fetch(`${api}/rest/v1/`, { headers: { apikey: env.ANON_KEY, authorization: `Bearer ${jwt}` } })
lines.push(`postgrest anon + user token: HTTP ${rest.status}`)

fs.appendFileSync(path.join(root, 'evidence', 'v4.1', 'R01', 'logs', 'attempt3-auth-smoke.log'), `${lines.join('\n')}\n`)
console.log(lines.join('\n'))

const ok = signup.status === 200 && grant.status === 200 && algorithm === 'ES256' && jwks.status === 200 && set?.keys?.length > 0 && rest.status === 200
if (!ok) {
  console.error('AUTH FAIL: the local authentication chain is not working')
  process.exit(1)
}
console.log('AUTH PASS: signup, ES256 password grant, JWKS publication and PostgREST all answered')
