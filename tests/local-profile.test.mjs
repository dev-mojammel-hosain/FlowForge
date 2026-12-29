/**
 * Local profile invariants for B02.
 *
 * These lock the parts a mistake could silently break: loopback-only hosts,
 * distinct explicit ports, private data directories, a secret-free environment
 * sample and setup docs that cover every core tool. They read the real files, so
 * they fail if the profile and the documentation drift apart.
 */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { DATA_DIRS, LOOPBACK, loadProfile, portEntries, toolsByGroup } from '../scripts/local/profile.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const read = (...parts) => fs.readFileSync(path.join(root, ...parts), 'utf8')

test('every declared service binds loopback and every port is distinct', () => {
  const profile = loadProfile({})
  const entries = portEntries(profile)
  assert.ok(entries.length >= 10, 'the profile must declare the whole local stack')
  for (const entry of entries) {
    assert.equal(entry.host, LOOPBACK, `${entry.key} must bind loopback only`)
    assert.ok(entry.port >= 1024 && entry.port <= 65535, `${entry.key} needs a real port`)
  }
  const ports = entries.map((entry) => entry.port)
  assert.equal(new Set(ports).size, ports.length, 'declared ports must not collide')
  assert.equal(profile.host, LOOPBACK)
})

test('overrides move a port but can never move the host', () => {
  const profile = loadProfile({ FFLOCAL_PORT_WEB: '3100', FFLOCAL_PORT_TEMPORAL_UI: '8333' })
  assert.equal(profile.ports.web, 3100)
  assert.equal(profile.ports.temporalUi, 8333)
  assert.equal(profile.host, '127.0.0.1')
  assert.equal(profile.optionalModelUrl, 'http://127.0.0.1:11434')
  assert.equal(profile.supabaseApiUrl, 'http://127.0.0.1:54321')
})

test('an invalid or duplicated override is refused', () => {
  assert.throws(() => loadProfile({ FFLOCAL_PORT_WEB: '80' }), /between 1024 and 65535/)
  assert.throws(() => loadProfile({ FFLOCAL_PORT_WEB: 'not-a-port' }), /between 1024 and 65535/)
  assert.throws(() => loadProfile({ FFLOCAL_PORT_WEB: '7233' }), /distinct/)
})

test('core tools are exactly the ones B02 needs and deferred tools name their batch', () => {
  const coreTools = toolsByGroup('core')
  const core = coreTools.map((tool) => tool.id).sort()
  assert.deepEqual(core, ['docker', 'python', 'supabase', 'temporal'])
  for (const tool of [...toolsByGroup('media'), ...toolsByGroup('inference')]) {
    assert.match(tool.neededBy, /^B\d\d$/, `${tool.id} must name the batch that needs it`)
    assert.ok(tool.install.length > 20, `${tool.id} needs an actionable install line`)
  }
  for (const tool of coreTools) {
    assert.ok(tool.install.length > 20, `${tool.id} needs an actionable install line`)
    assert.ok(tool.command.length > 0 && tool.versionArgs.length > 0)
  }
})

test('private data directories stay under data/ and are ignored by Git', () => {
  for (const dir of Object.values(DATA_DIRS)) {
    assert.ok(dir === 'data' || dir.startsWith('data/'), `${dir} must stay inside data/`)
  }
  const ignore = read('.gitignore')
  assert.match(ignore, /^data\/$/m, 'local service data must never be committed')
  assert.doesNotMatch(ignore, /^!data\//m)
  assert.match(ignore, /^\*\.tmp$/m, 'atomic-write scratch files must stay ignored')
})

test('the environment sample documents every overridable port and holds no secret', () => {
  const sample = read('.env.example')
  const expected = [
    'FFLOCAL_PORT_WEB',
    'FFLOCAL_PORT_API',
    'FFLOCAL_PORT_SUPABASE_API',
    'FFLOCAL_PORT_SUPABASE_DB',
    'FFLOCAL_PORT_SUPABASE_STUDIO',
    'FFLOCAL_PORT_SUPABASE_INBUCKET',
    'FFLOCAL_PORT_SUPABASE_SHADOW_DB',
    'FFLOCAL_PORT_TEMPORAL_GRPC',
    'FFLOCAL_PORT_TEMPORAL_UI',
    'FFLOCAL_PORT_OPTIONAL_MODEL',
  ]
  for (const key of expected) {
    assert.match(sample, new RegExp(`^${key}=\\d+$`, 'm'), `${key} must have a concrete sample value`)
  }
  assert.doesNotMatch(sample, /eyJ/, 'no JWT may appear in the sample')
  assert.doesNotMatch(sample, /service_role\s*[:=]/i, 'no service-role key may appear in the sample')
  assert.match(sample, /127\.0\.0\.1|loopback/i, 'the sample must state the loopback rule')
})

test('setup docs cover every core tool, the ports and the never-reset rule', () => {
  const docs = read('docs', 'local-setup.md')
  for (const needle of ['Docker Desktop', 'Supabase CLI', 'Temporal CLI', 'Python', 'FFmpeg', '127.0.0.1', 'supabase db reset', 'data/']) {
    assert.ok(docs.includes(needle), `docs must mention ${needle}`)
  }
  assert.match(docs, /25 GB/, 'docs must state the measured disk requirement')
  assert.match(docs, /npm run doctor/)
  assert.match(docs, /npm run services:start/)
})
