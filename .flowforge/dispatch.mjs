// Node.js 24 • built-ins only • the sanctioned dispatch entry for continuous work
//
// Written rules alone cannot stop a new item starting after the cutoff, so this
// wrapper asks .flowforge/session-clock before delegating to the controllers.
// `done`/`block` are never gated: an in-flight item must still be verifiable,
// evidenced and reported after the deadline.
//
//   npm run next                 (gate, then the normal v41 selection)
//   node .flowforge/dispatch.mjs start B15
import { spawnSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { dispatchGate } from './session-clock.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const [command, ...args] = process.argv.slice(2)

function run(script, argv) {
  const result = spawnSync(process.execPath, [path.join(root, '.flowforge', script), ...argv], {
    cwd: root,
    stdio: 'inherit',
    windowsHide: true,
  })
  process.exitCode = typeof result.status === 'number' ? result.status : 1
}

/** Passthrough commands: they finish or hand off work that already started. */
const ungated = new Set(['done', 'block', 'status', 'show'])

if (ungated.has(command)) {
  run('v41.mjs', [command, ...args])
} else if (command === 'start') {
  const gate = dispatchGate({ isResume: false })
  if (!gate.allowed) {
    console.error(`Clock gate refused start: ${gate.reason}`)
    console.error('Finish or hand off the in-flight item; begin a new session only with explicit authorization.')
    process.exitCode = gate.exitCode
  } else {
    run('batch.mjs', ['start', ...args])
  }
} else if (command === 'next') {
  const gate = dispatchGate({ isResume: false })
  if (!gate.allowed) {
    console.error(`Clock gate refused next: ${gate.reason}`)
    console.error('Do not start a new item. Finish or hand off the in-flight one, then stop.')
    process.exitCode = gate.exitCode
  } else {
    run('v41.mjs', ['next', ...args])
  }
} else {
  console.error('Use next, start ID, status, show ID, done …, block …')
  process.exitCode = 2
}
