import 'server-only'

import { ApiRejected, ApiUnavailable, apiRequest } from './client'
import { apiBaseUrl } from '../env'

/** Typed reads and commands for flows and their provisional drafts. */

export interface FlowSummary {
  readonly id: string
  readonly name: string
  readonly tags: readonly string[]
  readonly lifecycle: string
  readonly sourceKind: string
  readonly sample: boolean
  readonly version: number
  readonly draftRevision: number
  readonly draftStatus: string
  readonly updatedAt: string
}

export type FlowsOutcome =
  | { readonly state: 'ready'; readonly items: readonly FlowSummary[] }
  | { readonly state: 'denied'; readonly reason: string }
  | { readonly state: 'unavailable'; readonly reason: string }

export type CommandOutcome =
  | { readonly state: 'ok'; readonly message: string }
  | { readonly state: 'stale'; readonly message: string }
  | { readonly state: 'denied'; readonly message: string }
  | { readonly state: 'unavailable'; readonly message: string }
  | { readonly state: 'invalid'; readonly message: string }

interface FlowPayload {
  readonly id?: unknown
  readonly name?: unknown
  readonly tags?: unknown
  readonly lifecycle?: unknown
  readonly source_kind?: unknown
  readonly sample?: unknown
  readonly version?: unknown
  readonly draft_revision?: unknown
  readonly draft_status?: unknown
  readonly updated_at?: unknown
}

function flowOf(value: unknown): FlowSummary | null {
  if (typeof value !== 'object' || value === null) return null
  const payload = value as FlowPayload
  if (
    typeof payload.id !== 'string' ||
    typeof payload.name !== 'string' ||
    !Array.isArray(payload.tags) ||
    typeof payload.lifecycle !== 'string' ||
    typeof payload.source_kind !== 'string' ||
    typeof payload.sample !== 'boolean' ||
    typeof payload.version !== 'number' ||
    typeof payload.draft_revision !== 'number' ||
    typeof payload.draft_status !== 'string' ||
    typeof payload.updated_at !== 'string'
  ) {
    return null
  }
  return {
    id: payload.id,
    name: payload.name,
    tags: payload.tags.filter((tag): tag is string => typeof tag === 'string'),
    lifecycle: payload.lifecycle,
    sourceKind: payload.source_kind,
    sample: payload.sample,
    version: payload.version,
    draftRevision: payload.draft_revision,
    draftStatus: payload.draft_status,
    updatedAt: payload.updated_at,
  }
}

const PATH = (workspaceId: string): string =>
  `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/flows`

export async function listFlows(
  accessToken: string,
  workspaceId: string,
  search: string,
): Promise<FlowsOutcome> {
  const query = search.trim() === '' ? '' : `?search=${encodeURIComponent(search.trim().slice(0, 120))}`
  try {
    const body = await apiRequest<{ items?: unknown }>(apiBaseUrl(), `${PATH(workspaceId)}${query}`, {
      token: accessToken,
      timeoutMs: 5000,
    })
    const items = Array.isArray(body.items)
      ? body.items.map(flowOf).filter((row): row is FlowSummary => row !== null)
      : []
    return { state: 'ready', items }
  } catch (error) {
    if (error instanceof ApiRejected) {
      if (error.status === 401 || error.status === 403) return { state: 'denied', reason: error.code }
      return { state: 'unavailable', reason: `HTTP ${error.status}` }
    }
    return {
      state: 'unavailable',
      reason: error instanceof ApiUnavailable ? error.message : 'Unknown service failure.',
    }
  }
}

function commandFailure(error: unknown, conflictMessage: string): CommandOutcome {
  if (error instanceof ApiRejected) {
    if (error.status === 412) return { state: 'stale', message: conflictMessage }
    if (error.status === 401 || error.status === 403) {
      return { state: 'denied', message: 'Your session or role no longer allows this change.' }
    }
    if (error.status === 404) return { state: 'denied', message: 'That workflow is not available here.' }
    if (error.status === 422 || error.status === 400) {
      return { state: 'invalid', message: 'Check the name and try again.' }
    }
    return { state: 'unavailable', message: `The service answered HTTP ${error.status}. Nothing changed.` }
  }
  return {
    state: 'unavailable',
    message: 'The workspace service did not answer. Nothing changed.',
  }
}

export async function createFlow(
  accessToken: string,
  workspaceId: string,
  name: string,
): Promise<CommandOutcome> {
  try {
    const body = await apiRequest<FlowPayload>(apiBaseUrl(), PATH(workspaceId), {
      method: 'POST',
      token: accessToken,
      body: { name },
      timeoutMs: 5000,
    })
    const flow = flowOf(body)
    return { state: 'ok', message: flow === null ? 'Workflow created.' : `Created “${flow.name}”.` }
  } catch (error) {
    return commandFailure(error, 'The workflow changed; reload before renaming.')
  }
}

export async function renameFlow(
  accessToken: string,
  workspaceId: string,
  flowId: string,
  name: string,
  version: number,
): Promise<CommandOutcome> {
  try {
    await apiRequest(
      apiBaseUrl(),
      `${PATH(workspaceId)}/${encodeURIComponent(flowId)}`,
      {
        method: 'PATCH',
        token: accessToken,
        body: { name },
        headers: { 'If-Match': `"${version}"` },
        timeoutMs: 5000,
      },
    )
    return { state: 'ok', message: `Renamed to “${name}”.` }
  } catch (error) {
    return commandFailure(error, 'This workflow changed in another place; reload before renaming.')
  }
}

export async function resetSample(
  accessToken: string,
  workspaceId: string,
  sampleId: string,
): Promise<CommandOutcome> {
  try {
    const body = await apiRequest<FlowPayload>(
      apiBaseUrl(),
      `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/sample/reset`,
      { method: 'POST', token: accessToken, body: { sample_id: sampleId }, timeoutMs: 5000 },
    )
    const flow = flowOf(body)
    return {
      state: 'ok',
      message:
        flow === null
          ? 'Sample restored.'
          : `Sample restored at draft revision ${flow.draftRevision}.`,
    }
  } catch (error) {
    return commandFailure(error, 'The sample changed; reload before resetting.')
  }
}

export interface DraftSnapshot {
  readonly flowId: string
  readonly revision: number
  readonly graph: Record<string, unknown>
  readonly layout: Record<string, unknown>
  readonly validation: readonly unknown[]
  readonly status: string
  readonly executable: boolean
  readonly updatedAt: string
}

export type FlowOutcome =
  | { readonly state: 'ready'; readonly flow: FlowSummary }
  | { readonly state: 'denied'; readonly reason: string }
  | { readonly state: 'unavailable'; readonly reason: string }

export type DraftOutcome =
  | { readonly state: 'ready'; readonly draft: DraftSnapshot }
  | { readonly state: 'denied'; readonly reason: string }
  | { readonly state: 'unavailable'; readonly reason: string }

export interface CompiledIssue {
  readonly code: string
  readonly path: string
  readonly message: string
}

export interface CompiledDraft {
  readonly status: string
  readonly app: string | null
  readonly executable: boolean
  readonly issues: readonly CompiledIssue[]
  readonly workflowIdentity: string | null
  readonly decisionIdentity: string | null
  readonly draftRevision: number
  readonly projectionId: string | null
}

export type ValidateOutcome =
  | { readonly state: 'ready'; readonly compiled: CompiledDraft }
  | { readonly state: 'denied'; readonly reason: string }
  | { readonly state: 'unavailable'; readonly reason: string }

function draftOf(value: unknown): DraftSnapshot | null {
  if (typeof value !== 'object' || value === null) return null
  const payload = value as Record<string, unknown>
  if (
    typeof payload.flow_id !== 'string' ||
    typeof payload.revision !== 'number' ||
    typeof payload.graph !== 'object' ||
    payload.graph === null ||
    typeof payload.layout !== 'object' ||
    payload.layout === null ||
    typeof payload.status !== 'string' ||
    typeof payload.executable !== 'boolean' ||
    typeof payload.updated_at !== 'string'
  ) {
    return null
  }
  return {
    flowId: payload.flow_id,
    revision: payload.revision,
    graph: payload.graph as Record<string, unknown>,
    layout: payload.layout as Record<string, unknown>,
    validation: Array.isArray(payload.validation) ? payload.validation : [],
    status: payload.status,
    executable: payload.executable,
    updatedAt: payload.updated_at,
  }
}

export async function getFlow(
  accessToken: string,
  workspaceId: string,
  flowId: string,
): Promise<FlowOutcome> {
  try {
    const body = await apiRequest<FlowPayload>(
      apiBaseUrl(),
      `${PATH(workspaceId)}/${encodeURIComponent(flowId)}`,
      { token: accessToken, timeoutMs: 6000 },
    )
    const flow = flowOf(body)
    if (flow === null) return { state: 'unavailable', reason: 'The workflow answer was not readable.' }
    return { state: 'ready', flow }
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

export async function getDraft(
  accessToken: string,
  workspaceId: string,
  flowId: string,
): Promise<DraftOutcome> {
  try {
    const body = await apiRequest<unknown>(
      apiBaseUrl(),
      `${PATH(workspaceId)}/${encodeURIComponent(flowId)}/draft`,
      { token: accessToken, timeoutMs: 6000 },
    )
    const draft = draftOf(body)
    if (draft === null) return { state: 'unavailable', reason: 'The draft answer was not readable.' }
    return { state: 'ready', draft }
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

export async function validateDraft(
  accessToken: string,
  workspaceId: string,
  flowId: string,
  draftRevision: number,
): Promise<ValidateOutcome> {
  try {
    const body = await apiRequest<Record<string, unknown>>(
      apiBaseUrl(),
      `${PATH(workspaceId)}/${encodeURIComponent(flowId)}/validate`,
      { method: 'POST', token: accessToken, body: { draft_revision: draftRevision }, timeoutMs: 8000 },
    )
    const issues = Array.isArray(body.issues)
      ? (body.issues as unknown[])
          .filter((item): item is Record<string, unknown> => typeof item === 'object' && item !== null)
          .map((item) => ({
            code: typeof item.code === 'string' ? item.code : 'invalid',
            path: typeof item.path === 'string' ? item.path : '$',
            message: typeof item.message === 'string' ? item.message : 'The draft does not compile.',
          }))
      : []
    return {
      state: 'ready',
      compiled: {
        status: typeof body.status === 'string' ? body.status : 'invalid',
        app: typeof body.app === 'string' ? body.app : null,
        executable: body.executable === true,
        issues,
        workflowIdentity: typeof body.workflow_identity === 'string' ? body.workflow_identity : null,
        decisionIdentity: typeof body.decision_identity === 'string' ? body.decision_identity : null,
        draftRevision: typeof body.draft_revision === 'number' ? body.draft_revision : draftRevision,
        projectionId: typeof body.projection_id === 'string' ? body.projection_id : null,
      },
    }
  } catch (error) {
    if (error instanceof ApiRejected) {
      if (error.status === 401 || error.status === 403) return { state: 'denied', reason: error.code }
      if (error.status === 412) return { state: 'unavailable', reason: 'stale_revision' }
      return { state: 'unavailable', reason: `HTTP ${error.status}` }
    }
    return {
      state: 'unavailable',
      reason: error instanceof ApiUnavailable ? error.message : 'Unknown service failure.',
    }
  }
}

export interface SaveDraftOutcome {
  readonly state: 'ok' | 'stale' | 'denied' | 'invalid' | 'unavailable'
  readonly message: string
  readonly draft?: DraftSnapshot
  readonly currentRevision?: number
}

export async function saveDraft(
  accessToken: string,
  workspaceId: string,
  flowId: string,
  input: { readonly graph: unknown; readonly layout: unknown; readonly expectedRevision: number },
): Promise<SaveDraftOutcome> {
  try {
    const body = await apiRequest<unknown>(
      apiBaseUrl(),
      `${PATH(workspaceId)}/${encodeURIComponent(flowId)}/draft`,
      {
        method: 'PATCH',
        token: accessToken,
        body: { graph: input.graph, layout: input.layout },
        headers: { 'If-Match': `"${input.expectedRevision}"` },
        timeoutMs: 8000,
      },
    )
    const draft = draftOf(body)
    if (draft === null) {
      return { state: 'unavailable', message: 'The saved draft was not readable. Reload the editor.' }
    }
    return { state: 'ok', message: `Draft saved at revision ${draft.revision}.`, draft }
  } catch (error) {
    if (error instanceof ApiRejected) {
      if (error.status === 412) {
        const current = await getDraft(accessToken, workspaceId, flowId)
        if (current.state === 'ready') {
          return {
            state: 'stale',
            message: `This draft moved on to revision ${current.draft.revision}. Load it to continue.`,
            draft: current.draft,
            currentRevision: current.draft.revision,
          }
        }
        return { state: 'stale', message: 'This draft changed in another place. Reload the editor.' }
      }
      if (error.status === 401 || error.status === 403) {
        return { state: 'denied', message: 'Your session or role no longer allows saving this draft.' }
      }
      if (error.status === 422 || error.status === 400) {
        return { state: 'invalid', message: 'The draft shape was refused. Nothing was saved.' }
      }
      return { state: 'unavailable', message: `The service answered HTTP ${error.status}. Nothing was saved.` }
    }
    return { state: 'unavailable', message: 'The workspace service did not answer. Nothing was saved.' }
  }
}
