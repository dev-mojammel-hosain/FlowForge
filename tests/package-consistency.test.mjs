/**
 * Workspace package consistency for B01.
 *
 * The root manifest, the four workspace manifests, the lockfile and the strict
 * TypeScript config must agree. A green run here means npm can resolve the
 * graph and later batches inherit one strict type baseline.
 */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const json = (...parts) => JSON.parse(fs.readFileSync(path.join(root, ...parts), 'utf8'))

const WORKSPACES = {
  'apps/web': '@flowforge/web',
  'services/api': '@flowforge/api',
  workers: '@flowforge/workers',
  'packages/contracts': '@flowforge/contracts',
}

const rootManifest = json('package.json')

test('root manifest is private and pins Node 24 with npm 11', () => {
  assert.equal(rootManifest.private, true)
  assert.equal(rootManifest.type, 'module')
  assert.match(rootManifest.engines.node, /^>=24\.0\.0 <25\.0\.0$/)
  assert.match(rootManifest.engines.npm, /^>=11\.0\.0 <12\.0\.0$/)
})

test('root manifest lists exactly the declared workspaces', () => {
  assert.deepEqual([...rootManifest.workspaces].sort(), Object.keys(WORKSPACES).sort())
})

test('every workspace manifest is private with a matching scoped name', () => {
  const seen = new Set()
  for (const [dir, expected] of Object.entries(WORKSPACES)) {
    const manifest = json(dir, 'package.json')
    assert.equal(manifest.name, expected, `${dir} must be named ${expected}`)
    assert.equal(manifest.private, true, `${dir} must be private`)
    assert.equal(manifest.type, 'module', `${dir} must stay ESM`)
    assert.ok(!seen.has(manifest.name), `duplicate workspace name ${manifest.name}`)
    seen.add(manifest.name)
    assert.ok(fs.existsSync(path.join(root, dir, 'src', 'index.ts')), `${dir} needs a typed entry point`)
  }
})

test('npm scripts stay shell-agnostic for Windows and WSL2', () => {
  for (const [name, command] of Object.entries(rootManifest.scripts)) {
    assert.equal(typeof command, 'string', `script ${name} must be a string`)
    assert.doesNotMatch(command, /&&|\|\||[<>]|\$\(/, `script ${name} must not need a POSIX shell`)
  }
  assert.equal(rootManifest.scripts.verify, 'node scripts/verify.mjs')
  assert.equal(rootManifest.scripts.check, 'node scripts/verify.mjs --check')
})

test('lockfile records every workspace and an exact TypeScript pin', () => {
  const lock = json('package-lock.json')
  assert.ok(lock.lockfileVersion >= 3, 'lockfileVersion must be 3 or newer')
  for (const [dir, name] of Object.entries(WORKSPACES)) {
    const entry = lock.packages[`node_modules/${name}`]
    assert.ok(entry, `lockfile must link ${name}`)
    assert.equal(entry.resolved, dir.replaceAll('\\', '/'))
  }
  const pinned = rootManifest.devDependencies.typescript
  assert.match(pinned, /^\d+\.\d+\.\d+$/, 'TypeScript must be pinned exactly')
  assert.equal(lock.packages['node_modules/typescript'].version, pinned)
})

test('shared TypeScript config stays strict', () => {
  const base = json('tsconfig.base.json')
  assert.equal(base.compilerOptions.strict, true)
  assert.equal(base.compilerOptions.module, 'NodeNext')
  assert.equal(base.compilerOptions.moduleResolution, 'NodeNext')
  assert.equal(base.compilerOptions.noEmit, true)
  assert.equal(base.compilerOptions.forceConsistentCasingInFileNames, true)

  const project = json('tsconfig.json')
  const include = project.include.join(' ')
  for (const dir of Object.keys(WORKSPACES)) {
    const top = dir.split('/')[0]
    const glob = top === 'workers' ? 'workers/src/**/*.ts' : `${top}/*/src/**/*.ts`
    assert.ok(include.includes(glob), `root tsconfig must include ${glob}`)
  }
})
