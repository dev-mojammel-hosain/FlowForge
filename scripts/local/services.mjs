/**
 * FlowForge local service lifecycle.
 *
 * Starts, stops and reports the LOCAL_ZERO services: a persistent Temporal dev
 * server writing to data/temporal/temporal-dev.db and the local Supabase stack
 * on its loopback ports. Start and stop are idempotent; stop never deletes a
 * database, a volume or the Temporal dev file, and nothing here resets a user's
 * data. A process is stopped by the pid this script started, never by port.
 *
 *   npm run services:start     start what is missing, keep what is healthy
 *   npm run services:status    report health and persistence
 *   npm run services:stop      stop the services this profile started
 */
import { spawn, spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadProfile, supabasePublishedPorts } from './profile.mjs'
import { probeCommand, probeSupabaseStack, probeTemporal } from './detect.mjs'
import { inspectProjectPublications } from './bindings.mjs'
import { writeRuntimeFiles } from './supabase-env.mjs'

/** The project-scoped bridge whose default host binding is loopback only. */
export const LOOPBACK_NETWORK = 'flowforge-loopback'
/** The Docker bridge option that decides a publication's default host address. */
export const LOOPBACK_BINDING_OPTION = 'com.docker.network.bridge.host_binding_ipv4'
/** The Compose definition that owns the local stack's publications (R01 · A4-01). */
export const COMPOSE_FILE = 'supabase/compose.yaml'
/** Compose project name; keeps containers and networks grouped per checkout. */
export const COMPOSE_PROJECT = 'flowforge'


/** Absolute paths for every private artifact this module owns. */
export function resolvePaths(root) {
  const data = path.join(root, 'data')
  return {
    data,
    temporal: path.join(data, 'temporal'),
    supabase: path.join(data, 'supabase'),
    run: path.join(data, 'run'),
    temporalDb: path.join(data, 'temporal', 'temporal-dev.db'),
    temporalLog: path.join(data, 'run', 'temporal.log'),
    state: path.join(data, 'run', 'services.json'),
    // Supabase CLI 3.x writes config.jsonc; older CLIs wrote config.toml.
    // Both are accepted so a start never re-initialises an existing project.
    supabaseConfigJsonc: path.join(root, 'supabase', 'config.jsonc'),
    supabaseConfigToml: path.join(root, 'supabase', 'config.toml'),
  }
}

/**
 * Read the Supabase project id from the live config so the container filter and
 * the CLI agree. A targeted read avoids a JSONC parser dependency; a missing or
 * unusable value stays null and the binding check reports it as unverifiable.
 */
export function readSupabaseProjectId(root) {
  const paths = resolvePaths(root)
  for (const file of [paths.supabaseConfigJsonc, paths.supabaseConfigToml]) {
    let text
    try {
      text = fs.readFileSync(file, 'utf8')
    } catch {
      continue
    }
    const match = file.endsWith('.toml')
      ? /^\s*project_id\s*=\s*"([A-Za-z0-9_.-]{1,64})"/m.exec(text)
      : /"project_id"\s*:\s*"([A-Za-z0-9_.-]{1,64})"/.exec(text)
    if (match) return match[1]
  }
  return null
}

/** The exact Temporal dev-server arguments for this profile. */
export function temporalArgs(profile, dbFile) {
  return [
    'server',
    'start-dev',
    '--ip',
    profile.host,
    '--port',
    String(profile.ports.temporalGrpc),
    '--ui-ip',
    profile.host,
    '--ui-port',
    String(profile.ports.temporalUi),
    '--db-filename',
    dbFile,
    '--log-level',
    'warn',
  ]
}

/** Read the last written service state, tolerating a missing or corrupt file. */
export function readState(root) {
  const { state } = resolvePaths(root)
  try {
    const parsed = JSON.parse(fs.readFileSync(state, 'utf8'))
    return parsed && typeof parsed === 'object' ? parsed : null
  } catch {
    return null
  }
}

/** Write state atomically so a crash cannot leave a half file behind. */
export function writeState(root, state) {
  const paths = resolvePaths(root)
  fs.mkdirSync(paths.run, { recursive: true })
  const temp = `${paths.state}.${randomBytes(4).toString('hex')}.tmp`
  fs.writeFileSync(temp, `${JSON.stringify(state, null, 2)}\n`, { flag: 'wx' })
  fs.renameSync(temp, paths.state)
}

/** Spawn the Temporal dev server detached, logging to the ignored data folder. */
function spawnTemporal(profile, paths) {
  fs.mkdirSync(paths.temporal, { recursive: true })
  fs.mkdirSync(paths.run, { recursive: true })
  const logFd = fs.openSync(paths.temporalLog, 'a')
  const child = spawn('temporal', temporalArgs(profile, paths.temporalDb), {
    detached: true,
    stdio: ['ignore', logFd, logFd],
    windowsHide: true,
    env: process.env,
  })
  child.unref()
  return child
}

/** Run a blocking CLI command and keep the tail of its real output. */
function runCommandSync(command, args, options = {}) {
  const result = spawnSync(command, args, {
    cwd: options.cwd ?? process.cwd(),
    encoding: 'utf8',
    windowsHide: true,
    shell: process.platform === 'win32',
    timeout: options.timeoutMs ?? 10 * 60 * 1000,
    maxBuffer: 16 * 1024 * 1024,
    env: process.env,
  })
  const output = `${result.stdout ?? ''}\n${result.stderr ?? ''}`.trim()
  return {
    code: typeof result.status === 'number' ? result.status : 1,
    output: output.slice(-2000),
    error: result.error ?? null,
  }
}

/** Compose arguments shared by start, stop and readiness.
 *
 * The file is passed as a project-relative path because every call runs with the
 * repository root as its working directory; an absolute path would contain a
 * space in a typical checkout and break the Windows shell invocation.
 */
export function composeArgs() {
  return ['compose', '-f', COMPOSE_FILE, '--project-name', COMPOSE_PROJECT]
}

/**
 * Start the stack through the project's own Compose definition.
 *
 * The definition publishes every port on an explicit 127.0.0.1 mapping, so the
 * containment no longer depends on the engine honouring a per-network default.
 * Secrets and the gateway config are materialized first, from the ignored
 * `supabase/.env.local`, so nothing secret has to live in Git.
 */
export function startComposeStack(options) {
  const { root, profile, runCommand } = options
  writeRuntimeFiles(root, profile)
  const args = [...composeArgs(), 'up', '-d', '--wait', '--wait-timeout', '120', '--remove-orphans']
  const first = runCommand('docker', args, { cwd: root, timeoutMs: 5 * 60 * 1000 })
  if (first.code === 0) return { ...first, command: `docker ${args.join(' ')}` }
  // A container left behind by an interrupted run keeps its name, and Compose
  // refuses to reuse it. One recovery attempt, never a volume removal.
  const stale = /is already in use|Conflict/i.test(String(first.output ?? ''))
  if (!stale) return { ...first, command: `docker ${args.join(' ')}` }
  const down = [...composeArgs(), 'down', '--remove-orphans']
  const cleaned = runCommand('docker', down, { cwd: root, timeoutMs: 3 * 60 * 1000 })
  if (cleaned.code !== 0) return { ...first, command: `docker ${args.join(' ')}` }
  const second = runCommand('docker', args, { cwd: root, timeoutMs: 5 * 60 * 1000 })
  return { ...second, command: `docker ${args.join(' ')} (recovered from stale containers)` }
}

/** Stop the stack but keep every volume: `down` never removes data. */
export function stopComposeStack(options) {
  const { root, runCommand } = options
  const args = [...composeArgs(root), 'down', '--remove-orphans']
  return { ...runCommand('docker', args, { cwd: root, timeoutMs: 3 * 60 * 1000 }), command: `docker ${args.join(' ')}` }
}

/** Read what Compose thinks is running, without changing anything. */
export function composeStatus(options) {
  const { root, runCommand } = options
  const args = [...composeArgs(root), 'ps', '--format', 'json']
  return runCommand('docker', args, { cwd: root, timeoutMs: 60000 })
}

/**
 * Ensure the project-scoped bridge that asks Docker for a loopback default host
 * binding exists. An existing network with a different default is refused rather
 * than recreated, because recreating it would disturb a running stack; the global
 * Docker network configuration is never touched.
 */
export function ensureLoopbackNetwork(options = {}) {
  const runCommand = options.runCommand ?? ((command, args) => runCommandSync(command, args, {}))
  const name = options.name ?? LOOPBACK_NETWORK
  const current = runCommand('docker', ['network', 'inspect', name, '--format', '{{json .Options}}'])
  if (current.code === 0) {
    let parsed = null
    try {
      const text = String(current.output ?? '').trim()
      parsed = text ? JSON.parse(text) : null
    } catch {
      parsed = null
    }
    const value = parsed && typeof parsed === 'object' ? parsed[LOOPBACK_BINDING_OPTION] : null
    if (value !== '127.0.0.1') {
      throw new Error(
        `the Docker network ${name} exists without ${LOOPBACK_BINDING_OPTION}=127.0.0.1; remove it only when nothing uses it, then re-run`,
      )
    }
    return { created: false, name }
  }
  const created = runCommand('docker', [
    'network',
    'create',
    '--driver',
    'bridge',
    '--opt',
    `${LOOPBACK_BINDING_OPTION}=127.0.0.1`,
    name,
  ])
  if (created.code !== 0) {
    throw new Error(`the loopback Docker network could not be created (exit ${created.code})`)
  }
  return { created: true, name }
}

/** A short, secret-free description of why a binding report is not a pass. */
export function describeBindings(report) {
  if (report.status === 'unverifiable') {
    return `the publication of the local stack could not be verified (${report.reason ?? 'no report'})`
  }
  const published = report.violations.slice(0, 8).map((row) => `${row.hostPort} on ${row.address}`)
  const also = report.violations.length > published.length ? ', and more' : ''
  const missing = report.missing.length ? `; no loopback TCP publication for ${report.missing.join(', ')}` : ''
  return `the local stack publishes outside loopback (${published.join(', ')}${also}${missing})`
}

/**
 * Verify that every project port is published on a loopback address.
 *
 * The check is read-only. `status` is `pass`, `violation` or `unverifiable`;
 * anything other than `pass` blocks a readiness claim, because an empty, wildcard,
 * unknown or unreadable address is never treated as contained.
 */
export function verifyBindings(options) {
  const { root, profile } = options
  const inspect = options.inspect ?? inspectProjectPublications
  const projectId = options.projectId ?? readSupabaseProjectId(root)
  if (!projectId) {
    return { status: 'unverifiable', reason: 'the Supabase project id could not be read', findings: [], missing: [], violations: [] }
  }
  return inspect({
    projectId,
    expectedPorts: supabasePublishedPorts(profile),
    runDocker: options.runDocker,
    endpoint: options.endpoint,
  })
}

/** Poll a readiness probe until it answers or the profile timeout expires. */
export async function waitFor(label, probe, profile, deps) {
  const attempts = Math.max(1, Math.ceil(profile.thresholds.readinessTimeoutMs / profile.thresholds.pollIntervalMs))
  let last = null
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    last = await probe()
    if (last.reachable) return last
    await deps.sleep(profile.thresholds.pollIntervalMs)
  }
  const reason = last?.detail ?? 'no response'
  throw new Error(`${label} did not become ready within ${profile.thresholds.readinessTimeoutMs} ms: ${reason}`)
}

/** Default host access; tests replace these to prove logic without services. */
function createDeps(overrides = {}) {
  return {
    probe: overrides.probe ?? probeCommand,
    spawnTemporal: overrides.spawnTemporal ?? ((profile, paths) => spawnTemporal(profile, paths)),
    runCommand: overrides.runCommand ?? runCommandSync,
    temporalProbe: overrides.temporalProbe ?? probeTemporal,
    supabaseProbe: overrides.supabaseProbe ?? probeSupabaseStack,
    sleep: overrides.sleep ?? ((ms) => new Promise((resolve) => setTimeout(resolve, ms))),
    now: overrides.now ?? (() => new Date().toISOString()),
    readState: overrides.readState ?? readState,
    writeState: overrides.writeState ?? writeState,
    fileExists: overrides.fileExists ?? ((file) => fs.existsSync(file)),
    statSize: overrides.statSize ?? ((file) => fs.statSync(file).size),
    kill: overrides.kill ?? ((pid) => process.kill(pid)),
    ensureNetwork: overrides.ensureNetwork ?? ((options2) => ensureLoopbackNetwork(options2)),
    startCompose: overrides.startCompose ?? ((options2) => startComposeStack(options2)),
    stopCompose: overrides.stopCompose ?? ((options2) => stopComposeStack(options2)),
    bindings: overrides.bindings ?? ((options2) => verifyBindings(options2)),
  }
}

/**
 * Start what is missing and reuse what is healthy. Idempotent: a second call
 * against a healthy stack starts no new process and reports what it found.
 */
export async function startServices(options = {}) {
  const root = options.root ?? process.cwd()
  const profile = options.profile ?? loadProfile(options.env ?? process.env)
  const deps = createDeps(options.deps)
  const paths = resolvePaths(root)
  const log = options.quiet ? () => {} : (message) => console.log(message)
  const state = deps.readState(root) ?? { startedAt: null, temporal: null, supabase: null }
  const started = []

  const before = await deps.temporalProbe(profile)
  if (before.reachable) {
    log(`Temporal already healthy (${before.detail}); leaving it running.`)
    state.temporal ??= { pid: null, dbFile: paths.temporalDb, adopted: true, startedAt: deps.now() }
  } else {
    const cli = deps.probe('temporal', ['--version'])
    if (!cli.found) {
      throw new Error(
        'Temporal CLI is missing (temporal --version failed). Install it per docs/local-setup.md, then re-run npm run services:start',
      )
    }
    fs.mkdirSync(paths.temporal, { recursive: true })
    fs.mkdirSync(paths.run, { recursive: true })
    const child = deps.spawnTemporal(profile, paths)
    state.temporal = { pid: child?.pid ?? null, dbFile: paths.temporalDb, startedAt: deps.now() }
    started.push('temporal')
    log(`Temporal dev server starting on ${profile.host}:${profile.ports.temporalGrpc} with db ${paths.temporalDb}`)
  }
  await waitFor('Temporal', () => deps.temporalProbe(profile), profile, deps)

  const stack = await deps.supabaseProbe(profile)
  if (stack.reachable) {
    log(`Supabase already healthy (${stack.detail}); leaving it running.`)
    state.supabase ??= { adopted: true, startedAt: deps.now() }
  } else {
    const docker = deps.probe('docker', ['version'])
    if (!docker.found) {
      throw new Error(
        'Docker daemon is not answering. Start Docker Desktop (or a compatible runtime), then re-run npm run services:start',
      )
    }
    const cli = deps.probe('supabase', ['--version'])
    if (!cli.found) {
      log('Supabase CLI not found; it is only needed for migrations and status, not for the stack.')
    }
    const hasConfig = deps.fileExists(paths.supabaseConfigJsonc) || deps.fileExists(paths.supabaseConfigToml)
    if (!hasConfig) {
      throw new Error(
        `supabase/config.jsonc is missing; the project-scoped stack reads its project id from it. Restore the file, then re-run npm run services:start`,
      )
    }
    // Launch intent: every publication is an explicit loopback mapping in the
    // project's own Compose definition, verified below before any readiness claim.
    const result = deps.startCompose({ root, profile, runCommand: deps.runCommand })
    if (result.code !== 0) {
      throw new Error(`docker compose up failed (exit ${result.code}): ${result.output || result.error?.message || 'no output'}`)
    }
    state.supabase = { startedAt: deps.now(), managed: 'compose' }
    started.push('supabase')
    log(`Supabase stack starting on ${profile.supabaseApiUrl} (project-scoped Compose, loopback only)`)
  }
  await waitFor('Supabase', () => deps.supabaseProbe(profile), profile, deps)

  state.startedAt ??= deps.now()
  state.ports = profile.ports
  state.host = profile.host
  // Record the real bindings before any success claim, so a refused start still
  // leaves an inspection trail and the Temporal pid stays stoppable.
  const bindings = deps.bindings({ root, profile })
  state.bindings = { status: bindings.status, violations: bindings.violations.length, checkedAt: deps.now() }
  deps.writeState(root, state)

  if (bindings.status !== 'pass') {
    const startedSupabase = started.includes('supabase')
    let stoppedNote = ''
    if (startedSupabase) {
      const stopped = deps.stopCompose({ root, runCommand: deps.runCommand })
      if (stopped.code !== 0) {
        throw new Error(
          `supabase start refused: ${describeBindings(bindings)}. The new stack could not be stopped (exit ${stopped.code}); stop it before continuing.`,
        )
      }
      started.splice(started.indexOf('supabase'), 1)
      deps.writeState(root, { ...state, supabase: null, bindings: { ...state.bindings, stopped: true } })
      stoppedNote = ' The new stack was stopped and its volumes are preserved.'
      log('Stopped the unsafe stack; volumes and data are preserved.')
    }
    throw new Error(
      `supabase start refused: ${describeBindings(bindings)}.${stoppedNote} ` +
        'A loopback client URL or a host firewall alone is not sufficient; see docs/local-setup.md (Loopback publication).',
    )
  }

  return { started, state, bindings }
}

/**
 * Stop the services this profile started. Supabase keeps its volumes and the
 * Temporal dev file stays in place, so restart persistence is real.
 */
export async function stopServices(options = {}) {
  const root = options.root ?? process.cwd()
  const profile = options.profile ?? loadProfile(options.env ?? process.env)
  const deps = createDeps(options.deps)
  const state = deps.readState(root) ?? {}
  const log = options.quiet ? () => {} : (message) => console.log(message)
  const stopped = []

  const pid = state.temporal?.pid
  if (pid) {
    try {
      deps.kill(pid)
      stopped.push('temporal')
      log(`Stopped Temporal pid ${pid}.`)
    } catch (error) {
      if (error.code !== 'ESRCH') throw new Error(`Could not stop Temporal pid ${pid}: ${error.message}`)
      log(`Temporal pid ${pid} was already gone.`)
    }
  } else if ((await deps.temporalProbe(profile)).reachable) {
    log('Temporal answers but was not started by this profile; leaving it alone.')
  }

  if ((await deps.supabaseProbe(profile)).reachable) {
    const result = deps.stopCompose({ root, runCommand: deps.runCommand })
    if (result.code !== 0) {
      throw new Error(`docker compose down failed (exit ${result.code}): ${result.output || result.error?.message || 'no output'}`)
    }
    stopped.push('supabase')
    log('Stopped the Supabase stack; volumes and data are preserved.')
  }

  deps.writeState(root, { ...state, temporal: null, supabase: null, stoppedAt: deps.now() })
  return { stopped }
}

/** Report health, persistence and the recorded pid without changing anything. */
export async function statusServices(options = {}) {
  const root = options.root ?? process.cwd()
  const profile = options.profile ?? loadProfile(options.env ?? process.env)
  const deps = createDeps(options.deps)
  const paths = resolvePaths(root)
  const state = deps.readState(root)
  const temporal = await deps.temporalProbe(profile)
  const supabase = await deps.supabaseProbe(profile)
  const bindings = deps.bindings({ root, profile })
  const dbExists = deps.fileExists(paths.temporalDb)
  return {
    profile: profile.name,
    host: profile.host,
    temporal: {
      reachable: temporal.reachable,
      detail: temporal.detail,
      pid: state?.temporal?.pid ?? null,
      dbFile: paths.temporalDb,
      dbExists,
      dbBytes: dbExists ? deps.statSize(paths.temporalDb) : 0,
    },
    supabase: { reachable: supabase.reachable, detail: supabase.detail },
    bindings,
    state,
  }
}

/** Restart proves persistence: same dev file, no reset, services answer again. */
export async function restartServices(options = {}) {
  const stopped = await stopServices({ ...options, quiet: true })
  const started = await startServices(options)
  return { stopped, started: started.started, state: started.state }
}

function printStatus(status) {
  console.log(`FlowForge local services · ${status.profile} · ${status.host} only`)
  console.log(`Temporal: ${status.temporal.reachable ? 'ready' : 'not ready'} (${status.temporal.detail})${status.temporal.pid ? ` pid ${status.temporal.pid}` : ''}`)
  console.log(
    `  dev db: ${status.temporal.dbFile} ${status.temporal.dbExists ? `(${status.temporal.dbBytes} bytes, persistent)` : '(created on first start)'}`,
  )
  console.log(`Supabase: ${status.supabase.reachable ? 'ready' : 'not ready'} (${status.supabase.detail})`)
  console.log(
    `Bindings: ${status.bindings.status === 'pass' ? 'loopback only on every published port' : describeBindings(status.bindings)}`,
  )
}

async function main() {
  const argv = process.argv.slice(2)
  const known = new Set(['start', 'stop', 'restart', 'status'])
  const command = argv.find((arg) => known.has(arg)) ?? 'status'
  const asJson = argv.includes('--json')
  const rootFlag = argv.findIndex((arg) => arg === '--root')
  const root = rootFlag >= 0 ? argv[rootFlag + 1] : process.cwd()
  try {
    if (command === 'start') {
      const result = await startServices({ root })
      if (asJson) console.log(JSON.stringify(result, null, 2))
      else console.log(`Started: ${result.started.length ? result.started.join(', ') : 'nothing new (already healthy)'}`)
    } else if (command === 'stop') {
      const result = await stopServices({ root })
      if (asJson) console.log(JSON.stringify(result, null, 2))
      else console.log(`Stopped: ${result.stopped.length ? result.stopped.join(', ') : 'nothing this profile started'}`)
    } else if (command === 'restart') {
      const result = await restartServices({ root })
      if (asJson) console.log(JSON.stringify(result, null, 2))
      else console.log(`Restarted: ${result.started.length ? result.started.join(', ') : 'adopted a healthy stack'}`)
    } else if (command === 'status') {
      const status = await statusServices({ root })
      if (asJson) console.log(JSON.stringify(status, null, 2))
      else printStatus(status)
      process.exitCode = status.temporal.reachable && status.supabase.reachable ? 0 : 1
    } else {
      throw new Error('Use start, stop, restart or status')
    }
  } catch (error) {
    console.error(`Services failed: ${error.message}`)
    process.exitCode = 1
  }
}

const invokedDirectly = process.argv[1] ? path.resolve(process.argv[1]) === fileURLToPath(import.meta.url) : false
if (invokedDirectly) await main()
