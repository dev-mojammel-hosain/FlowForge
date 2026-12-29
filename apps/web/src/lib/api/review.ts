import 'server-only'

import { ApiRejected, ApiUnavailable, apiRequest } from './client'
import { apiBaseUrl } from '../env'
import { parseReview } from '../review-payload'

export type {
  BoundaryRow,
  ReviewAnswer,
  ReviewCandidate,
  ReviewCitation,
  ReviewData,
  ReviewGap,
  ReviewObservation,
  ReviewQuestion,
} from '../review-payload'

/** Typed reads and the answer command for the evidence review surface. */

export type ReviewOutcome =
  | { readonly state: 'ready'; readonly review: import('../review-payload').ReviewData }
  | { readonly state: 'denied'; readonly reason: string }
  | { readonly state: 'unavailable'; readonly reason: string }

export type AnswerOutcome =
  | { readonly state: 'ok'; readonly message: string; readonly invalidatedProposals: number }
  | { readonly state: 'stale'; readonly message: string }
  | { readonly state: 'denied'; readonly message: string }
  | { readonly state: 'unavailable'; readonly message: string }
  | { readonly state: 'invalid'; readonly message: string }

const base = (workspaceId: string, analysisId: string): string =>
  `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/analyses/${encodeURIComponent(analysisId)}`

export async function getReview(
  accessToken: string,
  workspaceId: string,
  analysisId: string,
): Promise<ReviewOutcome> {
  try {
    const body = await apiRequest<unknown>(apiBaseUrl(), `${base(workspaceId, analysisId)}/review`, {
      token: accessToken,
      timeoutMs: 6000,
    })
    const review = parseReview(body)
    if (review === null) return { state: 'unavailable', reason: 'The review answer was not readable.' }
    return { state: 'ready', review }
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

export async function submitAnswer(
  accessToken: string,
  workspaceId: string,
  analysisId: string,
  input: {
    readonly questionId: string
    readonly questionRevision: number
    readonly choice: 'gt' | 'gte' | 'check'
    readonly evidenceIds: readonly string[]
    readonly feedback: string | null
  },
): Promise<AnswerOutcome> {
  try {
    const body = await apiRequest<Record<string, unknown>>(apiBaseUrl(), `${base(workspaceId, analysisId)}/answers`, {
      method: 'POST',
      token: accessToken,
      body: {
        question_id: input.questionId,
        question_revision: input.questionRevision,
        choice: input.choice,
        evidence_ids: input.evidenceIds.slice(0, 20),
        ...(input.feedback === null || input.feedback.trim() === '' ? {} : { feedback: input.feedback }),
      },
      timeoutMs: 6000,
    })
    const state = typeof body.state === 'string' ? body.state : ''
    const invalidated = typeof body.invalidated_proposals === 'number' ? body.invalidated_proposals : 0
    return {
      state: 'ok',
      message:
        state === 'blocked'
          ? 'Marked \u201cI need to check\u201d. It stays open as a blocker until you confirm a rule.'
          : `Rule confirmed. ${invalidated} draft proposal${invalidated === 1 ? '' : 's'} now need regeneration.`,
      invalidatedProposals: invalidated,
    }
  } catch (error) {
    if (error instanceof ApiRejected) {
      if (error.status === 409) {
        return { state: 'stale', message: 'This question changed. Reload the question before answering.' }
      }
      if (error.status === 401 || error.status === 403) {
        return { state: 'denied', message: 'Your session or role no longer allows answering this question.' }
      }
      if (error.status === 404) return { state: 'denied', message: 'That question is not available here.' }
      if (error.status === 422) return { state: 'invalid', message: 'Choose one of the listed answers.' }
      return { state: 'unavailable', message: `The service answered HTTP ${error.status}. Nothing changed.` }
    }
    return { state: 'unavailable', message: 'The workspace service did not answer. Nothing changed.' }
  }
}
