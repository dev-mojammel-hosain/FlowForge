import { forwardRef, type InputHTMLAttributes } from 'react'

import styles from '../styles/ui.module.css'

export interface FieldProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'id'> {
  readonly id: string
  readonly label: string
  readonly hint?: string
  readonly error?: string
  /** Fill the column instead of the gallery's 280 px measure. */
  readonly full?: boolean
}

/**
 * Persistent label, real focus and error states wired through aria-describedby
 * and aria-invalid. The helper or error text reserves its line so focus does
 * not shift the layout. The ref reaches the input for focus restoration.
 */
export const Field = forwardRef<HTMLInputElement, FieldProps>(function Field(
  { id, label, hint, error, required, full = false, ...rest },
  ref,
) {
  const messageId = error === undefined ? (hint === undefined ? undefined : `${id}-hint`) : `${id}-error`
  return (
    <div className={styles.field} data-full={full ? 'true' : 'false'}>
      <label className={styles.fieldLabel} htmlFor={id}>
        {label}
        {required ? ' (required)' : ''}
      </label>
      <input
        {...rest}
        ref={ref}
        id={id}
        required={required}
        className={`${styles.input} ${rest.className ?? ''}`.trim()}
        aria-invalid={error === undefined ? undefined : true}
        aria-describedby={messageId}
      />
      {error === undefined ? (
        hint === undefined ? null : (
          <p className={styles.fieldHint} id={`${id}-hint`}>
            {hint}
          </p>
        )
      ) : (
        <p className={styles.fieldError} id={`${id}-error`}>
          {error}
        </p>
      )}
    </div>
  )
})
