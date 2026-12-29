import test from 'node:test'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'

import { loadManifest, verifyAssets } from '../scripts/local/offline-assets.mjs'

function sha256(value) {
  return createHash('sha256').update(value).digest('hex')
}

async function fixture(t, assets, files) {
  const base = await mkdtemp(path.join(os.tmpdir(), 'ff-offline-'))
  t.after(() => rm(base, { recursive: true, force: true }))
  for (const [relative, content] of Object.entries(files)) {
    const target = path.join(base, 'data', 'offline', relative)
    await mkdir(path.dirname(target), { recursive: true })
    await writeFile(target, content)
  }
  return { base, manifest: { root: 'data/offline', assets } }
}

test('a pinned asset with an exact digest is ready', async (t) => {
  const { base, manifest } = await fixture(
    t,
    [{ name: 'ffmpeg', path: 'bin/ffmpeg.exe', sha256: sha256('binary'), license: 'LGPL' }],
    { 'bin/ffmpeg.exe': 'binary' },
  )
  const verdict = await verifyAssets({ baseDir: base, manifest })
  assert.equal(verdict.ready, true)
  assert.equal(verdict.results[0].state, 'ok')
})

test('missing and unpinned assets stay unavailable, never trusted', async (t) => {
  const { base, manifest } = await fixture(
    t,
    [
      { name: 'tesseract', path: 'bin/tesseract.exe', sha256: null, license: 'Apache-2.0' },
      { name: 'whisper-cpp', path: 'bin/whisper-cli.exe', sha256: null, license: 'MIT' },
    ],
    { 'bin/tesseract.exe': 'unrecorded' },
  )
  const verdict = await verifyAssets({ baseDir: base, manifest })
  assert.equal(verdict.ready, false)
  assert.deepEqual(
    verdict.results.map((row) => row.state),
    ['unpinned', 'missing'],
  )
  assert.deepEqual(
    verdict.unavailable.map((row) => row.name),
    ['tesseract', 'whisper-cpp'],
  )
})

test('a digest mismatch blocks the profile', async (t) => {
  const { base, manifest } = await fixture(
    t,
    [{ name: 'ollama-model', path: 'models/observation-1.bin', sha256: 'a'.repeat(64), license: 'reviewed' }],
    { 'models/observation-1.bin': 'different bytes' },
  )
  const verdict = await verifyAssets({ baseDir: base, manifest })
  assert.equal(verdict.ready, false)
  assert.equal(verdict.blocking.length, 1)
  assert.equal(verdict.results[0].state, 'mismatch')
})

test('a manifest asset cannot escape the offline root', async (t) => {
  const { base, manifest } = await fixture(
    t,
    [{ name: 'escape', path: '../../secrets.txt', sha256: null, license: 'none' }],
    {},
  )
  await assert.rejects(() => verifyAssets({ baseDir: base, manifest }), /escapes the offline root/)
})

test('the pinned manifest covers the required offline tool and model set', async () => {
  const manifest = await loadManifest()
  const names = manifest.assets.map((asset) => asset.name).sort()
  assert.deepEqual(names, ['embedding-model', 'ffmpeg', 'ollama-model', 'tesseract', 'whisper-cpp'])
  for (const asset of manifest.assets) {
    assert.match(asset.path, /^(bin|models)\//)
    assert.ok(asset.install.length > 20, `${asset.name} needs an install hint`)
    assert.ok(asset.license.length > 0, `${asset.name} needs a licence`)
  }
  const ffmpeg = manifest.assets.find((asset) => asset.name === 'ffmpeg')
  assert.match(ffmpeg.sha256, /^[a-f0-9]{64}$/, 'the provisioned FFmpeg build must stay pinned')
})
