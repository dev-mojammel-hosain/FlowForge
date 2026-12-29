'use client'

import { useRouter } from 'next/navigation'
import { useCallback, useEffect, useRef, useState } from 'react'

import { SESSION_CHANNEL_KEY, sessionSignalOf } from './session-channel'
import styles from './shell.module.css'

type Phase = 'idle' | 'refreshing' | 'offline' | 'unavailable' | 'denied'

interface StatusPayload {
  readonly state?: unknown
  readonly reason?: unknown
}

/**
 * Live workspace status island.
 *
 * It performs a same-origin, no-store re-read of the authorized workspace: on
 * mount, after reconnecting, on a slow read (visible “Refreshing workspace…”
 * state), on a cross-tab sign-out and when history restores the page. Nothing is
 * animated to fake progress; every label describes a request that really ran.
 */
export function WorkspaceStatus({ initialState }: { initialState: 'ready' | 'empty' | 'unavailable' | 'denied' }) {
  const router = useRouter()
  const [phase, setPhase] = useState<Phase>(initialState === 'unavailable' ? 'unavailable' : 'idle')
  const [reason, setReason] = useState<string | null>(null)
  const inFlight = useRef<AbortController | null>(null)

  const refresh = useCallback(async () => {
    inFlight.current?.abort()
    const controller = new AbortController()
    inFlight.current = controller
    const online = typeof navigator === 'undefined' ? true : navigator.onLine
    setPhase(online ? 'refreshing' : 'offline')
    try {
      const response = await fetch('/api/workspace/status', {
        cache: 'no-store',
        headers: { accept: 'application/json' },
        signal: controller.signal,
      })
      const body = (await response.json().catch(() => null)) as StatusPayload | null
      if (controller.signal.aborted) return
      if (response.status === 401 || body?.state === 'denied' || body?.state === 'signed_out') {
        setPhase('denied')
        router.replace('/sign-in?next=%2Fworkspace&reason=session_revoked')
        return
      }
      if (body?.state === 'unavailable') {
        setReason(typeof body.reason === 'string' ? body.reason : null)
        setPhase('unavailable')
        return
      }
      setReason(null)
      setPhase('idle')
    } catch {
      if (controller.signal.aborted) return
      setPhase(online ? 'unavailable' : 'offline')
    }
  }, [router])

  useEffect(() => {
    void refresh()

    const onOnline = () => void refresh()
    const onOffline = () => setPhase('offline')
    const onStorage = (event: StorageEvent) => {
      if (event.key !== SESSION_CHANNEL_KEY) return
      if (sessionSignalOf(event.newValue) === null) return
      // Another tab signed out: drop the cached server render and leave the
      // authenticated route immediately. The next request is guarded again.
      router.refresh()
      router.replace('/sign-in?next=%2Fworkspace&reason=signed_out')
    }
    const onPageShow = (event: PageTransitionEvent) => {
      if (!event.persisted) return
      // Back/forward cache returned an authenticated view; verify it again.
      router.refresh()
      void refresh()
    }

    window.addEventListener('online', onOnline)
    window.addEventListener('offline', onOffline)
    window.addEventListener('storage', onStorage)
    window.addEventListener('pageshow', onPageShow)
    return () => {
      window.removeEventListener('online', onOnline)
      window.removeEventListener('offline', onOffline)
      window.removeEventListener('storage', onStorage)
      window.removeEventListener('pageshow', onPageShow)
      inFlight.current?.abort()
    }
  }, [refresh, router])

  return (
    <div className={styles.noticeStack} aria-live="polite" data-testid="workspace-status">
      {phase === 'refreshing' ? (
        <p className={styles.notice} data-tone="busy" data-testid="workspace-refreshing">
          <span className={styles.busyDot} aria-hidden="true" />
          Refreshing workspace…
        </p>
      ) : null}
      {phase === 'offline' ? (
        <p className={styles.notice} data-tone="info" data-testid="workspace-offline" role="status">
          You are offline. Cached reading stays visible; changes wait for the connection.
        </p>
      ) : null}
      {phase === 'unavailable' ? (
        <div className={styles.notice} data-tone="error" data-testid="workspace-unavailable" role="alert">
          <span>
            Workspace service unavailable{reason === null ? '' : ` (${reason})`}. Nothing was changed.
          </span>
          <button type="button" className={styles.noticeAction} onClick={() => void refresh()}>
            Retry
          </button>
        </div>
      ) : null}
    </div>
  )
}
