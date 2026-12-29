#!/usr/bin/env node
/**
 * Verify the explicit offline asset setup, or report what is missing.
 *
 * Nothing is downloaded: this command only reads the pinned manifest, hashes
 * files that exist and prints the exact install hint for anything absent. A
 * digest mismatch is always a failure, and an unpinned present file is reported
 * so an unrecorded asset cannot silently become trusted.
 *
 *   npm run offline:setup            human-readable report
 *   node scripts/local/offline-assets.mjs --json
 */
import { createHash } from 'node:crypto'
import { readFile, stat } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
export const DEFAULT_MANIFEST = path.join(root, 'services', 'api', 'offline-assets.lock.json')

export async function loadManifest(file = DEFAULT_MANIFEST) {
  const document = JSON.parse(await readFile(file, 'utf8'))
  if (!Array.isArray(document.assets) || document.assets.length === 0) {
    throw new Error('the offline asset manifest has no assets')
  }
  return document
}

async function digestOf(file) {
  return createHash('sha256').update(await readFile(file)).digest('hex')
}

export async function verifyAssets({ baseDir = root, manifest }) {
  const resolvedRoot = path.resolve(baseDir, manifest.root ?? 'data/offline')
  const results = []
  for (const asset of manifest.assets) {
    if (typeof asset?.name !== 'string' || typeof asset?.path !== 'string') {
      throw new Error('each manifest asset needs a name and a path')
    }
    const file = path.resolve(resolvedRoot, asset.path)
    if (!file.startsWith(resolvedRoot + path.sep)) {
      throw new Error(`asset ${asset.name} escapes the offline root`)
    }
    const status = await stat(file).then(
      (value) => (value.isFile() ? 'present' : 'missing'),
      () => 'missing',
    )
    if (status === 'missing') {
      results.push({ ...asset, file, state: 'missing' })
      continue
    }
    if (typeof asset.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(asset.sha256)) {
      results.push({ ...asset, file, state: 'unpinned' })
      continue
    }
    const actual = await digestOf(file)
    results.push({ ...asset, file, actual, state: actual === asset.sha256 ? 'ok' : 'mismatch' })
  }
  const blocking = results.filter((row) => row.state === 'mismatch')
  const unavailable = results.filter((row) => row.state === 'missing' || row.state === 'unpinned')
  return { root: resolvedRoot, results, blocking, unavailable, ready: blocking.length === 0 && unavailable.length === 0 }
}

function report(verdict) {
  for (const row of verdict.results) {
    const detail = row.state === 'ok' ? row.sha256 : row.state === 'mismatch' ? `expected ${row.sha256}, got ${row.actual}` : row.state
    console.log(`${row.state.padEnd(9)} ${row.name}: ${detail}`)
    if (row.state !== 'ok') console.log(`          ${row.install}`)
  }
  if (verdict.ready) console.log('offline assets: ready')
  else {
    console.log(`offline assets: ${verdict.unavailable.length} unavailable, ${verdict.blocking.length} mismatch`)
    if (verdict.blocking.length > 0) process.exitCode = 1
  }
}

async function main() {
  const manifest = await loadManifest()
  const verdict = await verifyAssets({ baseDir: root, manifest })
  if (process.argv.includes('--json')) console.log(JSON.stringify(verdict, null, 2))
  else report(verdict)
  if (verdict.blocking.length > 0) process.exitCode = 1
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  await main()
}
