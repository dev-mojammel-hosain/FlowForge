/**
 * Pure rules for the workflow list editor (B17, D07).
 *
 * Everything here is deterministic and free of React: money is parsed from
 * exact decimal text by string arithmetic (never a float conversion), pasted
 * executable expressions are refused, a comparison change keeps its target,
 * boundary cases move only equality, undo and redo restore the graph while the
 * evidence links kept in the draft layout stay intact, and any edit makes the
 * previously compiled decision stale until the draft is saved and recompiled.
 */

export type IrValue = unknown

export interface IrNode {
  readonly id: string
  readonly op: string
  readonly args: Readonly<Record<string, IrValue>>
}

export interface IrEdge {
  readonly from: string
  readonly port: string
  readonly to: string
}

export interface IrGraph {
  readonly schema: string
  readonly name: string
  readonly trigger: { readonly kind: string; readonly accept: readonly string[] }
  readonly policy: Readonly<Record<string, unknown>>
  readonly nodes: readonly IrNode[]
  readonly edges: readonly IrEdge[]
}

export type Operator = 'gt' | 'gte' | 'lt' | 'lte' | 'eq'

export const OPERATOR_LABELS: Readonly<Record<Operator, string>> = {
  gt: 'Greater than',
  gte: 'Greater than or equal to',
  lt: 'Less than',
  lte: 'Less than or equal to',
  eq: 'Is equal to',
}

export const OPERATOR_SENTENCES: Readonly<Record<Operator, string>> = {
  gt: 'greater than',
  gte: 'greater than or equal to',
  lt: 'less than',
  lte: 'less than or equal to',
  eq: 'is equal to',
}

const STEP_LABELS: Readonly<Record<string, string>> = {
  'input.document': 'Open document',
  'invoice.extract': 'Read invoice',
  'input.record': 'Read record',
  'sheets.append': 'Append row',
  'condition.if': 'Check amount',
  'slack.post': 'Notify finance',
  finish: 'Finish',
}

/** A pasted expression is refused anywhere a value is typed. */
const EXPRESSION = /(\$\{|\{\{|^\s*eval\s*\(|javascript:|data:|file:\/\/|https?:\/\/)/i

export function isPastedExpression(text: string): boolean {
  return EXPRESSION.test(text)
}

export function opBase(op: string): string {
  const [base] = op.split('@', 1)
  return base ?? op
}

export function opVersion(op: string): string {
  const at = op.indexOf('@')
  return at < 0 ? '' : op.slice(at + 1)
}

export function stepLabel(op: string): string {
  return STEP_LABELS[opBase(op)] ?? opBase(op)
}

export interface ParsedMoney {
  readonly ok: boolean
  readonly minor: number
  readonly message: string | null
}

/**
 * Exact decimal entry to integer minor units by string arithmetic.
 * `1000` -> 100000, `1000.5` -> 100050, `1,000.00` -> 100000. A third decimal,
 * a sign, an exponent or an expression is refused rather than rounded.
 */
export function parseMoneyToMinor(text: string): ParsedMoney {
  const raw = text.trim()
  if (raw === '') return { ok: false, minor: 0, message: 'Enter an amount in your currency.' }
  if (isPastedExpression(raw)) {
    return { ok: false, minor: 0, message: 'That looks like code, not an amount.' }
  }
  const cleaned = raw.replace(/,/g, '')
  const match = /^(\d{1,12})(?:\.(\d{0,2}))?$/.exec(cleaned)
  if (match === null) {
    return { ok: false, minor: 0, message: 'Use digits with at most two decimal places, such as 1000.00.' }
  }
  const whole = Number.parseInt(match[1] ?? '0', 10)
  const fraction = (match[2] ?? '').padEnd(2, '0')
  const minor = whole * 100 + Number.parseInt(fraction === '' ? '0' : fraction, 10)
  if (!Number.isSafeInteger(minor)) {
    return { ok: false, minor: 0, message: 'That amount is larger than a safe integer.' }
  }
  return { ok: true, minor, message: null }
}

/** `1000.00` without grouping, matching the server expectation text. */
export function formatMinor(minor: number): string {
  const safe = Number.isFinite(minor) ? Math.trunc(minor) : 0
  const sign = safe < 0 ? '-' : ''
  const value = Math.abs(safe)
  return `${sign}${Math.floor(value / 100)}.${String(value % 100).padStart(2, '0')}`
}

export function minorToInputText(minor: number): string {
  return formatMinor(minor)
}

export function moneyLabel(minor: number, currency: string): string {
  return `${currency} ${formatMinor(minor)}`
}

/** Ordered steps along the executable path: next edges first, then true/false. */
export function orderedSteps(graph: IrGraph): readonly IrNode[] {
  const nodes = new Map(graph.nodes.map((node) => [node.id, node] as const))
  const outgoing = new Map<string, Map<string, string>>()
  for (const edge of graph.edges) {
    const ports = outgoing.get(edge.from) ?? new Map<string, string>()
    ports.set(edge.port, edge.to)
    outgoing.set(edge.from, ports)
  }
  const incoming = new Map<string, number>()
  for (const node of graph.nodes) incoming.set(node.id, 0)
  for (const edge of graph.edges) {
    if (incoming.has(edge.to)) incoming.set(edge.to, (incoming.get(edge.to) ?? 0) + 1)
  }
  const start = [...incoming.entries()].filter(([, count]) => count === 0).map(([id]) => id)[0]
  if (start === undefined) return []
  const seen = new Set<string>()
  const ordered: IrNode[] = []
  const queue: string[] = [start]
  while (queue.length > 0) {
    const id = queue.shift() as string
    if (seen.has(id)) continue
    seen.add(id)
    const node = nodes.get(id)
    if (node !== undefined) ordered.push(node)
    const ports = outgoing.get(id)
    if (ports === undefined) continue
    for (const port of ['next', 'true', 'false']) {
      const target = ports.get(port)
      if (target !== undefined && !seen.has(target)) queue.push(target)
    }
  }
  return ordered
}

export interface Comparison {
  readonly nodeId: string
  readonly operator: Operator
  readonly variableRef: string | null
  readonly thresholdMinor: number | null
  readonly thresholdIndex: number
}

function isInt(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value) && Math.abs(value) <= 2 ** 53 - 1
}

function literalOf(value: unknown): unknown {
  if (typeof value === 'object' && value !== null && !Array.isArray(value)) {
    const record = value as Record<string, unknown>
    if (Object.keys(record).length === 1 && 'literal' in record) return record.literal
  }
  return value
}

function refOf(value: unknown): string | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null
  const record = value as Record<string, unknown>
  const keys = Object.keys(record)
  if (keys.length !== 1) return null
  const key = keys[0]
  if ((key === 'ref' || key === '$ref') && typeof record[key] === 'string') return record[key] as string
  return null
}

/** The threshold comparison of a condition step, if it has one. */
export function comparisonOf(graph: IrGraph, nodeId: string): Comparison | null {
  const node = graph.nodes.find((item) => item.id === nodeId)
  if (node === undefined || opBase(node.op) !== 'condition.if') return null
  const predicate = node.args.predicate
  if (typeof predicate !== 'object' || predicate === null || Array.isArray(predicate)) return null
  const entries = Object.entries(predicate as Record<string, unknown>)
  if (entries.length !== 1) return null
  const entry = entries[0]
  if (entry === undefined) return null
  const [operator, operands] = entry
  if (!(operator in OPERATOR_LABELS) || !Array.isArray(operands) || operands.length !== 2) return null
  for (const index of [0, 1]) {
    const literal = literalOf(operands[index])
    if (!isInt(literal)) continue
    const other = operands[1 - index]
    return {
      nodeId,
      operator: operator as Operator,
      variableRef: refOf(other),
      thresholdMinor: literal,
      thresholdIndex: index,
    }
  }
  return null
}

/** The first condition step that holds a threshold comparison. */
export function firstComparison(graph: IrGraph): Comparison | null {
  for (const node of orderedSteps(graph)) {
    if (opBase(node.op) !== 'condition.if') continue
    const comparison = comparisonOf(graph, node.id)
    if (comparison !== null) return comparison
  }
  return null
}

function replaceArgs(
  graph: IrGraph,
  nodeId: string,
  update: (args: Record<string, unknown>) => Record<string, unknown>,
): IrGraph {
  return {
    ...graph,
    nodes: graph.nodes.map((node) =>
      node.id === nodeId
        ? {
            ...node,
            args: update(JSON.parse(JSON.stringify(node.args)) as Record<string, unknown>),
          }
        : node,
    ),
  }
}

/** Change only the operator; the compared target and the threshold stay put. */
export function setComparison(graph: IrGraph, nodeId: string, operator: Operator): IrGraph {
  const comparison = comparisonOf(graph, nodeId)
  if (comparison === null) return graph
  const node = graph.nodes.find((item) => item.id === nodeId)
  if (node === undefined) return graph
  const predicate = (node.args.predicate ?? {}) as Record<string, unknown>
  const operands = predicate[comparison.operator]
  return replaceArgs(graph, nodeId, (args) => ({ ...args, predicate: { [operator]: operands } }))
}

/** Replace the integer threshold in place, keeping the variable on its side. */
export function setThreshold(graph: IrGraph, nodeId: string, minor: number): IrGraph {
  const comparison = comparisonOf(graph, nodeId)
  if (comparison === null) return graph
  const node = graph.nodes.find((item) => item.id === nodeId)
  if (node === undefined) return graph
  const predicate = (node.args.predicate ?? {}) as Record<string, unknown>
  const operands = [...((predicate[comparison.operator] as unknown[]) ?? [])]
  if (operands.length !== 2) return graph
  const current = operands[comparison.thresholdIndex]
  operands[comparison.thresholdIndex] =
    typeof current === 'object' && current !== null ? { ...(current as object), literal: minor } : minor
  return replaceArgs(graph, nodeId, (args) => ({ ...args, predicate: { [comparison.operator]: operands } }))
}

/** Point an effect at another confirmed simulation target. */
export function setTarget(graph: IrGraph, nodeId: string, target: string): IrGraph {
  return replaceArgs(graph, nodeId, (args) => ({ ...args, target: { literal: target } }))
}

export function targetOf(graph: IrGraph, nodeId: string): string | null {
  const node = graph.nodes.find((item) => item.id === nodeId)
  if (node === undefined) return null
  const raw = literalOf(node.args.target)
  return typeof raw === 'string' ? raw : null
}

export function setPolicyCurrency(graph: IrGraph, currency: string): IrGraph {
  return { ...graph, policy: { ...graph.policy, currency } }
}

export function policyCurrency(graph: IrGraph): string {
  const value = graph.policy.currency
  return typeof value === 'string' ? value : ''
}

export function allowedTargets(graph: IrGraph): readonly string[] {
  const raw = graph.policy.allowed_targets
  return Array.isArray(raw) ? raw.filter((item): item is string => typeof item === 'string') : []
}

/** Below, at and above a threshold; only equality depends on the operator. */
export interface BoundaryCase {
  readonly position: 'below' | 'at' | 'above'
  readonly amountMinor: number
  readonly triggers: boolean
}

export function compareValue(operator: Operator, left: number, right: number): boolean {
  switch (operator) {
    case 'gt':
      return left > right
    case 'gte':
      return left >= right
    case 'lt':
      return left < right
    case 'lte':
      return left <= right
    case 'eq':
      return left === right
    default:
      return false
  }
}

export function boundaryCases(thresholdMinor: number, operator: Operator): readonly BoundaryCase[] {
  const rows: readonly ['below' | 'at' | 'above', number][] = [
    ['below', thresholdMinor - 1],
    ['at', thresholdMinor],
    ['above', thresholdMinor + 1],
  ]
  return rows.map(([position, amountMinor]) => ({
    position,
    amountMinor,
    triggers: compareValue(operator, amountMinor, thresholdMinor),
  }))
}

/** Boundary positions whose outcome differs between two operators. */
export function affectedBoundaryPositions(
  thresholdMinor: number,
  previous: Operator,
  next: Operator,
): readonly ('below' | 'at' | 'above')[] {
  const before = boundaryCases(thresholdMinor, previous)
  const after = boundaryCases(thresholdMinor, next)
  return after.filter((row, index) => row.triggers !== before[index]?.triggers).map((row) => row.position)
}

/** How a value inside a step is bound: shape plus a written label, never colour alone. */
export type BindingKind = 'variable' | 'constant' | 'secret' | 'expression' | 'unresolved'

export interface Binding {
  readonly kind: BindingKind
  readonly label: string
  readonly shape: 'diamond' | 'square' | 'key' | 'pill' | 'ring'
  readonly detail: string
  readonly reference: string | null
}

const BINDING_COPY: Readonly<Record<BindingKind, { readonly label: string; readonly shape: Binding['shape'] }>> = {
  variable: { label: 'Variable', shape: 'diamond' },
  constant: { label: 'Confirmed constant', shape: 'square' },
  secret: { label: 'Secret handle', shape: 'key' },
  expression: { label: 'Typed expression', shape: 'pill' },
  unresolved: { label: 'Unresolved mapping', shape: 'ring' },
}

function binding(kind: BindingKind, detail: string, reference: string | null): Binding {
  const copy = BINDING_COPY[kind]
  return { kind, label: copy.label, shape: copy.shape, detail, reference }
}

/**
 * Classify one argument value. A `ref` is a variable and must name a declared
 * producer; a `literal` is a confirmed constant; a `secret` is only ever shown
 * as a handle; `concat` and `money_2dp` are the closed typed expressions.
 */
export function describeBinding(graph: IrGraph, value: unknown): Binding {
  if (typeof value === 'object' && value !== null && !Array.isArray(value)) {
    const record = value as Record<string, unknown>
    const keys = Object.keys(record)
    if (keys.length === 1) {
      const key = keys[0]
      if (key === undefined) return binding('unresolved', 'This value has no typed binding yet.', null)
      if (key === 'ref' || key === '$ref') {
        const name = record[key]
        if (typeof name !== 'string') return binding('unresolved', 'A reference needs a field name.', null)
        const producer = name.split('.', 1)[0]
        if (!graph.nodes.some((node) => node.id === producer)) {
          return binding('unresolved', `${name} has no producing step.`, name)
        }
        return binding('variable', `Read from ${name}`, name)
      }
      if (key === 'literal') {
        const literal = record.literal
        const shown = typeof literal === 'string' ? `“${literal}”` : JSON.stringify(literal)
        return binding('constant', `Confirmed constant ${shown}`, null)
      }
      if (key === 'secret') return binding('secret', 'Stored secret handle; the value is never shown.', null)
      if (key === 'concat') return binding('expression', 'Joined text parts in a fixed order.', null)
      if (key === 'money_2dp') return binding('expression', 'Integer minor units shown with two decimals.', null)
      if (key in OPERATOR_LABELS) return binding('expression', 'Typed comparison of two operands.', null)
    }
  }
  if (typeof value === 'string') return binding('constant', `Confirmed constant “${value}”`, null)
  if (typeof value === 'number' || typeof value === 'boolean') {
    return binding('constant', `Confirmed constant ${String(value)}`, null)
  }
  return binding('unresolved', 'This value has no typed binding yet.', null)
}

export interface ScenarioInputText {
  readonly invoiceId: string
  readonly supplierCode: string
  readonly issueDate: string
  readonly amount: string
  readonly currency: string
}

export interface ScenarioInputResult {
  readonly ok: boolean
  readonly issues: Readonly<Record<string, string>>
  readonly inputs: Readonly<Record<string, unknown>>
}

/**
 * Build the typed scenario inputs from form text. Money is an integer count of
 * minor units and every text field refuses a pasted expression.
 */
export function buildScenarioInputs(text: ScenarioInputText): ScenarioInputResult {
  const issues: Record<string, string> = {}
  const money = parseMoneyToMinor(text.amount)
  if (!money.ok && money.message !== null) issues['bill.amount_minor'] = money.message
  const invoiceId = text.invoiceId.trim()
  const supplierCode = text.supplierCode.trim()
  const issueDate = text.issueDate.trim()
  const currency = text.currency.trim().toUpperCase()
  if (invoiceId === '') issues['bill.invoice_id'] = 'Enter an invoice id.'
  else if (isPastedExpression(invoiceId)) issues['bill.invoice_id'] = 'That looks like code, not a sample value.'
  if (supplierCode === '') issues['bill.supplier_code'] = 'Enter a supplier code.'
  else if (isPastedExpression(supplierCode)) {
    issues['bill.supplier_code'] = 'That looks like code, not a sample value.'
  }
  if (isPastedExpression(issueDate)) issues['bill.issue_date'] = 'That looks like code, not a sample value.'
  else if (!/^\d{4}-\d{2}-\d{2}$/.test(issueDate)) issues['bill.issue_date'] = 'Use a date shaped YYYY-MM-DD.'
  if (isPastedExpression(currency)) issues['bill.currency'] = 'That looks like code, not a sample value.'
  else if (!/^[A-Z]{3}$/.test(currency)) issues['bill.currency'] = 'Use a three-letter currency such as USD.'
  const inputs: Record<string, unknown> = {}
  if (money.ok) inputs['bill.amount_minor'] = money.minor
  if (issues['bill.invoice_id'] === undefined) inputs['bill.invoice_id'] = invoiceId
  if (issues['bill.supplier_code'] === undefined) inputs['bill.supplier_code'] = supplierCode
  if (issues['bill.issue_date'] === undefined) inputs['bill.issue_date'] = issueDate
  if (issues['bill.currency'] === undefined) inputs['bill.currency'] = currency
  return { ok: Object.keys(issues).length === 0, issues, inputs }
}

/** Read typed inputs back into form text without losing a minor unit. */
export function scenarioInputText(inputs: Readonly<Record<string, unknown>>): ScenarioInputText {
  const text = (field: string): string => (typeof inputs[field] === 'string' ? (inputs[field] as string) : '')
  const amount = inputs['bill.amount_minor']
  return {
    invoiceId: text('bill.invoice_id'),
    supplierCode: text('bill.supplier_code'),
    issueDate: text('bill.issue_date'),
    amount: typeof amount === 'number' && Number.isInteger(amount) ? formatMinor(amount) : '',
    currency: text('bill.currency'),
  }
}

/** Override one reference with a boundary amount for a generated case. */
export function withBoundaryAmount(
  inputs: Readonly<Record<string, unknown>>,
  reference: string,
  amountMinor: number,
): Record<string, unknown> {
  return { ...inputs, [reference]: amountMinor }
}

export interface ExpectedView {
  readonly status: string
  readonly reason: string | null
  readonly rows: number
  readonly messages: number
  readonly missingInputs: readonly string[]
  readonly path: readonly string[]
}

const BLOCK_COPY: Readonly<Record<string, string>> = {
  currency_missing: 'The policy has no currency, so the run stops before effects.',
  currency_mismatch: 'The sample currency differs from the policy currency, so the run stops before effects.',
  missing_input: 'A required sample value is missing, so the run stops before effects.',
  draft_uncompilable: 'The draft does not compile yet, so no effects are expected.',
  wrong_type: 'A compared value has the wrong type, so no effects are expected.',
}

export function expectationSummary(expected: ExpectedView): string {
  if (expected.status !== 'evaluated') {
    const reason = expected.reason ?? 'blocked'
    return BLOCK_COPY[reason] ?? 'The scenario is blocked before any effect.'
  }
  const rows = `${expected.rows} row${expected.rows === 1 ? '' : 's'}`
  const messages = `${expected.messages} message${expected.messages === 1 ? '' : 's'}`
  return `${rows} appended, ${messages} posted`
}

export interface HistoryEntry<T> {
  readonly past: readonly T[]
  readonly present: T
  readonly future: readonly T[]
}

export function startHistory<T>(present: T): HistoryEntry<T> {
  return { past: [], present, future: [] }
}

export function pushHistory<T>(history: HistoryEntry<T>, next: T, limit = 40): HistoryEntry<T> {
  if (next === history.present) return history
  const past = [...history.past, history.present].slice(-limit)
  return { past, present: next, future: [] }
}

export function canUndo<T>(history: HistoryEntry<T>): boolean {
  return history.past.length > 0
}

export function canRedo<T>(history: HistoryEntry<T>): boolean {
  return history.future.length > 0
}

export function undoHistory<T>(history: HistoryEntry<T>): HistoryEntry<T> {
  if (history.past.length === 0) return history
  const previous = history.past[history.past.length - 1] as T
  return {
    past: history.past.slice(0, -1),
    present: previous,
    future: [history.present, ...history.future],
  }
}

export function redoHistory<T>(history: HistoryEntry<T>): HistoryEntry<T> {
  if (history.future.length === 0) return history
  const next = history.future[0] as T
  return {
    past: [...history.past, history.present],
    present: next,
    future: history.future.slice(1),
  }
}

export interface DecisionStamp {
  readonly revision: number
  readonly workflowIdentity: string
  readonly decisionIdentity: string
}

/**
 * A compiled decision is current only while the saved graph is what was
 * compiled. Any edit, undo or redo makes the stamp stale until a fresh save.
 */
export function decisionState(
  stamp: DecisionStamp | null,
  savedGraph: unknown,
  compiledGraph: unknown,
  savedRevision: number,
): 'current' | 'stale' | 'none' {
  if (stamp === null) return 'none'
  if (stamp.revision !== savedRevision) return 'stale'
  if (graphSignature(savedGraph as IrGraph) !== graphSignature(compiledGraph as IrGraph)) return 'stale'
  return 'current'
}

/** Comparable graph text used for dirty checks and conflict detection. */
export function graphSignature(graph: IrGraph): string {
  return JSON.stringify({
    schema: graph.schema,
    name: graph.name,
    trigger: graph.trigger,
    policy: graph.policy,
    nodes: graph.nodes,
    edges: graph.edges,
  })
}
