import test from 'node:test'
import assert from 'node:assert/strict'

import {
  applySnapshot,
  boundaryRows,
  citationSeek,
  clampSeek,
  formatAmount,
  formatTimecode,
  formatTimecodeExact,
  parseSseChunk,
  virtualWindow,
} from '../src/lib/evidence-rules.ts'

test('timecodes are whole seconds in a shared mono column', () => {
  assert.equal(formatTimecode(0), '00:00')
  assert.equal(formatTimecode(41000), '00:41')
  assert.equal(formatTimecode(113000), '01:53')
  assert.equal(formatTimecode(113949), '01:53')
  assert.equal(formatTimecode(-5), '00:00')
  assert.equal(formatTimecode(3600000), '60:00')
  assert.equal(formatTimecodeExact(113000), '1:53.0')
  assert.equal(formatTimecodeExact(113400), '1:53.4')
})

test('seek clamps to the measured duration and an expired citation never seeks', () => {
  assert.equal(clampSeek(41000, 185000), 41000)
  assert.equal(clampSeek(999000, 185000), 185000)
  assert.equal(clampSeek(-40, 185000), 0)
  assert.equal(citationSeek({ absStartMs: 113000, status: 'available' }, 185000), 113000)
  assert.equal(citationSeek({ absStartMs: 113000, status: 'expired' }, 185000), null)
  assert.equal(citationSeek({ absStartMs: 400000, status: 'available' }, 185000), 185000)
})

test('the boundary table changes only the equality row', () => {
  const inclusive = boundaryRows(100000, 'gte')
  const strict = boundaryRows(100000, 'gt')
  assert.deepEqual(
    inclusive.map((row) => row.amountDisplay),
    ['999.99', '1,000.00', '1,000.01'],
  )
  assert.deepEqual(
    inclusive.map((row) => row.triggers),
    [false, true, true],
  )
  assert.deepEqual(
    strict.map((row) => row.triggers),
    [false, false, true],
  )
  assert.deepEqual(inclusive[0], strict[0])
  assert.deepEqual(inclusive[2], strict[2])
  assert.notDeepEqual(inclusive[1], strict[1])
  assert.deepEqual(
    boundaryRows(100000, null).map((row) => row.triggers),
    [false, false, false],
  )
  assert.equal(formatAmount(125000), '1,250.00')
  assert.equal(formatAmount(99999), '999.99')
})

test('ordered snapshots never regress and a terminal state is final', () => {
  const running = { state: 'running', progress: { windows: 1 }, errorCode: null, receivedAt: 100 }
  const repeat = { state: 'running', progress: { windows: 9 }, errorCode: null, receivedAt: 200 }
  const older = { state: 'queued', progress: {}, errorCode: null, receivedAt: 50 }
  const done = { state: 'completed', progress: { windows: 4 }, errorCode: null, receivedAt: 300 }
  const late = { state: 'running', progress: {}, errorCode: null, receivedAt: 400 }
  assert.equal(applySnapshot(null, running), running)
  assert.equal(applySnapshot(running, repeat), running)
  assert.equal(applySnapshot(running, older), running)
  assert.equal(applySnapshot(running, done), done)
  assert.equal(applySnapshot(done, late), done)
})

test('the virtual timeline mounts a bounded fixed-height window', () => {
  const total = 200
  const window = virtualWindow(total, 0, 384, 64)
  assert.equal(window.start, 0)
  assert.ok(window.end <= 10, 'only the visible rows plus overscan are mounted')
  assert.equal(window.totalHeight, total * 64)
  const scrolled = virtualWindow(total, 6400, 384, 64)
  assert.equal(scrolled.offsetY, scrolled.start * 64)
  assert.ok(scrolled.start >= 90)
  assert.ok(scrolled.end - scrolled.start <= 16)
  const nearEnd = virtualWindow(total, 200 * 64, 384, 64)
  assert.equal(nearEnd.end, total)
  assert.deepEqual(virtualWindow(0, 0, 384, 64), { start: 0, end: 0, offsetY: 0, totalHeight: 0 })
})

test('SSE frames parse in order and a partial frame stays buffered', () => {
  const first = parseSseChunk('', 'event: open\ndata: {"analysis_id":"a"}\n\nevent: snapshot\ndata: {"state":"que')
  assert.equal(first.frames.length, 1)
  assert.equal(first.frames[0].event, 'open')
  assert.equal(first.rest, 'event: snapshot\ndata: {"state":"que')
  const second = parseSseChunk(first.rest, 'ued"}\n\n')
  assert.equal(second.frames.length, 1)
  assert.equal(second.frames[0].event, 'snapshot')
  assert.equal(second.frames[0].data, '{"state":"queued"}')
  assert.equal(second.rest, '')
})
