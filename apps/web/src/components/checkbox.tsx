'use client'

import { useEffect, useRef } from 'react'

import styles from '../styles/ui.module.css'

export interface CheckboxProps {
  readonly id: string
  readonly label: string
  readonly checked?: boolean
  readonly defaultChecked?: boolean
  readonly indeterminate?: boolean
  readonly disabled?: boolean
  readonly invalid?: boolean
  readonly onCheckedChange?: (checked: boolean) => void
}

/** Native checkbox with the drawn control; Space and mixed state keep working. */
export function Checkbox({
  id,
  label,
  checked,
  defaultChecked = false,
  indeterminate = false,
  disabled = false,
  invalid = false,
  onCheckedChange,
}: CheckboxProps) {
  const inputRef = useRef<HTMLInputElement>(null)
  useEffect(() => {
    if (inputRef.current !== null) inputRef.current.indeterminate = indeterminate
  }, [indeterminate])
  return (
    <label className={styles.checkboxRow} htmlFor={id}>
      <input
        ref={inputRef}
        id={id}
        type="checkbox"
        className={styles.checkbox}
        checked={checked}
        defaultChecked={checked === undefined ? defaultChecked : undefined}
        disabled={disabled}
        aria-invalid={invalid || undefined}
        onChange={(event) => onCheckedChange?.(event.currentTarget.checked)}
      />
      <span>{label}</span>
    </label>
  )
}
