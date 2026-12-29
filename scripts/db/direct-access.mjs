#!/usr/bin/env node
/**
 * E22 · direct access matrix with the publishable key and a signed-in user.
 *
 * Applies the migrations to the local database, signs up a synthetic local user,
 * then attempts direct schema reads, a direct membership write and private
 * object listing with only the publishable key (and with a real access token).
 * Every direct attempt must be refused; the FastAPI boundary must answer. Keys
 * and tokens stay in memory and are never printed or written.
 */
import { randomBytes, randomUUID } from 'node:crypto'
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { apiDir, databaseUrl, ensureDatabase, fail, pythonPath, requirePython, root } from '../api/lib.mjs'
import { checkPortFree } from '../local/detect.mjs'
import { loadProfile } from '../local/profile.mjs'

requirePython()
const profile = loadProfile(process.env)
const apiPort = profile.ports.api + 10
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const checks = []
const attempts = []

function record(name, ok, detail) {
  checks.push({ name, ok, detail })
  console.log(`${ok ? 'ok' : 'not ok'} ${checks.length} - ${name} (${detail})`)
  if (!ok) throw new Error(`${name}: ${detail}`)
}

function supabaseStatus() {
  const result = spawnSync('supabase', ['status', '-o', 'json'], { encoding: 'utf8', windowsHide: true, timeout: 60000 })
  if (result.status !== 0) fail(`supabase status exited ${result.status}; start the local stack first`)
  try {
    return JSON.parse(result.stdout)
  } catch {
    return fail('supabase status did not return JSON')
  }
}

const status = supabaseStatus()
const publishable = status.PUBLISHABLE_KEY ?? status.ANON_KEY
const serviceKey = status.SERVICE_ROLE_KEY
const apiUrl = status.API_URL
const restUrl = status.REST_URL ?? `${apiUrl}/rest/v1`
const dbUrl = status.DB_URL ?? databaseUrl()
if (!publishable || !serviceKey || !apiUrl) fail('supabase status did not expose the local keys')

async function attempt(name, url, init) {
  let statusCode = 0
  let code = 'network_error'
  let json = null
  try {
    const response = await fetch(url, { ...init, signal: AbortSignal.timeout(8000) })
    statusCode = response.status
    const text = await response.text()
    try {
      const body = JSON.parse(text)
      json = body
      code = body?.error?.code ?? body?.code ?? (body?.message ? 'message' : 'no_code')
    } catch {
      code = 'non_json'
    }
  } catch (error) {
    code = error instanceof Error ? error.name : 'network_error'
  }
  const entry = { name, status: statusCode, code, json }
  attempts.push(entry)
  return entry
}

const noExposedObjects = (result) =>
  result.status >= 400 || (result.status === 200 && Array.isArray(result.json) && result.json.length === 0)

async function createSyntheticUser() {
  const email = `b04-e22-${Date.now()}-${randomBytes(3).toString('hex')}@example.test`
  const password = `${randomBytes(12).toString('hex')}Aa1!`
  const signup = await fetch(`${apiUrl}/auth/v1/signup`, {
    method: 'POST',
    headers: { apikey: publishable, 'content-type': 'application/json' },
    body: JSON.stringify({ email, password }),
    signal: AbortSignal.timeout(10000),
  })
  const signupBody = await signup.json().catch(() => null)
  if (signup.ok && signupBody?.access_token && signupBody?.user?.id) {
    return { userId: signupBody.user.id, token: signupBody.access_token, via: 'signup' }
  }
  const created = await fetch(`${apiUrl}/auth/v1/admin/users`, {
    method: 'POST',
    headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}`, 'content-type': 'application/json' },
    body: JSON.stringify({ email, password, email_confirm: true }),
    signal: AbortSignal.timeout(10000),
  })
  const createdBody = await created.json().catch(() => null)
  if (!created.ok || !createdBody?.id) fail(`could not create the synthetic user (signup ${signup.status}, admin ${created.status})`)
  const grant = await fetch(`${apiUrl}/auth/v1/token?grant_type=password`, {
    method: 'POST',
    headers: { apikey: publishable, 'content-type': 'application/json' },
    body: JSON.stringify({ email, password }),
    signal: AbortSignal.timeout(10000),
  })
  const grantBody = await grant.json().catch(() => null)
  if (!grant.ok || !grantBody?.access_token) fail(`password grant failed with ${grant.status}`)
  return { userId: createdBody.id, token: grantBody.access_token, via: 'admin+password' }
}

async function deleteUser(userId) {
  await fetch(`${apiUrl}/auth/v1/admin/users/${userId}`, {
    method: 'DELETE',
    headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}` },
    signal: AbortSignal.timeout(10000),
  }).catch(() => {})
}

const database = await ensureDatabase()
const migrationRun = spawnSync(pythonPath, ['-m', 'tools.db_admin', 'apply', '--dsn', dbUrl], {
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

const user = await createSyntheticUser()
let api = null
try {
  // A real private bucket with one object: neither browser path may see it.
  const existingBucket = await attempt('admin bucket probe', `${apiUrl}/storage/v1/bucket/private`, {
    headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}` },
  })
  if (existingBucket.status === 200) {
    record('the proof has a private bucket', true, 'already present')
  } else {
    const bucketCreate = await attempt('admin bucket create', `${apiUrl}/storage/v1/bucket`, {
      method: 'POST',
      headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}`, 'content-type': 'application/json' },
      body: JSON.stringify({ id: 'private', name: 'private', public: false }),
    })
    record('the proof seeded a private bucket', bucketCreate.status === 200, `HTTP ${bucketCreate.status}`)
  }

  const upload = await attempt('admin object upload', `${apiUrl}/storage/v1/object/private/probe.txt`, {
    method: 'POST',
    headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}`, 'content-type': 'text/plain', 'x-upsert': 'true' },
    body: 'probe',
  })
  record('the proof seeded a private object', upload.status === 200, `HTTP ${upload.status}`)

  const adminListing = await attempt('admin private object listing', `${apiUrl}/storage/v1/object/list/private`, {
    method: 'POST',
    headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}`, 'content-type': 'application/json' },
    body: JSON.stringify({ prefix: '', limit: 10, offset: 0 }),
  })
  const adminItems = Array.isArray(adminListing.json) ? adminListing.json.length : -1
  record('the service role sees exactly the seeded object', adminListing.status === 200 && adminItems === 1, `HTTP ${adminListing.status}, items ${adminItems}`)

  const common = { apikey: publishable }
  const authed = { apikey: publishable, authorization: `Bearer ${user.token}` }

  const anonRead = await attempt('anon direct schema read', `${restUrl}/app.workspaces?select=id`, { headers: common })
  record('anon direct schema read is refused', anonRead.status >= 400, `HTTP ${anonRead.status} ${anonRead.code}`)

  const userRead = await attempt('authenticated direct schema read', `${restUrl}/app.workspaces?select=id`, { headers: authed })
  record('authenticated direct schema read is refused', userRead.status >= 400, `HTTP ${userRead.status} ${userRead.code}`)

  const userWrite = await attempt('authenticated direct membership write', `${restUrl}/app.memberships`, {
    method: 'POST',
    headers: { ...authed, 'content-type': 'application/json', prefer: 'return=representation' },
    body: JSON.stringify({ workspace_id: randomUUID(), user_id: user.userId, role: 'owner' }),
  })
  record('authenticated direct membership write is refused', userWrite.status >= 400, `HTTP ${userWrite.status} ${userWrite.code}`)

  const publicProbe = await attempt('authenticated public schema probe', `${restUrl}/workspaces?select=id`, { headers: authed })
  record('no business table is exposed in the public schema', publicProbe.status >= 400, `HTTP ${publicProbe.status} ${publicProbe.code}`)

  const anonListing = await attempt('anon private object listing', `${apiUrl}/storage/v1/object/list/private`, {
    method: 'POST',
    headers: { ...common, 'content-type': 'application/json' },
    body: JSON.stringify({ prefix: '', limit: 10, offset: 0 }),
  })
  record('anon private object listing exposes no objects', noExposedObjects(anonListing), `HTTP ${anonListing.status}`)

  const userListing = await attempt('authenticated private object listing', `${apiUrl}/storage/v1/object/list/private`, {
    method: 'POST',
    headers: { ...authed, 'content-type': 'application/json' },
    body: JSON.stringify({ prefix: '', limit: 10, offset: 0 }),
  })
  record('authenticated private object listing exposes no objects', noExposedObjects(userListing), `HTTP ${userListing.status}`)

  const anonDownload = await attempt('anon private object download', `${apiUrl}/storage/v1/object/private/probe.txt`, {
    headers: common,
  })
  record('anon private object download is refused', anonDownload.status >= 400, `HTTP ${anonDownload.status}`)

  const apiFree = await checkPortFree(profile.host, apiPort)
  if (!apiFree.free) fail(`port ${apiPort} ${apiFree.reason}; the positive path probe needs it free`)
  api = spawn(pythonPath, ['-m', 'uvicorn', 'app.main:app', '--host', profile.host, '--port', String(apiPort), '--no-access-log'], {
    cwd: apiDir,
    windowsHide: true,
    env: {
      ...process.env,
      FF_API_DATABASE_URL: databaseUrl(),
      FF_API_ALLOWED_ORIGINS: JSON.stringify(['http://127.0.0.1:3000']),
      FF_API_DIAGNOSTICS_ENABLED: 'true',
      PYTHONIOENCODING: 'utf-8',
    },
  })
  const deadline = Date.now() + 45000
  let live = null
  while (Date.now() < deadline) {
    live = await attempt('sanctioned API liveness', `http://${profile.host}:${apiPort}/internal/health/live`, {
      headers: { 'x-request-id': 'b04-direct-access' },
    })
    if (live.status === 200) break
    await sleep(250)
  }
  record('the sanctioned FastAPI path answers positively', live !== null && live.status === 200, `HTTP ${live?.status ?? 0}`)

  const report = {
    batch: 'B04',
    generatedAt: new Date().toISOString(),
    host: profile.host,
    apiPort,
    migrations: applied,
    database,
    signedInVia: user.via,
    attempts,
    positivePath: { name: live?.name ?? 'sanctioned API liveness', status: live?.status ?? 0 },
  }
  const dir = path.join(root, 'evidence', 'B04')
  fs.mkdirSync(dir, { recursive: true })
  const target = path.join(dir, 'direct-access.json')
  const temp = `${target}.${process.pid}.tmp`
  fs.writeFileSync(temp, `${JSON.stringify(report, null, 2)}\n`, { flag: 'wx' })
  fs.renameSync(temp, target)
  console.log('Evidence: evidence/B04/direct-access.json')
  console.log(`DIRECT-ACCESS PASS: ${checks.length} checks`)
} catch (error) {
  console.error(`DIRECT-ACCESS FAIL: ${error instanceof Error ? error.message : String(error)}`)
  process.exitCode = 1
} finally {
  if (api !== null && api.exitCode === null) {
    api.kill()
    await sleep(1200)
    if (api.exitCode === null) api.kill('SIGKILL')
  }
  await deleteUser(user.userId)
  await fetch(`${apiUrl}/storage/v1/object/private/probe.txt`, {
    method: 'DELETE',
    headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}` },
    signal: AbortSignal.timeout(8000),
  }).catch(() => {})
  await fetch(`${apiUrl}/storage/v1/bucket/private`, {
    method: 'DELETE',
    headers: { apikey: serviceKey, authorization: `Bearer ${serviceKey}` },
    signal: AbortSignal.timeout(8000),
  }).catch(() => {})
}
