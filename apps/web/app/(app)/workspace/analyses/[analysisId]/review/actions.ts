'use server'

import { revalidatePath } from 'next/cache'

import { submitAnswer, type AnswerOutcome } from '@/lib/api/review'
import { readIdentity, workspaceContext } from '@/lib/auth/session'

export interface AnswerState {
  readonly status: AnswerOutcome['state'] | null
  readonly message: string | null
}

const CHOICES = new Set(['gt', 'gte', 'check'])

/**
 * Record one authenticated answer. The question revision rendered with the form
 * is sent back so a question that changed is refused rather than overwritten.
 */
export async function answerQuestionAction(
  _previous: AnswerState,
  formData: FormData,
): Promise<AnswerState> {
  const identity = await readIdentity()
  if (identity === null) return { status: 'denied', message: 'Sign in again to answer this question.' }
  const context = await workspaceContext(identity.accessToken)
  if (context.state !== 'ready') {
    return { status: 'denied', message: 'Your session can no longer read this workspace.' }
  }
  const analysisId = String(formData.get('analysis_id') ?? '')
  const questionId = String(formData.get('question_id') ?? '')
  const questionRevision = Number.parseInt(String(formData.get('question_revision') ?? ''), 10)
  const choice = String(formData.get('choice') ?? '')
  const intent = String(formData.get('intent') ?? 'confirm')
  const rawFeedback = String(formData.get('intent') === null ? '' : (formData.get('feedback') ?? '')).trim()
  const evidenceIds = formData
    .getAll('evidence_id')
    .map((item) => String(item))
    .filter((item) => item.length > 0 && item.length <= 64)
  if (analysisId === '' || questionId === '' || !Number.isInteger(questionRevision) || questionRevision < 1) {
    return { status: 'invalid', message: 'Reload the question and try again.' }
  }
  if (!CHOICES.has(choice)) return { status: 'invalid', message: 'Choose one of the listed answers.' }
  const prefix =
    intent === 'accept'
      ? 'Accepted the regenerated comparison row.'
      : intent === 'keep'
        ? 'Kept the earlier comparison row.'
        : ''
  const feedback = [prefix, rawFeedback].filter((part) => part !== '').join(' ')
  const outcome = await submitAnswer(identity.accessToken, context.workspace.id, analysisId, {
    questionId,
    questionRevision,
    choice: choice as 'gt' | 'gte' | 'check',
    evidenceIds,
    feedback: feedback === '' ? null : feedback.slice(0, 1000),
  })
  if (outcome.state === 'ok') {
    revalidatePath(`/workspace/analyses/${analysisId}/review`)
    revalidatePath('/workspace')
  }
  return { status: outcome.state, message: outcome.message }
}
