import test from 'node:test'
import assert from 'node:assert/strict'
import { readdirSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { COMPONENT_MOTION, MOTION_INVENTORY, TEXT_ROLE_MOTION } from '../src/motion/inventory.ts'

const here = path.dirname(fileURLToPath(import.meta.url))
const componentDir = path.join(here, '..', 'src', 'components')
const componentFiles = readdirSync(componentDir)
  .filter((file) => file.endsWith('.tsx') && file !== 'icons.tsx')
  .map((file) => file.replace(/\.tsx$/, ''))

const roles = new Set(MOTION_INVENTORY.map((entry) => entry.role))

test('every component file has exactly one motion inventory entry', () => {
  assert.ok(componentFiles.length >= 15, 'the foundation must ship its primitive files')
  for (const file of componentFiles) {
    assert.ok(roles.has(file), `component ${file}.tsx has no motion entry`)
  }
})

test('every D01 text role has a motion entry', () => {
  for (const role of ['display', 'title', 'heading', 'body', 'label', 'mono']) {
    assert.ok(roles.has(role), `text role ${role} has no motion entry`)
  }
  assert.equal(TEXT_ROLE_MOTION.length, 6)
})

test('the shared motion primitives are inventoried', () => {
  for (const role of ['presence', 'text-transition', 'status-value']) {
    assert.ok(roles.has(role), `primitive ${role} has no motion entry`)
  }
})

test('tiers stay inside the drawn durations and reduced fallbacks are real', () => {
  const limits = { control: 120, state: 180, panel: 240, immediate: 0 }
  for (const entry of MOTION_INVENTORY) {
    assert.ok(entry.durationMs >= 0, `${entry.id} has a negative duration`)
    if (entry.tier === 'immediate') assert.equal(entry.durationMs, 0, `${entry.id} must be immediate`)
    if (entry.role === 'skeleton') {
      assert.equal(entry.durationMs, 1600, 'the shimmer loop is 1.6 s')
    } else {
      assert.ok(entry.durationMs <= limits[entry.tier], `${entry.id} exceeds its ${entry.tier} tier`)
    }
    assert.ok(entry.reduced.trim().length > 10, `${entry.id} needs a written reduced equivalent`)
    assert.match(entry.test, /spec\.ts › .+/, `${entry.id} must name the browser test that observes it`)
    assert.ok(entry.trigger.trim().length > 0, `${entry.id} needs a trigger`)
  }
})

test('animated entries state an immediate or static reduced fallback', () => {
  for (const entry of MOTION_INVENTORY) {
    if (entry.durationMs === 0) continue
    assert.match(
      entry.reduced,
      /Immediate|Instant|Static|instant/i,
      `${entry.id} must describe the drawn reduced equivalent`,
    )
  }
})

test('roles and ids are unique across the inventory', () => {
  const ids = MOTION_INVENTORY.map((entry) => entry.id)
  assert.equal(new Set(ids).size, ids.length, 'entry ids must be unique')
  const seen = new Set()
  for (const entry of MOTION_INVENTORY) {
    assert.ok(!seen.has(entry.role), `duplicate role ${entry.role}`)
    seen.add(entry.role)
  }
  assert.equal(COMPONENT_MOTION.length + TEXT_ROLE_MOTION.length, MOTION_INVENTORY.length)
})

test('primitives are labelled as primitives, not components', () => {
  for (const entry of COMPONENT_MOTION) {
    const expected = ['presence', 'text-transition', 'status-value'].includes(entry.role) ? 'primitive' : 'component'
    assert.equal(entry.kind, expected, `${entry.role} has the wrong kind`)
  }
})
