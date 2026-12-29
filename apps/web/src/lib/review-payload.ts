/**
 * Client-safe parsing of the review payload (B16).
 *
 * The server client and the browser island share one parser so a polled
 * refresh produces exactly the same typed shape as the initial server render.
 * Unknown or malformed fields become empty values; nothing is invented.
 */

export interface ReviewCandidate {
  readonly key: string
  readonly label: string
}

export interface ReviewCitation {
  readonly segmentId: string
  readonly absStartMs: number
  readonly absEndMs: number
  readonly track: string
  readonly modality: string
  readonly provenance: string
  readonly text: string
  readonly operator: string
  readonly status: string
}

export interface BoundaryRow {
  readonly position: string
  readonly amountMinor: number
  readonly amountDisplay: string
  readonly currency: string
  readonly triggers: boolean
}

export interface ReviewAnswer {
  readonly answerId: string
  readonly revision: number
  readonly selected: string
  readonly currency: string | null
  readonly evidenceIds: readonly string[]
  readonly authorUserId: string
  readonly createdAt: string
}

export interface ReviewQuestion {
  readonly questionId: string
  readonly fieldPath: string
  readonly reason: string
  readonly prompt: string
  readonly state: string
  readonly revision: number
  readonly candidates: readonly ReviewCandidate[]
  readonly citations: readonly ReviewCitation[]
  readonly answer: ReviewAnswer | null
  readonly operator: string | null
  readonly boundaryTests: readonly BoundaryRow[]
  readonly amountMinor: number
  readonly currency: string
}

export interface ReviewObservation {
  readonly track: string
  readonly modality: string
  readonly provenance: string
  readonly absStartMs: number
  readonly absEndMs: number
  readonly text: string
  readonly segmentIds: readonly string[]
  readonly mergedCount: number
  readonly available: boolean
}

export interface ReviewGap {
  readonly windowIndex: number | null
  readonly startMs: number
  readonly endMs: number
  readonly reason: string
}

export interface ReviewData {
  readonly analysisId: string
  readonly assetId: string
  readonly state: string
  readonly revision: number
  readonly durationMs: number
  readonly sourceAvailable: boolean
  readonly questions: readonly ReviewQuestion[]
  readonly observations: readonly ReviewObservation[]
  readonly gaps: readonly ReviewGap[]
  readonly approvalBlocked: boolean
  readonly blockers: readonly string[]
}

type Json = Record<string, unknown>

function record(value: unknown): Json | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? (value as Json) : null
}
function list(value: unknown): readonly unknown[] {
  return Array.isArray(value) ? value : []
}
function str(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}
function num(value: unknown, fallback = 0): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}
function bool(value: unknown, fallback = false): boolean {
  return typeof value === 'boolean' ? value : fallback
}
function strings(value: unknown): readonly string[] {
  return list(value).filter((item): item is string => typeof item === 'string')
}
function objects(value: unknown): readonly Json[] {
  return list(value)
    .map(record)
    .filter((item): item is Json => item !== null)
}

function citationOf(row: Json): ReviewCitation | null {
  const segmentId = str(row.segment_id)
  if (segmentId === '') return null
  return {
    segmentId,
    absStartMs: num(row.abs_start_ms),
    absEndMs: num(row.abs_end_ms),
    track: str(row.track),
    modality: str(row.modality),
    provenance: str(row.provenance),
    text: str(row.text),
    operator: str(row.operator),
    status: str(row.status, 'available'),
  }
}

function boundaryOf(row: Json): BoundaryRow {
  return {
    position: str(row.position),
    amountMinor: num(row.amount_minor),
    amountDisplay: str(row.amount_display),
    currency: str(row.currency, 'USD'),
    triggers: bool(row.triggers),
  }
}

function answerOf(value: unknown): ReviewAnswer | null {
  const row = record(value)
  if (row === null) return null
  return {
    answerId: str(row.answer_id),
    revision: num(row.revision),
    selected: str(row.selected),
    currency: typeof row.currency === 'string' ? row.currency : null,
    evidenceIds: strings(row.evidence_ids),
    authorUserId: str(row.author_user_id),
    createdAt: str(row.created_at),
  }
}

function questionOf(value: unknown): ReviewQuestion | null {
  const row = record(value)
  if (row === null) return null
  const questionId = str(row.question_id)
  if (questionId === '') return null
  return {
    questionId,
    fieldPath: str(row.field_path),
    reason: str(row.reason),
    prompt: str(row.prompt),
    state: str(row.state, 'open'),
    revision: num(row.revision, 1),
    candidates: objects(row.candidates).map((item) => ({ key: str(item.key), label: str(item.label) })),
    citations: list(row.citations)
      .map(record)
      .filter((item): item is Json => item !== null)
      .map(citationOf)
      .filter((item): item is ReviewCitation => item !== null),
    answer: answerOf(row.answer),
    operator: typeof row.operator === 'string' ? row.operator : null,
    boundaryTests: objects(row.boundary_tests).map(boundaryOf),
    amountMinor: num(row.amount_minor),
    currency: str(row.currency, 'USD'),
  }
}

function observationOf(value: unknown): ReviewObservation | null {
  const row = record(value)
  if (row === null) return null
  return {
    track: str(row.track),
    modality: str(row.modality),
    provenance: str(row.provenance),
    absStartMs: num(row.abs_start_ms),
    absEndMs: num(row.abs_end_ms),
    text: str(row.text),
    segmentIds: strings(row.segment_ids),
    mergedCount: num(row.merged_count, 1),
    available: bool(row.available, true),
  }
}

function gapOf(value: unknown): ReviewGap | null {
  const row = record(value)
  if (row === null) return null
  return {
    windowIndex: typeof row.window_index === 'number' ? row.window_index : null,
    startMs: num(row.start_ms),
    endMs: num(row.end_ms),
    reason: str(row.reason),
  }
}

/** Parse one review payload; null when it is not a readable review. */
export function parseReview(body: unknown): ReviewData | null {
  const row = record(body)
  if (row === null) return null
  const analysisId = str(row.analysis_id)
  if (analysisId === '') return null
  return {
    analysisId,
    assetId: str(row.asset_id),
    state: str(row.state),
    revision: num(row.revision, 1),
    durationMs: num(row.duration_ms),
    sourceAvailable: bool(row.source_available),
    questions: list(row.questions)
      .map(questionOf)
      .filter((item): item is ReviewQuestion => item !== null),
    observations: list(row.observations)
      .map(observationOf)
      .filter((item): item is ReviewObservation => item !== null),
    gaps: list(row.gaps)
      .map(gapOf)
      .filter((item): item is ReviewGap => item !== null),
    approvalBlocked: bool(row.approval_blocked),
    blockers: strings(row.blockers),
  }
}
