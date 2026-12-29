/**
 * Verification runner protocol checks for B01.
 *
 * Every scenario builds its own fixture in the OS temp directory, so the
 * fixtures never enter production evidence. Each required failure mode is
 * proved here: unknown ID, no checks, nonzero child, skipped required test,
 * changed run token, and a check without required assertions. One success path
 * proves the run-bound report and that the ledger is never modified.
 */
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import test, { after } from 'node:test'
import { getChecks } from '../scripts/lib/registry.mjs'
import { parseTap, runBatch } from '../scripts/lib/runner.mjs'

const TOKEN = '0123456789abcdef'
const fixtures = []

after(() => {
  for (const dir of fixtures) fs.rmSync(dir, { recursive: true, force: true })
})

function makeRoot({ state = 'ACTIVE', token = TOKEN, checked = false } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'flowforge-verify-'))
  fixtures.push(dir)
  const row = `- [${checked ? 'x' : ' '}] B01 | ${state} | Repository and honest verification | 2026-01-01T00:00:00.000Z run=${token} scope=0000000000000000`
  fs.writeFileSync(
    path.join(dir, 'FLOWFORGE.md'),
    ['# FlowForge fixture', '', row, '', '- [ ] B02 | TODO | Next batch | —', ''].join('\n'),
  )
  return dir
}

const okCheck = {
  name: 'trivial success',
  assertions: ['child exits zero'],
  command: 'node',
  args: ['-e', 'process.exit(0)'],
}

const failCheck = {
  name: 'trivial failure',
  assertions: ['child exits nonzero'],
  command: 'node',
  args: ['-e', 'process.exit(3)'],
}

function skippedCheck(root) {
  fs.writeFileSync(
    path.join(root, 'skipped.test.mjs'),
    "import test from 'node:test'\n\ntest('required behaviour', { skip: 'fixture: intentionally skipped' }, () => {})\n",
  )
  return {
    name: 'skipped required test',
    assertions: ['the required test actually runs'],
    command: 'node',
    args: ['--test', '--test-reporter=tap', 'skipped.test.mjs'],
  }
}

function tokenMutationCheck(root) {
  const ledger = path.join(root, 'FLOWFORGE.md')
  const script = [
    "const fs = require('node:fs')",
    `const file = ${JSON.stringify(ledger)}`,
    "const text = fs.readFileSync(file, 'utf8')",
    `fs.writeFileSync(file, text.replace('run=${TOKEN}', 'run=ffffffffffffffff'))`,
  ].join(';')
  return {
    name: 'token mutator',
    assertions: ['ledger token changes mid-run'],
    command: 'node',
    args: ['-e', script],
  }
}

const evidenceFile = (root) => path.join(root, 'evidence', 'B01', 'verification.json')

test('TAP parsing counts tests, skips and failures', () => {
  const tap = parseTap(
    ['ok 1 - alpha', 'ok 2 - beta # SKIP', 'not ok 3 - gamma', '# tests 3', '# pass 2', '# fail 1', '# skipped 1'].join('\n'),
  )
  assert.equal(tap.testsRun, 3)
  assert.equal(tap.skipped, 1)
  assert.equal(tap.failed, 1)
})

test('unknown batch ID fails', () => {
  const root = makeRoot()
  assert.throws(() => runBatch({ root, id: 'B99', checks: [okCheck] }), /Unknown batch ID: B99/)
  assert.throws(() => runBatch({ root, id: 'b1', checks: [okCheck] }), /Unknown batch ID/)
})

test('no registered checks fail', () => {
  const root = makeRoot()
  assert.throws(() => runBatch({ root, id: 'B01', checks: [] }), /No checks registered for B01/)
  assert.equal(fs.existsSync(evidenceFile(root)), false)

  const registry = path.join(root, 'registry.json')
  fs.writeFileSync(registry, JSON.stringify({ B01: [] }))
  assert.throws(() => getChecks('B01', registry), /No checks registered for B01/)
  assert.throws(() => getChecks('B99', registry), /Unknown batch ID: B99/)
})

test('a nonzero child command fails without publishing evidence', () => {
  const root = makeRoot()
  assert.throws(
    () => runBatch({ root, id: 'B01', checks: [okCheck, failCheck] }),
    /Check failed: trivial failure \(exit 3\)/,
  )
  assert.equal(fs.existsSync(evidenceFile(root)), false)
})

test('a skipped required test fails without publishing evidence', () => {
  const root = makeRoot()
  assert.throws(() => runBatch({ root, id: 'B01', checks: [skippedCheck(root)] }), /skipped/i)
  assert.equal(fs.existsSync(evidenceFile(root)), false)
})

test('a changed run token fails before publication', () => {
  const root = makeRoot()
  assert.throws(() => runBatch({ root, id: 'B01', checks: [tokenMutationCheck(root)] }), /token changed/i)
  assert.equal(fs.existsSync(evidenceFile(root)), false)
})

test('a check without required assertions fails', () => {
  const root = makeRoot()
  const hollow = { name: 'claims success', assertions: [], command: 'node', args: ['-e', 'process.exit(0)'] }
  assert.throws(() => runBatch({ root, id: 'B01', checks: [hollow] }), /missing required assertions/)
  assert.equal(fs.existsSync(evidenceFile(root)), false)
})

test('an inactive batch is refused by verify mode', () => {
  const root = makeRoot({ state: 'TODO' })
  assert.throws(() => runBatch({ root, id: 'B01', checks: [okCheck] }), /not ACTIVE/)
  assert.equal(fs.existsSync(evidenceFile(root)), false)
})

test('a stale success is deleted before the checks run', () => {
  const root = makeRoot()
  const dir = path.join(root, 'evidence', 'B01')
  fs.mkdirSync(dir, { recursive: true })
  fs.writeFileSync(
    evidenceFile(root),
    JSON.stringify({ batch: 'B01', run: TOKEN, passed: true, checks: [{ name: 'old', exitCode: 0 }] }),
  )

  assert.throws(() => runBatch({ root, id: 'B01', checks: [failCheck] }), /Check failed/)
  assert.equal(fs.existsSync(evidenceFile(root)), false, 'a failed run must not leave the old pass behind')
})

test('a valid ACTIVE batch publishes a run-bound report and leaves the ledger untouched', () => {
  const root = makeRoot()
  const before = fs.readFileSync(path.join(root, 'FLOWFORGE.md'), 'utf8')

  const report = runBatch({ root, id: 'B01', checks: [okCheck, honestCheck(root)] })

  assert.equal(report.batch, 'B01')
  assert.equal(report.run, TOKEN)
  assert.equal(report.passed, true)
  assert.equal(report.mode, 'verify')
  assert.equal(report.checks.length, 2)
  assert.ok(report.checks.every((check) => check.exitCode === 0))
  assert.ok(report.checks.every((check) => check.assertions.length > 0))
  assert.equal(report.totals.checks, 2)
  assert.ok(report.totals.testsRun >= 1)

  const published = JSON.parse(fs.readFileSync(evidenceFile(root), 'utf8'))
  assert.equal(published.batch, report.batch)
  assert.equal(published.run, TOKEN)
  assert.equal(published.passed, true)
  assert.equal(published.checks.length, report.checks.length)

  assert.equal(fs.readFileSync(path.join(root, 'FLOWFORGE.md'), 'utf8'), before, 'the runner must never edit the ledger')
  const leftovers = fs.readdirSync(path.join(root, 'evidence', 'B01')).filter((name) => name.endsWith('.tmp'))
  assert.deepEqual(leftovers, [], 'atomic writes must not leave scratch files behind')
})

test('replay mode checks a closed batch without touching evidence', () => {
  const root = makeRoot({ state: 'DONE', checked: true })
  const report = runBatch({ root, id: 'B01', mode: 'check', checks: [okCheck] })
  assert.equal(report.mode, 'check')
  assert.equal(report.passed, true)
  assert.equal(fs.existsSync(evidenceFile(root)), false, 'replay must not write evidence')
})

test('replay mode refuses a batch that is not DONE', () => {
  const root = makeRoot()
  assert.throws(() => runBatch({ root, id: 'B01', mode: 'check', checks: [okCheck] }), /not DONE/)
})

/** A second honest check so the success path covers more than one registered entry. */
function honestCheck(root) {
  fs.writeFileSync(
    path.join(root, 'honest.test.mjs'),
    "import assert from 'node:assert/strict'\nimport test from 'node:test'\n\ntest('one real assertion', () => {\n  assert.equal(1 + 1, 2)\n})\n",
  )
  return {
    name: 'honest required test',
    assertions: ['a real assertion runs and passes'],
    command: 'node',
    args: ['--test', '--test-reporter=tap', 'honest.test.mjs'],
  }
}
