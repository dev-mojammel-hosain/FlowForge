import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { execFileSync } from 'node:child_process'
import { randomUUID } from 'node:crypto'

const home = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const [op, requested, ...extra] = process.argv.slice(2)
const lock = path.join(home, '.flowforge', 'controller.lock')
const say = line => process.stdout.write(line + '\n')
function requireOk(ok, message) {
  if (!ok) throw new Error(message)
}
function localFile(relative) {
  const absolute = path.resolve(home, relative)
  requireOk(absolute.startsWith(home + path.sep), 'Outside project')
  let cursor = home
  for (const part of path.relative(home, absolute).split(path.sep)) {
    cursor = path.join(cursor, part)
    requireOk(!fs.lstatSync(cursor).isSymbolicLink(), 'Linked path refused')
  }
  requireOk(fs.statSync(absolute).isFile(), 'Expected regular file')
  return absolute
}
const read = file => fs.readFileSync(file, 'utf8')
const itemId = n => 'R' + String(n + 1).padStart(2, '0')
const gates = [15, 15, 15, 16, 16, 18, 19, 19]
function proof(id) {
  const dir = 'evidence/v4.1/' + id + '/'
  const summary = read(localFile(dir + 'summary.md')).replace(/\r\n/g, '\n')
  requireOk(summary.startsWith('Outcome: PASS\n') && summary.trim().length >= 160,
    id + ' requires a detailed PASS summary')
  const data = JSON.parse(read(localFile(dir + 'checks.json')))
  requireOk(data.item === id && Array.isArray(data.checks) && data.checks.length >= 2,
    id + ' requires focused checks and replay evidence')
  const names = new Set()
  for (const c of data.checks) {
    requireOk(c && c.exitCode === 0 && typeof c.command === 'string' && c.command.trim() &&
      typeof c.name === 'string' && c.name.trim() && !names.has(c.name.trim()),
      id + ' has a missing, failed or duplicate check')
    names.add(c.name.trim())
    requireOk(typeof c.evidence === 'string' && c.evidence.split('/').every(
      s => /^[a-zA-Z0-9_-][a-zA-Z0-9._-]*$/.test(s) && !s.endsWith('.')) &&
      !['checks.json', 'summary.md'].includes(c.evidence.toLowerCase()),
      id + ' requires separate relative log files')
    requireOk(fs.statSync(localFile(dir + c.evidence)).size > 0, id + ' empty proof')
  }
}
let fd, temp
try {
  requireOk(['status', 'next', 'done'].includes(op) && !extra.length &&
    (op === 'done' ? /^R0[1-8]$/.test(requested || '') : requested === undefined),
    'Use status, next, or done R01 through R08')
  const controller = localFile('.flowforge/batch.mjs')
  const file = localFile('FLOWFORGE-v4.1.md')
  const base = localFile('FLOWFORGE.md')
  if (op === 'done') fd = fs.openSync(lock, 'wx')
  const original = read(base)
  const md = read(file)
  function section(id) {
    const a = '<!-- FF41:' + id + ' -->'
    const b = '<!-- /FF41:' + id + ' -->'
    requireOk(md.split(a).length === 2 && md.split(b).length === 2 &&
      md.indexOf(a) < md.indexOf(b), 'Invalid section ' + id)
    const content = md.split(a)[1].split(b)[0].trim()
    requireOk(content, 'Empty section ' + id)
    return content
  }
  const status = execFileSync(process.execPath, [controller, 'status'],
    { cwd: home, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim()
  const match = /^(\d+)\/66 complete\. (?:- \[ \] (B\d{2}) \| (TODO|BLOCKED|ACTIVE) \| [^\r\n]*|All done\.)$/.exec(status)
  requireOk(match, 'Unexpected B controller status. Inspect the live helper.')
  const [, count, head, state] = match
  const n = Number(count) + 1
  requireOk(n >= 15 && n <= 67 && (head ? Number(head.slice(1)) === n : n === 67),
    'Check live project. B14 must be complete and B order intact.')
  const rows = [...md.matchAll(/^- \[([ x])\] (R\d{2}) \| B(\d{2}) \| ([^|\r\n]+)$/gm)]
  requireOk(rows.length === gates.length, 'Repair ledger length mismatch')
  let pending
  for (const [i, row] of rows.entries()) {
    requireOk(row[2] === itemId(i) && Number(row[3]) === gates[i],
      'Unexpected repair order or gate')
    if (row[1] === ' ') pending ??= row
    else {
      requireOk(!pending && gates[i] <= n, 'Nonsequential repair progress')
      proof(row[2])
    }
  }
  const due = pending && Number(pending[3]) <= n
  const selected = state === 'ACTIVE' ? head : due ? pending[2] : head
  const done = rows.filter(r => r[1] === 'x').length
  const common = section('COMMON')
  const body = selected && section(selected)
  requireOk(read(base) === original && read(file) === md, 'Concurrent change. Recheck status.')
  if (op === 'done') {
    requireOk(selected === requested && due && state !== 'ACTIVE', 'Only the eligible repair can close')
    proof(requested)
    const updated = md.slice(0, pending.index) + pending[0].replace('[ ]', '[x]') +
      md.slice(pending.index + pending[0].length)
    const dest = path.join(home, '.v41-' + randomUUID() + '.tmp')
    fs.writeFileSync(dest, updated, { flag: 'wx', mode: fs.statSync(file).mode })
    temp = dest
    requireOk(read(base) === original && read(file) === md, 'Concurrent change. Do not overwrite.')
    fs.renameSync(temp, file)
    temp = undefined
    requireOk(read(file) === updated, 'Read-back mismatch. Inspect the supplement.')
    say(requested + ' checked. Run status, report and stop.')
  } else {
    say(status)
    say('Repairs ' + done + '/8. Selected ' + (selected || 'none') + '.')
    if (selected?.startsWith('R')) {
      const p = 'evidence/v4.1/' + selected + '/summary.md'
      if (fs.existsSync(path.join(home, p))) {
        const first = read(localFile(p)).split(/\r?\n/)[0]
        say(/^Outcome: (BLOCKED|ACTIVE|PASS)$/.test(first) ? first + ' (unchecked)' : 'Review prior attempt.')
      }
    }
    if (op === 'next' && selected) {
      if (state === 'ACTIVE' && due) {
        say('Existing ACTIVE item. Do not start other work. Review the missing ' +
          pending[2] + ' prerequisite. Save a safe handoff and block if needed.')
      }
      say(common)
      say(body)
      if (selected.startsWith('B')) say('Load the matching original brief with node .flowforge/batch.mjs next.')
    }
  }
} catch (error) {
  console.error(error.message)
  process.exitCode = 1
} finally {
  if (temp) fs.rmSync(temp, { force: true })
  if (fd !== undefined) {
    fs.closeSync(fd)
    fs.rmSync(lock, { force: true })
  }
}
