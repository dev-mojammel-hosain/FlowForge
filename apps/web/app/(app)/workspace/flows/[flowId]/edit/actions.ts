'use server'

import { revalidatePath } from 'next/cache'

import { saveDraft, validateDraft, type CompiledIssue } from '@/lib/api/flows'
import {
  createScenario,
  deleteScenario,
  listScenarios,
  updateScenario,
  type ScenarioRecord,
} from '@/lib/api/scenarios'
import { readIdentity, workspaceContext } from '@/lib/auth/session'

export interface SavedDraftState {
  readonly revision: number
  readonly graph: Record<string, unknown>
  readonly layout: Record<string, unknown>
}

export interface SaveDraftState {
  readonly status: 'ok' | 'stale' | 'denied' | 'invalid' | 'unavailable' | null
  readonly message: string | null
  readonly draft?: SavedDraftState | undefined
  readonly issues?: readonly CompiledIssue[] | undefined
  readonly executable?: boolean | undefined
  readonly workflowIdentity?: string | null | undefined
  readonly decisionIdentity?: string | null | undefined
  readonly compiledRevision?: number | undefined
  readonly currentRevision?: number | undefined
}

function parseObject(raw: FormDataEntryValue | null): Record<string, unknown> | null {
  if (typeof raw !== 'string') return null
  try {
    const parsed = JSON.parse(raw) as unknown
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return null
    return parsed as Record<string, unknown>
  } catch {
    return null
  }
}

/**
 * Save one draft revision under If-Match, then compile it. A stale revision
 * returns the current server draft so the editor can show the conflict and
 * recover from it; nothing is overwritten.
 */
export async function saveDraftAction(
  _previous: SaveDraftState,
  formData: FormData,
): Promise<SaveDraftState> {
  const identity = await readIdentity()
  if (identity === null) return { status: 'denied', message: 'Sign in again to save this draft.' }
  const context = await workspaceContext(identity.accessToken)
  if (context.state !== 'ready') {
    return { status: 'denied', message: 'Your session can no longer read this workspace.' }
  }
  const flowId = String(formData.get('flow_id') ?? '')
  const revision = Number.parseInt(String(formData.get('draft_revision') ?? ''), 10)
  const graph = parseObject(formData.get('graph'))
  const layout = parseObject(formData.get('layout'))
  if (flowId === '' || !Number.isInteger(revision) || revision < 1 || graph === null || layout === null) {
    return { status: 'invalid', message: 'Reload the editor and try again.' }
  }
  const saved = await saveDraft(identity.accessToken, context.workspace.id, flowId, {
    graph,
    layout,
    expectedRevision: revision,
  })
  if (saved.state === 'stale') {
    const draft =
      saved.draft === undefined
        ? undefined
        : { revision: saved.draft.revision, graph: saved.draft.graph, layout: saved.draft.layout }
    return {
      status: 'stale',
      message: saved.message,
      currentRevision: saved.currentRevision,
      ...(draft === undefined ? {} : { draft }),
    }
  }
  if (saved.state !== 'ok' || saved.draft === undefined) {
    return {
      status: saved.state === 'ok' ? 'unavailable' : saved.state,
      message: saved.message,
    }
  }
  const compiled = await validateDraft(identity.accessToken, context.workspace.id, flowId, saved.draft.revision)
  revalidatePath(`/workspace/flows/${flowId}/edit`)
  revalidatePath('/workspace')
  return {
    status: 'ok',
    message: saved.message,
    draft: { revision: saved.draft.revision, graph: saved.draft.graph, layout: saved.draft.layout },
    ...(compiled.state === 'ready'
      ? {
          issues: compiled.compiled.issues,
          executable: compiled.compiled.executable,
          workflowIdentity: compiled.compiled.workflowIdentity,
          decisionIdentity: compiled.compiled.decisionIdentity,
          compiledRevision: compiled.compiled.draftRevision,
        }
      : {}),
  }
}

export interface ScenarioState {
  readonly status: 'ok' | 'stale' | 'denied' | 'invalid' | 'unavailable' | null
  readonly message: string | null
  readonly issues: readonly { readonly field: string; readonly message: string }[]
  readonly scenarios?: readonly ScenarioRecord[] | undefined
}

async function refreshScenarios(
  token: string,
  workspaceId: string,
  flowId: string,
): Promise<readonly ScenarioRecord[] | undefined> {
  const listed = await listScenarios(token, workspaceId, flowId)
  return listed.state === 'ready' ? listed.items : undefined
}

/** Create, edit, delete or boundary-generate scenarios. Every write is typed and revisioned. */
export async function scenarioAction(
  _previous: ScenarioState,
  formData: FormData,
): Promise<ScenarioState> {
  const identity = await readIdentity()
  if (identity === null) {
    return { status: 'denied', message: 'Sign in again to change scenarios.', issues: [] }
  }
  const context = await workspaceContext(identity.accessToken)
  if (context.state !== 'ready') {
    return { status: 'denied', message: 'Your session can no longer read this workspace.', issues: [] }
  }
  const token = identity.accessToken
  const workspaceId = context.workspace.id
  const flowId = String(formData.get('flow_id') ?? '')
  const intent = String(formData.get('intent') ?? '')
  const name = String(formData.get('name') ?? '')
  const inputs = parseObject(formData.get('inputs'))
  const scenarioId = String(formData.get('scenario_id') ?? '')
  const revision = Number.parseInt(String(formData.get('revision') ?? ''), 10)

  if (intent === 'create') {
    if (flowId === '' || inputs === null) {
      return { status: 'invalid', message: 'Check the sample values and try again.', issues: [] }
    }
    const outcome = await createScenario(token, workspaceId, flowId, { name, inputs })
    if (outcome.state === 'ok') revalidatePath(`/workspace/flows/${flowId}/edit`)
    return {
      status: outcome.state,
      message: outcome.message,
      issues:
        outcome.state === 'invalid'
          ? outcome.issues.map((item) => ({ field: item.field, message: item.message }))
          : [],
      scenarios: await refreshScenarios(token, workspaceId, flowId),
    }
  }

  if (intent === 'update') {
    if (scenarioId === '' || !Number.isInteger(revision) || inputs === null) {
      return { status: 'invalid', message: 'Check the sample values and try again.', issues: [] }
    }
    const outcome = await updateScenario(token, workspaceId, scenarioId, { revision, name, inputs })
    if (outcome.state === 'ok') revalidatePath(`/workspace/flows/${flowId}/edit`)
    return {
      status: outcome.state,
      message: outcome.message,
      issues:
        outcome.state === 'invalid'
          ? outcome.issues.map((item) => ({ field: item.field, message: item.message }))
          : [],
      scenarios: await refreshScenarios(token, workspaceId, flowId),
    }
  }

  if (intent === 'delete') {
    if (scenarioId === '' || !Number.isInteger(revision)) {
      return { status: 'invalid', message: 'Reload the scenario list and try again.', issues: [] }
    }
    const outcome = await deleteScenario(token, workspaceId, scenarioId, revision)
    if (outcome.state === 'ok') revalidatePath(`/workspace/flows/${flowId}/edit`)
    return {
      status: outcome.state,
      message: outcome.message,
      issues: [],
      scenarios: await refreshScenarios(token, workspaceId, flowId),
    }
  }

  if (intent === 'boundary') {
    const cases = parseCases(formData.get('cases'))
    if (flowId === '' || cases.length === 0) {
      return { status: 'invalid', message: 'Generate the boundary cases from the editor first.', issues: [] }
    }
    let created = 0
    let failure: ScenarioState | null = null
    for (const entry of cases.slice(0, 3)) {
      const attempt = await createScenario(token, workspaceId, flowId, {
        name: entry.name,
        inputs: entry.inputs,
      })
      if (attempt.state === 'ok') {
        created += 1
        continue
      }
      if (failure === null) {
        failure = {
          status: attempt.state,
          message: attempt.message,
          issues:
            attempt.state === 'invalid'
              ? attempt.issues.map((item) => ({ field: item.field, message: item.message }))
              : [],
        }
      }
    }
    revalidatePath(`/workspace/flows/${flowId}/edit`)
    const scenarios = await refreshScenarios(token, workspaceId, flowId)
    if (created === 0 && failure !== null) return { ...failure, scenarios }
    const total = cases.slice(0, 3).length
    return {
      status: 'ok',
      message:
        created === total
          ? `Created ${created} boundary scenarios: below, at and above the threshold.`
          : `Created ${created} of ${total} boundary scenarios. ${failure?.message ?? ''}`.trim(),
      issues: [],
      scenarios,
    }
  }

  return { status: 'invalid', message: 'Unknown scenario action.', issues: [] }
}

function parseCases(raw: FormDataEntryValue | null): { name: string; inputs: Record<string, unknown> }[] {
  if (typeof raw !== 'string') return []
  try {
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter((entry): entry is Record<string, unknown> => typeof entry === 'object' && entry !== null)
      .map((entry) => ({
        name: String(entry.name ?? ''),
        inputs: (typeof entry.inputs === 'object' && entry.inputs !== null
          ? (entry.inputs as Record<string, unknown>)
          : {}),
      }))
  } catch {
    return []
  }
}
