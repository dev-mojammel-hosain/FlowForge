#!/usr/bin/env node
/**
 * B05 live proof: real local Supabase sign-in against the real FastAPI routes.
 *
 * It opens two independent sessions for one synthetic user, races the first
 * personal workspace, edits it under If-Match, revokes one session and replays
 * its unexpired token, then proves a foreign-project and an expired token are
 * refused while a valid identity without membership reads nothing. Evidence is
 * written sanitized to evidence/B05/session.json and the synthetic rows are
 * removed again. No token, key or password is printed or written.
 */
import { generateKeyPairSync, randomUUID, sign } from 'node:crypto'
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { checkPortFree } from '../local/detect.mjs'
import { loadProfile } from '../local/profile.mjs'
import { apiDir, databaseUrl, ensureDatabase, fail, pythonPath, requirePython, root } from './lib.mjs'

requirePython()
const profile = loadProfile(process.env)
const primaryPort = profile.ports.api + 11
const inlinePort = profile.ports.api + 12
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const checks = []
const state = { users: [], primary: null, inline: null }

function record(name, ok, detail) {
  checks.push({ name, ok, ...(detail === undefined ? {} : { detail }) })
  console.log(`${ok ? 'ok' : 'not ok'} ${checks.length} - ${name}${detail === undefined ? '' : ` (${detail})`}`)
  if (!ok) throw new Error(`${name}: ${detail ?? 'failed'}`)
}

function supabaseStatus() {
  const result = spawnSync('supabase', ['status', '-o', 'json'], { encoding: 'utf8', windowsHide: true, timeout: 60000 })
  if (result.status !== 0) fail('supabase status failed; start the local stack first')
  try {
    return JSON.parse(result.stdout)
  } catch {
    return fail('supabase status did not return JSON')
  }
}

function spawnApi(port, extraEnv = {}) {
  const logs = []
  const child = spawn(
    pythonPath,
    [
      '-m',
      'uvicorn',
      'app.main:app',
      '--host',
      profile.host,
      '--port',
      String(port),
      '--no-access-log',
      '--loop',
      'app.platform_compat:selector_loop',
    ],
    {
      cwd: apiDir,
      windowsHide: true,
      env: {
        ...process.env,
        FF_API_HOST: profile.host,
        FF_API_PORT: String(port),
        FF_API_DATABASE_URL: databaseUrl(),
        FF_API_SUPABASE_URL: status.API_URL,
        FF_API_ALLOWED_ORIGINS: JSON.stringify(['http://127.0.0.1:3000']),
        FF_API_DIAGNOSTICS_ENABLED: 'false',
        PYTHONIOENCODING: 'utf-8',
        PYTHONDONTWRITEBYTECODE: '1',
        ...extraEnv,
      },
    },
  )
  child.stdout.on('data', (chunk) => logs.push(String(chunk)))
  child.stderr.on('data', (chunk) => logs.push(String(chunk)))
  return { child, logs }
}

async function stopApi(handle) {
  if (!handle || handle.child.exitCode !== null) return
  handle.child.kill()
  await sleep(1200)
  if (handle.child.exitCode === null) handle.child.kill('SIGKILL')
}

async function waitForLive(port, timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs
  let last = 'no attempt'
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://${profile.host}:${port}/internal/health/live`, {
        signal: AbortSignal.timeout(1500),
      })
      if (response.status === 200) return
      last = `HTTP ${response.status}`
    } catch (error) {
      last = error instanceof Error ? error.message : String(error)
    }
    await sleep(250)
  }
  throw new Error(`the API on ${profile.host}:${port} never answered: ${last}`)
}

async function call(base, method, route, { token, body, headers = {} } = {}) {
  const response = await fetch(`${base}${route}`, {
    method,
    headers: {
      ...(body === undefined ? {} : { 'content-type': 'application/json' }),
      ...(token ? { authorization: `Bearer ${token}` } : {}),
      ...headers,
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    signal: AbortSignal.timeout(20000),
  })
  let json = null
  try {
    json = await response.json()
  } catch {
    json = null
  }
  return { status: response.status, body: json, etag: response.headers.get('etag') }
}

function authHeaders() {
  return { apikey: status.SERVICE_ROLE_KEY, authorization: `Bearer ${status.SERVICE_ROLE_KEY}` }
}

async function createUser(tag) {
  const email = `b05-${tag}-${Date.now()}-${randomUUID().slice(0, 8)}@example.test`
  const password = `Probe-${randomUUID()}-Aa1!`
  const created = await fetch(`${status.API_URL}/auth/v1/admin/users`, {
    method: 'POST',
    headers: { ...authHeaders(), 'content-type': 'application/json' },
    body: JSON.stringify({ email, password, email_confirm: true }),
    signal: AbortSignal.timeout(15000),
  })
  const body = await created.json().catch(() => null)
  if (!created.ok || !body?.id) throw new Error(`admin user create failed: HTTP ${created.status}`)
  state.users.push(body.id)
  return { id: body.id, email, password }
}

async function passwordGrant(user) {
  const response = await fetch(`${status.API_URL}/auth/v1/token?grant_type=password`, {
    method: 'POST',
    headers: { apikey: status.PUBLISHABLE_KEY ?? status.ANON_KEY, 'content-type': 'application/json' },
    body: JSON.stringify({ email: user.email, password: user.password }),
    signal: AbortSignal.timeout(15000),
  })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.access_token) throw new Error(`password grant failed: HTTP ${response.status}`)
  return body.access_token
}

function b64url(value) {
  return Buffer.from(value).toString('base64url')
}

function mintEs256(privateKey, kid, claims) {
  const header = b64url(JSON.stringify({ alg: 'ES256', typ: 'JWT', kid }))
  const payload = b64url(JSON.stringify(claims))
  const data = `${header}.${payload}`
  const signature = sign('sha256', Buffer.from(data), { key: privateKey, dsaEncoding: 'ieee-p1363' }).toString(
    'base64url',
  )
  return `${data}.${signature}`
}

function claimsFor(userId, { expiresIn = 3600, issuer, audience = 'authenticated' } = {}) {
  const now = Math.floor(Date.now() / 1000)
  return {
    iss: issuer ?? `${status.API_URL}/auth/v1`,
    aud: audience,
    sub: userId,
    session_id: randomUUID(),
    role: 'authenticated',
    iat: now,
    exp: now + expiresIn,
    email: 'synthetic@example.test',
    is_anonymous: false,
    aal: 'aal1',
  }
}

function purgeAccount(userId) {
  spawnSync(pythonPath, ['-m', 'tools.db_admin', 'purge-account', '--dsn', databaseUrl(), '--user', userId], {
    cwd: apiDir,
    encoding: 'utf8',
    windowsHide: true,
    timeout: 60000,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
  })
}

async function deleteUser(userId) {
  await fetch(`${status.API_URL}/auth/v1/admin/users/${userId}`, {
    method: 'DELETE',
    headers: authHeaders(),
    signal: AbortSignal.timeout(10000),
  }).catch(() => {})
}

const status = supabaseStatus()
const publishable = status.PUBLISHABLE_KEY ?? status.ANON_KEY
if (!publishable || !status.SERVICE_ROLE_KEY || !status.API_URL) fail('supabase status did not expose the local keys')

const database = await ensureDatabase()
const migrationRun = spawnSync(pythonPath, ['-m', 'tools.db_admin', 'apply', '--dsn', databaseUrl()], {
  cwd: apiDir,
  encoding: 'utf8',
  windowsHide: true,
  timeout: 240000,
  env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
})
if (migrationRun.error || migrationRun.status !== 0) {
  console.error(`${migrationRun.stdout ?? ''}\n${migrationRun.stderr ?? ''}`.slice(-3000))
  fail('could not apply the tenant migrations to the local database')
}
const applied = JSON.parse(`${migrationRun.stdout ?? ''}`.trim()).applied

for (const port of [primaryPort, inlinePort]) {
  const free = await checkPortFree(profile.host, port)
  if (!free.free) fail(`port ${port} ${free.reason}; stop the holder or set FFLOCAL_PORT_API in .env`)
}

const probeKeyPair = generateKeyPairSync('ec', { namedCurve: 'P-256' })
const probeJwks = {
  keys: [{ ...probeKeyPair.publicKey.export({ format: 'jwk' }), kid: 'b05-probe-key', alg: 'ES256', use: 'sig' }],
}

state.primary = spawnApi(primaryPort)
state.inline = spawnApi(inlinePort, { FF_API_SUPABASE_JWKS_JSON: JSON.stringify(probeJwks) })
const primaryBase = `http://${profile.host}:${primaryPort}`
const inlineBase = `http://${profile.host}:${inlinePort}`

try {
  await waitForLive(primaryPort)
  await waitForLive(inlinePort)

  const owner = await createUser('owner')
  const outsider = await createUser('outsider')
  const sessionOne = await passwordGrant(owner)
  const sessionTwo = await passwordGrant(owner)
  const outsiderToken = await passwordGrant(outsider)

  const opened = await call(primaryBase, 'POST', '/api/v1/session/open', { token: sessionOne })
  record(
    'a real local sign-in opens an active application session',
    opened.status === 200 &&
      opened.body?.status === 'active' &&
      opened.body?.user_id === owner.id &&
      opened.body?.revoked_at === null,
    `HTTP ${opened.status}`,
  )

  const emptyMe = await call(primaryBase, 'GET', '/api/v1/me', { token: sessionOne })
  record(
    'the account context starts with no memberships',
    emptyMe.status === 200 && Array.isArray(emptyMe.body?.memberships) && emptyMe.body.memberships.length === 0,
    `HTTP ${emptyMe.status}`,
  )

  const payload = { name: 'B05 Probe Workspace', timezone: 'Europe/Berlin' }
  const [first, second] = await Promise.all([
    call(primaryBase, 'POST', '/api/v1/workspaces', { token: sessionOne, body: payload }),
    call(primaryBase, 'POST', '/api/v1/workspaces', { token: sessionOne, body: payload }),
  ])
  record(
    'two racing first-workspace requests create one personal workspace',
    [first, second].every((result) => result.status === 200 || result.status === 201) &&
      first.body?.id === second.body?.id &&
      first.body?.kind === 'personal',
    `HTTP ${first.status}/${second.status}`,
  )
  const workspaceId = first.body?.id
  if (typeof workspaceId !== 'string') throw new Error('the workspace id is missing')

  const me = await call(primaryBase, 'GET', '/api/v1/me', { token: sessionOne })
  const memberships = Array.isArray(me.body?.memberships) ? me.body.memberships : []
  record(
    'the account context lists exactly that workspace',
    me.status === 200 &&
      memberships.length === 1 &&
      memberships[0].workspace_id === workspaceId &&
      memberships[0].name === payload.name &&
      memberships[0].timezone === payload.timezone,
    `${memberships.length} membership(s)`,
  )

  const read = await call(primaryBase, 'GET', `/api/v1/workspaces/${workspaceId}`, { token: sessionOne })
  record(
    'a member reads the workspace revision',
    read.status === 200 && read.body?.version === 1 && read.body?.role === 'owner' && read.etag === '"1"',
    `HTTP ${read.status}, ETag ${read.etag}`,
  )

  const patched = await call(primaryBase, 'PATCH', `/api/v1/workspaces/${workspaceId}`, {
    token: sessionOne,
    body: { name: 'B05 Renamed', timezone: 'America/New_York' },
    headers: { 'If-Match': '"1"' },
  })
  record(
    'an owner edit under If-Match advances the revision',
    patched.status === 200 &&
      patched.body?.version === 2 &&
      patched.body?.name === 'B05 Renamed' &&
      patched.etag === '"2"',
    `HTTP ${patched.status}, ETag ${patched.etag}`,
  )

  const stale = await call(primaryBase, 'PATCH', `/api/v1/workspaces/${workspaceId}`, {
    token: sessionOne,
    body: { name: 'Stale write' },
    headers: { 'If-Match': '"1"' },
  })
  record(
    'a stale If-Match is refused without writing',
    stale.status === 412 && stale.body?.error?.code === 'precondition_failed' && stale.etag === '"2"',
    `HTTP ${stale.status}`,
  )

  const revoked = await call(primaryBase, 'POST', '/api/v1/session/revoke', { token: sessionOne })
  record(
    'revocation persists a fence on the session',
    revoked.status === 200 && revoked.body?.status === 'revoked' && typeof revoked.body?.revoked_at === 'string',
    `HTTP ${revoked.status}`,
  )

  const replayMe = await call(primaryBase, 'GET', '/api/v1/me', { token: sessionOne })
  record(
    'a revoked replay is refused although the token is unexpired',
    replayMe.status === 401 && replayMe.body?.error?.code === 'session_revoked',
    `HTTP ${replayMe.status}`,
  )

  const replayOpen = await call(primaryBase, 'POST', '/api/v1/session/open', { token: sessionOne })
  record(
    'a revoked session cannot be reopened by replay',
    replayOpen.status === 401 && replayOpen.body?.error?.code === 'session_revoked',
    `HTTP ${replayOpen.status}`,
  )

  const meTwo = await call(primaryBase, 'GET', '/api/v1/me', { token: sessionTwo })
  const twoMemberships = Array.isArray(meTwo.body?.memberships) ? meTwo.body.memberships : []
  record(
    'the independent second session keeps its own memberships',
    meTwo.status === 200 && twoMemberships.length === 1 && twoMemberships[0].workspace_id === workspaceId,
    `${twoMemberships.length} membership(s)`,
  )

  const outsiderMe = await call(primaryBase, 'GET', '/api/v1/me', { token: outsiderToken })
  const noLeak = await call(primaryBase, 'GET', `/api/v1/workspaces/${workspaceId}`, { token: outsiderToken })
  record(
    'a valid identity without membership reads no foreign workspace',
    outsiderMe.status === 200 &&
      (outsiderMe.body?.memberships ?? []).length === 0 &&
      noLeak.status === 404 &&
      noLeak.body?.error?.code === 'not_found' &&
      !JSON.stringify(noLeak.body ?? {}).includes('B05 Renamed'),
    `me HTTP ${outsiderMe.status}, read HTTP ${noLeak.status}`,
  )

  const foreignKeyPair = generateKeyPairSync('ec', { namedCurve: 'P-256' })
  const foreignToken = mintEs256(foreignKeyPair.privateKey, 'another-project-key', claimsFor(owner.id))
  const foreignOpen = await call(primaryBase, 'POST', '/api/v1/session/open', { token: foreignToken })
  record(
    'a token from another project is refused',
    foreignOpen.status === 401 && foreignOpen.body?.error?.code === 'invalid_token',
    `HTTP ${foreignOpen.status}`,
  )

  const controlToken = mintEs256(probeKeyPair.privateKey, 'b05-probe-key', claimsFor(outsider.id))
  const controlOpen = await call(inlineBase, 'POST', '/api/v1/session/open', { token: controlToken })
  record(
    'the pinned verifier accepts a correctly signed control token',
    controlOpen.status === 200 && controlOpen.body?.status === 'active',
    `HTTP ${controlOpen.status}`,
  )

  const expiredToken = mintEs256(probeKeyPair.privateKey, 'b05-probe-key', claimsFor(outsider.id, { expiresIn: -60 }))
  const expiredOpen = await call(inlineBase, 'POST', '/api/v1/session/open', { token: expiredToken })
  record(
    'an expired token is refused',
    expiredOpen.status === 401 && expiredOpen.body?.error?.code === 'token_expired',
    `HTTP ${expiredOpen.status}`,
  )

  const wrongIssuerToken = mintEs256(
    probeKeyPair.privateKey,
    'b05-probe-key',
    claimsFor(outsider.id, { issuer: 'http://127.0.0.1:54999/auth/v1' }),
  )
  const wrongIssuerOpen = await call(inlineBase, 'POST', '/api/v1/session/open', { token: wrongIssuerToken })
  record(
    'a token from a foreign issuer is refused',
    wrongIssuerOpen.status === 401 && wrongIssuerOpen.body?.error?.code === 'invalid_token',
    `HTTP ${wrongIssuerOpen.status}`,
  )

  const report = {
    batch: 'B05',
    generatedAt: new Date().toISOString(),
    host: profile.host,
    primaryPort,
    inlinePort,
    migrations: applied,
    database,
    signedInVia: 'local Supabase admin user + password grant (two sessions)',
    checks,
    totals: { checks: checks.length, passed: checks.filter((check) => check.ok).length },
  }
  const dir = path.join(root, 'evidence', 'B05')
  fs.mkdirSync(dir, { recursive: true })
  const target = path.join(dir, 'session.json')
  const temp = `${target}.${process.pid}.tmp`
  fs.writeFileSync(temp, `${JSON.stringify(report, null, 2)}\n`, { flag: 'wx' })
  fs.renameSync(temp, target)
  console.log('Evidence: evidence/B05/session.json')
  console.log(`SESSION PASS: ${checks.length} checks against ${primaryBase}`)
} catch (error) {
  console.error(`SESSION FAIL: ${error instanceof Error ? error.message : String(error)}`)
  const tail = `${state.primary?.logs.join('') ?? ''}${state.inline?.logs.join('') ?? ''}`.trim()
  if (tail) console.error(tail.slice(-2000))
  process.exitCode = 1
} finally {
  await stopApi(state.inline)
  await stopApi(state.primary)
  for (const userId of state.users) {
    purgeAccount(userId)
    await deleteUser(userId)
  }
}
