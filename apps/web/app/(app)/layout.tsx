import { redirect } from 'next/navigation'
import type { ReactNode } from 'react'

import { AppShell } from '@/components/shell/app-shell'
import { requireIdentity, workspaceContext } from '@/lib/auth/session'

export const runtime = 'nodejs'
/** Authenticated rendering is private and dynamic: never prerendered or cached. */
export const dynamic = 'force-dynamic'
export const fetchCache = 'force-no-store'
export const revalidate = 0

export default async function GuardedLayout({ children }: { readonly children: ReactNode }) {
  const identity = await requireIdentity('/workspace')
  const context = await workspaceContext(identity.accessToken)
  if (context.state === 'denied') {
    redirect('/sign-in?next=%2Fworkspace&reason=session_revoked')
  }
  const workspace = context.state === 'ready' ? context.workspace : null

  return (
    <AppShell
      workspace={{
        state: context.state,
        name: workspace?.name ?? null,
        role: workspace?.role ?? null,
      }}
    >
      {children}
    </AppShell>
  )
}
