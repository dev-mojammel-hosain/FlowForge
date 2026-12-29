import type { Metadata } from 'next'
import { redirect } from 'next/navigation'

import { getDraft, getFlow, validateDraft } from '@/lib/api/flows'
import { listScenarios } from '@/lib/api/scenarios'
import { requireIdentity, workspaceContext } from '@/lib/auth/session'
import { WorkflowEditor } from './workflow-editor'
import styles from './editor.module.css'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'
export const fetchCache = 'force-no-store'

export const metadata: Metadata = {
  title: 'Workflow editor · FlowForge',
  robots: { index: false, follow: false },
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export default async function FlowEditorPage({
  params,
}: {
  readonly params: Promise<{ flowId?: string }>
}) {
  const { flowId } = await params
  const flowKey = typeof flowId === 'string' && UUID.test(flowId) ? flowId : null
  const returnPath = `/workspace/flows/${flowKey ?? ''}/edit`
  const identity = await requireIdentity(returnPath)
  const context = await workspaceContext(identity.accessToken)
  if (context.state === 'denied') {
    redirect(`/sign-in?next=${encodeURIComponent(returnPath)}&reason=session_revoked`)
  }
  const unavailableReason = context.state === 'unavailable' ? context.reason : null
  const workspaceId = context.state === 'ready' ? context.workspace.id : null

  const flow = flowKey !== null && workspaceId !== null ? await getFlow(identity.accessToken, workspaceId, flowKey) : null
  const draft = flowKey !== null && workspaceId !== null ? await getDraft(identity.accessToken, workspaceId, flowKey) : null
  const scenarios =
    flowKey !== null && workspaceId !== null
      ? await listScenarios(identity.accessToken, workspaceId, flowKey)
      : null
  const compiled =
    flowKey !== null && workspaceId !== null && draft !== null && draft.state === 'ready'
      ? await validateDraft(identity.accessToken, workspaceId, flowKey, draft.draft.revision)
      : null

  const readyFlow = flow !== null && flow.state === 'ready' ? flow.flow : null
  const readyDraft = draft !== null && draft.state === 'ready' ? draft.draft : null
  const loaded = flowKey !== null && readyFlow !== null && readyDraft !== null

  return (
    <div className={styles.page}>
      <header className={styles.intro}>
        <p className={`ff-label ff-secondary ${styles.eyebrow}`}>WORKFLOW EDITOR</p>
        <h1 className="ff-title">{readyFlow !== null ? readyFlow.name : 'Edit the draft'}</h1>
        <p className={`ff-body ff-secondary ${styles.lead}`}>
          Edit the compiled draft step by step. Sample values stay typed integers, a comparison keeps its
          target, and no scenario runs until the persistent simulator exists.
        </p>
      </header>

      {flowKey === null ? (
        <section className={styles.notice} aria-labelledby="editor-missing">
          <h2 id="editor-missing" className="ff-heading">
            Editor unavailable
          </h2>
          <p className="ff-body ff-secondary">
            Open a workflow from the workspace list; the identifier in this link is not one.
          </p>
          <a className={styles.retryLink} href="/workspace">
            Return to the workspace
          </a>
        </section>
      ) : null}

      {flowKey !== null && unavailableReason !== null ? (
        <section className={styles.notice} aria-labelledby="editor-down">
          <h2 id="editor-down" className="ff-heading">
            Editor unavailable
          </h2>
          <p className="ff-body ff-secondary">
            The workspace service did not answer ({unavailableReason}). Nothing was changed.
          </p>
          <a className={styles.retryLink} href={returnPath}>
            Reload the editor
          </a>
        </section>
      ) : null}

      {flowKey !== null && workspaceId !== null && !loaded ? (
        <section className={styles.notice} aria-labelledby="editor-not-found">
          <h2 id="editor-not-found" className="ff-heading">
            Workflow not available
          </h2>
          <p className="ff-body ff-secondary">
            This workflow or its draft is not available in this workspace, or the service did not answer.
          </p>
          <a className={styles.retryLink} href="/workspace">
            Return to the workspace
          </a>
        </section>
      ) : null}

      {loaded && flowKey !== null && readyFlow !== null && readyDraft !== null ? (
        <WorkflowEditor
          flowId={flowKey}
          flowName={readyFlow.name}
          initialDraft={{
            revision: readyDraft.revision,
            graph: readyDraft.graph,
            layout: readyDraft.layout,
          }}
          initialCompiled={
            compiled !== null && compiled.state === 'ready'
              ? {
                  executable: compiled.compiled.executable,
                  issues: compiled.compiled.issues,
                  workflowIdentity: compiled.compiled.workflowIdentity,
                  decisionIdentity: compiled.compiled.decisionIdentity,
                  compiledRevision: compiled.compiled.draftRevision,
                }
              : null
          }
          initialScenarios={scenarios !== null && scenarios.state === 'ready' ? scenarios.items : []}
        />
      ) : null}
    </div>
  )
}
