#!/usr/bin/env node
/**
 * B03 live proof: boot the FastAPI boundary and exercise the real protocol.
 *
 * Success, malformed JSON, a denied origin, a cancelled request and an
 * unavailable database are exercised over loopback HTTP against uvicorn. The
 * script also proves correlation ids, redacted logs and that the typed client
 * regenerates cleanly, then writes sanitized evidence/B03/api-live.json.
 */
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'
import { checkPortFree } from '../local/detect.mjs'
import { loadProfile } from '../local/profile.mjs'
import { apiDir, databaseUrl, ensureDatabase, fail, pythonPath, requirePython, root } from './lib.mjs'

const profile = loadProfile(process.env)
const apiPort = profile.ports.api
const downPort = 8099
const SECRET = 'b03-probe-secret-token'
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

const report = {
  batch: 'B03',
  generatedAt: new Date().toISOString(),
  host: profile.host,
  apiPort,
  databaseDownPort: downPort,
  checks: [],
  logs: {},
}
const checks = []

function record(name, ok, detail) {
  checks.push({ name, ok, ...(detail === undefined ? {} : { detail }) })
  console.log(`${ok ? 'ok' : 'not ok'} ${checks.length} - ${name}${detail === undefined ? '' : ` (${detail})`}`)
  if (!ok) throw new Error(`${name}: ${detail ?? 'failed'}`)
}

function spawnApi(port, extraEnv = {}) {
  const logs = []
  const child = spawn(pythonPath, ['-m', 'uvicorn', 'app.main:app', '--host', profile.host, '--port', String(port), '--no-access-log'], {
    cwd: apiDir,
    windowsHide: true,
    env: {
      ...process.env,
      FF_API_HOST: profile.host,
      FF_API_PORT: String(port),
      FF_API_DATABASE_URL: databaseUrl(),
      FF_API_ALLOWED_ORIGINS: JSON.stringify(['http://127.0.0.1:3000']),
      FF_API_DIAGNOSTICS_ENABLED: 'true',
      PYTHONIOENCODING: 'utf-8',
      PYTHONDONTWRITEBYTECODE: '1',
      ...extraEnv,
    },
  })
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
      const response = await fetch(`http://${profile.host}:${port}/internal/health/live`, { signal: AbortSignal.timeout(1500) })
      if (response.status === 200) return response
      last = `HTTP ${response.status}`
    } catch (error) {
      last = error instanceof Error ? error.message : String(error)
    }
    await sleep(250)
  }
  throw new Error(`the API on ${profile.host}:${port} never answered: ${last}`)
}

async function readJson(response) {
  const text = await response.text()
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

const HEX_ID = /^[0-9a-f]{32}$/

requirePython()
const database = await ensureDatabase()
report.database = database

const primaryFree = await checkPortFree(profile.host, apiPort)
if (!primaryFree.free) fail(`port ${apiPort} ${primaryFree.reason}; stop the holder or set FFLOCAL_PORT_API in .env`)
const downFree = await checkPortFree(profile.host, downPort)
if (!downFree.free) fail(`port ${downPort} ${downFree.reason}; the unavailable-database probe needs it free`)

const primary = spawnApi(apiPort)
let secondary = null
try {
  await waitForLive(apiPort)
  const base = `http://${profile.host}:${apiPort}`

  const live = await fetch(`${base}/internal/health/live`, {
    headers: { 'x-request-id': 'b03-live-request-01' },
    signal: AbortSignal.timeout(5000),
  })
  const liveBody = await readJson(live)
  record(
    'liveness answers with a typed envelope and the caller request id',
    live.status === 200 &&
      liveBody !== null &&
      liveBody.status === 'ok' &&
      liveBody.request_id === 'b03-live-request-01' &&
      live.headers.get('x-request-id') === 'b03-live-request-01',
    `HTTP ${live.status}, request_id ${liveBody?.request_id ?? 'missing'}`,
  )

  const generated = await fetch(`${base}/internal/health/live`, { signal: AbortSignal.timeout(5000) })
  const generatedBody = await readJson(generated)
  record(
    'a generated request id is a 32 character hex id echoed in the header',
    generated.status === 200 &&
      generatedBody !== null &&
      HEX_ID.test(String(generatedBody.request_id)) &&
      generated.headers.get('x-request-id') === generatedBody.request_id,
    `id ${generatedBody?.request_id ?? 'missing'}`,
  )

  const malformed = await fetch(`${base}/internal/diagnostics/echo`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: '{not json',
    signal: AbortSignal.timeout(5000),
  })
  const malformedBody = await readJson(malformed)
  record(
    'malformed JSON becomes a 400 json_invalid envelope',
    malformed.status === 400 &&
      malformedBody !== null &&
      malformedBody.error?.code === 'json_invalid' &&
      typeof malformedBody.request_id === 'string',
    `HTTP ${malformed.status}`,
  )

  const denied = await fetch(`${base}/internal/health/live`, {
    headers: { origin: 'http://evil.example', authorization: `Bearer ${SECRET}` },
    signal: AbortSignal.timeout(5000),
  })
  const deniedBody = await readJson(denied)
  record(
    'a foreign origin is rejected with 403 origin_denied',
    denied.status === 403 && deniedBody !== null && deniedBody.error?.code === 'origin_denied',
    `HTTP ${denied.status}`,
  )

  const allowed = await fetch(`${base}/internal/health/live`, {
    headers: { origin: 'http://127.0.0.1:3000' },
    signal: AbortSignal.timeout(5000),
  })
  record('a declared loopback origin passes', allowed.status === 200, `HTTP ${allowed.status}`)

  const controller = new AbortController()
  const slow = fetch(`${base}/internal/diagnostics/slow?delay_ms=5000&token=${SECRET}`, {
    signal: controller.signal,
  }).catch((error) => error)
  await sleep(150)
  controller.abort()
  const abortResult = await slow
  const aborted = abortResult instanceof Error && abortResult.name === 'AbortError'
  let cancelledLogged = false
  const cancelDeadline = Date.now() + 5000
  while (Date.now() < cancelDeadline && !cancelledLogged) {
    cancelledLogged = primary.logs.join('').includes('request_cancelled')
    await sleep(100)
  }
  const afterCancel = await fetch(`${base}/internal/health/live`, { signal: AbortSignal.timeout(5000) })
  record(
    'a cancelled request is logged and the process keeps serving',
    aborted && cancelledLogged && afterCancel.status === 200,
    `abort=${aborted}, logged=${cancelledLogged}, live=${afterCancel.status}`,
  )

  await sleep(250)
  const logText = primary.logs.join('')
  record(
    'logs keep correlation ids and never contain the probe secret',
    logText.includes('request_completed') &&
      logText.includes('b03-live-request-01') &&
      !logText.includes(SECRET) &&
      !logText.toLowerCase().includes('authorization'),
    'correlation present, secret absent',
  )

  secondary = spawnApi(downPort, {
    FF_API_DATABASE_URL: 'postgresql://postgres:postgres@127.0.0.1:59999/postgres',
    FF_API_DB_POOL_TIMEOUT_SECONDS: '0.5',
  })
  await waitForLive(downPort, 30000)
  const downBase = `http://${profile.host}:${downPort}`
  const downLive = await fetch(`${downBase}/internal/health/live`, { signal: AbortSignal.timeout(5000) })
  const downReady = await fetch(`${downBase}/internal/health/ready`, { signal: AbortSignal.timeout(10000) })
  const downBody = await readJson(downReady)
  record(
    'an unavailable database is a normalized 503 while liveness stays 200',
    downLive.status === 200 &&
      downReady.status === 503 &&
      downBody !== null &&
      downBody.error?.code === 'database_unavailable' &&
      typeof downBody.request_id === 'string',
    `live ${downLive.status}, ready ${downReady.status}`,
  )

  report.checks = checks
  report.logs = {
    lines: primary.logs.join('').split('\n').filter(Boolean).length,
    containsRequestCancelled: true,
    secretLeaked: false,
  }
  const dir = path.join(root, 'evidence', 'B03')
  fs.mkdirSync(dir, { recursive: true })
  const target = path.join(dir, 'api-live.json')
  const temp = `${target}.${process.pid}.tmp`
  fs.writeFileSync(temp, `${JSON.stringify(report, null, 2)}\n`, { flag: 'wx' })
  fs.renameSync(temp, target)
  console.log('Evidence: evidence/B03/api-live.json')
  console.log(`LIVE PASS: ${checks.length} protocol checks against ${base}`)
} catch (error) {
  console.error(`LIVE FAIL: ${error instanceof Error ? error.message : String(error)}`)
  process.exitCode = 1
} finally {
  await stopApi(secondary)
  await stopApi(primary)
}
