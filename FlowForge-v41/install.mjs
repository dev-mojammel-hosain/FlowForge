// Run from the live project root. Node 24, no package installs.
// The package is read-only. Only missing v4.1 files may be created in the project.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createHash } from 'node:crypto'
import { spawnSync } from 'node:child_process'

const base = fs.realpathSync(process.cwd())
const bundle = path.dirname(fileURLToPath(import.meta.url))
const [op = '--check', ...extra] = process.argv.slice(2)
const doc = 'FLOWFORGE-v4.1.md'
const selector = '.flowforge/v41.mjs'
const lock = '.flowforge/controller.lock'
const sha = '2aecda0c3b9f2ffe37db172907fbe1836084979b6e1583bfa43d0c1ab93d14f1'
const digest = s => createHash('sha256').update(s).digest('hex')
const norm = s => s.replace(/^\uFEFF/, '').replace(/\r\n/g, '\n').trimEnd()
const zero = s => norm(s).replace(/^- \[x\] (R0[1-8] \| )/gm, '- [ ] $1')
const ensure = (ok, reason) => { if (!ok) throw Error(reason) }
const log = s => process.stdout.write(s + '\n')
const read = p => fs.readFileSync(p, 'utf8')
const stat = p => fs.lstatSync(p, { throwIfNoEntry: false })
const created = []
let handle
let lockStat
function target(name) {
  let current = base
  for (const part of name.split('/')) {
    ensure(/^[a-zA-Z0-9._-]+$/.test(part) && !['.', '..'].includes(part), 'Invalid path')
    current = path.join(current, part)
    const entry = stat(current)
    if (!entry) continue
    ensure(!entry.isSymbolicLink(), 'Linked file or directory refused at ' + name)
    ensure(entry.isDirectory() || entry.isFile(), 'Unexpected file type at ' + name)
  }
  return current
}
function node(args) {
  const result = spawnSync(process.execPath, args, { cwd: base, encoding: 'utf8', timeout: 30000,
    windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'], maxBuffer: 2 * 1024 * 1024 })
  ensure(result.status === 0, 'Check failed. Review the local command: node ' + args.join(' '))
  return result.stdout.trim()
}
function getPart(md, id, lang) {
  const start = '<!-- FF41:' + id + ' -->\n```' + lang + '\n'
  const end = '\n```\n<!-- /FF41:' + id + ' -->'
  ensure(md.split(start).length === 2 && md.split(end).length === 2 && md.indexOf(start) < md.indexOf(end),
    'Malformed package section ' + id)
  return md.split(start)[1].split(end)[0] + '\n'
}
function snapshot(names) {
  return names.map(f => digest(fs.readFileSync(target(f)))).join('\n')
}
function putMissing(file, data) {
  const fd = fs.openSync(target(file), 'wx')
  try {
    created.push({ file, data, identity: fs.fstatSync(fd) })
    fs.writeFileSync(fd, data)
    fs.fsyncSync(fd)
  } finally { fs.closeSync(fd) }
}
function sameFile(a, b) {
  return a && b && !a.isSymbolicLink() && a.dev === b.dev && a.ino === b.ino
}

try {
  ensure(Number(process.versions.node.split('.')[0]) >= 24, 'This kit uses Node 24 or later.')
  ensure(['--check', '--install'].includes(op) && !extra.length, 'Usage: node FlowForge-v41/install.mjs --check or --install')
  ensure(base !== fs.realpathSync(bundle), 'Run from the project root, outside the kit folder.')
  const payload = path.join(bundle, 'payload', doc)
  ensure(!stat(path.dirname(payload))?.isSymbolicLink() && stat(payload)?.isFile(), 'Missing or linked package payload.')
  const md = norm(read(payload)) + '\n'
  ensure(digest(norm(md)) === sha, 'Package differs from the supplied v4.1 revision.')
  const helper = getPart(md, 'selector', 'js')
  const rule = getPart(md, 'rule', 'md')
  const dirs = ['.clinerules', '.cline/rules'].filter(d => {
    const entry = stat(target(d))
    return entry?.isDirectory() && stat(target(d + '/01-flowforge.md'))?.isFile()
  })
  ensure(dirs.length === 1, 'Expected one live 01-flowforge.md rule directory. Check the workspace root and active rules.')
  const rulePath = dirs[0] + '/03-flowforge-v41.md'
  const protectedFiles = ['FLOWFORGE.md', '.flowforge/batch.mjs', dirs[0] + '/01-flowforge.md',
    'evidence/B14/verification.json', 'evidence/B14/summary.md']
  const daily = dirs[0] + '/02-flowforge-daily.md'
  if (stat(target(daily))) protectedFiles.push(daily)
  for (const f of protectedFiles) ensure(stat(target(f))?.isFile(), 'Missing live file ' + f + '. Check the project root and B14 history.')
  ensure(!stat(target(lock)), 'Controller lock exists. Leave it in place and wait for a safe boundary.')
  if (op === '--install') {
    handle = fs.openSync(target(lock), 'wx')
    lockStat = fs.fstatSync(handle)
  }
  const initial = snapshot(protectedFiles)
  const status = node(['.flowforge/batch.mjs', 'status'])
  const parsed = /^(\d+)\/66 complete\. (?:- \[ \] (B\d\d) \| (TODO|BLOCKED|ACTIVE) \| [^\n\r]*|All done\.)$/.exec(status)
  ensure(parsed, 'Unexpected status response. Review the existing controller before installation.')
  const n = Number(parsed[1])
  ensure(n >= 14 && n <= 66 && (parsed[2] ? Number(parsed[2].slice(1)) === n + 1 : n === 66),
    'Need the live ledger with B14 complete. Do not import the audit count into a fresh copy.')
  ensure(parsed[3] !== 'ACTIVE', 'Finish or safely hand off the current batch first. No installation during active work.')
  const b14 = JSON.parse(read(target('evidence/B14/verification.json')).replace(/^\uFEFF/, ''))
  ensure(b14.batch === 'B14' && b14.passed === true && Array.isArray(b14.checks) && b14.checks.length &&
    b14.checks.every(c => c?.exitCode === 0) && read(target('evidence/B14/summary.md')).trim().length >= 100,
    'B14 proof is missing or inconsistent. Reconcile local history before installing.')
  log('Local ledger ' + n + '/66. ' + (parsed[2] ? parsed[2] + ' ' + parsed[3] : 'All B items done.'))
  const files = [[doc, md], [selector, helper], [rulePath, rule]]
  const missing = []
  const existing = new Map()
  for (const [file, data] of files) {
    const p = target(file)
    if (!stat(p)) { missing.push([file, data]); continue }
    ensure(stat(p).isFile(), 'Expected a regular file at ' + file)
    const old = read(p)
    ensure((file === doc ? zero(old) : norm(old)) === norm(data),
      'Conflict at ' + file + '. Keep this local file and compare before proceeding.')
    existing.set(file, old)
  }
  if (!existing.has(doc)) {
    const prior = target('evidence/v4.1')
    ensure(!stat(prior) || fs.readdirSync(prior).length === 0,
      'Prior repair evidence found without its supplement. Recover the original working copy first.')
  }
  for (const [file] of files) log((existing.has(file) ? 'Keep ' : 'Add  ') + file)
  const intact = () => snapshot(protectedFiles) === initial && [...existing].every(([p, data]) => read(target(p)) === data)
  ensure(intact(), 'Project changed during preflight.')
  if (op === '--install') {
    for (const [file, data] of missing) {
      ensure(intact(), 'Project changed during installation.')
      putMissing(file, data)
      ensure(read(target(file)) === data, 'Read-back failure for ' + file)
    }
  }
  if (op === '--install' || !missing.length) {
    node(['--check', selector])
    const result = node([selector, 'status'])
    const selected = result.match(/^Repairs \d+\/8\. Selected (R\d\d|B\d\d|none)\.$/m)
    ensure(selected && intact(), 'Check the supplement status and project integrity.')
    log(selected[0])
  }
  log(op === '--install' ? 'Verified. No B or R item was started or completed.' : 'Preflight passed. No files were written.')
} catch (error) {
  process.exitCode = 1
  console.error('Stopped. ' + error.message)
  for (const { file, data, identity } of created.reverse()) {
    try {
      const p = target(file)
      if (sameFile(stat(p), identity) && read(p) === data) fs.unlinkSync(p)
      else console.error('Preserved changed or partial new file for review: ' + file)
    } catch { console.error('Inspect new file: ' + file) }
  }
} finally {
  if (handle !== undefined) {
    fs.closeSync(handle)
    const p = target(lock)
    if (sameFile(stat(p), lockStat)) fs.unlinkSync(p)
    else { console.error('Lock changed during installation. Inspect it before continuing.'); process.exitCode = 1 }
  }
}
