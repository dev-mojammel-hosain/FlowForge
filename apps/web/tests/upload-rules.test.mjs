import test from 'node:test'
import assert from 'node:assert/strict'

import {
  MAX_ATTEMPTS,
  RETRY_DELAYS_MS,
  codecForFile,
  ordinalsForGaps,
  percentOf,
  planParts,
  retryDelay,
  shortReceipt,
} from '../src/components/import/upload-queue.ts'

test('parts tile the file exactly, with a bounded final tail', () => {
  const parts = planParts(20_000, 8192)
  assert.deepEqual(parts, [
    { ordinal: 0, offset: 0, length: 8192 },
    { ordinal: 1, offset: 8192, length: 8192 },
    { ordinal: 2, offset: 16_384, length: 3616 },
  ])
  assert.equal(parts.reduce((total, part) => total + part.length, 0), 20_000)

  const exact = planParts(16_384, 8192)
  assert.equal(exact.length, 2)
  assert.equal(exact[1]?.length, 8192)
})

test('impossible plans produce no parts instead of a broken queue', () => {
  assert.deepEqual(planParts(0, 8192), [])
  assert.deepEqual(planParts(-5, 8192), [])
  assert.deepEqual(planParts(1024, 0), [])
  assert.deepEqual(planParts(Number.NaN, 8192), [])
})

test('retry delays are finite and stop', () => {
  assert.deepEqual([...RETRY_DELAYS_MS], [300, 900, 2000])
  assert.equal(retryDelay(1), 300)
  assert.equal(retryDelay(2), 900)
  assert.equal(retryDelay(3), 2000)
  assert.equal(retryDelay(4), null)
  assert.equal(MAX_ATTEMPTS, 4)
})

test('a gap maps to the ordinals that cover it', () => {
  assert.deepEqual(ordinalsForGaps([{ start: 8192, length: 8192 }], 8192), [1])
  assert.deepEqual(ordinalsForGaps([{ start: 0, length: 20_000 }], 8192), [0, 1, 2])
  assert.deepEqual(ordinalsForGaps([{ start: 4000, length: 9000 }], 8192), [0, 1])
  assert.deepEqual(ordinalsForGaps([], 8192), [])
  assert.deepEqual(ordinalsForGaps([{ start: 0, length: 0 }], 8192), [])
})

test('the codec label describes the file or stays unknown', () => {
  assert.equal(codecForFile('clip.webm', ''), 'vp9')
  assert.equal(codecForFile('clip.mp4', ''), 'h264')
  assert.equal(codecForFile('clip.mov', 'video/quicktime'), 'h264')
  assert.equal(codecForFile('clip.bin', 'application/octet-stream'), 'unknown')
})

test('progress and receipts never invent a value', () => {
  assert.equal(percentOf(50, 200), 25)
  assert.equal(percentOf(0, 0), 0)
  assert.equal(percentOf(500, 200), 100)
  assert.equal(shortReceipt('a1b2c3d4-e5f6'), 'a1b2c3d4')
  assert.equal(shortReceipt('abc'), '')
})
