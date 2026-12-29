'use client'

import { useActionState, useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { Button } from '@/components/button'
import { Field } from '@/components/field'
import { TextTransition } from '@/motion/text-transition'
import { signInAction } from './actions'
import { EMPTY_SIGN_IN_STATE } from './form-state'
import styles from './sign-in.module.css'

function subscribeOnline(onChange: () => void): () => void {
  window.addEventListener('online', onChange)
  window.addEventListener('offline', onChange)
  return () => {
    window.removeEventListener('online', onChange)
    window.removeEventListener('offline', onChange)
  }
}

function useOnline(): boolean {
  return useSyncExternalStore(
    subscribeOnline,
    () => navigator.onLine,
    () => true,
  )
}

export interface SignInFormProps {
  readonly next: string
  /** A server-decided notice such as an expired callback or a cleared session. */
  readonly notice: string | null
  readonly noticeTone: 'error' | 'info'
}

/**
 * D02 form island. Submit state, the error summary and the offline notice are
 * real state from the server action; the email survives a failure, the password
 * stays in place while “Show password” toggles its type, and focus returns to
 * the summary when a new failure arrives.
 */
export function SignInForm({ next, notice, noticeTone }: SignInFormProps) {
  const [state, action, pending] = useActionState(signInAction, EMPTY_SIGN_IN_STATE)
  const [email, setEmail] = useState(state.email)
  const [passwordValue, setPasswordValue] = useState('')
  const [visible, setVisible] = useState(false)
  const online = useOnline()
  const summaryRef = useRef<HTMLDivElement>(null)
  const passwordRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (state.message !== null) summaryRef.current?.focus()
  }, [state.message])

  const message = state.message ?? notice
  const messageIsError = state.message !== null || noticeTone === 'error'
  const blocked = !online

  return (
    <form action={action} className={styles.form} noValidate data-offline={blocked ? 'true' : 'false'}>
      <input type="hidden" name="next" value={next} />
      <div
        ref={summaryRef}
        tabIndex={-1}
        className={styles.summary}
        data-testid="sign-in-summary"
        data-tone={message === null ? 'none' : messageIsError ? 'error' : 'info'}
        role={messageIsError ? 'alert' : 'status'}
        aria-live="polite"
        aria-atomic="true"
      >
        {message === null ? null : <TextTransition text={message} />}
      </div>

      <Field
        id="sign-in-email"
        name="email"
        label="Email"
        type="email"
        inputMode="email"
        autoComplete="username"
        autoCapitalize="none"
        spellCheck={false}
        value={email}
        onChange={(event) => setEmail(event.target.value)}
        readOnly={pending}
        required
        full
        hint="The local workspace account you created on this machine."
      />

      <div className={styles.passwordRow}>
        <Field
          ref={passwordRef}
          id="sign-in-password"
          name="password"
          label="Password"
          type={visible ? 'text' : 'password'}
          autoComplete="current-password"
          value={passwordValue}
          onChange={(event) => setPasswordValue(event.target.value)}
          readOnly={pending}
          required
          full
        />
        <button
          type="button"
          className={styles.reveal}
          aria-pressed={visible}
          aria-controls="sign-in-password"
          onClick={() => {
            setVisible((current) => !current)
            passwordRef.current?.focus()
          }}
        >
          <TextTransition text={visible ? 'Hide password' : 'Show password'} />
        </button>
      </div>

      <div className={styles.offline} role="status" aria-live="polite">
        {blocked ? (
          <span>
            You are offline. Sign-in needs the local services on this machine; the form is paused until the
            connection returns.
          </span>
        ) : null}
      </div>

      <Button type="submit" variant="primary" loading={pending} disabled={blocked} className={styles.submit}>
        {pending ? 'Signing in…' : 'Sign in'}
      </Button>

      <p className={styles.localLabel}>
        <span className={styles.localDot} aria-hidden="true" />
        Local workspace · 127.0.0.1 only · Nothing leaves this machine
      </p>
    </form>
  )
}
