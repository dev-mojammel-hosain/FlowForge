import 'server-only'

import { ApiRejected, ApiUnavailable, apiRequest } from './client'
import { apiBaseUrl } from '../env'

/** Typed reads and commands for saved scenarios (B17). */

export interface ScenarioEffect {
  readonly node: string
  readonly kind: string
  readonly target: string
  readonly text: string | null
}

export interface ScenarioExpected {
  readonly status: string
  readonly reason: string | null
  readonly path: readonly string[]
  readonly rows: number
  readonly messages: number
  readonly effects: readonly ScenarioEffect[]
  readonly missingInputs: readonly string[]
  readonly operator: string | null
  readonly thresholdMinor: number | null
}

export interface ScenarioRecord {
  readonly id: string
  readonly flowId: string
  readonly name: string
  readonly inputs: Readonly<Record<string, unknown>>
  readonly expected: ScenarioExpected
  readonly status: string
  readonly revision: number
  readonly computedRevision: number
  readonly draftRevision: number
  readonly updatedAt: string
}

export type ScenariosOutcome =
  | { readonly state: 'ready'; readonly draftRevision: number; readonly items: readonly ScenarioRecord[] }
  | { readonly state: 'denied'; readonly reason: string }
  | { readonly state: 'unavailable'; readonly reason: string }

export interface ScenarioIssue {
  readonly field: string
  readonly code: string
  readonly message: string
}

export type ScenarioCommandOutcome =
  | { readonly state: 'ok'; readonly message: string }
  | { readonly state: 'stale'; readonly message: string }
  | { readonly state: 'denied'; readonly message: string }
  | { readonly state: 'unavailable'; readonly message: string }
  | { readonly state: 'invalid'; readonly message: string; readonly issues: readonly ScenarioIssue[] }

type Json = Record<string, unknown>

function record(value: unknown): Json | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Json) : null
}
function str(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}
function num(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}
function strings(value: unknown): readonly string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}

function expectedOf(value: unknown): ScenarioExpected {
  const row = record(value) ?? {}
  const effects = Array.isArray(row.effects) ? row.effects : []
  return {
    status: str(row.status, 'blocked'),
    reason: typeof row.reason === 'string' ? row.reason : null,
    path: strings(row.path),
    rows: num(row.rows),
    messages: num(row.messages),
    effects: effects
      .map(record)
      .filter((item): item is Json => item !== null)
      .map((item) => ({
        node: str(item.node),
        kind: str(item.kind),
        target: str(item.target),
        text: typeof item.text === 'string' ? item.text : null,
      })),
    missingInputs: strings(row.missing_inputs),
    operator: typeof row.operator === 'string' ? row.operator : null,
    thresholdMinor: typeof row.threshold_minor === 'number' ? row.threshold_minor : null,
  }
}

function scenarioOf(value: unknown): ScenarioRecord | null {
  const row = record(value)
  if (row === null) return null
  const id = str(row.scenario_id)
  if (id === '') return null
  return {
    id,
    flowId: str(row.flow_id),
    name: str(row.name),
    inputs: record(row.inputs) ?? {},
    expected: expectedOf(row.expected),
    status: str(row.status, 'ready'),
    revision: num(row.revision, 1),
    computedRevision: num(row.computed_revision, 1),
    draftRevision: num(row.draft_revision, 1),
    updatedAt: str(row.updated_at),
  }
}

const base = (workspaceId: string, flowId: string): string =>
  `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/flows/${encodeURIComponent(flowId)}/scenarios`

const item = (workspaceId: string, scenarioId: string): string =>
  `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/scenarios/${encodeURIComponent(scenarioId)}`

export async function listScenarios(
  accessToken: string,
  workspaceId: string,
  flowId: string,
): Promise<ScenariosOutcome> {
  try {
    const body = await apiRequest<Json>(apiBaseUrl(), base(workspaceId, flowId), {
      token: accessToken,
      timeoutMs: 6000,
    })
    const items = Array.isArray(body.items) ? body.items : []
    return {
      state: 'ready',
      draftRevision: num(body.draft_revision, 1),
      items: items.map(scenarioOf).filter((entry): entry is ScenarioRecord => entry !== null),
    }
  } catch (error) {
    if (error instanceof ApiRejected) {
      if (error.status === 401 || error.status === 403) return { state: 'denied', reason: error.code }
      if (error.status === 404) return { state: 'denied', reason: 'not_found' }
      return { state: 'unavailable', reason: `HTTP ${error.status}` }
    }
    return {
      state: 'unavailable',
      reason: error instanceof ApiUnavailable ? error.message : 'Unknown service failure.',
    }
  }
}

function failure(error: unknown): ScenarioCommandOutcome {
  if (error instanceof ApiRejected) {
    if (error.status === 412) {
      return { state: 'stale', message: 'This scenario changed in another place. Reload the list.' }
    }
    if (error.status === 409) {
      return { state: 'invalid', message: 'This flow already has a scenario with that name.', issues: [] }
    }
    if (error.status === 422) {
      const issues = error.fieldIssues.filter((entry) => entry.field !== '')
      return {
        state: 'invalid',
        message: issues[0]?.message ?? 'The scenario could not be saved.',
        issues,
      }
    }
    if (error.status === 401 || error.status === 403) {
      return { state: 'denied', message: 'Your session or role no longer allows changing scenarios.' }
    }
    if (error.status === 404) return { state: 'denied', message: 'That scenario is not available here.' }
    return { state: 'unavailable', message: `The service answered HTTP ${error.status}. Nothing changed.` }
  }
  return { state: 'unavailable', message: 'The workspace service did not answer. Nothing changed.' }
}

export async function createScenario(
  accessToken: string,
  workspaceId: string,
  flowId: string,
  input: { readonly name: string; readonly inputs: Readonly<Record<string, unknown>> },
): Promise<ScenarioCommandOutcome> {
  try {
    const body = await apiRequest<unknown>(apiBaseUrl(), base(workspaceId, flowId), {
      method: 'POST',
      token: accessToken,
      body: { name: input.name, inputs: input.inputs },
      timeoutMs: 8000,
    })
    const scenario = scenarioOf(body)
    return {
      state: 'ok',
      message:
        scenario === null
          ? 'Scenario saved.'
          : `Scenario “${scenario.name}” saved: ${scenario.expected.rows} row(s), ${scenario.expected.messages} message(s).`,
    }
  } catch (error) {
    return failure(error)
  }
}

export async function updateScenario(
  accessToken: string,
  workspaceId: string,
  scenarioId: string,
  input: {
    readonly revision: number
    readonly name?: string
    readonly inputs?: Readonly<Record<string, unknown>>
  },
): Promise<ScenarioCommandOutcome> {
  try {
    const payload: Json = {}
    if (input.name !== undefined) payload.name = input.name
    if (input.inputs !== undefined) payload.inputs = input.inputs
    const body = await apiRequest<unknown>(apiBaseUrl(), item(workspaceId, scenarioId), {
      method: 'PATCH',
      token: accessToken,
      body: payload,
      headers: { 'If-Match': `"${input.revision}"` },
      timeoutMs: 8000,
    })
    const scenario = scenarioOf(body)
    return {
      state: 'ok',
      message:
        scenario === null
          ? 'Scenario saved.'
          : `Scenario “${scenario.name}” saved at revision ${scenario.revision}: ${scenario.expected.rows} row(s), ${scenario.expected.messages} message(s).`,
    }
  } catch (error) {
    return failure(error)
  }
}

export async function deleteScenario(
  accessToken: string,
  workspaceId: string,
  scenarioId: string,
  revision: number,
): Promise<ScenarioCommandOutcome> {
  try {
    await apiRequest<unknown>(apiBaseUrl(), item(workspaceId, scenarioId), {
      method: 'DELETE',
      token: accessToken,
      headers: { 'If-Match': `"${revision}"` },
      timeoutMs: 8000,
    })
    return { state: 'ok', message: 'Scenario deleted.' }
  } catch (error) {
    return failure(error)
  }
}
