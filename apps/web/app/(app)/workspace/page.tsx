import type { Metadata } from 'next'
import { redirect } from 'next/navigation'

import { StatusPill } from '@/components/status-pill'
import { listFlows } from '@/lib/api/flows'
import { requireIdentity, workspaceContext } from '@/lib/auth/session'
import { CreateFlowForm, RenameFlowForm, ResetSampleDialog } from './flow-actions'
import styles from './workspace.module.css'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'
export const fetchCache = 'force-no-store'

export const metadata: Metadata = {
  title: 'Workspace · FlowForge',
  robots: { index: false, follow: false },
}

const SAMPLE_NAME = 'Invoice intake (sample)'

function when(iso: string): string {
  const parsed = new Date(iso)
  if (Number.isNaN(parsed.getTime())) return 'unknown'
  return `${parsed.toISOString().slice(0, 16).replace('T', ' ')} UTC`
}

export default async function WorkspacePage({
  searchParams,
}: {
  readonly searchParams: Promise<{ q?: string }>
}) {
  const params = await searchParams
  const search = typeof params.q === 'string' ? params.q.trim().slice(0, 120) : ''
  const identity = await requireIdentity('/workspace')
  const context = await workspaceContext(identity.accessToken)
  if (context.state === 'denied') {
    redirect('/sign-in?next=%2Fworkspace&reason=session_revoked')
  }

  const flows =
    context.state === 'ready'
      ? await listFlows(identity.accessToken, context.workspace.id, search)
      : null

  return (
    <div className={styles.page}>
      <header className={styles.intro}>
        <p className={`ff-label ff-secondary ${styles.eyebrow}`}>WORKSPACE</p>
        <h1 className="ff-title">Continue where you left off</h1>
        <p className={`ff-body ff-secondary ${styles.lead}`}>
          One private workspace on this machine. Workflows start as provisional drafts; nothing runs from
          here yet.
        </p>
        {context.state === 'ready' ? <CreateFlowForm /> : null}
      </header>

      {context.state === 'unavailable' ? (
        <section className={styles.panel} aria-labelledby="workspace-unavailable">
          <h2 id="workspace-unavailable" className="ff-heading">
            Workspace unavailable
          </h2>
          <p className="ff-body ff-secondary">
            The local workspace service did not answer ({context.reason}). Nothing was changed, and no
            cached value is shown as current.
          </p>
          <a className={styles.retryLink} href="/workspace">
            Reload the workspace
          </a>
        </section>
      ) : null}

      {context.state === 'empty' ? (
        <section className={styles.panel} aria-labelledby="workspace-empty">
          <h2 id="workspace-empty" className="ff-heading">
            No workspace membership yet
          </h2>
          <p className="ff-body ff-secondary">
            Your account is signed in, but this installation has not opened a personal workspace for it.
            Sign in again to run the first-sign-in step.
          </p>
          <a className={styles.retryLink} href="/workspace">
            Check again
          </a>
        </section>
      ) : null}

      {context.state === 'ready' && flows !== null ? (
        <section className={styles.panel} aria-labelledby="workflows-title">
          <div className={styles.panelHead}>
            <h2 id="workflows-title" className="ff-heading">
              Workflows
            </h2>
            <p className={`ff-label ${styles.panelMeta}`}>
              {context.workspace.name} · revision{' '}
              <span className="ff-mono">{context.workspace.version}</span>
            </p>
          </div>

          <div className={styles.toolbar}>
            <form className={styles.searchForm} action="/workspace" method="get" role="search">
              <label className={`ff-label ${styles.searchLabel}`} htmlFor="flow-search">
                Search workflows by name
              </label>
              <div className={styles.searchRow}>
                <input
                  id="flow-search"
                  name="q"
                  type="search"
                  defaultValue={search}
                  maxLength={120}
                  className={styles.searchInput}
                  placeholder="Invoice intake"
                />
                <button type="submit" className={styles.searchButton}>
                  Search
                </button>
                {search === '' ? null : (
                  <a className={styles.clearSearch} href="/workspace">
                    Clear
                  </a>
                )}
              </div>
            </form>
            <ResetSampleDialog sampleName={SAMPLE_NAME} />
          </div>

          {flows.state === 'unavailable' ? (
            <div className={styles.listNotice} role="alert" data-tone="error">
              <span>The workflow list did not load ({flows.reason}). Nothing was changed.</span>
              <a className={styles.retryLink} href="/workspace">
                Retry
              </a>
            </div>
          ) : null}

          {flows.state === 'denied' ? (
            <div className={styles.listNotice} role="alert" data-tone="error">
              <span>Your session can no longer read this workspace ({flows.reason}).</span>
              <a className={styles.retryLink} href="/sign-in?next=%2Fworkspace&reason=session_revoked">
                Sign in again
              </a>
            </div>
          ) : null}

          {flows.state === 'ready' ? (
            <>
              <p className={`ff-label ${styles.countLine}`} data-testid="flow-count">
                {flows.items.length === 0
                  ? search === ''
                    ? 'No workflows yet'
                    : 'No matching workflows'
                  : `${flows.items.length} workflow${flows.items.length === 1 ? '' : 's'}${
                      search === '' ? '' : ` matching “${search}”`
                    }`}
              </p>

              {flows.items.length === 0 ? (
                <div className={styles.emptyState} data-testid="flows-empty">
                  <p className="ff-body">
                    {search === ''
                      ? 'Nothing to continue yet.'
                      : `No workflow name contains “${search}”.`}
                  </p>
                  <p className={`ff-body ff-secondary ${styles.emptyBody}`}>
                    {search === ''
                      ? 'Create a draft above, or reset the synthetic sample to see a recorded invoice workflow. The Sample label marks fixture data.'
                      : 'Clear the search to see every workflow in this workspace.'}
                  </p>
                </div>
              ) : (
                <div className={styles.tableWrap}>
                  <table className={styles.table}>
                    <caption className="ff-sr-only">Workflows in this workspace</caption>
                    <thead>
                      <tr>
                        <th scope="col">Name</th>
                        <th scope="col">Draft</th>
                        <th scope="col">Revision</th>
                        <th scope="col">Last change</th>
                        <th scope="col">Edit</th>
                      </tr>
                    </thead>
                    <tbody>
                      {flows.items.map((flow) => (
                        <tr key={flow.id} data-testid="flow-row">
                          <td>
                            <span className={styles.flowName}>{flow.name}</span>
                            {flow.sample ? <span className={styles.sampleTag}>Sample</span> : null}
                          </td>
                          <td>
                            <StatusPill
                              tone={flow.draftStatus === 'pending' ? 'pending' : 'ready'}
                              label={`${flow.draftStatus} · not executable`}
                            />
                          </td>
                          <td className="ff-mono">{flow.draftRevision}</td>
                          <td className="ff-mono">{when(flow.updatedAt)}</td>
                          <td>
                            <div className={styles.editCell}>
                              <a className={styles.editorLink} href={`/workspace/flows/${flow.id}/edit`}>
                                Open editor
                              </a>
                              <RenameFlowForm flowId={flow.id} version={flow.version} name={flow.name} />
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : null}
        </section>
      ) : null}
    </div>
  )
}
