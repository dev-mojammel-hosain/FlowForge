/**
 * Fixed per-batch check registry.
 *
 * Every batch registers real commands and at least one named assertion. A batch
 * with no entry, no checks or an assertion-less check fails verification rather
 * than passing quietly. Extend it with scripts/add-check.mjs.
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
export const REGISTRY_FILE = path.resolve(here, '..', 'checks', 'registry.json')

/** Read and shape-check the registry file. */
export function loadRegistry(file = REGISTRY_FILE) {
  const raw = fs.readFileSync(file, 'utf8')
  let data
  try {
    data = JSON.parse(raw)
  } catch (error) {
    throw new Error(`Registry is not valid JSON: ${error.message}`)
  }
  if (!data || typeof data !== 'object' || Array.isArray(data)) {
    throw new Error('Registry must be an object keyed by batch ID')
  }
  return data
}

/** Return the checks for `id`, failing loudly when nothing real is registered. */
export function getChecks(id, file = REGISTRY_FILE) {
  if (!/^B\d\d$/.test(String(id))) throw new Error(`Unknown batch ID: ${id} (expected a Bnn batch ID)`)
  const registry = loadRegistry(file)
  if (!Object.hasOwn(registry, id)) throw new Error(`Unknown batch ID: ${id} (no registry entry)`)
  const checks = registry[id]
  if (!Array.isArray(checks) || checks.length === 0) throw new Error(`No checks registered for ${id}`)
  return checks
}

/**
 * Reject a check that could not prove anything: it needs a name, at least one
 * required assertion, a command and an argument list.
 */
export function assertCheckShape(id, check, index) {
  const where = `${id} check ${index + 1}`
  if (!check || typeof check !== 'object' || Array.isArray(check)) throw new Error(`${where} is not an object`)
  if (typeof check.name !== 'string' || check.name.trim() === '') throw new Error(`${where} has no name`)
  if (!Array.isArray(check.assertions) || check.assertions.filter((a) => typeof a === 'string' && a.trim()).length === 0) {
    throw new Error(`Check "${check.name.trim()}" is missing required assertions`)
  }
  if (typeof check.command !== 'string' || check.command.trim() === '') throw new Error(`${where} has no command`)
  if (!Array.isArray(check.args) || check.args.some((a) => typeof a !== 'string')) {
    throw new Error(`${where} has no string argument list`)
  }
  return check
}
