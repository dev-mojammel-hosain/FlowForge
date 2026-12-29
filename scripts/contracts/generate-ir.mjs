#!/usr/bin/env node
/**
 * Deterministic generation and drift detection for the typed IR validator (B15).
 *
 *   node scripts/contracts/generate-ir.mjs            verify the generated validator
 *   node scripts/contracts/generate-ir.mjs --write    regenerate it
 *
 * The template is scripts/contracts/ir-validator.template.ts. Schema and limits
 * come from packages/contracts/ir/flowforge-ir-1.json, which the Python compiler
 * built. A hand edit to the generated file fails this check.
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..')
const vectorsFile = path.join(root, 'packages', 'contracts', 'ir', 'flowforge-ir-1.json')
const templateFile = path.join(root, 'scripts', 'contracts', 'ir-validator.template.ts')
const outputFile = path.join(root, 'packages', 'contracts', 'src', 'ir', 'flowforge-ir-1.generated.ts')

function fail(message) {
  console.error(`IR CONTRACTS FAIL: ${message}`)
  process.exit(1)
}

const vectors = JSON.parse(readFileSync(vectorsFile, 'utf8'))
const template = readFileSync(templateFile, 'utf8').replace(/\r\n/g, '\n')
const limits = vectors.limits
if (vectors.schema !== 'flowforge.ir/1') fail('unsupported vectors schema')
if (
  ![limits.nodes, limits.edges, limits.paths, limits.effects, limits.safeInteger].every((value) =>
    Number.isInteger(value),
  )
) {
  fail('limits must be integers')
}

const header = [
  '// GENERATED FILE - do not edit by hand.',
  '// Written by scripts/contracts/generate-ir.mjs from scripts/contracts/ir-validator.template.ts',
  '// and packages/contracts/ir/flowforge-ir-1.json (built by the Python compiler).',
  '// Run `node scripts/contracts/generate-ir.mjs --write` to regenerate.',
  '',
  '',
].join('\n')

const source =
  header +
  template
    .replace('__IR_SCHEMA__', JSON.stringify(vectors.schema))
    .replace('__MAX_NODES__', String(limits.nodes))
    .replace('__MAX_EDGES__', String(limits.edges))
    .replace('__MAX_PATHS__', String(limits.paths))
    .replace('__MAX_EFFECTS__', String(limits.effects))
    .replace('__MAX_SAFE_INT__', String(limits.safeInteger))

if (process.argv.includes('--write')) {
  mkdirSync(path.dirname(outputFile), { recursive: true })
  writeFileSync(outputFile, source, 'utf8')
  console.log(`wrote ${path.relative(root, outputFile)}`)
} else {
  if (!existsSync(outputFile)) fail('generated validator is missing; run with --write')
  const current = readFileSync(outputFile, 'utf8').replace(/\r\n/g, '\n')
  if (current !== source) fail('generated validator drifted from the template or vectors; run with --write')
  console.log(`IR CONTRACTS OK (${vectors.vectors.length} vectors, ${vectors.negatives.length} negatives)`)
}
