#!/usr/bin/env node
/**
 * Register a real check for a batch.
 *
 *   node scripts/add-check.mjs B02 "check name" "required assertion" \
 *     -- node --test --test-reporter=tap tests/example.test.mjs
 *
 * Add --dry-run to print the entry without writing it. The batch ID must exist
 * in FLOWFORGE.md, and a duplicate check name is refused, so a typo cannot
 * quietly register a check that never runs.
 */
import { randomBytes } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseRow, readLedger } from './lib/ledger.mjs'
import { REGISTRY_FILE, loadRegistry } from './lib/registry.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

const usage = [
  'Usage: node scripts/add-check.mjs <Bnn> "<check name>" "<required assertion>" -- <command> [...args]',
  'Flags: --dry-run  print the entry without writing registry.json',
  'Example: node scripts/add-check.mjs B02 "layout smoke" "required file exists" -- node --test --test-reporter=tap tests/example.test.mjs',
].join('\n')

const argv = process.argv.slice(2)
if (argv.includes('--help') || argv.length === 0) {
  console.log(usage)
  process.exit(argv.length === 0 ? 2 : 0)
}

const dryRun = argv.includes('--dry-run')
const rest = argv.filter((arg) => arg !== '--dry-run')
const divider = rest.indexOf('--')

if (divider < 0) {
  console.error(`Missing "--" before the command.\n${usage}`)
  process.exit(2)
}

const [id, name, assertion] = rest.slice(0, divider)
const [command, ...args] = rest.slice(divider + 1)

if (!id || !name || !assertion || !command) {
  console.error(usage)
  process.exit(2)
}

try {
  parseRow(readLedger(root).text, id)

  const registry = loadRegistry()
  const existing = registry[id] ?? []
  const trimmed = name.trim()
  if (existing.some((check) => check.name.trim() === trimmed)) {
    throw new Error(`Check "${trimmed}" is already registered for ${id}`)
  }

  const entry = { name: trimmed, assertions: [assertion.trim()], command, args }
  const next = { ...registry, [id]: [...existing, entry] }
  const ordered = Object.fromEntries(
    Object.keys(next)
      .sort()
      .map((key) => [key, next[key]]),
  )
  const serialised = JSON.stringify(ordered, null, 2) + '\n'

  if (dryRun) {
    console.log(JSON.stringify(entry, null, 2))
    console.log(`(dry run: ${REGISTRY_FILE} unchanged)`)
  } else {
    const temp = path.join(path.dirname(REGISTRY_FILE), `.registry.${randomBytes(6).toString('hex')}.tmp`)
    fs.writeFileSync(temp, serialised, { flag: 'wx' })
    fs.renameSync(temp, REGISTRY_FILE)
    console.log(`Registered for ${id}: ${trimmed}`)
    console.log(`Next: node .flowforge/batch.mjs start ${id} && npm run verify -- ${id}`)
  }
} catch (error) {
  console.error(`Cannot add check: ${error.message}`)
  process.exitCode = 1
}
