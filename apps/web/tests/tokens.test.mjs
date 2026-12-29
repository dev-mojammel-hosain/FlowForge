import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const css = readFileSync(new URL('../src/styles/tokens.css', import.meta.url), 'utf8')

const D01_COLOURS = {
  'intent-primary': '#006249',
  'intent-primary-hover': '#00523d',
  'intent-primary-pressed': '#004635',
  'intent-media-accent': '#9cf2ba',
  'intent-question': '#824900',
  'intent-question-subtle': '#fbf0e1',
  'intent-destructive': '#a52d30',
  'intent-destructive-subtle': '#fbeceb',
  'intent-success-subtle': '#e6f2ea',
  'text-primary': '#16211d',
  'text-secondary': '#4f5d58',
  'text-tertiary': '#5f6c65',
  'text-on-media': '#eef4f1',
  'text-on-media-muted': '#9db2a9',
  'surface-canvas': '#f4f6f3',
  'surface-workspace': '#f4f6f3',
  'surface-editor': '#ffffff',
  'surface-raised': '#fafbf9',
  'surface-neutral': '#ebeeea',
  'surface-media': '#0e1a17',
  'surface-media-raised': '#17251f',
  'border-hairline': '#e5eae4',
  'border-subtle': '#d9e0da',
  'border-control': '#7c8983',
  'border-strong': '#aeb9b3',
  'border-media': '#3c534c',
  'focus-light': '#006249',
  'focus-dark': '#9cf2ba',
}

test('every D01 colour variable is mirrored with its exact value', () => {
  for (const [name, value] of Object.entries(D01_COLOURS)) {
    assert.ok(css.includes(`--${name}: ${value};`), `missing --${name}: ${value}`)
  }
})

test('the stylesheet carries no colour outside the D01 set', () => {
  const used = new Set((css.match(/#[0-9a-fA-F]{6}/g) ?? []).map((value) => value.toLowerCase()))
  const expected = new Set(Object.values(D01_COLOURS))
  for (const value of used) {
    assert.ok(expected.has(value), `unexpected colour ${value} in tokens.css`)
  }
})

test('the 4 px spacing scale, radii and sizes are present', () => {
  for (const step of [0, 4, 8, 12, 16, 20, 24, 28, 32, 40, 48, 56, 64]) {
    assert.ok(css.includes(`--spacing-${step}: ${step}px;`), `missing spacing/${step}`)
  }
  assert.match(css, /--radius-control: 8px;/)
  assert.match(css, /--radius-panel: 12px;/)
  assert.match(css, /--radius-pill: 999px;/)
  assert.match(css, /--size-header: 56px;/)
  assert.match(css, /--size-touch: 44px;/)
  assert.match(css, /--size-row: 40px;/)
})

test('the type ramp mirrors Display to Mono plus the caption step', () => {
  const expected = [
    ['--type-display-size', '28px'],
    ['--type-display-line', '36px'],
    ['--type-display-tracking', '-0.5px'],
    ['--type-title-size', '21px'],
    ['--type-title-line', '28px'],
    ['--type-title-tracking', '-0.3px'],
    ['--type-heading-size', '16px'],
    ['--type-heading-line', '24px'],
    ['--type-body-size', '14px'],
    ['--type-body-line', '21px'],
    ['--type-label-size', '13px'],
    ['--type-label-line', '18px'],
    ['--type-mono-size', '13px'],
    ['--type-mono-line', '18px'],
    ['--type-caption-size', '12px'],
    ['--type-caption-line', '16px'],
  ]
  for (const [name, value] of expected) {
    assert.ok(css.includes(`${name}: ${value};`), `missing ${name}: ${value}`)
  }
})

test('layout widths, elevation and the reduced motion travel are single-sourced', () => {
  assert.match(css, /--layout-rail: 232px;/)
  assert.match(css, /--layout-reading: 720px;/)
  assert.match(css, /--layout-content: 1120px;/)
  assert.match(css, /--elevation-panel: /)
  assert.match(css, /--elevation-popover: /)
  assert.match(css, /--motion-travel: 4px;/)
  assert.match(css, /--motion-travel-panel: 6px;/)
  assert.match(css, /--motion-travel: 0px;/)
})

test('every style file references declared tokens only', () => {
  const declared = new Set((css.match(/^\s+(--[a-z0-9-]+):/gm) ?? []).map((line) => line.trim().replace(/:$/, '')))
  const fontVars = new Set(['--font-inter', '--font-mono'])
  const roots = [path.join(here, '..', 'src'), path.join(here, '..', 'app')]
  const files = []
  const walk = (dir) => {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name)
      if (entry.isDirectory()) walk(full)
      else if (entry.name.endsWith('.css')) files.push(full)
    }
  }
  for (const root of roots) walk(root)
  assert.ok(files.length >= 6, 'the stylesheets must be present')
  const orphans = new Set()
  for (const file of files) {
    const text = readFileSync(file, 'utf8')
    for (const match of text.matchAll(/var\((--[a-z0-9-]+)/g)) {
      const name = match[1]
      if (name === undefined || fontVars.has(name)) continue
      if (!declared.has(name)) orphans.add(`${path.basename(file)}: ${name}`)
    }
  }
  assert.deepEqual([...orphans], [], `undeclared tokens: ${[...orphans].join(', ')}`)
})

test('motion tiers are 120, 180 and 240 ms with reduced overrides', () => {
  assert.match(css, /--motion-control: 120ms;/)
  assert.match(css, /--motion-state: 180ms;/)
  assert.match(css, /--motion-panel: 240ms;/)
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)/)
  assert.match(css, /\[data-reduced-motion='true'\]/)
  assert.match(css, /--motion-control: 1ms;/)
})
