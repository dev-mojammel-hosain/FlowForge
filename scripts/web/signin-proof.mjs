#!/usr/bin/env node
/**
 * Shared live proof for the signed-in surface (B07 shell, B08 drafts) against the real local stack.
 *
 * It creates one synthetic Supabase account, applies the tenant migrations,
 * starts FastAPI on a dedicated loopback port, then runs the Playwright shell
 * suite through the real sign-in form and server session. Evidence stays
 * sanitized: no token, key, cookie value or password is written. The account and
 * the API process are removed again.
 */
import { randomUUID } from 'node:crypto'
import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { apiDir, databaseUrl, ensureDatabase, fail, pythonPath, requirePython, root } from '../api/lib.mjs'
import { checkPortFree } from '../local/detect.mjs'
import { loadProfile } from '../local/profile.mjs'

requirePython()
const profile = loadProfile(process.env)
const apiPort = profile.ports.api + 13
const webPort = 3100
const batch = (process.argv[2] ?? 'B07').toUpperCase()
if (!/^B\d{2}$/.test(batch)) fail(`unknown batch id ${batch}`)
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const evidenceDir = path.join(root, 'evidence', batch)
const mediaRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'ff-proof-media-'))
const facts = []
const state = { user: null, api: null, status: null }

function fact(name, ok, detail) {
  facts.push({ name, ok, ...(detail === undefined ? {} : { detail }) })
  console.log(`${ok ? 'ok' : 'not ok'} - ${name}${detail === undefined ? '' : ` (${detail})`}`)
  if (!ok) throw new Error(name)
}

function supabaseStatus() {
  const result = spawnSync('supabase', ['status', '-o', 'json'], {
    encoding: 'utf8',
    windowsHide: true,
    timeout: 60000,
  })
  if (result.status !== 0) fail('supabase status failed; start the local stack first')
  try {
    return JSON.parse(result.stdout)
  } catch {
    return fail('supabase status did not return JSON')
  }
}

function spawnApi() {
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
      String(apiPort),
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
        FF_API_PORT: String(apiPort),
        FF_API_DATABASE_URL: databaseUrl(),
        FF_API_MEDIA_ROOT: mediaRoot,
        FF_API_SUPABASE_URL: state.status.API_URL,
        FF_API_ALLOWED_ORIGINS: JSON.stringify([`http://127.0.0.1:${webPort}`]),
        FF_API_DIAGNOSTICS_ENABLED: 'false',
        PYTHONIOENCODING: 'utf-8',
        PYTHONDONTWRITEBYTECODE: '1',
        PYTHONUNBUFFERED: '1',
        PYTHONFAULTHANDLER: '1',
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

async function waitForLive(timeoutMs = 45000) {
  const deadline = Date.now() + timeoutMs
  let last = 'no attempt'
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`http://${profile.host}:${apiPort}/internal/health/live`, {
        signal: AbortSignal.timeout(1500),
      })
      if (response.status === 200) return
      last = `HTTP ${response.status}`
    } catch (error) {
      last = error instanceof Error ? error.message : String(error)
    }
    await sleep(250)
  }
  throw new Error(`the API on ${profile.host}:${apiPort} never answered: ${last}`)
}

state.status = supabaseStatus()
const publishable = state.status.PUBLISHABLE_KEY ?? state.status.ANON_KEY
if (!publishable || !state.status.SERVICE_ROLE_KEY || !state.status.API_URL) {
  fail('supabase status did not expose the local keys')
}

const database = await ensureDatabase()
const migrationRun = spawnSync(
  pythonPath,
  ['-m', 'tools.db_admin', 'apply', '--dsn', databaseUrl()],
  {
    cwd: apiDir,
    encoding: 'utf8',
    windowsHide: true,
    timeout: 240000,
    env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
  },
)
if (migrationRun.error || migrationRun.status !== 0) {
  console.error(`${migrationRun.stdout ?? ''}\n${migrationRun.stderr ?? ''}`.slice(-3000))
  fail('could not apply the tenant migrations to the local database')
}
const applied = JSON.parse(`${migrationRun.stdout ?? ''}`.trim()).applied

for (const port of [apiPort, webPort]) {
  const free = await checkPortFree(profile.host, port)
  if (!free.free) fail(`port ${port} ${free.reason}; stop the holder before the ${batch} proof`)
}

async function createUser() {
  const email = `ff-proof-${Date.now()}-${randomUUID().slice(0, 8)}@example.test`
  const password = `Proof-${randomUUID()}-Aa1!`
  const response = await fetch(`${state.status.API_URL}/auth/v1/admin/users`, {
    method: 'POST',
    headers: {
      apikey: state.status.SERVICE_ROLE_KEY,
      authorization: `Bearer ${state.status.SERVICE_ROLE_KEY}`,
      'content-type': 'application/json',
    },
    body: JSON.stringify({ email, password, email_confirm: true }),
    signal: AbortSignal.timeout(15000),
  })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.id) throw new Error(`admin user create failed: HTTP ${response.status}`)
  return { id: body.id, email, password }
}


state.api = spawnApi()
try {
  await waitForLive()
  fact('the FastAPI boundary answers on loopback before the browser runs', true, `${profile.host}:${apiPort}`)

  state.user = await createUser()
  fact('a synthetic local Supabase account exists for the proof', true)

  fs.mkdirSync(evidenceDir, { recursive: true })
  const playwrightCli = path.join(root, 'node_modules', '@playwright', 'test', 'cli.js')
  const playwrightEnv = {
    ...process.env,
    NEXT_TELEMETRY_DISABLED: '1',
    NEXT_PUBLIC_SUPABASE_URL: state.status.API_URL,
    NEXT_PUBLIC_SUPABASE_ANON_KEY: publishable,
    FF_WEB_API_BASE_URL: `http://${profile.host}:${apiPort}`,
    FF_B07_EMAIL: state.user.email,
    FF_B07_PASSWORD: state.user.password,
  }
  const runPlaywright = (args) =>
    spawnSync(process.execPath, [playwrightCli, 'test', '--config', 'apps/web/playwright.config.ts', ...args], {
      cwd: root,
      stdio: 'inherit',
      windowsHide: true,
      timeout: 900_000,
      env: playwrightEnv,
    })

  if (process.argv.length > 3) {
    // Manual slice for diagnosis: run exactly the requested files or grep.
    const slice = runPlaywright(process.argv.slice(3))
    fact('the requested Playwright slice passed', slice.status === 0, `exit ${slice.status}`)
  } else {
    // The local single-worker API stops accepting connections after a long,
    // uninterrupted browser run on this Windows host. Each proof half therefore
    // runs against its own live API process; the restart is real, not a stub.
    const regression = runPlaywright(['apps/web/tests', '--grep-invert', 'upload, verify'])
    fact('the Playwright regression proof passed', regression.status === 0, `exit ${regression.status}`)

    await stopApi(state.api)
    state.api = spawnApi()
    await waitForLive()
    fact('a fresh local API serves the isolated upload proof', true, `${profile.host}:${apiPort}`)

    const devFreeDeadline = Date.now() + 20_000
    while (Date.now() < devFreeDeadline) {
      const holder = await checkPortFree(profile.host, webPort)
      if (holder.free) break
      await sleep(500)
    }

    const upload = runPlaywright(['apps/web/tests/upload.spec.ts'])
    fact('the Playwright verified-upload proof passed', upload.status === 0, `exit ${upload.status}`)
  }

  const browserEvidence = path.join(evidenceDir, 'browser.json')
  if (!fs.existsSync(browserEvidence)) fail(`the browser proof wrote no evidence/${batch}/browser.json`)
  const browser = JSON.parse(fs.readFileSync(browserEvidence, 'utf8'))
  fact(
    'every browser assertion in the evidence report recorded a pass',
    Array.isArray(browser.checks) &&
      browser.checks.length >= 10 &&
      browser.checks.every((check) => check.ok === true),
    `${browser.checks?.length ?? 0} checks`,
  )

  const report = {
    batch,
    generatedAt: new Date().toISOString(),
    host: profile.host,
    apiPort,
    webPort,
    migrations: applied,
    database,
    signedInVia: 'local Supabase admin account + the real sign-in form server action',
    suite: 'Playwright apps/web/tests (gallery + shell)',
    checks: facts,
    browserChecks: browser.checks.length,
    totals: { checks: facts.length, passed: facts.filter((entry) => entry.ok).length },
  }
  const target = path.join(evidenceDir, 'live.json')
  const temp = `${target}.${process.pid}.tmp`
  fs.writeFileSync(temp, `${JSON.stringify(report, null, 2)}\n`, { flag: 'wx' })
  fs.renameSync(temp, target)
  console.log(`Evidence: evidence/${batch}/live.json and evidence/${batch}/browser.json`)
  console.log(
    `SIGN-IN PROOF PASS: ${facts.length} orchestration facts, ${browser.checks.length} browser checks`,
  )
} catch (error) {
  console.error(`SIGN-IN PROOF FAIL: ${error instanceof Error ? error.message : String(error)}`)
  const live = await fetch(`http://${profile.host}:${apiPort}/internal/health/live`, {
    signal: AbortSignal.timeout(3000),
  })
    .then((response) => `live ${response.status}`)
    .catch((probe) => `live failed: ${probe instanceof Error ? probe.name : String(probe)}`)
  console.error(`api exitCode=${state.api?.child.exitCode ?? 'n/a'} ${live}`)
  const tail = `${state.api?.logs.join('') ?? ''}`.trim()
  if (tail) console.error(tail.slice(-12000))
  process.exitCode = 1
} finally {
  await stopApi(state.api)
  try {
    fs.rmSync(mediaRoot, { recursive: true, force: true })
  } catch {
    // A lingering handle on Windows must not turn a finished proof into a failure.
  }
  if (state.user !== null) {
    spawnSync(
      pythonPath,
      ['-m', 'tools.db_admin', 'purge-account', '--dsn', databaseUrl(), '--user', state.user.id],
      {
        cwd: apiDir,
        encoding: 'utf8',
        windowsHide: true,
        timeout: 60000,
        env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONDONTWRITEBYTECODE: '1' },
      },
    )
    await fetch(`${state.status.API_URL}/auth/v1/admin/users/${state.user.id}`, {
      method: 'DELETE',
      headers: {
        apikey: state.status.SERVICE_ROLE_KEY,
        authorization: `Bearer ${state.status.SERVICE_ROLE_KEY}`,
      },
      signal: AbortSignal.timeout(10000),
    }).catch(() => undefined)
  }
}
