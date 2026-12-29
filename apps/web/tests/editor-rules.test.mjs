import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import {
  affectedBoundaryPositions,
  allowedTargets,
  boundaryCases,
  buildScenarioInputs,
  canRedo,
  canUndo,
  comparisonOf,
  decisionState,
  describeBinding,
  expectationSummary,
  firstComparison,
  formatMinor,
  isPastedExpression,
  orderedSteps,
  parseMoneyToMinor,
  policyCurrency,
  pushHistory,
  redoHistory,
  scenarioInputText,
  setComparison,
  setPolicyCurrency,
  setTarget,
  setThreshold,
  startHistory,
  stepLabel,
  targetOf,
  undoHistory,
} from '../src/lib/editor-rules.ts'

const here = path.dirname(fileURLToPath(import.meta.url))
const graph = JSON.parse(
  readFileSync(
    path.join(here, '..', '..', '..', 'services', 'api', 'tests', 'fixtures', 'ir', 'invoice.json'),
    'utf8',
  ),
)

test('money parses from exact decimal text without float conversion', () => {
  assert.deepEqual(parseMoneyToMinor('1000'), { ok: true, minor: 100000, message: null })
  assert.equal(parseMoneyToMinor('999.99').minor, 99999)
  assert.equal(parseMoneyToMinor('1000.00').minor, 100000)
  assert.equal(parseMoneyToMinor('1000.01').minor, 100001)
  assert.equal(parseMoneyToMinor('1000.5').minor, 100050)
  assert.equal(parseMoneyToMinor('1,250.00').minor, 125000)
  assert.equal(parseMoneyToMinor('0.01').minor, 1)
  for (const bad of ['1000.555', '-5', '1e3', '1.000,00', 'abc', '', '12.3.4']) {
    assert.equal(parseMoneyToMinor(bad).ok, false, `${bad} must be refused`)
  }
  assert.equal(parseMoneyToMinor('${7*7}').ok, false)
  assert.equal(formatMinor(100000), '1000.00')
  assert.equal(formatMinor(5), '0.05')
})

test('pasted executable expressions are refused', () => {
  for (const text of ['${7*7}', '{{secret}}', 'eval(1)', 'javascript:void', 'http://evil.test', 'file:///c:/x']) {
    assert.equal(isPastedExpression(text), true, text)
  }
  for (const text of ['INV-043', 'NORTHWIND', 'USD', '2026-12-08']) {
    assert.equal(isPastedExpression(text), false, text)
  }
})

test('steps follow the executable path with readable labels', () => {
  const steps = orderedSteps(graph)
  assert.deepEqual(
    steps.map((node) => node.id),
    ['source', 'bill', 'row', 'large', 'message', 'end'],
  )
  assert.equal(stepLabel('invoice.extract@4'), 'Read invoice')
  assert.equal(stepLabel('sheets.append@3'), 'Append row')
  assert.equal(stepLabel('condition.if@3'), 'Check amount')
  assert.equal(stepLabel('slack.post@3'), 'Notify finance')
})

test('the comparison keeps its target when the operator changes', () => {
  const before = comparisonOf(graph, 'large')
  assert.equal(before.operator, 'gte')
  assert.equal(before.variableRef, 'bill.amount_minor')
  assert.equal(before.thresholdMinor, 100000)
  const changed = setComparison(graph, 'large', 'gt')
  const after = comparisonOf(changed, 'large')
  assert.equal(after.operator, 'gt')
  assert.equal(after.variableRef, 'bill.amount_minor')
  assert.equal(after.thresholdMinor, 100000)
  const node = changed.nodes.find((item) => item.id === 'large')
  assert.deepEqual(node.args.predicate, {
    gt: [{ ref: 'bill.amount_minor' }, { literal: 100000 }],
  })
  // The original graph is untouched.
  assert.equal(comparisonOf(graph, 'large').operator, 'gte')
})

test('only the equality case moves between greater-than and greater-than-or-equal', () => {
  const strict = boundaryCases(100000, 'gt')
  const inclusive = boundaryCases(100000, 'gte')
  assert.deepEqual(
    strict.map((row) => [row.position, row.amountMinor, row.triggers]),
    [
      ['below', 99999, false],
      ['at', 100000, false],
      ['above', 100001, true],
    ],
  )
  assert.equal(inclusive[1].triggers, true)
  assert.deepEqual(affectedBoundaryPositions(100000, 'gt', 'gte'), ['at'])
  assert.deepEqual(affectedBoundaryPositions(100000, 'gte', 'gt'), ['at'])
  assert.deepEqual(affectedBoundaryPositions(100000, 'gte', 'gte'), [])
})

test('threshold and recipient changes keep the rest of the step intact', () => {
  const raised = setThreshold(graph, 'large', 150000)
  assert.equal(comparisonOf(raised, 'large').thresholdMinor, 150000)
  assert.equal(comparisonOf(raised, 'large').variableRef, 'bill.amount_minor')
  assert.deepEqual(allowedTargets(graph), ['ledger', 'finance'])
  assert.equal(targetOf(graph, 'message'), 'finance')
  const moved = setTarget(graph, 'message', 'ops')
  assert.equal(targetOf(moved, 'message'), 'ops')
  assert.deepEqual(
    moved.nodes.find((item) => item.id === 'message').args.text,
    graph.nodes.find((item) => item.id === 'message').args.text,
  )
  assert.equal(targetOf(moved, 'row'), 'ledger')
  assert.equal(policyCurrency(graph), 'USD')
  assert.equal(policyCurrency(setPolicyCurrency(graph, 'EUR')), 'EUR')
})

test('variables, constants, secret handles and unresolved mappings read differently', () => {
  const variable = describeBinding(graph, { ref: 'bill.amount_minor' })
  assert.equal(variable.kind, 'variable')
  assert.equal(variable.label, 'Variable')
  assert.equal(variable.reference, 'bill.amount_minor')
  const constant = describeBinding(graph, { literal: 100000 })
  assert.equal(constant.kind, 'constant')
  assert.equal(constant.label, 'Confirmed constant')
  const secret = describeBinding(graph, { secret: 'top-secret-value' })
  assert.equal(secret.kind, 'secret')
  assert.equal(secret.label, 'Secret handle')
  assert.equal(secret.detail.includes('top-secret-value'), false)
  const unresolved = describeBinding(graph, { ref: 'ghost.amount_minor' })
  assert.equal(unresolved.kind, 'unresolved')
  assert.equal(unresolved.label, 'Unresolved mapping')
  const expression = describeBinding(graph, { concat: [{ literal: 'x' }] })
  assert.equal(expression.kind, 'expression')
})

test('undo and redo restore the graph while a stale decision stays stale', () => {
  const applied = setComparison(graph, 'large', 'gt')
  let history = startHistory(graph)
  assert.equal(canUndo(history), false)
  history = pushHistory(history, applied)
  assert.equal(canUndo(history), true)
  const stamp = { revision: 4, workflowIdentity: 'a'.repeat(64), decisionIdentity: 'b'.repeat(64) }
  assert.equal(decisionState(stamp, graph, graph, 4), 'current')
  assert.equal(decisionState(stamp, applied, graph, 4), 'stale')
  const undone = undoHistory(history)
  assert.equal(comparisonOf(undone.present, 'large').operator, 'gte')
  assert.equal(canRedo(undone), true)
  assert.equal(decisionState(stamp, undone.present, graph, 5), 'stale')
  const redone = redoHistory(undone)
  assert.equal(comparisonOf(redone.present, 'large').operator, 'gt')
  assert.equal(canUndo(startHistory(graph)), false)
  assert.deepEqual(undoHistory(startHistory(graph)).present, graph)
})

test('evidence links live in the layout and no graph edit touches them', () => {
  const layout = {
    positions: { large: { x: 1, y: 2 } },
    evidence: { large: [{ kind: 'answer', label: '$1,000 or more · confirmed' }] },
  }
  const edited = setTarget(setComparison(graph, 'large', 'gt'), 'message', 'ledger')
  assert.deepEqual(layout.evidence, { large: [{ kind: 'answer', label: '$1,000 or more · confirmed' }] })
  assert.equal(JSON.stringify(edited).includes('confirmed'), false)
})

test('typed scenario inputs reject expressions, floats and bad currencies', () => {
  const base = {
    invoiceId: 'INV-044',
    supplierCode: 'NORTHWIND',
    issueDate: '2026-12-08',
    amount: '1000.00',
    currency: 'USD',
  }
  const good = buildScenarioInputs(base)
  assert.equal(good.ok, true)
  assert.deepEqual(good.inputs, {
    'bill.amount_minor': 100000,
    'bill.invoice_id': 'INV-044',
    'bill.supplier_code': 'NORTHWIND',
    'bill.issue_date': '2026-12-08',
    'bill.currency': 'USD',
  })
  assert.equal(Number.isInteger(good.inputs['bill.amount_minor']), true)
  const expressive = buildScenarioInputs({ ...base, invoiceId: '${7*7}' })
  assert.equal(expressive.ok, false)
  assert.match(expressive.issues['bill.invoice_id'], /looks like code/)
  const tooPrecise = buildScenarioInputs({ ...base, amount: '1000.555' })
  assert.equal(tooPrecise.ok, false)
  assert.match(tooPrecise.issues['bill.amount_minor'], /two decimal places/)
  const currency = buildScenarioInputs({ ...base, currency: 'usd1' })
  assert.equal(currency.ok, false)
  assert.match(currency.issues['bill.currency'], /three-letter currency/)
  const date = buildScenarioInputs({ ...base, issueDate: '08/12/2026' })
  assert.equal(date.ok, false)
  assert.match(date.issues['bill.issue_date'], /YYYY-MM-DD/)
  assert.deepEqual(scenarioInputText(good.inputs), base)
})

test('expectation summary names rows and messages or the blocking reason', () => {
  assert.equal(
    expectationSummary({ status: 'evaluated', reason: null, rows: 1, messages: 1, missingInputs: [], path: [] }),
    '1 row appended, 1 message posted',
  )
  assert.equal(
    expectationSummary({ status: 'evaluated', reason: null, rows: 1, messages: 0, missingInputs: [], path: [] }),
    '1 row appended, 0 messages posted',
  )
  assert.match(
    expectationSummary({
      status: 'blocked',
      reason: 'currency_mismatch',
      rows: 0,
      messages: 0,
      missingInputs: [],
      path: [],
    }),
    /currency differs/,
  )
  assert.match(
    expectationSummary({
      status: 'blocked',
      reason: 'missing_input',
      rows: 0,
      messages: 0,
      missingInputs: ['bill.currency'],
      path: [],
    }),
    /sample value is missing/,
  )
})

test('the first comparison is the one the boundary generator varies', () => {
  const comparison = firstComparison(graph)
  assert.equal(comparison.nodeId, 'large')
  assert.equal(comparison.thresholdMinor, 100000)
})
