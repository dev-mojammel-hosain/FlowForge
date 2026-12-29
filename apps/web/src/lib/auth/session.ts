import 'server-only'

import { redirect } from 'next/navigation'
import { cache } from 'react'

import { ApiRejected, ApiUnavailable, apiRequest } from '../api/client'
import { apiBaseUrl } from '../env'
import { createServerSupabase } from '../supabase/server'
import { safeReturnPath } from './return-path'

export interface SignedInIdentity {
  readonly userId: string
  readonly accessToken: string
}

export interface WorkspaceSummary {
  readonly id: string
  readonly name: string
  readonly timezone: string
  readonly kind: string
  readonly status: string
  readonly role: string
  readonly version: number
}

/** The honest state of the workspace read; nothing here is decorative. */
export type WorkspaceOutcome =
  | { readonly state: 'ready'; readonly workspace: WorkspaceSummary }
  | { readonly state: 'empty' }
  | { readonly state: 'unavailable'; readonly reason: string }
  | { readonly state: 'denied'; readonly reason: string }

export type SessionLifecycle = 'opened' | 'revoked' | 'unavailable'

interface MembershipPayload {
  readonly workspace_id?: unknown
  readonly name?: unknown
  readonly timezone?: unknown
  readonly kind?: unknown
  readonly status?: unknown
  readonly role?: unknown
  readonly version?: unknown
}

interface MePayload {
  readonly user_id?: unknown
  readonly memberships?: unknown
}

interface WorkspacePayload extends MembershipPayload {
  readonly id?: unknown
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function membershipOf(value: unknown): WorkspaceSummary | null {
  if (!isRecord(value)) return null
  const payload = value as MembershipPayload
  const id = payload.workspace_id ?? (payload as WorkspacePayload).id
  if (
    typeof id !== 'string' ||
    typeof payload.name !== 'string' ||
    typeof payload.timezone !== 'string' ||
    typeof payload.kind !== 'string' ||
    typeof payload.status !== 'string' ||
    typeof payload.role !== 'string' ||
    typeof payload.version !== 'number'
  ) {
    return null
  }
  return {
    id,
    name: payload.name,
    timezone: payload.timezone,
    kind: payload.kind,
    status: payload.status,
    role: payload.role,
    version: payload.version,
  }
}

/**
 * Verify the browser session with Supabase on the server, then return the
 * access token. A missing, expired or tampered cookie yields `null`, so the
 * guard never trusts a client claim.
 */
export async function readIdentity(): Promise<SignedInIdentity | null> {
  try {
    const supabase = await createServerSupabase()
    const { data: userData, error: userError } = await supabase.auth.getUser()
    if (userError !== null || userData.user === null) return null
    const { data: sessionData } = await supabase.auth.getSession()
    const accessToken = sessionData.session?.access_token
    if (typeof accessToken !== 'string' || accessToken === '') return null
    return { userId: userData.user.id, accessToken }
  } catch {
    return null
  }
}

/** Redirect to sign-in with an allowlisted destination when no session exists. */
export async function requireIdentity(returnPath: string): Promise<SignedInIdentity> {
  const identity = await readIdentity()
  if (identity === null) {
    const next = encodeURIComponent(safeReturnPath(returnPath))
    redirect(`/sign-in?next=${next}&reason=signed_out`)
  }
  return identity
}

/** FastAPI session lifecycle: open or refresh the application session row. */
export async function openApplicationSession(accessToken: string): Promise<SessionLifecycle> {
  try {
    const body = await apiRequest<{ status?: unknown }>(apiBaseUrl(), '/api/v1/session/open', {
      method: 'POST',
      token: accessToken,
      timeoutMs: 4000,
    })
    return body.status === 'revoked' ? 'revoked' : 'opened'
  } catch (error) {
    if (error instanceof ApiRejected && error.code === 'session_revoked') return 'revoked'
    return 'unavailable'
  }
}

/**
 * First sign-in creates the personal workspace through the authorized API. The
 * zone comes from the server's resolved zone and the API validates it again, so
 * nothing here can invent a workspace or bypass policy. A failure is reported,
 * not hidden: the shell then shows its real empty or unavailable state.
 */
export async function ensurePersonalWorkspace(accessToken: string): Promise<boolean> {
  try {
    const me = await apiRequest<MePayload>(apiBaseUrl(), '/api/v1/me', { token: accessToken })
    if (Array.isArray(me.memberships) && me.memberships.length > 0) return true
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone
    await apiRequest(apiBaseUrl(), '/api/v1/workspaces', {
      method: 'POST',
      token: accessToken,
      body: { name: 'Personal workspace', timezone: timezone === '' ? 'UTC' : timezone },
      timeoutMs: 5000,
    })
    return true
  } catch {
    return false
  }
}

/** FastAPI session lifecycle: persist the replay fence for this session. */
export async function revokeApplicationSession(accessToken: string): Promise<SessionLifecycle> {
  try {
    await apiRequest(apiBaseUrl(), '/api/v1/session/revoke', {
      method: 'POST',
      token: accessToken,
      timeoutMs: 4000,
    })
    return 'revoked'
  } catch (error) {
    if (error instanceof ApiRejected && error.status === 401) return 'revoked'
    return 'unavailable'
  }
}

async function readWorkspace(accessToken: string): Promise<WorkspaceOutcome> {
  let me: MePayload
  try {
    me = await apiRequest<MePayload>(apiBaseUrl(), '/api/v1/me', { token: accessToken })
  } catch (error) {
    if (error instanceof ApiRejected) {
      if (error.status === 401 || error.status === 403) return { state: 'denied', reason: error.code }
      return { state: 'unavailable', reason: `HTTP ${error.status}` }
    }
    return {
      state: 'unavailable',
      reason: error instanceof ApiUnavailable ? error.message : 'Unknown service failure.',
    }
  }

  if (!Array.isArray(me.memberships)) return { state: 'unavailable', reason: 'unreadable membership list' }
  const memberships = me.memberships
    .map(membershipOf)
    .filter((row): row is WorkspaceSummary => row !== null)
  if (memberships.length === 0) return { state: 'empty' }
  const chosen = memberships.find((row) => row.kind === 'personal') ?? memberships[0]
  if (chosen === undefined) return { state: 'empty' }

  try {
    const payload = await apiRequest<WorkspacePayload>(
      apiBaseUrl(),
      `/api/v1/workspaces/${encodeURIComponent(chosen.id)}`,
      { token: accessToken },
    )
    const summary = membershipOf(payload)
    if (summary === null) return { state: 'unavailable', reason: 'unreadable workspace' }
    return { state: 'ready', workspace: summary }
  } catch (error) {
    if (error instanceof ApiRejected) {
      if (error.status === 401 || error.status === 403) return { state: 'denied', reason: error.code }
      return { state: 'unavailable', reason: `HTTP ${error.status}` }
    }
    return {
      state: 'unavailable',
      reason: error instanceof ApiUnavailable ? error.message : 'Unknown service failure.',
    }
  }
}

/**
 * One authorized workspace read per request: the guarded layout and the page
 * share this result instead of asking the API twice.
 */
export const workspaceContext = cache(
  async (accessToken: string): Promise<WorkspaceOutcome> => readWorkspace(accessToken),
)

/**
 * The import surface needs a workspace to admit bytes. If the first-sign-in step
 * did not open one, this opens it through the same authorized call and re-reads
 * once, instead of leaving a dead page behind.
 */
export async function workspaceForImport(accessToken: string): Promise<WorkspaceOutcome> {
  let context = await workspaceContext(accessToken)
  if (context.state === 'empty') {
    const opened = await ensurePersonalWorkspace(accessToken)
    if (opened) context = await readWorkspace(accessToken)
  } else if (context.state === 'unavailable') {
    // One bounded retry: a cold local read must not strand the import surface.
    context = await readWorkspace(accessToken)
  }
  return context
}
