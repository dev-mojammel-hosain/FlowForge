#!/usr/bin/env node
/**
 * FlowForge verification entry point.
 *
 *   npm run verify -- B01    run the registered checks for an ACTIVE batch and
 *                            publish evidence/B01/verification.json on success
 *   npm run check -- B01     replay the registered checks for a DONE batch
 *                            without touching the ledger or the old evidence
 */
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { getChecks } from './lib/registry.mjs'
import { runBatch } from './lib/runner.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const argv = process.argv.slice(2)
const mode = argv.includes('--check') ? 'check' : 'verify'
const id = argv.find((arg) => /^B\d\d$/.test(arg))

if (!id) {
  console.error('Usage: npm run verify -- Bnn   |   npm run check -- Bnn')
  process.exit(2)
}

try {
  const report = runBatch({ root, id, mode, checks: getChecks(id) })
  const verb = mode === 'check' ? 'REPLAY OK' : 'PASS'
  console.log(
    `${verb} ${report.batch} run=${report.run} checks=${report.totals.checks} tests=${report.totals.testsRun} skipped=${report.totals.skipped}`,
  )
  for (const check of report.checks) {
    console.log(`  - ${check.name}: exit ${check.exitCode}, ${check.testsRun} test(s), ${check.durationMs} ms`)
  }
  if (mode === 'verify') console.log(`Evidence: evidence/${report.batch}/verification.json`)
} catch (error) {
  console.error(`FAIL ${id}: ${error.message}`)
  process.exitCode = 1
}
