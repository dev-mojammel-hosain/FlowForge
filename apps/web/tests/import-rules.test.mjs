import test from 'node:test'
import assert from 'node:assert/strict'

import {
  ACCEPTED_EXTENSIONS,
  ACCEPTED_TYPES,
  MAX_BYTES,
  classifyFile,
  extensionOf,
  formatBytes,
  formatDuration,
  stageAfterChosen,
} from '../src/components/import/import-rules.ts'

test('only one supported recording family is accepted', () => {
  assert.deepEqual([...ACCEPTED_TYPES], ['video/mp4', 'video/webm', 'video/quicktime'])
  assert.deepEqual([...ACCEPTED_EXTENSIONS], ['.mp4', '.webm', '.mov'])
  assert.deepEqual(classifyFile({ name: 'clip.mp4', size: 2048, type: 'video/mp4' }), { ok: true })
  assert.deepEqual(classifyFile({ name: 'clip.webm', size: 2048, type: 'video/webm' }), { ok: true })
  assert.deepEqual(classifyFile({ name: 'clip.mov', size: 2048, type: 'video/quicktime' }), { ok: true })
  // A known extension is enough even when the browser reports an empty type.
  assert.deepEqual(classifyFile({ name: 'clip.mp4', size: 2048, type: '' }), { ok: true })
})

test('unsupported files and empty files are refused before any read', () => {
  const pdf = classifyFile({ name: 'invoice.pdf', size: 2048, type: 'application/pdf' })
  assert.equal(pdf.ok, false)
  assert.equal(pdf.ok === false ? pdf.problem : null, 'type')

  const image = classifyFile({ name: 'frame.png', size: 2048, type: 'image/png' })
  assert.equal(image.ok, false)

  const empty = classifyFile({ name: 'clip.mp4', size: 0, type: 'video/mp4' })
  assert.equal(empty.ok, false)
  assert.equal(empty.ok === false ? empty.problem : null, 'size')

  const oversized = classifyFile({ name: 'clip.mp4', size: MAX_BYTES + 1, type: 'video/mp4' })
  assert.equal(oversized.ok, false)
  assert.equal(oversized.ok === false ? oversized.problem : null, 'size')
  assert.match(oversized.ok === false ? oversized.message : '', /250 MiB/)
})

test('a refused file never advances the stage past empty', () => {
  assert.equal(stageAfterChosen({ ok: true }), 'chosen')
  assert.equal(
    stageAfterChosen({ ok: false, problem: 'type', message: 'no' }),
    'empty',
  )
})

test('byte and duration formatting never invents a value', () => {
  assert.equal(formatBytes(512), '512 B')
  assert.equal(formatBytes(1536), '1.5 KiB')
  assert.equal(formatBytes(1024 * 1024 * 12), '12 MiB')
  assert.equal(formatBytes(Number.NaN), 'unknown')
  assert.equal(formatDuration(93_000), '1:33')
  assert.equal(formatDuration(3_723_000), '1:02:03')
  assert.equal(formatDuration(null), 'unknown')
  assert.equal(formatDuration(Number.POSITIVE_INFINITY), 'unknown')
  assert.equal(extensionOf('Folder.Name.MP4'), '.mp4')
  assert.equal(extensionOf('no-extension'), '')
})
