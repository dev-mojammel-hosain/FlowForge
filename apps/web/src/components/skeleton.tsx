'use client'

import { useMotionReduced } from '../motion/provider'
import styles from '../styles/ui.module.css'

/**
 * Loading skeleton. The shimmer is 1.6 s and stops on exit; under reduced
 * motion the bars are static and the loading label is visible instead.
 */
export function Skeleton({ label = 'Loading invoice…' }: { label?: string }) {
  const reduced = useMotionReduced()
  return (
    <div className={styles.skeleton} data-reduced={reduced} aria-busy="true" aria-live="polite">
      {reduced ? null : <span className="ff-sr-only">{label}</span>}
      <span className={styles.skeletonBar} aria-hidden="true" />
      <span className={styles.skeletonBar} aria-hidden="true" />
      <span className={styles.skeletonBar} aria-hidden="true" />
      {reduced ? <span className={styles.skeletonLabel}>{label}</span> : null}
    </div>
  )
}
