import { redirect } from 'next/navigation'

import { readIdentity } from '@/lib/auth/session'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** The signed-in workspace is the product home; the guard decides which door. */
export default async function HomePage() {
  const identity = await readIdentity()
  redirect(identity === null ? '/sign-in' : '/workspace')
}
