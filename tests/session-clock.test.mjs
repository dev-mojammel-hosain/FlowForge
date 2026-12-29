/**
 * Deterministic session clock (Phase 6).
 *
 * Every boundary is exercised with an injected instant, so these tests never
 * read or change the Windows system clock. TZ-stability is proved by spawning a
 * child with a different OS timezone and comparing output.
 */
import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { pathToFileURL } from 'node:url'
import {
  EXIT,
  beginSession,
  canStart,
  computeDeadline,
  createSession,
  dispatchGate,
  evaluateSession,
  finishSession,
  formatZoned,
  loadSession,
  parseCutoff,
  saveSession,
  wallClockToEpoch,
  zonedParts,
} from '../.flowforge/session-clock.mjs'

const dirs = []
function tempFile() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'flowforge-clock-'))
  dirs.push(dir)
  return path.join(dir, 'session.json')
}
after(() => {
  for (const dir of dirs) fs.rmSync(dir, { recursive: true, force: true })
})

const D = (iso) => Date.parse(iso)

test('the deadline is the dated 18:00 instant in Asia/Dhaka', () => {
  const now = D('2026-12-23T10:00:00+06:00')
  const deadline = computeDeadline({ now, cutoff: '18:00' })
  assert.equal(deadline.epochMs, D('2026-12-23T18:00:00+06:00'))
  assert.equal(deadline.local, '2026-12-23 18:00:00 +06:00')
})

test('display time uses the zone offset derived from Intl, not a hardcoded one', () => {
  assert.equal(formatZoned(D('2026-12-23T12:00:00Z')), '2026-12-23 18:00:00 +06:00')
  assert.equal(formatZoned(D('2026-12-23T20:30:00Z')), '2026-12-24 02:30:00 +06:00')
  assert.deepEqual(zonedParts(D('2026-12-23T12:00:00Z')), {
    year: 2026, month: 12, day: 23, hour: 18, minute: 0, second: 0,
  })
})

test('wall-clock conversion round-trips through the zone', () => {
  const epoch = D('2026-12-23T18:00:00+06:00')
  const back = wallClockToEpoch({ year: 2026, month: 12, day: 23, hour: 18, minute: 0 })
  assert.equal(back, epoch)
})

test('an invalid cutoff is rejected instead of guessed', () => {
  assert.throws(() => parseCutoff('18:60'), /HH:MM/)
  assert.throws(() => parseCutoff('6pm'), /HH:MM/)
  assert.throws(() => parseCutoff(''), /HH:MM/)
})

test('before the cutoff a new batch is permitted', () => {
  const file = tempFile()
  const now = D('2026-12-23T16:00:00+06:00')
  beginSession({ now, cutoff: '18:00', file })
  const decision = canStart({ now, file })
  assert.equal(decision.canStartNewBatch, true)
  assert.equal(decision.exitCode, EXIT.ALLOWED)
  assert.equal(decision.remainingSeconds, 2 * 3600)
  assert.equal(decision.originalCutoff, '2026-12-23 18:00:00 +06:00')
  assert.match(decision.currentDhaka, /^2026-12-23 16:00:00 \+06:00$/)
  assert.equal(decision.currentUtc, '2026-12-23T10:00:00.000Z')
})

test('exactly at the cutoff a new batch is refused', () => {
  const file = tempFile()
  beginSession({ now: D('2026-12-23T10:00:00+06:00'), cutoff: '18:00', file })
  const decision = canStart({ now: D('2026-12-23T18:00:00+06:00'), file })
  assert.equal(decision.canStartNewBatch, false)
  assert.equal(decision.exitCode, EXIT.CUTOFF)
  assert.equal(decision.remainingSeconds, 0)
})

test('after the cutoff a new batch is refused', () => {
  const file = tempFile()
  beginSession({ now: D('2026-12-23T10:00:00+06:00'), cutoff: '18:00', file })
  const decision = canStart({ now: D('2026-12-23T20:14:00+06:00'), file })
  assert.equal(decision.canStartNewBatch, false)
  assert.equal(decision.exitCode, EXIT.CUTOFF)
  assert.match(decision.reason, /cutoff reached/)
})

test('midnight rollover never renews the deadline', () => {
  const file = tempFile()
  const session = beginSession({ now: D('2026-12-23T17:30:00+06:00'), cutoff: '18:00', file })
  const deadline = session.deadlineEpochMs
  // Still the same evening.
  assert.equal(canStart({ now: D('2026-12-23T23:59:00+06:00'), file }).exitCode, EXIT.CUTOFF)
  // Past midnight, a full day later: the stored deadline is untouched.
  const afterMidnight = canStart({ now: D('2026-12-24T00:05:00+06:00'), file })
  assert.equal(afterMidnight.exitCode, EXIT.CUTOFF)
  assert.equal(afterMidnight.originalCutoff, '2026-12-23 18:00:00 +06:00')
  assert.equal(loadSession(file).state.deadlineEpochMs, deadline)
})

test('the same instant formats identically under different OS timezones', () => {
  const url = pathToFileURL(path.resolve('.flowforge', 'session-clock.mjs')).href
  const code = `import { formatZoned } from ${JSON.stringify(url)}; process.stdout.write(formatZoned(${D('2026-12-23T12:00:00Z')}))`
  const outputs = ['UTC', 'America/New_York', 'Asia/Kolkata', 'Australia/Sydney'].map((TZ) =>
    execFileSync(process.execPath, ['--input-type=module', '-e', code], { env: { ...process.env, TZ }, encoding: 'utf8' }),
  )
  assert.deepEqual(outputs, Array(4).fill('2026-12-23 18:00:00 +06:00'))
})

test('a context interruption reloads the same session and deadline', () => {
  const file = tempFile()
  const created = beginSession({ now: D('2026-12-23T09:00:00+06:00'), cutoff: '18:00', file })
  // A fresh read models a new process after context loss.
  const reloaded = loadSession(file).state
  assert.equal(reloaded.sessionId, created.sessionId)
  assert.equal(reloaded.deadlineEpochMs, created.deadlineEpochMs)
  assert.equal(canStart({ now: D('2026-12-23T17:00:00+06:00'), file }).exitCode, EXIT.ALLOWED)
})

test('session recovery keeps the original deadline after writing again', () => {
  const file = tempFile()
  const created = beginSession({ now: D('2026-12-23T08:00:00+06:00'), cutoff: '18:00', file })
  saveSession(file, { ...created })
  const again = loadSession(file).state
  assert.equal(again.deadlineEpochMs, D('2026-12-23T18:00:00+06:00'))
})


test('an expired unfinished session cannot be renewed without explicit authorization', () => {
  const file = tempFile()
  beginSession({ now: D('2026-12-23T10:00:00+06:00'), cutoff: '18:00', file })
  const later = D('2026-12-23T19:00:00+06:00')
  assert.throws(() => beginSession({ now: later, cutoff: '18:00', file }), /unfinished session/)
  // The stored deadline is not silently moved by the refused attempt.
  assert.equal(loadSession(file).state.deadlineEpochMs, D('2026-12-23T18:00:00+06:00'))
  const renewed = beginSession({ now: later, cutoff: '18:00', file, authorizeNew: true })
  assert.equal(renewed.finishedAtUtc, null)
  assert.equal(renewed.deadlineEpochMs, D('2026-12-23T18:00:00+06:00'))
})

test('a missing session state is reported as invalid, not as permission', () => {
  const decision = canStart({ now: D('2026-12-23T10:00:00+06:00'), file: tempFile() })
  assert.equal(decision.canStartNewBatch, false)
  assert.equal(decision.exitCode, EXIT.INVALID)
  assert.match(decision.reason, /no active session/)
})

test('corrupt session state fails closed', () => {
  const file = tempFile()
  fs.writeFileSync(file, '{not json')
  const decision = canStart({ now: D('2026-12-23T10:00:00+06:00'), file })
  assert.equal(decision.canStartNewBatch, false)
  assert.equal(decision.exitCode, EXIT.INVALID)
  assert.match(decision.reason, /invalid session state/)
  // The dispatch gate must refuse too, rather than treating it as single-item mode.
  assert.equal(dispatchGate({ now: D('2026-12-23T10:00:00+06:00'), file }).allowed, false)
})

test('a structurally wrong session state fails closed', () => {
  const file = tempFile()
  fs.writeFileSync(file, JSON.stringify({ version: 1, sessionId: 'x' }))
  assert.equal(canStart({ now: D('2026-12-23T10:00:00+06:00'), file }).exitCode, EXIT.INVALID)
})

test('an item already in flight may finish after the cutoff', () => {
  const file = tempFile()
  beginSession({ now: D('2026-12-23T10:00:00+06:00'), cutoff: '18:00', file })
  const gate = dispatchGate({ now: D('2026-12-23T21:00:00+06:00'), file, isResume: true })
  assert.equal(gate.allowed, true)
  assert.equal(gate.exitCode, EXIT.ALLOWED)
  assert.match(gate.reason, /already in flight/)
})

test('a new batch is blocked after the cutoff by the dispatch gate itself', () => {
  const file = tempFile()
  beginSession({ now: D('2026-12-23T10:00:00+06:00'), cutoff: '18:00', file })
  const gate = dispatchGate({ now: D('2026-12-23T18:00:01+06:00'), file, isResume: false })
  assert.equal(gate.allowed, false)
  assert.equal(gate.exitCode, EXIT.CUTOFF)
  assert.equal(gate.decision.canStartNewBatch, false)
})

test('a finished session returns dispatch to single-item mode', () => {
  const file = tempFile()
  beginSession({ now: D('2026-12-23T10:00:00+06:00'), cutoff: '18:00', file })
  finishSession({ now: D('2026-12-23T19:00:00+06:00'), file })
  assert.equal(dispatchGate({ now: D('2026-12-23T19:30:00+06:00'), file }).allowed, true)
  assert.equal(canStart({ now: D('2026-12-23T19:30:00+06:00'), file }).exitCode, EXIT.INVALID)
})

test('finishing without a session is an invalid-state error', () => {
  assert.throws(() => finishSession({ now: Date.now(), file: tempFile() }), /no session to finish/)
})

test('the CLI reports the same decision with the documented exit codes', () => {
  const file = tempFile()
  const env = { ...process.env, FF_SESSION_CLOCK_TEST: '1' }
  const cli = (args) => {
    try {
      return { status: 0, out: execFileSync(process.execPath, ['.flowforge/session-clock.mjs', ...args], { env, encoding: 'utf8' }) }
    } catch (error) {
      return { status: error.status, out: String(error.stdout ?? '') }
    }
  }

  const begun = cli(['begin', '--cutoff', '18:00', '--state', file, '--now', '2026-12-23T10:00:00+06:00'])
  assert.equal(begun.status, 0)
  assert.match(begun.out, /18:00:00 \+06:00/)

  const allowed = cli(['can-start', '--state', file, '--now', '2026-12-23T17:59:00+06:00'])
  assert.equal(allowed.status, 0)
  assert.equal(JSON.parse(allowed.out).canStartNewBatch, true)

  const refused = cli(['can-start', '--state', file, '--now', '2026-12-23T18:00:00+06:00'])
  assert.equal(refused.status, 1)
  assert.equal(JSON.parse(refused.out).canStartNewBatch, false)

  const invalid = cli(['can-start', '--state', tempFile(), '--now', '2026-12-23T10:00:00+06:00'])
  assert.equal(invalid.status, 2)

  const finished = cli(['finish', '--state', file, '--now', '2026-12-23T19:00:00+06:00'])
  assert.equal(finished.status, 0)
})

test('the CLI refuses an injected clock outside a test run', () => {
  const env = { ...process.env }
  delete env.FF_SESSION_CLOCK_TEST
  try {
    execFileSync(
      process.execPath,
      ['.flowforge/session-clock.mjs', 'can-start', '--state', tempFile(), '--now', '2026-12-23T10:00:00+06:00'],
      { env, encoding: 'utf8' },
    )
    assert.fail('an injected clock must be refused')
  } catch (error) {
    assert.equal(error.status, EXIT.INVALID)
    assert.match(String(error.stderr), /reserved for automated tests/)
  }
})

test('malformed CLI calls never create, replace or authorize a session', () => {
  const file = tempFile()
  const env = { ...process.env, FF_SESSION_CLOCK_TEST: '1' }
  const cli = (args) => {
    try {
      return {
        status: 0,
        out: execFileSync(process.execPath, ['.flowforge/session-clock.mjs', ...args], { env, encoding: 'utf8' }),
        err: '',
      }
    } catch (error) {
      return { status: error.status, out: String(error.stdout ?? ''), err: String(error.stderr ?? '') }
    }
  }
  const help = cli(['begin', '--help', '--state', file])
  assert.equal(help.status, 0)
  assert.match(help.out, /Use begin/)
  assert.equal(loadSession(file).state, null)
  const bogus = cli(['bogus', '--state', file])
  assert.equal(bogus.status, EXIT.INVALID)
  assert.equal(loadSession(file).state, null)
  const flag = cli(['begin', '--bogus', '--state', file])
  assert.equal(flag.status, EXIT.INVALID)
  assert.equal(loadSession(file).state, null)
  const missing = cli(['begin', '--cutoff', '--state', file])
  assert.equal(missing.status, EXIT.INVALID)
  assert.equal(loadSession(file).state, null)
  const begun = cli(['begin', '--cutoff', '18:00', '--state', file, '--now', '2026-12-23T10:00:00+06:00'])
  assert.equal(begun.status, 0)
  const created = loadSession(file).state
  assert.ok(created !== null)
  const after = cli(['begin', '--help', '--state', file, '--now', '2026-12-23T11:00:00+06:00'])
  assert.equal(after.status, 0)
  assert.equal(loadSession(file).state.sessionId, created.sessionId)
  assert.equal(loadSession(file).state.deadlineEpochMs, created.deadlineEpochMs)
  const flagAfter = cli(['begin', '--authorize-new=yes', '--state', file])
  assert.equal(flagAfter.status, EXIT.INVALID)
  assert.equal(loadSession(file).state.sessionId, created.sessionId)
  const renewed = cli(['begin', '--cutoff', '18:00', '--authorize-new', '--state', file, '--now', '2026-12-23T10:00:00+06:00'])
  assert.equal(renewed.status, 0)
  assert.notEqual(loadSession(file).state.sessionId, created.sessionId)
  const strayAuthorize = cli(['status', '--authorize-new', '--state', file])
  assert.equal(strayAuthorize.status, EXIT.INVALID)
})

test('evaluateSession compares epochs, so a late clock reading expires the session', () => {
  const session = createSession({ now: D('2026-12-23T10:00:00+06:00'), cutoff: '18:00' })
  assert.equal(evaluateSession({ session, now: D('2026-12-23T17:59:59+06:00') }).expired, false)
  assert.equal(evaluateSession({ session, now: D('2026-12-23T18:00:00+06:00') }).expired, true)
})
