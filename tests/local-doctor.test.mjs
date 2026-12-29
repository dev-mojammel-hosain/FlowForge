/**
 * Doctor behaviour checks for B02.
 *
 * Every host probe is injected, so each required message is proved without
 * touching the real machine: a missing core tool, a stopped Docker daemon, a
 * busy port, an unavailable optional model, low or unmeasured disk and an
 * outdated tool. The doctor must stay read-only and never turn a defer into a
 * failure.
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import { loadProfile } from '../scripts/local/profile.mjs'
import { runDoctor } from '../scripts/local/doctor.mjs'

const GB = 1024 ** 3
const presentAll = {
  docker: '27.3.1',
  supabase: '2.54.11',
  temporal: '1.25.2',
  python: '3.14.4',
  npm: '11.19.0',
  ffmpeg: '7.1.0',
}

function probeFrom(present) {
  return (command) =>
    present[command]
      ? { found: true, version: present[command], detail: `${command} ${present[command]}` }
      : { found: false, version: null, detail: 'not found on PATH' }
}

function doctor(overrides = {}) {
  const docker = overrides.docker ?? { found: true, reachable: true, version: '27.3.1', detail: 'daemon answers' }
  return runDoctor({
    root: process.cwd(),
    profile: loadProfile({}),
    probe: probeFrom(overrides.present ?? presentAll),
    docker: () => docker,
    portFree: overrides.portFree ?? (async () => ({ free: true, reason: 'bindable' })),
    disk: overrides.disk ?? (() => ({ measured: true, freeBytes: 100 * GB, totalBytes: 400 * GB })),
    fetchStatus: overrides.fetchStatus ?? (async () => ({ reachable: false, status: null, reason: 'ECONNREFUSED' })),
    supabaseStack: overrides.supabaseStack ?? (async () => ({ reachable: true, detail: 'gateway answered HTTP 401' })),
    nodeVersion: overrides.nodeVersion ?? '24.21.0',
    publications:
      overrides.publications ??
      (() => ({
        status: 'pass',
        containers: 5,
        findings: [{ hostPort: '54321', address: '127.0.0.1', allowed: true }],
        missing: [],
        violations: [],
      })),
  })
}

const byId = (report, id) => report.checks.find((check) => check.id === id)

test('a publication outside loopback fails the preflight with real addresses', async () => {
  const report = await doctor({
    publications: () => ({
      status: 'violation',
      containers: 2,
      findings: [],
      missing: ['54322'],
      violations: [
        { hostPort: '54321', address: '0.0.0.0' },
        { hostPort: '54321', address: '::' },
      ],
    }),
  })
  const bindings = byId(report, 'bindings')
  assert.equal(bindings.status, 'fail')
  assert.equal(bindings.group, 'core')
  assert.match(bindings.detail, /54321 on 0\.0\.0\.0; 54321 on ::/)
  assert.match(bindings.detail, /no loopback TCP publication for 54322/)
  assert.match(bindings.action, /docs\/local-setup\.md/)
  assert.equal(report.ok, false)
})

test('an idle stack defers the binding row instead of claiming it passed', async () => {
  const report = await doctor({
    publications: () => ({ status: 'unverifiable', reason: 'the local stack is not running', findings: [], missing: [], violations: [] }),
  })
  assert.equal(byId(report, 'bindings').status, 'defer')
})

test('an incomplete inspection fails rather than passing quietly', async () => {
  const report = await doctor({
    publications: () => ({ status: 'unverifiable', reason: 'the container bindings could not be inspected', findings: [], missing: [], violations: [] }),
  })
  assert.equal(byId(report, 'bindings').status, 'fail')
})

test('a complete host passes and keeps deferred tools out of the failure count', async () => {
  const report = await doctor()
  assert.equal(report.ok, true)
  assert.equal(report.counts.fail, 0)
  assert.equal(byId(report, 'docker').status, 'pass')
  assert.equal(byId(report, 'node').status, 'pass')
  assert.equal(byId(report, 'ports').status, 'pass')
  assert.equal(byId(report, 'postgres').status, 'pass')
  assert.equal(byId(report, 'optionalModel').status, 'defer')
  assert.equal(report.disk.measured, true)
  assert.equal(report.disk.freeBytes, 100 * GB)
})

test('missing core tools fail with an install action for each', async () => {
  const report = await doctor({
    present: { npm: '11.19.0', python: '3.14.4' },
    docker: { found: false, reachable: false, version: null, detail: 'not found on PATH' },
  })
  assert.equal(report.ok, false)
  for (const id of ['docker', 'supabase', 'temporal', 'postgres']) {
    const check = byId(report, id)
    assert.equal(check.status, 'fail', `${id} must fail when the core tool is missing`)
    assert.ok(check.action && check.action.length > 10, `${id} must carry an action`)
  }
  assert.match(byId(report, 'docker').action, /Install/)
  assert.match(byId(report, 'temporal').action, /releases|scoop/)
})

test('a stopped daemon is reported apart from a missing CLI', async () => {
  const report = await doctor({ docker: { found: true, reachable: false, version: '27.3.1', detail: 'daemon did not answer' } })
  const docker = byId(report, 'docker')
  assert.equal(docker.status, 'fail')
  assert.match(docker.detail, /daemon is not answering/)
  assert.match(docker.action, /Start Docker Desktop/)
  assert.match(byId(report, 'postgres').detail, /daemon is not answering/)
})

test('a busy port is named with the explicit override action', async () => {
  const report = await doctor({ portFree: async () => ({ free: false, reason: 'already in use' }) })
  const ports = byId(report, 'ports')
  assert.equal(ports.status, 'fail')
  assert.match(ports.detail, /already in use/)
  assert.match(ports.action, /FFLOCAL_PORT_/)
  assert.equal(report.ok, false)
})

test('an unavailable optional model only defers and never fails', async () => {
  const missing = await doctor()
  assert.equal(byId(missing, 'optionalModel').status, 'defer')
  assert.equal(missing.ok, true)

  const running = await doctor({ fetchStatus: async () => ({ reachable: true, status: 200 }) })
  assert.equal(byId(running, 'optionalModel').status, 'pass')
})

test('low disk fails and an unmeasured volume warns', async () => {
  const low = await doctor({ disk: () => ({ measured: true, freeBytes: 5 * GB, totalBytes: 100 * GB }) })
  assert.equal(byId(low, 'disk').status, 'fail')
  assert.match(byId(low, 'disk').detail, /5\.0 GB free/)
  assert.equal(low.ok, false)

  const unknown = await doctor({ disk: () => ({ measured: false, freeBytes: null, totalBytes: null, reason: 'ENOSYS' }) })
  assert.equal(byId(unknown, 'disk').status, 'warn')
  assert.equal(unknown.disk.measured, false)
})

test('Node outside the pinned range fails with the exact range', async () => {
  const report = await doctor({ nodeVersion: '22.11.0' })
  const node = byId(report, 'node')
  assert.equal(node.status, 'fail')
  assert.match(node.detail, />=24\.0\.0 <25\.0\.0/)
  assert.equal(report.ok, false)
})

test('an outdated core tool fails and an outdated deferred tool only warns', async () => {
  const report = await doctor({ present: { ...presentAll, python: '3.9.9', ffmpeg: '5.1.0' } })
  const python = byId(report, 'python')
  assert.equal(python.status, 'fail')
  assert.match(python.detail, /older than 3\.11\.0/)
  assert.match(python.action, /3\.11\.0/)
  assert.equal(byId(report, 'ffmpeg').status, 'warn')
})

test('every check carries a real id, detail and known status', async () => {
  const report = await doctor()
  for (const check of report.checks) {
    assert.ok(check.id && check.id.trim(), 'a check needs an id')
    assert.ok(check.detail && check.detail.trim(), `${check.id} needs a detail`)
    assert.ok(['pass', 'warn', 'fail', 'defer'].includes(check.status), `${check.id} has an unknown status`)
    assert.ok(['core', 'media', 'inference'].includes(check.group), `${check.id} has an unknown group`)
  }
  const total = Object.values(report.counts).reduce((sum, value) => sum + value, 0)
  assert.equal(total, report.checks.length)
})
