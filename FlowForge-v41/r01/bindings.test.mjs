import { test } from 'node:test'
import assert from 'node:assert/strict'
import { evaluate } from './bindings.mjs'

const mapping = (HostIp, HostPort = '54321') => ({ HostIp, HostPort })
const item = (...rows) => ({ running: true, mode: 'bridge', ports: { '8000/tcp': rows, '9000/tcp': null } })
const local = item(mapping('127.0.0.1'), mapping('::1'))
const check = (...inventory) => evaluate(inventory, ['54321'])

test('both canonical loopback families work', () => {
  assert.equal(check(local).passed, true)
  assert.equal(check(local).findings.length, 2)
})
test('any wildcard or unknown binding fails including secondary entries', () => {
  for (const ip of ['0.0.0.0', '::', '', '10.0.0.1', 'localhost', undefined, '127.0.0.1.evil.test']) {
    assert.equal(check(item(mapping('127.0.0.1'), mapping(ip))).passed, false)
  }
})
test('another container cannot hide an unsafe publication', () => {
  assert.equal(check(local, item(mapping('::', '54327'))).passed, false)
})
test('the five audited wildcard bindings fail', () => {
  const ports = ['54321', '54322', '54323', '54324', '54327']
  const out = evaluate(ports.map(p => item(mapping('0.0.0.0', p))), ports)
  assert.equal(out.passed, false)
  assert.equal(out.findings.length, 5)
  assert.deepEqual(out.missing, ports)
})
test('missing TCP service cannot pass by UDP or absence', () => {
  const udp = { ...local, ports: { '8000/udp': [mapping('127.0.0.1')] } }
  assert.deepEqual(check(udp).missing, ['54321'])
  assert.equal(evaluate([local], ['54321', '54322']).passed, false)
  assert.equal(check({ ...local, ports: {} }).passed, false)
})
test('ambiguous inventory fails closed', () => {
  assert.throws(() => check())
  for (const bad of [item(), item(mapping('::1', '0')), { ...local, running: false },
    { ...local, mode: 'host' }, { ...local, ports: null }, { ...local, mode: 'container:other' }]) {
    assert.throws(() => check(bad))
  }
  assert.throws(() => evaluate([local], []))
})
