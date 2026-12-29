// GENERATED FILE - do not edit by hand.
// Written by scripts/contracts/generate-ir.mjs from scripts/contracts/ir-validator.template.ts
// and packages/contracts/ir/flowforge-ir-1.json (built by the Python compiler).
// Run `node scripts/contracts/generate-ir.mjs --write` to regenerate.

import { createHash } from 'node:crypto'

export const IR_SCHEMA = "flowforge.ir/1"
export const MAX_NODES = 30
export const MAX_EDGES = 50
export const MAX_PATHS = 10
export const MAX_EFFECTS = 5
export const MAX_SAFE_INT = 9007199254740991

export type IrIssue = { code: string; path: string; message: string }
export type IrValidation = { executable: boolean; codes: string[]; issues: IrIssue[] }
export type IrIdentities = {
  executable: boolean
  issues: IrIssue[]
  canonical: string | null
  projection: Record<string, unknown> | null
  workflowIdentity: string | null
  decisionIdentity: string | null
}

type Json = null | boolean | number | string | Json[] | { [key: string]: Json }

const NODE_ID = /^[a-z][a-z0-9_]{0,31}$/
const OP_NAME = /^([a-z][a-z0-9_.]*)@([0-9]+)$/
const TOP_KEYS = ['schema', 'name', 'trigger', 'policy', 'nodes', 'edges']
const POLICY_KEYS = ['approval', 'business_key', 'on_missing', 'currency', 'allowed_targets']
const TRIGGER_KEYS = ['kind', 'accept']
const NODE_KEYS = ['id', 'op', 'args']
const EDGE_KEYS = ['from', 'port', 'to']
const INPUT_OPS = new Set(['input.document', 'input.record'])
const EFFECT_OPS = new Set(['sheets.append', 'slack.post'])
const TRIGGER_ACCEPT = new Set(['upload_pdf', 'drive_pdf', 'record'])
const PORTS = new Set(['next', 'true', 'false'])

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function plain(value: unknown): Json {
  if (value === null || typeof value === 'boolean' || typeof value === 'string') return value
  if (typeof value === 'number') {
    if (!Number.isInteger(value)) throw new Error('floats are not allowed')
    if (Math.abs(value) > MAX_SAFE_INT) throw new Error('unsafe integer')
    return value
  }
  if (Array.isArray(value)) return value.map(plain)
  if (isRecord(value)) {
    const out: { [key: string]: Json } = {}
    for (const key of Object.keys(value)) {
      const item = value[key]
      if (item !== undefined) out[key] = plain(item)
    }
    return out
  }
  throw new Error('unsupported JSON value')
}

function serialize(value: Json): string {
  if (value === null) return 'null'
  if (typeof value === 'string' || typeof value === 'boolean') return JSON.stringify(value)
  if (typeof value === 'number') {
    if (!Number.isInteger(value) || Math.abs(value) > MAX_SAFE_INT) throw new Error('unsafe integer')
    return String(value)
  }
  if (Array.isArray(value)) return '[' + value.map(serialize).join(',') + ']'
  const keys = Object.keys(value).sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
  return '{' + keys.map((key) => JSON.stringify(key) + ':' + serialize(value[key] as Json)).join(',') + '}'
}

/** Sorted keys, no insignificant whitespace, integers only (mirrors app.ir.canonical_bytes). */
export function canonicalJson(value: unknown): string {
  return serialize(plain(value))
}

export function sha256Hex(text: string): string {
  return createHash('sha256').update(text, 'utf8').digest('hex')
}

function compareTuple(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0
}

/** The executable projection: no name, no coordinates, no labels (mirrors app.ir.projection_of). */
export function projectionOf(graph: Record<string, unknown>): Record<string, unknown> {
  const trigger = isRecord(graph.trigger) ? graph.trigger : {}
  const policy = isRecord(graph.policy) ? graph.policy : {}
  const accept = Array.isArray(trigger.accept) ? [...new Set(trigger.accept as string[])].sort(compareTuple) : []
  const policyOut: Record<string, unknown> = {}
  for (const key of Object.keys(policy).filter((name) => POLICY_KEYS.includes(name)).sort(compareTuple)) {
    policyOut[key] = policy[key]
  }
  const nodes = (Array.isArray(graph.nodes) ? graph.nodes : [])
    .map((node) => {
      const item = node as Record<string, unknown>
      return { id: item.id, op: item.op, args: isRecord(item.args) ? item.args : {} }
    })
    .sort((a, b) => compareTuple(String(a.id), String(b.id)))
  const edges = (Array.isArray(graph.edges) ? graph.edges : [])
    .map((edge) => {
      const item = edge as Record<string, unknown>
      return { from: item.from, port: item.port, to: item.to }
    })
    .sort(
      (a, b) =>
        compareTuple(String(a.from), String(b.from)) ||
        compareTuple(String(a.port), String(b.port)) ||
        compareTuple(String(a.to), String(b.to)),
    )
  return { schema: IR_SCHEMA, trigger: { kind: trigger.kind, accept }, policy: policyOut, nodes, edges }
}

/** Validate the transport shape and compute canonical bytes and identities. */
export function identitiesOf(graph: unknown): IrIdentities {
  const validation = validateIr(graph)
  if (!validation.executable || !isRecord(graph)) {
    return {
      executable: false,
      issues: validation.issues,
      canonical: null,
      projection: null,
      workflowIdentity: null,
      decisionIdentity: null,
    }
  }
  const projection = projectionOf(graph)
  const canonical = canonicalJson(projection)
  return {
    executable: true,
    issues: [],
    canonical,
    projection,
    workflowIdentity: sha256Hex(canonicalJson({ ...projection, name: graph.name })),
    decisionIdentity: sha256Hex(canonical),
  }
}

/** Transport-side structural guard. The Python compiler stays the authority for arguments and policy. */
export function validateIr(graph: unknown): IrValidation {
  const issues: IrIssue[] = []
  const add = (code: string, path: string, message: string) => {
    issues.push({ code, path, message })
  }
  const finish = (): IrValidation => ({
    executable: issues.length === 0,
    codes: [...new Set(issues.map((item) => item.code))],
    issues,
  })
  if (!isRecord(graph)) {
    add('invalid_root', '$', 'The graph must be a JSON object.')
    return finish()
  }
  for (const key of Object.keys(graph)) {
    if (!TOP_KEYS.includes(key)) add('unknown_key', '$.'.concat(key), 'That key is not part of the closed IR.')
  }
  if (graph.schema !== IR_SCHEMA) add('unsupported_schema', '$.schema', 'The schema must be ' + IR_SCHEMA + '.')
  if (typeof graph.name !== 'string' || graph.name.trim().length < 1 || graph.name.length > 120) {
    add('invalid_name', '$.name', 'A flow needs a name of 1 to 120 characters.')
  }
  if (!isRecord(graph.trigger)) add('invalid_trigger', '$.trigger', 'A trigger object is required.')
  else {
    for (const key of Object.keys(graph.trigger)) {
      if (!TRIGGER_KEYS.includes(key)) {
        add('unknown_key', '$.trigger.'.concat(key), 'That key is not part of the closed IR.')
      }
    }
    if (graph.trigger.kind !== 'manual') add('invalid_trigger', '$.trigger.kind', 'Only the manual trigger is supported.')
    const accept = graph.trigger.accept
    if (
      !Array.isArray(accept) ||
      accept.length < 1 ||
      accept.length > 10 ||
      accept.some((item) => typeof item !== 'string' || !TRIGGER_ACCEPT.has(item))
    ) {
      add('invalid_trigger', '$.trigger.accept', 'Choose supported accepted inputs.')
    }
  }
  if (!isRecord(graph.policy)) add('invalid_policy', '$.policy', 'A policy object is required.')
  else {
    for (const key of Object.keys(graph.policy)) {
      if (!POLICY_KEYS.includes(key)) {
        add('unknown_key', '$.policy.'.concat(key), 'That key is not part of the closed IR.')
      }
    }
  }
  const rawNodes = graph.nodes
  const rawEdges = graph.edges
  if (!Array.isArray(rawNodes) || rawNodes.length < 1 || rawNodes.length > MAX_NODES) {
    add('invalid_nodes', '$.nodes', 'A graph needs between 1 and 30 nodes.')
    return finish()
  }
  if (!Array.isArray(rawEdges) || rawEdges.length > MAX_EDGES) {
    add('invalid_edges', '$.edges', 'A graph needs at most 50 edges.')
    return finish()
  }
  const nodes = new Map<string, { op: string }>()
  for (let index = 0; index < rawNodes.length; index += 1) {
    const path = 'nodes[' + index + ']'
    const node = rawNodes[index]
    if (!isRecord(node)) {
      add('invalid_node', path, 'A node must be an object.')
      continue
    }
    for (const key of Object.keys(node)) {
      if (!NODE_KEYS.includes(key)) add('unknown_key', path + '.' + key, 'That key is not part of the closed IR.')
    }
    const id = node.id
    if (typeof id !== 'string' || !NODE_ID.test(id)) {
      add('invalid_id', path + '.id', 'Node ids are lower snake case, at most 32 characters.')
      continue
    }
    if (nodes.has(id)) {
      add('duplicate_id', path + '.id', 'Node ids must be unique.')
      continue
    }
    const op = node.op
    if (typeof op !== 'string' || !OP_NAME.test(op)) {
      add('invalid_operation', path + '.op', 'An operation is name@version.')
      continue
    }
    const args = 'args' in node ? node.args : {}
    if (!isRecord(args)) {
      add('invalid_arguments', path + '.args', 'Node arguments must be an object.')
      continue
    }
    nodes.set(id, { op })
  }
  const adjacency = new Map<string, Array<[string, string]>>()
  const indegree = new Map<string, number>()
  for (const id of nodes.keys()) {
    adjacency.set(id, [])
    indegree.set(id, 0)
  }
  const seenPorts = new Set<string>()
  for (let index = 0; index < rawEdges.length; index += 1) {
    const path = 'edges[' + index + ']'
    const edge = rawEdges[index]
    if (!isRecord(edge)) {
      add('invalid_edge', path, 'An edge must be an object.')
      continue
    }
    for (const key of Object.keys(edge)) {
      if (!EDGE_KEYS.includes(key)) add('unknown_key', path + '.' + key, 'That key is not part of the closed IR.')
    }
    const source = edge.from
    const target = edge.to
    const port = edge.port
    if (typeof source !== 'string' || typeof target !== 'string' || !nodes.has(source) || !nodes.has(target)) {
      add('unknown_edge_node', path, 'Both edge ends must be declared nodes.')
      continue
    }
    if (source === target) {
      add('self_edge', path, 'A node cannot point at itself.')
      continue
    }
    if (typeof port !== 'string' || !PORTS.has(port)) {
      add('invalid_port', path + '.port', 'Ports are next, true or false.')
      continue
    }
    const key = source + '|' + port
    if (seenPorts.has(key)) {
      add('duplicate_port', path, 'A port can leave a node only once.')
      continue
    }
    seenPorts.add(key)
    adjacency.get(source)!.push([port, target])
    indegree.set(target, (indegree.get(target) ?? 0) + 1)
  }
  const starts = [...nodes.keys()].filter((id) => indegree.get(id) === 0)
  if (starts.length !== 1) {
    add('invalid_start', '$.nodes', 'Exactly one node has no incoming edge.')
    return finish()
  }
  const start = starts[0]!
  if (!INPUT_OPS.has(nodes.get(start)!.op.split('@')[0]!)) {
    add('invalid_start', 'nodes.' + start + '.op', 'The first node must be an input operation.')
  }
  const order: string[] = []
  const remaining = new Map(indegree)
  const queue = [...starts].sort(compareTuple)
  while (queue.length > 0) {
    const node = queue.shift()!
    order.push(node)
    const outgoing = [...(adjacency.get(node) ?? [])].sort((a, b) => compareTuple(a[0]!, b[0]!))
    for (const [, target] of outgoing) {
      remaining.set(target, (remaining.get(target) ?? 0) - 1)
      if (remaining.get(target) === 0) queue.push(target)
    }
  }
  if (order.length !== nodes.size) {
    add('cycle', '$.edges', 'Edges must form a directed acyclic graph.')
    return finish()
  }
  const reachable = new Set<string>([start])
  for (const node of order) {
    for (const [, target] of adjacency.get(node) ?? []) reachable.add(target)
  }
  for (const node of [...nodes.keys()].sort(compareTuple)) {
    if (!reachable.has(node)) add('unreachable_node', 'nodes.' + node, 'Every node must be reachable from the start.')
  }
  for (const [node, info] of nodes) {
    const ports = (adjacency.get(node) ?? []).map(([port]) => port).sort(compareTuple)
    const key = info.op.split('@')[0]
    if (key === 'finish') {
      if (ports.length > 0) add('invalid_terminal', 'nodes.' + node, 'The terminal node has no outgoing edge.')
    } else if (key === 'condition.if') {
      if (ports.length !== 2 || ports[0] !== 'false' || ports[1] !== 'true') {
        add('branch_incomplete', 'nodes.' + node, 'A condition needs exactly true and false ports.')
      }
    } else if (ports.length !== 1 || ports[0] !== 'next') {
      add('path_incomplete', 'nodes.' + node, 'A non-terminal node needs exactly one next edge.')
    }
  }
  return finish()
}

