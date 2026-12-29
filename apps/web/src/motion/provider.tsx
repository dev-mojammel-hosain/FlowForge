'use client'

import { MotionConfig, useReducedMotion } from 'motion/react'
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'

interface MotionPreferenceState {
  readonly forceReduced: boolean
  readonly reduced: boolean
  readonly setForceReduced: (value: boolean) => void
}

const MotionPreferenceContext = createContext<MotionPreferenceState | null>(null)

/**
 * D01 motion provider.
 *
 * `MotionConfig reducedMotion="user"` keeps the OS preference authoritative for
 * every Motion component. The gallery can additionally force the drawn reduced
 * variants on. The preference is applied after mount so server HTML and the
 * first client render always agree (no hydration mismatch when the OS has
 * reduced motion enabled).
 */
export function MotionProvider({ children }: { children: ReactNode }) {
  const systemReduced = useReducedMotion()
  const [mounted, setMounted] = useState(false)
  const [forceReduced, setForceReduced] = useState(false)
  useEffect(() => {
    setMounted(true)
  }, [])
  const reduced = mounted && (forceReduced || systemReduced === true)
  const value = useMemo<MotionPreferenceState>(
    () => ({
      forceReduced,
      reduced,
      setForceReduced,
    }),
    [forceReduced, reduced],
  )
  return (
    <MotionPreferenceContext.Provider value={value}>
      <MotionConfig reducedMotion="user">
        <div style={{ display: 'contents' }} data-reduced-motion={value.reduced ? 'true' : 'false'}>
          {children}
        </div>
      </MotionConfig>
    </MotionPreferenceContext.Provider>
  )
}

export function useMotionPreference(): MotionPreferenceState {
  const value = useContext(MotionPreferenceContext)
  if (value === null) throw new Error('useMotionPreference must be used inside MotionProvider')
  return value
}

/** The effective preference for component transitions and reduced CSS tokens. */
export function useMotionReduced(): boolean {
  return useMotionPreference().reduced
}
