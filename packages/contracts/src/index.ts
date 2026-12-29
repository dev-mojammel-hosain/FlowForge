/**
 * Shared, backend-owned transport shapes for FlowForge.
 *
 * These types describe what crosses a boundary. They are never a source of
 * authority: business rules, permission checks and state transitions belong to
 * the FastAPI service, and browser or Node clients cannot bypass those guards.
 */

/** Ledger states, mirroring the FlowForge batch queue. */
export type BatchState = 'TODO' | 'ACTIVE' | 'BLOCKED' | 'DONE'

/** One queue row as the controller reports it. Read-only by construction. */
export interface BatchRow {
  readonly id: string
  readonly state: BatchState
  readonly title: string
}

/** Version of this contract package. Bumped only when shapes change. */
export const CONTRACTS_VERSION = '0.0.0' as const

export { ApiClientError, createApiClient } from './client.ts'
export type {
  ApiClient,
  ApiClientOptions,
  FieldIssue,
  LiveStatus,
  ReadyStatus,
  RequestInitLike,
  RequestOptions,
} from './client.ts'
export { assertLoopbackBaseUrl, publicApiConfig, serverApiBaseUrl, serverAuthorizationHeaders } from './config.ts'
export type { PublicApiConfig, ServerApiCredentials } from './config.ts'
export type { paths } from './generated/openapi.ts'

