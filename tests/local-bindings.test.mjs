/**
 * Loopback publication policy checks (R01 · A4-01).
 *
 * These prove the evaluator and the live reader with synthetic inventories, so no
 * test needs Docker. The live proof is the registered R01 command that inspects
 * the real project containers.
 */
import assert from 'node:assert/strict'
import test from 'node:test'
import {
  LOOPBACK_HOSTS,
  WILDCARD_HOSTS,
  evaluatePublications,
  inspectProjectPublications,
  parseInventory,
  projectFilter,
} from '../scripts/local/bindings.mjs'

const mapping = (HostIp, HostPort = '54321') => ({ HostIp, HostPort })
const item = (...rows) => ({ name: 'supabase_kong_FlowForge', running: true, mode: 'bridge', ports: { '8000/tcp': rows, '9000/tcp': null } })
const local = item(mapping('127.0.0.1'), mapping('::1'))
const check = (...inventory) => evaluatePublications(inventory, ['54321'])

test('both canonical loopback families are accepted', () => {
  assert.equal(check(local).passed, true)
  assert.equal(check(local).findings.length, 2)
  assert.deepEqual([...LOOPBACK_HOSTS].sort(), ['127.0.0.1', '::1'])
})

test('any wildcard, empty or unknown address fails, including a second entry', () => {
  for (const ip of ['0.0.0.0', '::', '', '10.0.0.1', 'localhost', undefined, '127.0.0.1.evil.test', '127.0.1.1']) {
    assert.equal(check(item(mapping('127.0.0.1'), mapping(ip))).passed, false, `${ip} must not pass`)
  }
  assert.deepEqual([...WILDCARD_HOSTS], ['0.0.0.0', '::', '[::]'], 'every wildcard form stays a violation')
})

test('another container cannot hide an unsafe publication', () => {
  assert.equal(check(local, item(mapping('::', '54327'))).passed, false)
})

test('the five audited wildcard bindings fail as one bad fixture', () => {
  const ports = ['54321', '54322', '54323', '54324', '54327']
  const report = evaluatePublications(ports.map((port) => item(mapping('0.0.0.0', port))), ports)
  assert.equal(report.passed, false)
  assert.equal(report.findings.length, 5)
  assert.equal(report.violations.length, 5)
  assert.deepEqual(report.missing, ports)
  assert.ok(report.violations.every((row) => row.address === '0.0.0.0'))
})

test('a missing expected TCP port cannot pass through UDP or absence', () => {
  const udp = { ...local, ports: { '8000/udp': [mapping('127.0.0.1')] } }
  assert.deepEqual(check(udp).missing, ['54321'])
  assert.equal(evaluatePublications([local], ['54321', '54322']).passed, false)
  assert.equal(check({ ...local, ports: {} }).passed, false)
})

test('an ambiguous or incomplete inventory fails closed', () => {
  assert.throws(() => check())
  for (const bad of [
    item(),
    item(mapping('::1', '0')),
    { ...local, running: false },
    { ...local, mode: 'host' },
    { ...local, mode: 'none' },
    { ...local, ports: null },
    { ...local, mode: 'container:other' },
  ]) {
    assert.throws(() => check(bad))
  }
  assert.throws(() => evaluatePublications([local], []))
  assert.throws(() => evaluatePublications([local], ['54321', '54321']))
})

test('the project filter names exactly one Supabase project', () => {
  assert.equal(projectFilter('FlowForge'), 'label=com.supabase.cli.project=FlowForge')
  for (const bad of ['', 'a b', '../etc', 'x'.repeat(65), null]) {
    assert.throws(() => projectFilter(bad))
  }
})

test('a short or malformed inspect answer is refused', () => {
  assert.throws(() => parseInventory(['{}'], 2), /Missing container output/)
  assert.throws(() => parseInventory(['not json'], 1))
})

// --- live reader with an injected Docker CLI ------------------------------

const ENDPOINT = 'npipe:////./pipe/dockerDesktopLinuxEngine'
const ID = 'a'.repeat(12)
const row = (ports, extra = {}) =>
  JSON.stringify({ name: '/supabase_kong_FlowForge', running: true, mode: 'supabase_network_FlowForge', ports, ...extra })

function fakeDocker(options = {}) {
  const calls = []
  const run = (args) => {
    calls.push(args.join(' '))
    if (args[0] === 'context') return { status: 0, stdout: ENDPOINT }
    if (args.includes('ps')) return { status: options.psStatus ?? 0, stdout: options.ids ?? ID }
    if (args.includes('inspect')) return { status: options.inspectStatus ?? 0, stdout: options.rows ?? row({ '8000/tcp': [{ HostIp: '127.0.0.1', HostPort: '54321' }] }) }
    return { status: 1, stdout: '' }
  }
  return { run, calls }
}

test('the live reader passes only a loopback-only publication', () => {
  const docker = fakeDocker()
  const report = inspectProjectPublications({
    projectId: 'FlowForge',
    expectedPorts: ['54321'],
    endpoint: ENDPOINT,
    runDocker: docker.run,
  })
  assert.equal(report.status, 'pass')
  assert.equal(report.findings.length, 1)
  assert.ok(docker.calls.some((line) => line.includes('--filter label=com.supabase.cli.project=FlowForge')))
})

test('the live reader reports a wildcard publication as a violation', () => {
  const docker = fakeDocker({
    rows: row({ '8000/tcp': [{ HostIp: '0.0.0.0', HostPort: '54321' }, { HostIp: '::', HostPort: '54321' }] }),
  })
  const report = inspectProjectPublications({
    projectId: 'FlowForge',
    expectedPorts: ['54321'],
    endpoint: ENDPOINT,
    runDocker: docker.run,
  })
  assert.equal(report.status, 'violation')
  assert.equal(report.violations.length, 2)
  assert.deepEqual(report.missing, ['54321'])
})

test('the live reader is unverifiable when inspection is incomplete', () => {
  const base = { projectId: 'FlowForge', expectedPorts: ['54321'], endpoint: ENDPOINT }
  for (const options of [
    { ids: '' },
    { ids: 'not-a-container-id' },
    { ids: `${ID}\n${ID}` },
    { psStatus: 1 },
    { inspectStatus: 1 },
    { rows: 'not json' },
    { rows: row({ '8000/tcp': [{ HostIp: '0.0.0.0' }] }) },
    { rows: JSON.stringify({ name: 'x', running: false, mode: 'bridge', ports: {} }) },
  ]) {
    const docker = fakeDocker(options)
    const report = inspectProjectPublications({ ...base, runDocker: docker.run })
    assert.equal(report.status, 'unverifiable', JSON.stringify(options))
    assert.ok(report.reason)
  }
})

test('the live reader refuses a non-local Docker endpoint', () => {
  for (const endpoint of ['tcp://10.0.0.5:2375', 'ssh://user@host', 'npipe:////./pipe/../escape']) {
    const docker = fakeDocker()
    const report = inspectProjectPublications({
      projectId: 'FlowForge',
      expectedPorts: ['54321'],
      endpoint,
      runDocker: docker.run,
    })
    assert.equal(report.status, 'unverifiable')
    assert.match(report.reason, /local Docker socket or Windows named pipe/)
  }
  // No explicit endpoint means "read the live Docker context", not "trust anything".
  const docker = fakeDocker()
  const context = inspectProjectPublications({
    projectId: 'FlowForge',
    expectedPorts: ['54321'],
    endpoint: '',
    runDocker: docker.run,
  })
  assert.equal(context.status, 'pass')
  assert.ok(docker.calls.some((line) => line.startsWith('context inspect')))
})
