'use server'

import { revalidatePath } from 'next/cache'

import { createFlow, renameFlow, resetSample, type CommandOutcome } from '@/lib/api/flows'
import { readIdentity, workspaceContext } from '@/lib/auth/session'

export interface CommandState {
  readonly status: CommandOutcome['state'] | null
  readonly message: string | null
}

async function authorizedWorkspace() {
  const identity = await readIdentity()
  if (identity === null) return null
  const context = await workspaceContext(identity.accessToken)
  if (context.state !== 'ready') return null
  return { accessToken: identity.accessToken, workspaceId: context.workspace.id }
}

function report(outcome: CommandOutcome): CommandState {
  if (outcome.state === 'ok') revalidatePath('/workspace')
  return { status: outcome.state, message: outcome.message }
}

/** Create one draft workflow. The name is validated by the API, not here alone. */
export async function createFlowAction(_previous: CommandState, formData: FormData): Promise<CommandState> {
  const scope = await authorizedWorkspace()
  if (scope === null) return { status: 'denied', message: 'Sign in again to create a workflow.' }
  const name = String(formData.get('name') ?? '').trim()
  if (name === '') return { status: 'invalid', message: 'Enter a workflow name.' }
  return report(await createFlow(scope.accessToken, scope.workspaceId, name))
}

/** Rename under the revision the row was rendered with. A stale form is refused. */
export async function renameFlowAction(_previous: CommandState, formData: FormData): Promise<CommandState> {
  const scope = await authorizedWorkspace()
  if (scope === null) return { status: 'denied', message: 'Sign in again to rename a workflow.' }
  const flowId = String(formData.get('flow_id') ?? '')
  const version = Number.parseInt(String(formData.get('version') ?? ''), 10)
  const name = String(formData.get('name') ?? '').trim()
  if (flowId === '' || !Number.isInteger(version) || version < 1) {
    return { status: 'invalid', message: 'Reload the workspace and try again.' }
  }
  if (name === '') return { status: 'invalid', message: 'Enter a workflow name.' }
  return report(await renameFlow(scope.accessToken, scope.workspaceId, flowId, name, version))
}

/** Reset the synthetic sample. The API targets only this workspace's sample row. */
export async function resetSampleAction(_previous: CommandState, formData: FormData): Promise<CommandState> {
  const scope = await authorizedWorkspace()
  if (scope === null) return { status: 'denied', message: 'Sign in again to reset the sample.' }
  const sampleId = String(formData.get('sample_id') ?? 'invoice-intake')
  if (sampleId !== 'invoice-intake') return { status: 'invalid', message: 'Unknown sample.' }
  return report(await resetSample(scope.accessToken, scope.workspaceId, sampleId))
}
