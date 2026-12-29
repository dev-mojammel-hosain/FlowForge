import type { Metadata } from 'next'
import { redirect } from 'next/navigation'

import { getReview } from '@/lib/api/review'
import { requireIdentity, workspaceContext } from '@/lib/auth/session'
import { EvidenceReview } from './evidence-review'
import styles from './evidence.module.css'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'
export const fetchCache = 'force-no-store'

export const metadata: Metadata = {
  title: 'Evidence review · FlowForge',
  robots: { index: false, follow: false },
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export default async function EvidenceReviewPage({
  params,
}: {
  readonly params: Promise<{ analysisId?: string }>
}) {
  const { analysisId } = await params
  const returnPath = `/workspace/analyses/${analysisId ?? ''}/review`
  const identity = await requireIdentity(returnPath)
  const context = await workspaceContext(identity.accessToken)
  if (context.state === 'denied') {
    redirect(`/sign-in?next=${encodeURIComponent(returnPath)}&reason=session_revoked`)
  }
  const outcome =
    context.state === 'ready' && typeof analysisId === 'string' && UUID.test(analysisId)
      ? await getReview(identity.accessToken, context.workspace.id, analysisId)
      : null

  return (
    <div className={styles.page}>
      <header className={styles.intro}>
        <p className={`ff-label ff-secondary ${styles.eyebrow}`}>EVIDENCE REVIEW</p>
        <h1 className="ff-title">Check what the recording says</h1>
        <p className={`ff-body ff-secondary ${styles.lead}`}>
          Ordered observations, exact time ranges and one comparison question when two statements
          compete. Nothing here comes from a guess, and no confidence percentage is invented.
        </p>
      </header>

      {outcome === null ? (
        <section className={styles.notice} aria-labelledby="review-missing">
          <h2 id="review-missing" className="ff-heading">
            Review unavailable
          </h2>
          <p className="ff-body ff-secondary">
            {context.state === 'unavailable'
              ? `The workspace service did not answer (${context.reason}). Nothing was changed.`
              : 'Open a review from a recorded analysis; the identifier in this link is not one.'}
          </p>
          <a className={styles.retryLink} href="/workspace">
            Return to the workspace
          </a>
        </section>
      ) : null}

      {outcome !== null && outcome.state === 'unavailable' ? (
        <section className={styles.notice} aria-labelledby="review-down">
          <h2 id="review-down" className="ff-heading">
            Review unavailable
          </h2>
          <p className="ff-body ff-secondary">
            The local service did not answer the review read ({outcome.reason}). No cached value is
            shown as current.
          </p>
          <a className={styles.retryLink} href={returnPath}>
            Reload the review
          </a>
        </section>
      ) : null}

      {outcome !== null && outcome.state === 'denied' ? (
        <section className={styles.notice} aria-labelledby="review-denied">
          <h2 id="review-denied" className="ff-heading">
            Review not available
          </h2>
          <p className="ff-body ff-secondary">
            This session can no longer read that analysis ({outcome.reason}). Sign in again to
            continue; nothing was changed.
          </p>
          <a
            className={styles.retryLink}
            href={`/sign-in?next=${encodeURIComponent(returnPath)}&reason=session_revoked`}
          >
            Sign in again
          </a>
        </section>
      ) : null}

      {outcome !== null && outcome.state === 'ready' && context.state === 'ready' ? (
        <EvidenceReview
          workspaceId={context.workspace.id}
          analysisId={outcome.review.analysisId}
          initialReview={outcome.review}
        />
      ) : null}
    </div>
  )
}
