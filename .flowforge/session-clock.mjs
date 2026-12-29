// Node.js 24 • built-ins only • deterministic session clock for FlowForge
//
// Time is never estimated and never hand-converted. Every value comes from
// Date.now() and Intl zone formatting, so the same code produces the same answer
// on any OS timezone. The deadline is persisted as an absolute epoch, which is
// what keeps it stable across context resets, interruptions and midnight.
//
//   node .flowforge/session-clock.mjs begin --cutoff 18:00 [--authorize-new]
//   node .flowforge/session-clock.mjs status
//   node .flowforge/session-clock.mjs can-start     # exit 0 ok · 1 cutoff · 2 invalid
//   node .flowforge/session-clock.mjs finish
import fs from 'node:fs'
import path from 'node:path'
import { randomBytes } from 'node:crypto'
import { fileURLToPath } from 'node:url'

export const TIME_ZONE = 'Asia/Dhaka'
export const DEFAULT_CUTOFF = '18:00'
export const SESSION_VERSION = 1
export const EXIT = Object.freeze({ ALLOWED: 0, CUTOFF: 1, INVALID: 2 })

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
export const DEFAULT_STATE_FILE = path.join(root, '.flowforge', 'session.json')

/** Split cutoff text into hour and minute. Throws on anything else. */
export function parseCutoff(text) {
  const match = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(String(text ?? ''))
  if (!match) throw new Error(`cutoff must be HH:MM in 24-hour form, received "${text}"`)
  return { hour: Number(match[1]), minute: Number(match[2]) }
}

const partsCache = new Map()
function formatter(timeZone) {
  if (!partsCache.has(timeZone)) {
    partsCache.set(
      timeZone,
      new Intl.DateTimeFormat('en-US', {
        timeZone,
        hourCycle: 'h23',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      }),
    )
  }
  return partsCache.get(timeZone)
}

/** Wall-clock parts of one instant in a zone, straight from Intl. */
export function zonedParts(epochMs, timeZone = TIME_ZONE) {
  const parts = {}
  for (const part of formatter(timeZone).formatToParts(new Date(epochMs))) {
    if (part.type !== 'literal') parts[part.type] = part.value
  }
  return {
    year: Number(parts.year),
    month: Number(parts.month),
    day: Number(parts.day),
    hour: Number(parts.hour),
    minute: Number(parts.minute),
    second: Number(parts.second),
  }
}

/** The zone's offset at one instant, in minutes, derived rather than assumed. */
export function offsetMinutes(epochMs, timeZone = TIME_ZONE) {
  const p = zonedParts(epochMs, timeZone)
  const asUtc = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second)
  return Math.round((asUtc - Math.floor(epochMs / 1000) * 1000) / 60000)
}

function offsetLabel(minutes) {
  const sign = minutes < 0 ? '-' : '+'
  const abs = Math.abs(minutes)
  return `${sign}${String(Math.floor(abs / 60)).padStart(2, '0')}:${String(abs % 60).padStart(2, '0')}`
}

/** `YYYY-MM-DD HH:mm:ss +06:00` for the given zone. */
export function formatZoned(epochMs, timeZone = TIME_ZONE) {
  const p = zonedParts(epochMs, timeZone)
  return `${p.year}-${String(p.month).padStart(2, '0')}-${String(p.day).padStart(2, '0')} ${String(p.hour).padStart(2, '0')}:${String(p.minute).padStart(2, '0')}:${String(p.second).padStart(2, '0')} ${offsetLabel(offsetMinutes(epochMs, timeZone))}`
}

/** Turn a wall-clock reading in a zone into an absolute instant. */
export function wallClockToEpoch({ year, month, day, hour, minute }, timeZone = TIME_ZONE) {
  const want = Date.UTC(year, month - 1, day, hour, minute, 0)
  let guess = want - offsetMinutes(want, timeZone) * 60000
  // One correction pass settles a daylight-saving edge without manual offsets.
  const seen = zonedParts(guess, timeZone)
  const got = Date.UTC(seen.year, seen.month - 1, seen.day, seen.hour, seen.minute, 0)
  return guess + (want - got)
}

/** The absolute instant of today's cutoff, in the configured zone. */
export function computeDeadline({ now, cutoff = DEFAULT_CUTOFF, timeZone = TIME_ZONE }) {
  const { hour, minute } = parseCutoff(cutoff)
  const today = zonedParts(now, timeZone)
  const epochMs = wallClockToEpoch({ ...today, hour, minute }, timeZone)
  return { epochMs, local: formatZoned(epochMs, timeZone), cutoff }
}

// ---------------------------------------------------------------- state file

/** Read the session file. `{ state: null }` when absent, throws when corrupt. */
export function loadSession(file = DEFAULT_STATE_FILE) {
  let text
  try {
    text = fs.readFileSync(file, 'utf8')
  } catch (error) {
    if (error.code === 'ENOENT') return { state: null }
    throw new Error(`session state could not be read (${error.code})`)
  }
  let parsed
  try {
    parsed = JSON.parse(text.replace(/^\uFEFF/, ''))
  } catch {
    throw new Error('session state is not valid JSON')
  }
  if (!parsed || typeof parsed !== 'object' || parsed.version !== SESSION_VERSION) {
    throw new Error('session state has an unexpected shape')
  }
  if (typeof parsed.sessionId !== 'string' || !parsed.sessionId) throw new Error('session state has no sessionId')
  if (!Number.isFinite(parsed.deadlineEpochMs)) throw new Error('session state has no deadline')
  return { state: parsed }
}

/** Write the session file atomically, creating the directory if needed. */
export function saveSession(file, state) {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  const temp = `${file}.${process.pid}.${randomBytes(4).toString('hex')}.tmp`
  fs.writeFileSync(temp, `${JSON.stringify(state, null, 2)}\n`, { flag: 'wx' })
  fs.renameSync(temp, file)
  return state
}

/** Build a fresh session for today's cutoff. */
export function createSession({ now, cutoff = DEFAULT_CUTOFF, timeZone = TIME_ZONE }) {
  const deadline = computeDeadline({ now, cutoff, timeZone })
  const started = zonedParts(now, timeZone)
  const stamp = `${started.year}${String(started.month).padStart(2, '0')}${String(started.day).padStart(2, '0')}T${String(started.hour).padStart(2, '0')}${String(started.minute).padStart(2, '0')}${String(started.second).padStart(2, '0')}`
  return {
    version: SESSION_VERSION,
    sessionId: `${stamp}-${randomBytes(3).toString('hex')}`,
    startedAtUtc: new Date(now).toISOString(),
    startedAtDhaka: formatZoned(now, timeZone),
    cutoffLocal: deadline.cutoff,
    deadlineEpochMs: deadline.epochMs,
    deadlineLocal: deadline.local,
    finishedAtUtc: null,
  }
}

/** Start a session. An unfinished one must never be renewed automatically. */
export function beginSession({ now, cutoff = DEFAULT_CUTOFF, file = DEFAULT_STATE_FILE, authorizeNew = false }) {
  const { state } = loadSession(file)
  if (state && !state.finishedAtUtc && !authorizeNew) {
    throw new Error(
      `an unfinished session ${state.sessionId} already exists (deadline ${state.deadlineLocal}); ` +
        'finish it, or pass --authorize-new only when the user explicitly authorized a new session',
    )
  }
  return saveSession(file, createSession({ now, cutoff }))
}

/** Close the current session; the deadline stays recorded for the audit trail. */
export function finishSession({ now, file = DEFAULT_STATE_FILE }) {
  const { state } = loadSession(file)
  if (!state) throw new Error('there is no session to finish')
  return saveSession(file, { ...state, finishedAtUtc: new Date(now).toISOString(), finishedAtDhaka: formatZoned(now) })
}

// ---------------------------------------------------------------- decisions

/**
 * Decide whether the current session still permits a new item.
 * Expiry is decided by comparing absolute epochs, never by reading a string.
 */
export function evaluateSession({ session, now }) {
  const remainingMs = session.deadlineEpochMs - now
  return {
    expired: remainingMs <= 0,
    remainingSeconds: Math.max(0, Math.floor(remainingMs / 1000)),
    finished: Boolean(session.finishedAtUtc),
  }
}

/**
 * The public decision, with the exact fields the dispatch layer needs.
 * Exit 0 permitted · 1 cutoff reached · 2 invalid clock or session state.
 */
export function canStart({ now = Date.now(), file = DEFAULT_STATE_FILE } = {}) {
  const base = { currentUtc: new Date(now).toISOString(), currentDhaka: formatZoned(now) }
  let loaded
  try {
    loaded = loadSession(file)
  } catch (error) {
    return {
      ...base,
      originalCutoff: null,
      remainingSeconds: null,
      sessionId: null,
      canStartNewBatch: false,
      reason: `invalid session state: ${error.message}`,
      exitCode: EXIT.INVALID,
    }
  }
  const { state } = loaded
  if (!state) {
    return {
      ...base,
      originalCutoff: null,
      remainingSeconds: null,
      sessionId: null,
      canStartNewBatch: false,
      reason: 'no active session (single-item mode)',
      exitCode: EXIT.INVALID,
    }
  }
  const decision = evaluateSession({ session: state, now })
  if (decision.finished) {
    return {
      ...base,
      originalCutoff: state.deadlineLocal,
      remainingSeconds: decision.remainingSeconds,
      sessionId: state.sessionId,
      canStartNewBatch: false,
      reason: 'session already finished',
      exitCode: EXIT.INVALID,
    }
  }
  if (decision.expired) {
    return {
      ...base,
      originalCutoff: state.deadlineLocal,
      remainingSeconds: 0,
      sessionId: state.sessionId,
      canStartNewBatch: false,
      reason: `cutoff reached at ${state.deadlineLocal}`,
      exitCode: EXIT.CUTOFF,
    }
  }
  return {
    ...base,
    originalCutoff: state.deadlineLocal,
    remainingSeconds: decision.remainingSeconds,
    sessionId: state.sessionId,
    canStartNewBatch: true,
    reason: `${decision.remainingSeconds}s remain before ${state.deadlineLocal}`,
    exitCode: EXIT.ALLOWED,
  }
}

/**
 * Gate used by the batch controller itself.
 *
 * A missing or finished session means ordinary single-item use, which is
 * allowed. An active session enforces the cutoff for every new item, while a
 * resume of the item already in flight stays allowed so it can be verified,
 * evidenced and reported after the deadline.
 */
export function dispatchGate({ now = Date.now(), file = DEFAULT_STATE_FILE, isResume = false } = {}) {
  if (isResume) {
    return { allowed: true, reason: 'resuming the item already in flight', exitCode: EXIT.ALLOWED, decision: null }
  }
  let loaded
  try {
    loaded = loadSession(file)
  } catch (error) {
    return { allowed: false, reason: `invalid session state: ${error.message}`, exitCode: EXIT.INVALID, decision: null }
  }
  if (!loaded.state || loaded.state.finishedAtUtc) {
    return { allowed: true, reason: 'no continuous session; single-item mode', exitCode: EXIT.ALLOWED, decision: null }
  }
  const decision = canStart({ now, file })
  return { allowed: decision.canStartNewBatch, reason: decision.reason, exitCode: decision.exitCode, decision }
}

// --------------------------------------------------------------------- CLI

function flag(name, fallback = null) {
  const at = process.argv.indexOf(`--${name}`)
  return at > 0 && process.argv[at + 1] && !process.argv[at + 1].startsWith('--') ? process.argv[at + 1] : fallback
}

/** A fixed clock is honoured only for automated tests, never for a real session. */
function resolveNow() {
  const injected = flag('now')
  if (!injected) return Date.now()
  if (process.env.FF_SESSION_CLOCK_TEST !== '1') {
    throw new Error('--now is reserved for automated tests; set FF_SESSION_CLOCK_TEST=1 only in a test run')
  }
  const parsed = Date.parse(injected)
  if (!Number.isFinite(parsed)) throw new Error(`--now is not a valid ISO timestamp: "${injected}"`)
  return parsed
}

const USAGE = 'Use begin [--cutoff HH:MM] [--authorize-new], status, can-start or finish'
const OPS = new Set(['begin', 'status', 'can-start', 'finish'])

/**
 * Validate argv before any state can be written.
 *
 * `--help`, an empty command, an unknown command, an unknown flag or a flag
 * without its value is a malformed call: it reports usage and never creates,
 * replaces or authorizes a session. Only a complete `begin` reaches state.
 */
function parseArgs(argv) {
  const help = { help: true, op: null, cutoff: null, authorizeNew: false, state: null }
  if (argv.length === 0) return help
  if (argv.includes('--help') || argv.includes('-h')) return help
  const [op, ...rest] = argv
  if (!OPS.has(op)) throw new Error(`unknown command "${op}". ${USAGE}`)
  const parsed = { help: false, op, cutoff: null, authorizeNew: false, state: null }
  for (let index = 0; index < rest.length; index += 1) {
    const token = rest[index]
    if (token === '--authorize-new') {
      if (op !== 'begin') throw new Error('--authorize-new is only valid with begin')
      parsed.authorizeNew = true
      continue
    }
    if (token === '--cutoff' || token === '--state' || token === '--now') {
      const value = rest[index + 1]
      if (value === undefined || value.startsWith('--')) throw new Error(`${token} needs a value`)
      if (token === '--cutoff') {
        if (op !== 'begin') throw new Error('--cutoff is only valid with begin')
        parsed.cutoff = value
      } else if (token === '--state') {
        parsed.state = value
      }
      index += 1
      continue
    }
    throw new Error(`unknown argument "${token}". ${USAGE}`)
  }
  return parsed
}

function main() {
  let args
  try {
    args = parseArgs(process.argv.slice(2))
  } catch (error) {
    console.error(`session-clock: ${error.message}`)
    return EXIT.INVALID
  }
  if (args.help) {
    console.log(USAGE)
    return EXIT.ALLOWED
  }
  const op = args.op
  const file = args.state ?? DEFAULT_STATE_FILE
  const now = resolveNow()

  if (op === 'begin') {
    const session = beginSession({
      now,
      cutoff: args.cutoff ?? DEFAULT_CUTOFF,
      file,
      authorizeNew: args.authorizeNew,
    })
    console.log(`session ${session.sessionId}`)
    console.log(`started      ${session.startedAtDhaka} (${session.startedAtUtc})`)
    console.log(`deadline     ${session.deadlineLocal} (epoch ${session.deadlineEpochMs})`)
    return EXIT.ALLOWED
  }

  if (op === 'status') {
    const { state } = loadSession(file)
    console.log(`now          ${formatZoned(now)} (${new Date(now).toISOString()})`)
    if (!state) {
      console.log('session      none (single-item mode)')
      return EXIT.ALLOWED
    }
    const decision = evaluateSession({ session: state, now })
    console.log(`session      ${state.sessionId}`)
    console.log(`deadline     ${state.deadlineLocal} (epoch ${state.deadlineEpochMs})`)
    console.log(`remaining    ${decision.remainingSeconds}s`)
    console.log(`state        ${state.finishedAtUtc ? `finished ${state.finishedAtDhaka}` : decision.expired ? 'expired' : 'active'}`)
    return EXIT.ALLOWED
  }

  if (op === 'can-start') {
    const decision = canStart({ now, file })
    console.log(JSON.stringify(decision, null, 2))
    return decision.exitCode
  }

  const session = finishSession({ now, file })
  console.log(`session ${session.sessionId} finished at ${session.finishedAtDhaka} (${session.finishedAtUtc})`)
  return EXIT.ALLOWED
}

const invokedDirectly = process.argv[1] ? path.resolve(process.argv[1]) === fileURLToPath(import.meta.url) : false
if (invokedDirectly) {
  try {
    process.exitCode = main()
  } catch (error) {
    console.error(`session-clock: ${error.message}`)
    process.exitCode = EXIT.INVALID
  }
}
