import type { Metadata } from 'next'
import { redirect } from 'next/navigation'

import { safeReturnPath } from '@/lib/auth/return-path'
import { readIdentity } from '@/lib/auth/session'
import { SignInForm } from './sign-in-form'
import styles from './sign-in.module.css'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'
export const fetchCache = 'force-no-store'

export const metadata: Metadata = {
  title: 'Sign in · FlowForge',
  description: 'Sign in to the local FlowForge workspace.',
  robots: { index: false, follow: false },
}

interface SignInSearch {
  readonly next?: string
  readonly error?: string
  readonly reason?: string
}

const NOTICES: Readonly<Record<string, { tone: 'error' | 'info'; text: string }>> = {
  'error:callback_expired': {
    tone: 'error',
    text: 'That sign-in link has expired. Sign in again to continue.',
  },
  'error:callback_invalid': {
    tone: 'error',
    text: 'That sign-in link is no longer valid. Sign in again to continue.',
  },
  'error:service': {
    tone: 'error',
    text: 'The local sign-in service did not answer. Start the local stack, then try again.',
  },
  'reason:signed_out': { tone: 'info', text: 'You are signed out. Sign in to open your workspace.' },
  'reason:session_revoked': {
    tone: 'error',
    text: 'This session was revoked. Sign in again to continue.',
  },
}

function noticeFor(params: SignInSearch): { tone: 'error' | 'info'; text: string | null } {
  const errorKey = typeof params.error === 'string' ? `error:${params.error}` : null
  const reasonKey = typeof params.reason === 'string' ? `reason:${params.reason}` : null
  const found = (errorKey === null ? undefined : NOTICES[errorKey]) ?? (reasonKey === null ? undefined : NOTICES[reasonKey])
  if (found === undefined) return { tone: 'info', text: null }
  return { tone: found.tone, text: found.text }
}

export default async function SignInPage({
  searchParams,
}: {
  readonly searchParams: Promise<SignInSearch>
}) {
  const params = await searchParams
  const next = safeReturnPath(params.next)
  const identity = await readIdentity()
  if (identity !== null) redirect(next)
  const notice = noticeFor(params)

  return (
    <main id="main" className={styles.page}>
      <section className={styles.formColumn} aria-labelledby="sign-in-title">
        <p className={`ff-label ${styles.mark}`}>FLOWFORGE · LOCAL WORKSPACE</p>
        <h1 id="sign-in-title" className="ff-display">
          Sign in
        </h1>
        <p className={`ff-body ff-secondary ${styles.lead}`}>
          Teach a workflow once. Check every decision.
        </p>
        <SignInForm next={next} notice={notice.text} noticeTone={notice.tone} />
        <p className={`ff-label ff-secondary ${styles.footer}`}>
          No hosted account. The recording, the model and the workspace stay on this machine.
        </p>
      </section>

      <aside className={styles.stage} data-surface="media" aria-label="An invoice rule traced to its evidence">
        <div className={styles.stageInner}>
          <p className={`ff-label ${styles.stageLabel}`}>EVIDENCE → RULE</p>
          <figure className={styles.invoice}>
            <p className="ff-label">INVOICE · INV-042</p>
            <dl className={styles.invoiceRows}>
              <div>
                <dt className="ff-body">Subtotal</dt>
                <dd className="ff-mono">$940.00</dd>
              </div>
              <div>
                <dt className="ff-body">Tax</dt>
                <dd className="ff-mono">$60.00</dd>
              </div>
              <div className={styles.totalRow}>
                <dt className="ff-body">Total</dt>
                <dd className="ff-mono">$1,000.00</dd>
              </div>
            </dl>
          </figure>

          <div className={styles.trace} aria-hidden="true">
            <span className={styles.traceLine} />
            <span className={styles.traceDot} />
          </div>

          <blockquote className={styles.transcript}>
            <p className={`ff-label ${styles.stageLabel}`}>TRANSCRIPT · 01:53</p>
            <p className={`ff-heading ${styles.quote}`}>
              “if the total is <mark className={styles.markWord}>$1,000 or more</mark>, route it for
              approval.”
            </p>
            <p className={`ff-body ${styles.rule}`}>Rule: total ≥ $1,000 → approval</p>
          </blockquote>
        </div>
      </aside>
    </main>
  )
}
