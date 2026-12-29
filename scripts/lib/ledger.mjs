/**
 * Targeted ledger parser for the FlowForge controller file.
 *
 * The verification protocol may read only the row it was asked about. It never
 * rewrites the ledger: checking off work belongs to the controller alone.
 */
import fs from 'node:fs'
import path from 'node:path'

/** One ledger row, exactly as the controller writes it. */
const ROW = /^- \[([ x])\] (B\d\d) \| ([A-Z]+) \| ([^|\r\n]+) \| ([^\r\n]*)$/gm

/** The run token the controller stamps on an ACTIVE row. */
const RUN = /\brun=([a-f0-9]{16})\b/

export const LEDGER_FILE = 'FLOWFORGE.md'

/** Read the ledger and normalise line endings so parsing is platform-stable. */
export function readLedger(root) {
  const file = path.join(root, LEDGER_FILE)
  const text = fs.readFileSync(file, 'utf8').replace(/\r\n/g, '\n')
  return { file, text }
}

/**
 * Return the single row for `id`. Throws for an unknown ID, a malformed ID or a
 * repeated row, so an ambiguous ledger can never be read as a success.
 */
export function parseRow(text, id) {
  if (!/^B\d\d$/.test(String(id))) {
    throw new Error(`Unknown batch ID: ${id} (expected a Bnn batch ID)`)
  }
  const rows = [...text.matchAll(ROW)].filter((match) => match[2] === id)
  if (rows.length === 0) throw new Error(`Unknown batch ID: ${id} (no ledger row)`)
  if (rows.length > 1) throw new Error(`Ambiguous ledger: more than one row for ${id}`)
  const match = rows[0]
  return {
    id,
    checked: match[1] === 'x',
    state: match[3],
    title: match[4].trim(),
    note: match[5],
    token: match[5].match(RUN)?.[1] ?? null,
    raw: match[0],
  }
}

/** Verify mode runs only against a started, unfinished batch with a live token. */
export function requireActive(row) {
  if (row.state !== 'ACTIVE') {
    throw new Error(`${row.id} is ${row.state}, not ACTIVE. Run: node .flowforge/batch.mjs start ${row.id}`)
  }
  if (!row.token) throw new Error(`${row.id} is ACTIVE without a run token. Restart the batch.`)
  return row
}

/** Replay mode is for a closed batch, so the row must already read DONE. */
export function requireDone(row) {
  if (row.state !== 'DONE') {
    throw new Error(`${row.id} is ${row.state}, not DONE. Replay only closes batches.`)
  }
  return row
}
