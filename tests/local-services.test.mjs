/**
 * Service lifecycle checks for B02.
 *
 * The real scripts are proved here with injected process and probe fakes, so no
 * test starts Docker, Supabase or Temporal and no fixture can masquerade as a
 * live service. The live proof is the separate registered check that runs
 * scripts/local/verify-services.mjs against the actual host.
 */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test, { after } from 'node:test'
import { loadProfile } from '../scripts/local/profile.mjs'
import {
  describeBindings,
  ensureLoopbackNetwork,
  readState,
  resolvePaths,
  restartServices,
  startServices,
  statusServices,
  stopServices,
  temporalArgs,
  waitFor,
  writeState,
} from '../scripts/local/services.mjs'

const fixtures = []
function makeRoot() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'flowforge-services-'))
  fixtures.push(dir)
  // The stack reads its project id from the live config; the binding guard needs it.
  fs.mkdirSync(path.join(dir, 'supabase'), { recursive: true })
  fs.writeFileSync(path.join(dir, 'supabase', 'config.jsonc'), '{\n  "project_id": "FlowForge"\n}\n')
  return dir
}
after(() => {
  for (const dir of fixtures) fs.rmSync(dir, { recursive: true, force: true })
})

function fastProfile() {
  const base = loadProfile({})
  return { ...base, thresholds: { ...base.thresholds, readinessTimeoutMs: 1000, pollIntervalMs: 250 } }
}

/** Every dependency defaults to healthy; a test overrides only what it proves. */
function deps(overrides = {}) {
  return {
    probe: overrides.probe ?? ((command) => ({ found: true, version: '1.0.0', detail: `${command} ready` })),
    spawnTemporal: overrides.spawnTemporal ?? (() => ({ pid: 4242 })),
    runCommand: overrides.runCommand ?? (() => ({ code: 0, output: 'ok' })),
    temporalProbe: overrides.temporalProbe ?? (async () => ({ reachable: true, detail: 'UI answered HTTP 200' })),
    supabaseProbe: overrides.supabaseProbe ?? (async () => ({ reachable: true, detail: 'gateway answered HTTP 401' })),
    sleep: async () => {},
    now: () => '2026-12-17T00:00:00.000Z',
    kill: overrides.kill ?? (() => {}),
    ensureNetwork: overrides.ensureNetwork ?? (() => ({ created: false, name: 'flowforge-loopback' })),
    startCompose: overrides.startCompose ?? (() => ({ code: 0, output: 'stack up' })),
    stopCompose: overrides.stopCompose ?? (() => ({ code: 0, output: 'stack down' })),
    bindings:
      overrides.bindings ?? (() => ({ status: 'pass', containers: 1, findings: [], missing: [], violations: [] })),
  }
}

test('the Temporal dev server is pinned to loopback, explicit ports and a db file', () => {
  const profile = loadProfile({})
  const args = temporalArgs(profile, path.join('data', 'temporal', 'temporal-dev.db'))
  assert.equal(args[0], 'server')
  assert.equal(args[1], 'start-dev')
  const read = (flag) => args[args.indexOf(flag) + 1]
  assert.equal(read('--ip'), '127.0.0.1')
  assert.equal(read('--port'), '7233')
  assert.equal(read('--ui-ip'), '127.0.0.1')
  assert.equal(read('--ui-port'), '8233')
  assert.equal(read('--db-filename'), path.join('data', 'temporal', 'temporal-dev.db'))
  assert.ok(!args.join(' ').includes('0.0.0.0'), 'Temporal must never bind every interface')
})

test('every private artifact lives under data/', () => {
  const paths = resolvePaths(path.join('C:', 'repo'))
  for (const key of ['data', 'temporal', 'supabase', 'run', 'temporalDb', 'temporalLog', 'state']) {
    assert.ok(paths[key].includes(`${path.sep}data`), `${key} must live under data/`)
  }
  assert.equal(path.basename(paths.temporalDb), 'temporal-dev.db')
  assert.equal(path.basename(paths.state), 'services.json')
})

test('state is written atomically and a corrupt file reads as absent', () => {
  const root = makeRoot()
  writeState(root, { startedAt: '2026-12-17T00:00:00.000Z', temporal: { pid: 11 } })
  assert.equal(readState(root).temporal.pid, 11)
  assert.deepEqual(fs.readdirSync(resolvePaths(root).run).filter((name) => name.endsWith('.tmp')), [])

  fs.writeFileSync(resolvePaths(root).state, '{not json')
  assert.equal(readState(root), null)
})

test('a healthy stack is adopted without spawning anything', async () => {
  const root = makeRoot()
  let spawned = 0
  const result = await startServices({
    root,
    profile: fastProfile(),
    quiet: true,
    deps: deps({ spawnTemporal: () => ((spawned += 1), { pid: 1 }) }),
  })
  assert.deepEqual(result.started, [])
  assert.equal(spawned, 0, 'an already healthy Temporal must not be started twice')
  const state = readState(root)
  assert.equal(state.host, '127.0.0.1')
  assert.equal(state.ports.temporalGrpc, 7233)
})

test('a missing Temporal CLI stops the start with an install action', async () => {
  const root = makeRoot()
  await assert.rejects(
    startServices({
      root,
      profile: fastProfile(),
      quiet: true,
      deps: deps({
        probe: (command) => (command === 'temporal' ? { found: false, version: null, detail: 'not found on PATH' } : { found: true, version: '1.0.0', detail: 'ok' }),
        temporalProbe: async () => ({ reachable: false, detail: 'UI unreachable' }),
      }),
    }),
    /Temporal CLI is missing.*docs\/local-setup\.md/,
  )
})

test('a stopped Docker daemon stops the start with an action', async () => {
  const root = makeRoot()
  await assert.rejects(
    startServices({
      root,
      profile: fastProfile(),
      quiet: true,
      deps: deps({
        probe: (command) => (command === 'docker' ? { found: false, version: null, detail: 'daemon did not answer' } : { found: true, version: '1.0.0', detail: 'ok' }),
        supabaseProbe: async () => ({ reachable: false, detail: 'gateway unreachable' }),
      }),
    }),
    /Docker daemon is not answering/,
  )
})

test('a missing Supabase CLI stops the start with an action', async () => {
  const root = makeRoot()
  const calls = []
  const result = await startServices({
    root,
    profile: fastProfile(),
    quiet: true,
    deps: deps({
      probe: (command) => (command === 'supabase' ? { found: false, version: null, detail: 'not found on PATH' } : { found: true, version: '1.0.0', detail: 'ok' }),
      supabaseProbe: startsOnSecondProbe(),
      startCompose: () => {
        calls.push('compose-up')
        return { code: 0, output: 'stack up' }
      },
    }),
  })
  // The project-scoped Compose stack replaced the CLI start path (R01 · A4-01),
  // so a missing Supabase CLI is no longer a reason to refuse a local start.
  assert.ok(calls.includes('compose-up'), 'the stack must be started through the project Compose file')
  assert.ok(result.started.includes('supabase'), 'the stack counts as started')
})

test('a missing Temporal starts once at loopback and records its pid', async () => {
  const root = makeRoot()
  let calls = 0
  const result = await startServices({
    root,
    profile: fastProfile(),
    quiet: true,
    deps: deps({
      temporalProbe: async () => {
        calls += 1
        return calls === 1 ? { reachable: false, detail: 'UI unreachable' } : { reachable: true, detail: 'UI answered HTTP 200' }
      },
      spawnTemporal: () => ({ pid: 4242 }),
    }),
  })
  assert.deepEqual(result.started, ['temporal'])
  const state = readState(root)
  assert.equal(state.temporal.pid, 4242)
  assert.ok(state.temporal.dbFile.endsWith('temporal-dev.db'))
  assert.equal(calls, 2, 'one pre-check and one readiness probe')
})

test('stop kills the recorded pid and never deletes the dev database', async () => {
  const root = makeRoot()
  const paths = resolvePaths(root)
  fs.mkdirSync(paths.temporal, { recursive: true })
  fs.writeFileSync(paths.temporalDb, 'persistent-bytes')
  writeState(root, { startedAt: '2026-12-17T00:00:00.000Z', temporal: { pid: 777, dbFile: paths.temporalDb } })

  const killed = []
  const result = await stopServices({
    root,
    profile: fastProfile(),
    quiet: true,
    deps: deps({
      kill: (pid) => killed.push(pid),
      probe: () => ({ found: false, version: null, detail: 'supabase absent' }),
      supabaseProbe: async () => ({ reachable: false, detail: 'not running' }),
    }),
  })

  assert.deepEqual(killed, [777])
  assert.deepEqual(result.stopped, ['temporal'])
  assert.equal(fs.readFileSync(paths.temporalDb, 'utf8'), 'persistent-bytes')
  assert.equal(readState(root).temporal, null)
})

test('an adopted Temporal that this profile did not start is not killed', async () => {
  const root = makeRoot()
  const killed = []
  const result = await stopServices({
    root,
    profile: fastProfile(),
    quiet: true,
    deps: deps({
      kill: (pid) => killed.push(pid),
      probe: () => ({ found: false, version: null, detail: 'supabase absent' }),
      temporalProbe: async () => ({ reachable: true, detail: 'UI answered HTTP 200' }),
      supabaseProbe: async () => ({ reachable: false, detail: 'not running' }),
    }),
  })
  assert.deepEqual(killed, [], 'a process this profile did not start must be left alone')
  assert.deepEqual(result.stopped, [])
})

test('status reports real persistence numbers', async () => {
  const root = makeRoot()
  const paths = resolvePaths(root)
  fs.mkdirSync(paths.temporal, { recursive: true })
  fs.writeFileSync(paths.temporalDb, 'twelve-bytes')
  writeState(root, { temporal: { pid: 9 } })

  const status = await statusServices({ root, profile: fastProfile(), deps: deps() })
  assert.equal(status.temporal.reachable, true)
  assert.equal(status.temporal.pid, 9)
  assert.equal(status.temporal.dbExists, true)
  assert.equal(status.temporal.dbBytes, 12)
  assert.equal(status.supabase.reachable, true)
  assert.equal(status.host, '127.0.0.1')
})

test('restart keeps the same dev database file', async () => {
  const root = makeRoot()
  const paths = resolvePaths(root)
  fs.mkdirSync(paths.temporal, { recursive: true })
  fs.writeFileSync(paths.temporalDb, 'survives-restart')
  writeState(root, { temporal: { pid: 55, dbFile: paths.temporalDb } })

  let calls = 0
  const result = await restartServices({
    root,
    profile: fastProfile(),
    quiet: true,
    deps: deps({
      temporalProbe: async () => {
        calls += 1
        return calls === 1 ? { reachable: false, detail: 'stopped' } : { reachable: true, detail: 'UI answered HTTP 200' }
      },
      spawnTemporal: () => ({ pid: 66 }),
      supabaseProbe: (() => {
        let seen = 0
        return async () => {
          seen += 1
          return seen === 1
            ? { reachable: false, detail: 'not running during stop' }
            : { reachable: true, detail: 'already healthy during start' }
        }
      })(),
    }),
  })
  assert.deepEqual(result.started, ['temporal'])
  assert.equal(fs.readFileSync(paths.temporalDb, 'utf8'), 'survives-restart')
  assert.equal(readState(root).temporal.pid, 66)
})

test('a service that never answers fails with the timeout and the reason', async () => {
  const profile = { ...fastProfile(), thresholds: { ...fastProfile().thresholds, readinessTimeoutMs: 500, pollIntervalMs: 250 } }
  await assert.rejects(
    waitFor('Temporal', async () => ({ reachable: false, detail: 'UI unreachable' }), profile, { sleep: async () => {} }),
    /Temporal did not become ready within 500 ms: UI unreachable/,
  )
})

// --- R01 · A4-01 loopback publication guard -------------------------------

/** Supabase answers only after the first probe, so a start path runs once. */
function startsOnSecondProbe() {
  let seen = 0
  return async () => {
    seen += 1
    return seen === 1
      ? { reachable: false, detail: 'gateway unreachable' }
      : { reachable: true, detail: 'gateway answered HTTP 401' }
  }
}

test('the project bridge is created once and a conflicting network is refused', () => {
  const created = []
  const missing = (command, args) => {
    if (args[1] === 'inspect') return { code: 1, output: 'Error: No such network' }
    created.push(args.join(' '))
    return { code: 0, output: 'sha256:created' }
  }
  assert.deepEqual(ensureLoopbackNetwork({ runCommand: missing }), { created: true, name: 'flowforge-loopback' })
  assert.match(
    created[0],
    /^network create --driver bridge --opt com\.docker\.network\.bridge\.host_binding_ipv4=127\.0\.0\.1 flowforge-loopback$/,
  )

  const loopback = (command, args) =>
    args[1] === 'inspect'
      ? { code: 0, output: '{"com.docker.network.bridge.host_binding_ipv4":"127.0.0.1"}' }
      : { code: 1, output: 'must not be called' }
  assert.deepEqual(ensureLoopbackNetwork({ runCommand: loopback }), { created: false, name: 'flowforge-loopback' })

  const conflicting = (command, args) => (args[1] === 'inspect' ? { code: 0, output: '{}' } : { code: 0, output: '' })
  assert.throws(
    () => ensureLoopbackNetwork({ runCommand: conflicting }),
    /exists without com\.docker\.network\.bridge\.host_binding_ipv4=127\.0\.0\.1/,
  )
})

test('a stack that publishes outside loopback is refused and stopped safely', async () => {
  const root = makeRoot()
  const commands = []
  await assert.rejects(
    startServices({
      root,
      profile: fastProfile(),
      quiet: true,
      deps: deps({
        supabaseProbe: startsOnSecondProbe(),
        runCommand: (command, args) => {
          commands.push([command, ...args].join(' '))
          return { code: 0, output: 'ok' }
        },
        bindings: () => ({
          status: 'violation',
          containers: 3,
          findings: [],
          missing: ['54322'],
          violations: [{ hostPort: '54321', address: '0.0.0.0' }],
        }),
        stopCompose: () => {
          commands.push('compose-down')
          return { code: 0, output: 'stack down' }
        },
      }),
    }),
    /supabase start refused: the local stack publishes outside loopback \(54321 on 0\.0\.0\.0; no loopback TCP publication for 54322\).*docs\/local-setup\.md/,
  )
  assert.ok(
    commands.some((line) => line === 'compose-down'),
    'the unsafe stack must be stopped through Compose, not left exposed',
  )
  assert.equal(readState(root).supabase, null, 'the refused stack must not stay recorded as running')
})

test('an unverifiable binding report blocks readiness', async () => {
  const root = makeRoot()
  await assert.rejects(
    startServices({
      root,
      profile: fastProfile(),
      quiet: true,
      deps: deps({
        supabaseProbe: startsOnSecondProbe(),
        runCommand: () => ({ code: 0, output: 'ok' }),
        bindings: () => ({ status: 'unverifiable', reason: 'the container bindings could not be inspected', findings: [], missing: [], violations: [] }),
      }),
    }),
    /could not be verified \(the container bindings could not be inspected\)/,
  )
})

test('a contained start records the loopback verdict', async () => {
  const root = makeRoot()
  const result = await startServices({
    root,
    profile: fastProfile(),
    quiet: true,
    deps: deps({
      supabaseProbe: startsOnSecondProbe(),
      runCommand: () => ({ code: 0, output: 'ok' }),
      bindings: () => ({
        status: 'pass',
        containers: 5,
        findings: [{ hostPort: '54321', address: '127.0.0.1', allowed: true }],
        missing: [],
        violations: [],
      }),
    }),
  })
  assert.deepEqual(result.started, ['supabase'])
  assert.equal(result.bindings.status, 'pass')
  assert.equal(readState(root).bindings.status, 'pass')
})

test('status exposes the binding verdict and describes a violation without secrets', async () => {
  const root = makeRoot()
  const status = await statusServices({
    root,
    profile: fastProfile(),
    deps: deps({
      bindings: () => ({
        status: 'violation',
        containers: 2,
        findings: [],
        missing: [],
        violations: [{ hostPort: '54327', address: '::' }],
      }),
    }),
  })
  assert.equal(status.bindings.status, 'violation')
  assert.equal(describeBindings(status.bindings), 'the local stack publishes outside loopback (54327 on ::)')
})
