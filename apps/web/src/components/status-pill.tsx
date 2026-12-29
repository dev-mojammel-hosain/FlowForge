import styles from '../styles/ui.module.css'

export type StatusTone = 'ready' | 'review' | 'error' | 'pending'

/** Quiet status pill: tone comes from the drawn variants, no animation. */
export function StatusPill({ tone, label }: { tone: StatusTone; label: string }) {
  return (
    <span className={styles.statusPill} data-tone={tone}>
      <span className={styles.statusDot} aria-hidden="true" />
      <span>{label}</span>
    </span>
  )
}
