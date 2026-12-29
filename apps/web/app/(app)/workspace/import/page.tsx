import type { Metadata } from 'next'

import { ImportStudio } from '@/components/import/import-studio'
import { requireIdentity, workspaceForImport } from '@/lib/auth/session'
import styles from './import.module.css'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'
export const fetchCache = 'force-no-store'

export const metadata: Metadata = {
  title: 'Import · FlowForge',
  robots: { index: false, follow: false },
}

export default async function ImportPage() {
  const identity = await requireIdentity('/workspace/import')
  const context = await workspaceForImport(identity.accessToken)

  return (
    <div className={styles.page}>
      <header className={styles.intro}>
        <p className={`ff-label ff-secondary ${styles.eyebrow}`}>IMPORT</p>
        <h1 className="ff-title">Choose a recording</h1>
        <p className={`ff-body ff-secondary ${styles.lead}`}>
          Preview stays on this device. Sending, approval and analysis are separate decisions, and every
          read of an approved source is checked again.
        </p>
      </header>
      {context.state === 'ready' ? (
        <ImportStudio workspaceId={context.workspace.id} />
      ) : (
        <section className={styles.step} aria-labelledby="import-unavailable">
          <h2 id="import-unavailable" className="ff-heading">
            Import unavailable
          </h2>
          <p className="ff-body ff-secondary">
            The workspace did not load ({context.state}), so no recording can be admitted. Nothing was
            read or sent.
          </p>
          {context.state === 'unavailable' ? (
            <p className="ff-label ff-secondary" data-testid="import-reason">
              Reason: {context.reason}
            </p>
          ) : null}
          <a className={styles.retryLink} href="/workspace">
            Return to the workspace
          </a>
        </section>
      )}
    </div>
  )
}
