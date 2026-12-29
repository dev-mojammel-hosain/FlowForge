/**
 * Real detection-helper checks for B02.
 *
 * These use the actual Node binary, the actual loopback stack and the actual
 * workspace volume, so they prove the helpers read the host rather than a
 * fixture. Nothing here starts Docker, Supabase, Temporal or a model.
 */
import assert from 'node:assert/strict'
import net from 'node:net'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import {
  checkPortFree,
  compareVersions,
  diskFree,
  extractVersion,
  fetchStatus,
  probeCommand,
} from '../scripts/local/detect.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

test('extractVersion reads the first dotted version from real tool output', () => {
  assert.equal(extractVersion('Docker version 27.3.1, build ce12230'), '27.3.1')
  assert.equal(extractVersion('2.54.11'), '2.54.11')
  assert.equal(extractVersion('temporal version 1.25.2 (server 1.25.2)'), '1.25.2')
  assert.equal(extractVersion('Python 3.14.4'), '3.14.4')
  assert.equal(extractVersion('ffmpeg version 7.1-full_build'), '7.1')
  assert.equal(extractVersion('no digits here'), null)
})

test('compareVersions orders dotted versions without string sorting', () => {
  assert.equal(compareVersions('24.21.0', '24.0.0'), 1)
  assert.equal(compareVersions('2.9.0', '2.10.0'), -1)
  assert.equal(compareVersions('1.0', '1.0.0'), 0)
  assert.equal(compareVersions('3.14.4', '3.11.0'), 1)
})

test('probeCommand finds the running Node binary and reports its version', () => {
  const probe = probeCommand(process.execPath, ['--version'])
  assert.equal(probe.found, true)
  assert.match(probe.version, /^24\./)
})

test('probeCommand reports an absent tool instead of throwing', () => {
  const probe = probeCommand('flowforge-tool-that-does-not-exist')
  assert.equal(probe.found, false)
  assert.equal(probe.version, null)
  assert.ok(probe.detail.length > 0)
})

test('checkPortFree sees a real held port and a real free port', async () => {
  const server = net.createServer()
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen({ host: '127.0.0.1', port: 0 }, resolve)
  })
  const address = server.address()
  assert.equal(typeof address, 'object')

  const busy = await checkPortFree('127.0.0.1', address.port)
  assert.equal(busy.free, false)
  assert.equal(busy.reason, 'already in use')

  await new Promise((resolve) => server.close(resolve))
  const free = await checkPortFree('127.0.0.1', address.port)
  assert.equal(free.free, true)
})

test('diskFree measures the real workspace volume', () => {
  const disk = diskFree(root)
  assert.equal(disk.measured, true)
  assert.ok(disk.freeBytes > 0)
  assert.ok(disk.totalBytes >= disk.freeBytes)
})

test('fetchStatus reports a closed loopback port without throwing', async () => {
  const server = net.createServer()
  await new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen({ host: '127.0.0.1', port: 0 }, resolve)
  })
  const port = server.address().port
  await new Promise((resolve) => server.close(resolve))

  const result = await fetchStatus(`http://127.0.0.1:${port}/`, 1000)
  assert.equal(result.reachable, false)
  assert.equal(result.status, null)
  assert.ok(result.reason)
})
