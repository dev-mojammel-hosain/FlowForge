'use client'

import styles from '../styles/ui.module.css'

export interface EvidenceChipProps {
  readonly timecode: string
  readonly label: string
  readonly selected?: boolean
  readonly disabled?: boolean
  readonly onSelect?: () => void
}

/** Evidence stays a pressable chip: timecode in mono, selected state drawn. */
export function EvidenceChip({ timecode, label, selected = false, disabled = false, onSelect }: EvidenceChipProps) {
  return (
    <button
      type="button"
      className={styles.chip}
      aria-pressed={selected}
      disabled={disabled}
      onClick={onSelect}
    >
      <span className={styles.chipTime}>{timecode}</span>
      <span>{label}</span>
    </button>
  )
}
