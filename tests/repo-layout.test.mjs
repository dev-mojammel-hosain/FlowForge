/**
 * Repository layout checks for B01.
 *
 * These assert durable invariants of the workspace skeleton: the directories
 * and root files every later batch depends on, ignore rules that keep secrets
 * and raw evidence out of Git while keeping the ledger in, and the documented
 * verification commands.
 */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'
import { parseRow, readLedger } from '../scripts/lib/ledger.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const at = (...parts) => path.join(root, ...parts)
const read = (...parts) => fs.readFileSync(at(...parts), 'utf8')

test('required workspace directories exist', () => {
  const dirs = [
    'apps/web',
    'services/api',
    'workers',
    'packages/contracts',
    'tests',
    'scripts',
    'scripts/lib',
    'scripts/checks',
    'evidence',
    '.flowforge',
  ]
  for (const dir of dirs) {
    assert.ok(fs.statSync(at(dir)).isDirectory(), `${dir} must be a directory`)
  }
})

test('required root files exist and are regular files', () => {
  const files = [
    'package.json',
    'package-lock.json',
    '.editorconfig',
    '.gitignore',
    'README.md',
    'FLOWFORGE.md',
    'tsconfig.base.json',
    'tsconfig.json',
    '.flowforge/batch.mjs',
    'scripts/verify.mjs',
    'scripts/add-check.mjs',
    'scripts/checks/registry.json',
    'evidence/README.md',
  ]
  for (const file of files) {
    const stat = fs.lstatSync(at(file))
    assert.ok(stat.isFile(), `${file} must be a regular file`)
    assert.ok(!stat.isSymbolicLink(), `${file} must not be a symlink`)
  }
})

test('ledger and controller stay readable targets, not ignored', () => {
  const ignore = read('.gitignore')
  assert.match(ignore, /^!FLOWFORGE\.md$/m, 'the ledger must stay tracked')
  assert.match(ignore, /^!\.flowforge\/batch\.mjs$/m, 'the controller must stay tracked')
  assert.doesNotMatch(ignore, /^FLOWFORGE\.md$/m, 'the ledger must not be ignored')
  assert.doesNotMatch(ignore, /^\.flowforge\/$/m, 'the controller directory must not be ignored')
})

test('ignore rules keep caches, secrets and raw evidence out of Git', () => {
  const ignore = read('.gitignore')
  for (const pattern of ['node_modules/', '.env', '*.tmp', 'evidence/**/raw/', 'evidence/**/private/', '.flowforge/controller.lock']) {
    assert.ok(ignore.includes(pattern), `ignore rules must cover ${pattern}`)
  }
})

test('editorconfig pins utf-8 and lf line endings', () => {
  const config = read('.editorconfig')
  assert.match(config, /^root = true$/m)
  assert.match(config, /^charset = utf-8$/m)
  assert.match(config, /^end_of_line = lf$/m)
  assert.match(config, /^insert_final_newline = true$/m)
})

test('README documents verify, replay and the B02 extension command', () => {
  const readme = read('README.md')
  assert.ok(readme.includes('npm run verify -- B01'), 'README must document the verify command')
  assert.ok(readme.includes('npm run check -- B01'), 'README must document the replay command')
  assert.ok(readme.includes('node scripts/add-check.mjs'), 'README must document the B02 check extender')
})

test('the ledger parser reads the real B01 row without scanning untrusted text', () => {
  const row = parseRow(readLedger(root).text, 'B01')
  assert.equal(row.id, 'B01')
  assert.equal(row.title, 'Repository and honest verification')
  assert.ok(['TODO', 'ACTIVE', 'BLOCKED', 'DONE'].includes(row.state))
})

test('evidence explains what may be tracked', () => {
  const note = read('evidence/README.md')
  assert.ok(note.length > 100, 'evidence README must carry real guidance')
  assert.match(note, /sanitiz/i)
})
