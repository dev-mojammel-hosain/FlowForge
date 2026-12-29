'use client'

import {
  useActionState,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from 'react'

import { Button } from '@/components/button'
import { TextTransition } from '@/motion/text-transition'
import {
  applySnapshot,
  boundaryRows,
  citationSeek,
  clampSeek,
  formatAmount,
  formatTimecode,
  formatTimecodeExact,
  parseSseChunk,
  virtualWindow,
  type StatusSnapshot,
} from '@/lib/evidence-rules'
import { parseReview, type ReviewData, type ReviewObservation, type ReviewQuestion } from '@/lib/review-payload'
import { answerQuestionAction, type AnswerState } from './actions'
import styles from './evidence.module.css'

const ROW_HEIGHT = 64
const VIEWPORT_HEIGHT = 384
const SPEEDS = [1, 1.5, 2] as const
const SEEK_STEP_MS = 5000
const INITIAL_ANSWER: AnswerState = { status: null, message: null }

interface TranscriptItem {
  readonly key: string
  readonly kind: 'observation' | 'gap'
  readonly startMs: number
  readonly endMs: number
  readonly observation: ReviewObservation | null
  readonly gapReason: string | null
}

interface TraceLine {
  readonly x1: number
  readonly y1: number
  readonly x2: number
  readonly y2: number
}

type Tone = 'ready' | 'pending' | 'question' | 'error' | 'neutral'
interface Badge {
  readonly label: string
  readonly tone: Tone
}

const TONE_CLASS: Record<Tone, string | undefined> = {
  ready: styles.chipReady,
  pending: styles.chipPending,
  question: styles.chipQuestion,
  error: styles.chipError,
  neutral: '',
}

const GAP_LABEL: Record<string, string> = {
  failed: 'Missing span',
  pending: 'Pending OCR',
  unavailable: 'Offline model',
  not_observed: 'Missing span',
  missing_final_coverage: 'Missing span',
}

function itemsOf(review: ReviewData): readonly TranscriptItem[] {
  const observations: TranscriptItem[] = review.observations.map((observation, index) => ({
    key: `obs-${observation.segmentIds[0] ?? index}`,
    kind: 'observation',
    startMs: observation.absStartMs,
    endMs: observation.absEndMs,
    observation,
    gapReason: null,
  }))
  const gaps: TranscriptItem[] = review.gaps.map((gap, index) => ({
    key: `gap-${gap.windowIndex ?? 'tail'}-${gap.startMs}-${index}`,
    kind: 'gap',
    startMs: gap.startMs,
    endMs: gap.endMs,
    observation: null,
    gapReason: gap.reason,
  }))
  return [...observations, ...gaps].sort((a, b) => a.startMs - b.startMs || a.endMs - b.endMs)
}

function badgesOf(item: TranscriptItem, review: ReviewData, selectedKey: string | null): readonly Badge[] {
  if (item.kind === 'gap') {
    const reason = item.gapReason ?? 'missing_final_coverage'
    return [{ label: GAP_LABEL[reason] ?? 'Missing span', tone: 'question' }]
  }
  const observation = item.observation
  if (observation === null) return []
  const badges: Badge[] = []
  if (!observation.available) badges.push({ label: 'Expired clip', tone: 'error' })
  else if (!review.sourceAvailable) badges.push({ label: 'Access withdrawn', tone: 'error' })
  if (item.key === selectedKey) badges.push({ label: 'Selected observation', tone: 'ready' })
  if (observation.mergedCount > 1) badges.push({ label: `Merged ×${observation.mergedCount}`, tone: 'neutral' })
  return badges
}

export function EvidenceReview({
  workspaceId,
  analysisId,
  initialReview,
}: {
  readonly workspaceId: string
  readonly analysisId: string
  readonly initialReview: ReviewData
}) {
  const [review, setReview] = useState<ReviewData>(initialReview)
  const [status, setStatus] = useState<StatusSnapshot | null>(null)
  const [stream, setStream] = useState<'connecting' | 'live' | 'polling'>('connecting')
  const [playheadMs, setPlayheadMs] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState<number>(1)
  const [selectedKey, setSelectedKey] = useState<string | null>(null)
  const [scrollTop, setScrollTop] = useState(0)
  const [trace, setTrace] = useState<TraceLine | null>(null)
  const statusRef = useRef<StatusSnapshot | null>(null)
  const studioRef = useRef<HTMLDivElement>(null)
  const cropRef = useRef<HTMLSpanElement>(null)
  const rowRefs = useRef(new Map<string, HTMLButtonElement>())

  const durationMs = Math.max(1, review.durationMs)
  const items = useMemo(() => itemsOf(review), [review])
  const question = review.questions[0] ?? null
  const selected = items.find((item) => item.key === selectedKey) ?? null

  const acceptSnapshot = useCallback((incoming: StatusSnapshot) => {
    const next = applySnapshot(statusRef.current, incoming)
    statusRef.current = next
    setStatus(next)
  }, [])

  /* One subscription per view: same-origin SSE with ordered snapshots, then a
     polling fallback against the review read when the stream cannot stay up. */
  useEffect(() => {
    let disposed = false
    let controller: AbortController | null = null
    let retryTimer: number | null = null
    let pollTimer: number | null = null
    let retry = 0
    const base = `/api/workspaces/${encodeURIComponent(workspaceId)}/analyses/${encodeURIComponent(analysisId)}`
    const eventsUrl = `${base}/events`
    const reviewUrl = `${base}/review`

    const refresh = async (): Promise<void> => {
      try {
        const response = await fetch(reviewUrl, { cache: 'no-store', credentials: 'same-origin' })
        if (!response.ok) return
        const parsed = parseReview(await response.json())
        if (disposed || parsed === null) return
        setReview(parsed)
        acceptSnapshot({ state: parsed.state, progress: {}, errorCode: null, receivedAt: Date.now() })
      } catch {
        /* keep the current view; nothing is invented */
      }
    }

    const startPolling = (): void => {
      if (pollTimer !== null || disposed) return
      setStream('polling')
      pollTimer = window.setInterval(() => {
        void refresh()
      }, 4000)
    }

    const connect = async (): Promise<void> => {
      if (disposed) return
      controller = new AbortController()
      try {
        const response = await fetch(eventsUrl, {
          headers: { accept: 'text/event-stream' },
          cache: 'no-store',
          credentials: 'same-origin',
          signal: controller.signal,
        })
        const type = response.headers.get('content-type') ?? ''
        if (!response.ok || response.body === null || !type.includes('text/event-stream')) {
          throw new Error('stream unavailable')
        }
        if (disposed) return
        setStream('live')
        retry = 0
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        for (;;) {
          const { value, done } = await reader.read()
          if (done) break
          const chunk = parseSseChunk(buffer, decoder.decode(value, { stream: true }))
          buffer = chunk.rest
          for (const frame of chunk.frames) {
            if (frame.event === 'snapshot') {
              try {
                const data = JSON.parse(frame.data) as Record<string, unknown>
                const progress =
                  typeof data.progress === 'object' && data.progress !== null
                    ? (data.progress as Record<string, unknown>)
                    : {}
                acceptSnapshot({
                  state: typeof data.state === 'string' ? data.state : 'unknown',
                  progress,
                  errorCode: typeof data.error_code === 'string' ? data.error_code : null,
                  receivedAt: Date.now(),
                })
              } catch {
                /* an unreadable frame changes nothing */
              }
            } else if (frame.event === 'error' || frame.event === 'done') {
              void refresh()
            }
          }
        }
        if (!disposed) throw new Error('stream ended')
      } catch {
        if (disposed) return
        startPolling()
        retry = Math.min(retry + 1, 5)
        retryTimer = window.setTimeout(() => {
          void connect()
        }, Math.min(15000, 1000 * 2 ** retry))
      }
    }

    const onVisible = (): void => {
      if (document.visibilityState !== 'visible') return
      void refresh()
      if (pollTimer === null && controller?.signal.aborted !== false) void connect()
    }

    void connect()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      disposed = true
      document.removeEventListener('visibilitychange', onVisible)
      controller?.abort()
      if (retryTimer !== null) window.clearTimeout(retryTimer)
      if (pollTimer !== null) window.clearInterval(pollTimer)
    }
  }, [workspaceId, analysisId, acceptSnapshot])

  /* Playback advances the playhead in real time; it stops at the measured end. */
  useEffect(() => {
    if (!playing) return
    const timer = window.setInterval(() => {
      setPlayheadMs((current) => {
        const next = current + 250 * speed
        return next >= durationMs ? durationMs : next
      })
    }, 250)
    return () => window.clearInterval(timer)
  }, [playing, speed, durationMs])

  useEffect(() => {
    if (playing && playheadMs >= durationMs) setPlaying(false)
  }, [playing, playheadMs, durationMs])

  /* Trace from the crop to the transcript row of the selected, available line. */
  useEffect(() => {
    if (selected === null || selected.observation === null || !selected.observation.available) {
      setTrace(null)
      return
    }
    const measure = (): void => {
      const studio = studioRef.current
      const crop = cropRef.current
      const row = rowRefs.current.get(selected.key)
      if (studio === null || crop === null || row === undefined) {
        setTrace(null)
        return
      }
      const origin = studio.getBoundingClientRect()
      const from = crop.getBoundingClientRect()
      const to = row.getBoundingClientRect()
      setTrace({
        x1: from.right - origin.left,
        y1: from.top - origin.top + from.height / 2,
        x2: to.left - origin.left,
        y2: to.top - origin.top + Math.min(to.height, ROW_HEIGHT) / 2,
      })
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [selected, scrollTop, review])

  const seekTo = useCallback(
    (targetMs: number) => {
      setPlayheadMs(clampSeek(targetMs, durationMs))
    },
    [durationMs],
  )

  const selectItem = useCallback(
    (item: TranscriptItem) => {
      setSelectedKey(item.key)
      if (item.kind !== 'observation') return
      const observation = item.observation
      if (observation === null || !observation.available) return
      seekTo(observation.absStartMs)
    },
    [seekTo],
  )

  const onPlayerKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    if (event.target instanceof HTMLSelectElement) return
    if (event.key === 'ArrowLeft') {
      event.preventDefault()
      seekTo(playheadMs - SEEK_STEP_MS)
    } else if (event.key === 'ArrowRight') {
      event.preventDefault()
      seekTo(playheadMs + SEEK_STEP_MS)
    }
  }

  const activeItem =
    items.find(
      (item) =>
        item.kind === 'observation' &&
        item.observation !== null &&
        playheadMs >= item.startMs &&
        playheadMs < item.endMs,
    ) ?? null
  const captionItem = activeItem ?? (selected?.kind === 'observation' ? selected : null)
  const pct = Math.min(100, Math.max(0, (playheadMs / durationMs) * 100))
  const view = virtualWindow(items.length, scrollTop, VIEWPORT_HEIGHT, ROW_HEIGHT)
  const visible = items.slice(view.start, view.end)
  const streamLabel = stream === 'live' ? 'Live stream' : stream === 'polling' ? 'Polling every 4 s' : 'Connecting'
  const statusLabel = status === null ? 'starting' : status.state

  const selectCitation = (citation: ReviewQuestion['citations'][number]): void => {
    const target = citationSeek({ absStartMs: citation.absStartMs, status: citation.status }, durationMs)
    if (target === null) return
    const match = items.find(
      (item) => item.kind === 'observation' && item.observation?.segmentIds.includes(citation.segmentId) === true,
    )
    if (match !== undefined) {
      selectItem(match)
      return
    }
    setSelectedKey(`cite-${citation.segmentId}`)
    seekTo(target)
  }

  return (
    <>
      <div className={styles.studio} ref={studioRef} data-testid="evidence-studio">
        <section className={styles.player} aria-label="Evidence player" onKeyDown={onPlayerKeyDown}>
          <div className={styles.stage}>
            <div className={styles.invoiceCrop}>
              <div className={styles.invoiceHead}>
                <span className={styles.invoiceVendor}>Northwind Studio</span>
                <span className={styles.invoiceMeta}>INV-042 · VN-7</span>
              </div>
              <div className={styles.invoiceLine}>
                <span>Issued</span>
                <span className="ff-mono">2026-12-08</span>
              </div>
              <div className={styles.invoiceTotalRow}>
                <span className={styles.invoiceTotalLabel}>Entered total</span>
                <span
                  ref={cropRef}
                  className={`${styles.invoiceTotal} ${
                    selected?.observation != null ? styles.invoiceTotalSelected : ''
                  }`}
                  data-testid="invoice-total"
                >
                  1,250.00
                </span>
              </div>
            </div>
            <p className={styles.caption}>
              <span className={styles.captionTime}>{formatTimecode(playheadMs)}</span>
              {captionItem?.observation ? (
                <span>{captionItem.observation.text}</span>
              ) : (
                <span className={styles.captionMuted}>Select a transcript line or a cue to seek.</span>
              )}
            </p>
            <div className={styles.controls}>
              <button
                className={`${styles.controlButton} ${styles.playButton}`}
                type="button"
                data-testid="play-toggle"
                aria-label={playing ? 'Pause playback' : 'Play playback'}
                onClick={() => setPlaying((current) => !current)}
              >
                {playing ? 'Pause' : 'Play'}
              </button>
              <button
                className={styles.controlButton}
                type="button"
                data-testid="seek-back"
                onClick={() => seekTo(playheadMs - SEEK_STEP_MS)}
              >
                −5 s
              </button>
              <button
                className={styles.controlButton}
                type="button"
                data-testid="seek-forward"
                onClick={() => seekTo(playheadMs + SEEK_STEP_MS)}
              >
                +5 s
              </button>
              <label className={styles.speedLabel}>
                Speed
                <select
                  className={styles.speedSelect}
                  value={speed}
                  data-testid="speed"
                  onChange={(event) => setSpeed(Number(event.target.value))}
                >
                  {SPEEDS.map((option) => (
                    <option key={option} value={option}>
                      {option}×
                    </option>
                  ))}
                </select>
              </label>
              <span className={styles.playerTime} data-testid="playhead-time">
                {formatTimecodeExact(playheadMs)} / {formatTimecode(durationMs)}
              </span>
            </div>
          </div>
        </section>

        <section className={styles.transcript} aria-label="Action transcript">
          <div className={styles.transcriptHead}>
            <h2 className="ff-heading">Transcript</h2>
            <p className={styles.transcriptMeta} data-testid="stream-status">
              {streamLabel} · {statusLabel}
            </p>
          </div>
          {items.length === 0 ? (
            <p className={styles.transcriptEmpty}>
              No observations are stored for this analysis yet. Nothing is shown as read when it was not
              observed.
            </p>
          ) : (
            <div
              className={styles.transcriptViewport}
              style={{ height: VIEWPORT_HEIGHT }}
              data-testid="transcript-viewport"
              onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
            >
              <div className={styles.transcriptInner} style={{ height: view.totalHeight }}>
                {visible.map((item, offset) => {
                  const top = (view.start + offset) * ROW_HEIGHT
                  const isSelected = item.key === selectedKey
                  const badges = badgesOf(item, review, selectedKey)
                  if (item.kind === 'gap') {
                    return (
                      <div key={item.key} className={styles.row} style={{ top }} data-testid="transcript-gap">
                        <div className={styles.gapRow}>
                          <span className={styles.rowTime}>{formatTimecode(item.startMs)}</span>
                          <span className={styles.rowBody}>
                            <span className={styles.gapText}>
                              {GAP_LABEL[item.gapReason ?? ''] ?? 'Missing span'} {formatTimecode(item.startMs)}
                              –{formatTimecode(item.endMs)}
                            </span>
                            <span className={styles.rowTags}>
                              {badges.map((badge) => (
                                <span key={badge.label} className={`${styles.chip} ${TONE_CLASS[badge.tone]}`}>
                                  <span className={styles.chipDot} aria-hidden="true" />
                                  {badge.label}
                                </span>
                              ))}
                            </span>
                          </span>
                        </div>
                      </div>
                    )
                  }
                  const observation = item.observation
                  const expired = observation !== null && !observation.available
                  return (
                    <div key={item.key} className={styles.row} style={{ top }}>
                      <button
                        type="button"
                        ref={(node) => {
                          if (node === null) rowRefs.current.delete(item.key)
                          else rowRefs.current.set(item.key, node)
                        }}
                        className={`${styles.rowButton} ${isSelected ? styles.rowSelected : ''} ${
                          expired ? styles.rowExpired : ''
                        }`}
                        aria-pressed={isSelected}
                        data-testid="transcript-row"
                        onClick={() => selectItem(item)}
                      >
                        <span className={styles.rowTime}>{formatTimecode(item.startMs)}</span>
                        <span className={styles.rowBody}>
                          <span className={styles.rowText}>{observation?.text}</span>
                          <span className={styles.rowTags}>
                            <span className={styles.chip}>{observation?.provenance}</span>
                            {badges.map((badge) => (
                              <span key={badge.label} className={`${styles.chip} ${TONE_CLASS[badge.tone]}`}>
                                <span className={styles.chipDot} aria-hidden="true" />
                                {badge.label}
                              </span>
                            ))}
                          </span>
                        </span>
                      </button>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </section>

        <section className={styles.ruler} aria-label="Time ruler">
          <div className={styles.rulerTrack} data-testid="ruler">
            {review.gaps.map((gap, index) => (
              <span
                key={`gap-${gap.windowIndex ?? 'tail'}-${index}`}
                className={styles.rulerGap}
                style={{
                  left: `${(gap.startMs / durationMs) * 100}%`,
                  width: `${Math.max(0.6, ((gap.endMs - gap.startMs) / durationMs) * 100)}%`,
                }}
              />
            ))}
            <span className={styles.rulerPlayed} style={{ width: `${pct}%` }} />
            {(question?.citations ?? []).map((citation) => (
              <button
                key={citation.segmentId}
                type="button"
                className={`${styles.rulerMarker} ${
                  selected?.observation?.segmentIds.includes(citation.segmentId) === true
                    ? styles.rulerMarkerActive
                    : ''
                }`}
                style={{ left: `${(citation.absStartMs / durationMs) * 100}%` }}
                data-testid="ruler-marker"
                aria-label={`Seek to citation at ${formatTimecode(citation.absStartMs)}${
                  citation.status === 'expired' ? ' — evidence expired' : ''
                }`}
                disabled={citation.status !== 'available'}
                onClick={() => selectCitation(citation)}
              />
            ))}
            <span className={styles.playhead} style={{ left: `${pct}%` }} data-testid="playhead">
              <span className={styles.playheadKnob} aria-hidden="true" />
            </span>
          </div>
          <div className={styles.rulerLabels}>
            <span>00:00</span>
            <span>{formatTimecode(durationMs)}</span>
          </div>
        </section>

        <svg
          className={`${styles.trace} ${trace === null ? '' : styles.traceVisible}`}
          aria-hidden="true"
          focusable="false"
        >
          {trace === null ? null : (
            <path
              className={styles.tracePath}
              d={`M ${trace.x1} ${trace.y1} C ${trace.x1 + 40} ${trace.y1}, ${trace.x2 - 40} ${trace.y2}, ${trace.x2} ${trace.y2}`}
            />
          )}
        </svg>
      </div>

      {question === null ? (
        <p className={styles.commandMessage} data-testid="no-question">
          No comparison question is open. One observed statement never becomes a rule on its own.
        </p>
      ) : (
        <RulePanel analysisId={analysisId} question={question} review={review} onSeekCitation={selectCitation} />
      )}
    </>
  )
}

const BLOCKER_LABEL: Record<string, string> = {
  question_open: 'Answer the comparison question before approval.',
  answer_skipped: 'You marked “I need to check”. The question stays open as an editable blocker.',
  evidence_expired: 'A cited clip expired; the citation stays visible but cannot be opened.',
  coverage_gap: 'An interval has no observed coverage; approval stays blocked until it is observed.',
}

function RulePanel({
  analysisId,
  question,
  review,
  onSeekCitation,
}: {
  readonly analysisId: string
  readonly question: ReviewQuestion
  readonly review: ReviewData
  readonly onSeekCitation: (citation: ReviewQuestion['citations'][number]) => void
}) {
  const [choice, setChoice] = useState<'gt' | 'gte' | 'check' | null>(null)
  const [state, action, pending] = useActionState(answerQuestionAction, INITIAL_ANSWER)
  const headRef = useRef<HTMLHeadingElement>(null)

  const confirmedOperator = question.operator === 'gt' || question.operator === 'gte' ? question.operator : null
  const previewOperator = choice === 'gt' || choice === 'gte' ? choice : confirmedOperator
  const rows = boundaryRows(question.amountMinor, previewOperator)
  const labelFor = (key: string | null | undefined): string =>
    question.candidates.find((candidate) => candidate.key === key)?.label ?? key ?? ''
  const confirmedLabel = question.answer === null ? null : labelFor(question.answer.selected)
  const operators = Array.from(new Set(question.citations.map((citation) => citation.operator)))
  const competitor = operators.find((operator) => operator !== confirmedOperator) ?? null
  const symbol = (operator: string | null): string => (operator === 'gte' ? '≥' : operator === 'gt' ? '>' : '—')
  const comparison = (operator: string | null): string => `${symbol(operator)} ${formatAmount(question.amountMinor)}`

  useEffect(() => {
    if (state.status !== null && state.status !== 'ok') headRef.current?.focus()
  }, [state])

  return (
    <section className={styles.rulePanel} aria-labelledby="rule-prompt" data-testid="rule-panel">
      <header className={styles.ruleHead}>
        <p className={`ff-label ff-secondary ${styles.eyebrow}`}>RESOLVE A RULE</p>
        <h2 id="rule-prompt" className="ff-title" tabIndex={-1} ref={headRef}>
          {question.prompt}
        </h2>
      </header>

      <ol className={styles.quoteList} aria-label="Competing statements">
        {question.citations.map((citation) => (
          <li
            key={citation.segmentId}
            className={`${styles.quote} ${citation.status === 'expired' ? styles.quoteExpired : ''}`}
          >
            <span className={styles.quoteTime}>{formatTimecode(citation.absStartMs)}</span>
            <span className={styles.quoteBody}>
              <button
                type="button"
                className={`${styles.chip} ${styles.chipQuestion}`}
                data-testid="quote-seek"
                disabled={citation.status !== 'available'}
                aria-label={`Seek to ${formatTimecode(citation.absStartMs)}${
                  citation.status === 'expired' ? ' — evidence expired' : ''
                }`}
                onClick={() => onSeekCitation(citation)}
              >
                <span className={styles.chipDot} aria-hidden="true" />
                {citation.provenance}
              </button>
              <span className={styles.quoteText}>{citation.text}</span>
              {citation.status === 'expired' ? (
                <span className={`${styles.chip} ${styles.chipError}`}>
                  <span className={styles.chipDot} aria-hidden="true" />
                  Evidence expired
                </span>
              ) : null}
            </span>
          </li>
        ))}
      </ol>

      <form action={action}>
        <input type="hidden" name="analysis_id" value={analysisId} />
        <input type="hidden" name="question_id" value={question.questionId} />
        <input type="hidden" name="question_revision" value={question.revision} />
        {question.citations.map((citation) => (
          <input key={citation.segmentId} type="hidden" name="evidence_id" value={citation.segmentId} />
        ))}
        <fieldset className={styles.choiceGroup}>
          <legend className={styles.choiceLegend}>Which rule does the recording support?</legend>
          {question.candidates.map((candidate) => (
            <label
              key={candidate.key}
              className={`${styles.choice} ${choice === candidate.key ? styles.choiceSelected : ''}`}
            >
              <input
                className={styles.choiceInput}
                type="radio"
                name="choice"
                value={candidate.key}
                data-testid={`choice-${candidate.key}`}
                checked={choice === candidate.key}
                disabled={pending}
                onChange={() => setChoice(candidate.key as 'gt' | 'gte' | 'check')}
              />
              <span>{candidate.label}</span>
            </label>
          ))}
        </fieldset>
        <div className={styles.confirmRow}>
          <Button
            type="submit"
            variant="primary"
            loading={pending}
            disabled={choice === null}
            data-testid="confirm-rule"
          >
            {pending ? 'Confirming…' : choice === 'check' ? 'Keep open' : 'Confirm rule'}
          </Button>
          {confirmedLabel !== null && confirmedOperator !== null ? (
            <span className={styles.ruleChip} data-testid="rule-chip">
              <span className={styles.ruleChipDot} aria-hidden="true" />
              {confirmedLabel} · confirmed
            </span>
          ) : null}
        </div>
        <p
          className={`${styles.commandMessage} ${
            state.status === 'ok'
              ? styles.commandMessageOk
              : state.status !== null
                ? styles.commandMessageError
                : ''
          }`}
          role="status"
          aria-live="polite"
          data-testid="answer-status"
        >
          {state.message === null ? null : <TextTransition text={state.message} />}
        </p>
      </form>

      <table className={styles.boundaryTable}>
        <caption>Boundary examples</caption>
        <thead>
          <tr>
            <th scope="col" className={styles.amountCellHead}>
              Amount ({question.currency})
            </th>
            <th scope="col">Position</th>
            <th scope="col">Result</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.position} className={styles.rowChanged} data-testid={`boundary-${row.position}`}>
              <td className={styles.amountCell}>{row.amountDisplay}</td>
              <td className={styles.resultCell}>
                {row.position === 'at' ? 'At the threshold' : row.position === 'below' ? 'Below' : 'Above'}
              </td>
              <td
                className={`${styles.resultCell} ${
                  previewOperator === null ? '' : row.triggers ? styles.resultYes : styles.resultNo
                }`}
              >
                {previewOperator === null ? '—' : row.triggers ? 'Notifies' : 'No notification'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {confirmedOperator !== null ? (
        <div className={styles.diffPanel} data-testid="regeneration-diff">
          <h3 className="ff-heading">Regeneration diff</h3>
          <div className={styles.diffRow}>
            <span className={styles.diffLabel}>Destination</span>
            <span className={styles.diffValue}>Finance notification · slack.post</span>
            <span className={styles.locked}>Locked</span>
          </div>
          <div className={styles.diffRow}>
            <span className={styles.diffLabel}>Comparison</span>
            <span className={styles.diffValue}>
              {competitor !== null && competitor !== confirmedOperator ? (
                <>
                  <span className={styles.diffBefore}>{comparison(competitor)}</span>
                  {' → '}
                </>
              ) : null}
              <span className={styles.diffAfter}>{comparison(confirmedOperator)}</span>
            </span>
          </div>
          <form action={action}>
            <input type="hidden" name="analysis_id" value={analysisId} />
            <input type="hidden" name="question_id" value={question.questionId} />
            <input type="hidden" name="question_revision" value={question.revision} />
            <input type="hidden" name="choice" value={confirmedOperator} />
            {question.citations.map((citation) => (
              <input key={citation.segmentId} type="hidden" name="evidence_id" value={citation.segmentId} />
            ))}
            <label className={styles.feedbackLabel} htmlFor="review-feedback">
              Private feedback (optional)
            </label>
            <textarea
              id="review-feedback"
              name="feedback"
              className={styles.feedbackInput}
              rows={2}
              maxLength={600}
            />
            <div className={styles.confirmRow}>
              <Button type="submit" name="intent" value="accept" variant="primary" loading={pending}>
                Accept change
              </Button>
              <Button type="submit" name="intent" value="keep" variant="secondary" loading={pending}>
                Keep mine
              </Button>
            </div>
          </form>
        </div>
      ) : null}

      {review.blockers.length > 0 ? (
        <ul className={styles.blockers} aria-label="Approval blockers" data-testid="blockers">
          {review.blockers.map((blocker) => (
            <li key={blocker} className={styles.blockerItem}>
              <span className={styles.blockerDot} aria-hidden="true" />
              {BLOCKER_LABEL[blocker] ?? blocker}
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}



