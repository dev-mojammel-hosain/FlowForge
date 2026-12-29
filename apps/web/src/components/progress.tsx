import styles from '../styles/ui.module.css'

export type ProgressState = 'progress' | 'complete' | 'error'

/**
 * Real values only: aria-valuenow always reflects the number handed in, and a
 * complete or error state is announced through aria-valuetext. Width changes
 * use the 180 ms state tier.
 */
export function Progress({
  label,
  value,
  state = 'progress',
}: {
  label: string
  value: number
  state?: ProgressState
}) {
  const clamped = Math.min(100, Math.max(0, Math.round(value)))
  const valueText = state === 'error' ? 'Error' : state === 'complete' ? 'Complete' : `${clamped}%`
  return (
    <div className={styles.progress}>
      <div className={styles.progressMeta}>
        <span>{label}</span>
        <span className={styles.monoCell}>{valueText}</span>
      </div>
      <div
        className={styles.progressTrack}
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={clamped}
        aria-valuetext={valueText}
      >
        <div className={styles.progressFill} data-state={state} style={{ width: `${clamped}%` }} />
      </div>
    </div>
  )
}
