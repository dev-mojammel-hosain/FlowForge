'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { Button } from '@/components/button'
import { TextTransition } from '@/motion/text-transition'
import styles from '../../../app/(app)/workspace/import/import.module.css'
import {
  ACCEPTED_EXTENSIONS,
  ACCEPTED_TYPES,
  classifyFile,
  formatBytes,
  formatDuration,
  type ImportStage,
} from './import-rules'
import { contentUrl, decideConsent, discardRecording, approvePreview, uploadRecording, UploadError, type UploadProgress } from './upload-client'
import { percentOf } from './upload-queue'

interface ChosenFile {
  readonly name: string
  readonly size: number
  readonly type: string
}

interface MediaState {
  readonly status: 'loading' | 'ready' | 'unavailable'
  readonly durationMs: number | null
  readonly width: number | null
  readonly height: number | null
}

const UNKNOWN_MEDIA: MediaState = { status: 'loading', durationMs: null, width: null, height: null }

/**
 * Choose → preview decision. The file never leaves the device here: the preview
 * is a local object URL, discard revokes it, and the send and analysis steps are
 * visibly unavailable until the uploader and inference boundaries exist.
 */
export function ImportStudio({ workspaceId }: { readonly workspaceId: string }) {
  const [file, setFile] = useState<ChosenFile | null>(null)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [media, setMedia] = useState<MediaState>(UNKNOWN_MEDIA)
  const [problem, setProblem] = useState<string | null>(null)
  const [stage, setStage] = useState<ImportStage>('empty')
  const [space, setSpace] = useState<{ usage: number; quota: number } | null | undefined>(undefined)
  const [phase, setPhase] = useState<'idle' | 'running' | 'verified' | 'failed' | 'discarded'>('idle')
  const [progress, setProgress] = useState<UploadProgress | null>(null)
  const [asset, setAsset] = useState<{
    id: string
    sha256: string
    bytes: number
    parts: number
    receipts: number
  } | null>(null)
  const [approval, setApproval] = useState<'none' | 'active' | 'revoked'>('none')
  const [consent, setConsent] = useState<'none' | 'active' | 'withdrawn'>('none')
  const [purge, setPurge] = useState<{ state: string; bytes: number } | null>(null)
  const [command, setCommand] = useState<{ tone: 'info' | 'error' | 'ok'; message: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const chooseRef = useRef<HTMLButtonElement>(null)
  const previewRef = useRef<string | null>(null)
  const fileRef = useRef<File | null>(null)

  const revoke = useCallback(() => {
    if (previewRef.current !== null) {
      URL.revokeObjectURL(previewRef.current)
      previewRef.current = null
    }
    setPreviewUrl(null)
  }, [])

  useEffect(() => {
    return () => {
      if (previewRef.current !== null) URL.revokeObjectURL(previewRef.current)
    }
  }, [])

  useEffect(() => {
    let cancelled = false
    const storage = navigator.storage
    if (storage === undefined || typeof storage.estimate !== 'function') {
      setSpace(null)
      return
    }
    storage
      .estimate()
      .then((estimate) => {
        if (cancelled) return
        if (typeof estimate.usage === 'number' && typeof estimate.quota === 'number') {
          setSpace({ usage: estimate.usage, quota: estimate.quota })
        } else {
          setSpace(null)
        }
      })
      .catch(() => {
        if (!cancelled) setSpace(null)
      })
    return () => {
      cancelled = true
    }
  }, [])

  function resetUpload() {
    setPhase('idle')
    setProgress(null)
    setAsset(null)
    setApproval('none')
    setConsent('none')
    setPurge(null)
    setCommand(null)
  }

  async function startUpload() {
    const current = fileRef.current
    if (current === null) return
    setBusy(true)
    setPhase('running')
    setCommand(null)
    try {
      const result = await uploadRecording(current, workspaceId, setProgress)
      setAsset({
        id: result.assetId,
        sha256: result.sha256,
        bytes: result.verifiedBytes,
        parts: result.parts,
        receipts: result.receipts,
      })
      setPhase('verified')
      setCommand({ tone: 'ok', message: 'Verified. The reconstructed hash matches the recorded parts.' })
    } catch (error) {
      setPhase('failed')
      setCommand({
        tone: 'error',
        message:
          error instanceof UploadError
            ? `${error.message} (${error.code})`
            : 'The upload did not complete. Nothing was verified.',
      })
    } finally {
      setBusy(false)
    }
  }

  async function approve() {
    if (asset === null) return
    setBusy(true)
    try {
      await approvePreview(workspaceId, asset.id, asset.sha256)
      setApproval('active')
      setCommand({ tone: 'ok', message: 'Preview approved for this verified original.' })
    } catch (error) {
      setCommand({
        tone: 'error',
        message: error instanceof UploadError ? error.message : 'The approval did not complete.',
      })
    } finally {
      setBusy(false)
    }
  }

  async function consentAction(decision: 'grant' | 'withdraw') {
    if (asset === null) return
    setBusy(true)
    try {
      const result = await decideConsent(workspaceId, asset.id, decision)
      setConsent(result.state === 'active' ? 'active' : 'withdrawn')
      setCommand({
        tone: 'ok',
        message:
          decision === 'grant'
            ? 'Analysis consent granted as a separate decision.'
            : 'Analysis consent withdrawn. The next protected read is blocked.',
      })
    } catch (error) {
      setCommand({
        tone: 'error',
        message: error instanceof UploadError ? error.message : 'The consent decision did not complete.',
      })
    } finally {
      setBusy(false)
    }
  }

  async function discardRecordingNow() {
    if (asset === null) return
    setBusy(true)
    try {
      const result = await discardRecording(workspaceId, asset.id)
      setPurge({ state: result.state, bytes: result.bytes_removed })
      setApproval('revoked')
      if (consent !== 'none') setConsent('withdrawn')
      setPhase('discarded')
      setCommand({
        tone: 'ok',
        message: `Recording discarded. ${formatBytes(result.bytes_removed)} removed; the purge is journaled.`,
      })
    } catch (error) {
      setCommand({
        tone: 'error',
        message: error instanceof UploadError ? error.message : 'The discard did not complete.',
      })
    } finally {
      setBusy(false)
    }
  }

  function choose(next: File | null) {
    setProblem(null)
    if (next === null) {
      setStage(file === null ? 'empty' : 'chosen')
      return
    }
    const verdict = classifyFile(next)
    if (!verdict.ok) {
      revoke()
      fileRef.current = null
      resetUpload()
      setFile(null)
      setStage('empty')
      setProblem(verdict.message)
      inputRef.current?.focus()
      return
    }
    revoke()
    fileRef.current = next
    resetUpload()
    const url = URL.createObjectURL(next)
    previewRef.current = url
    setPreviewUrl(url)
    setMedia(UNKNOWN_MEDIA)
    setFile({ name: next.name, size: next.size, type: next.type })
    setStage('preview')
  }

  function discard() {
    revoke()
    fileRef.current = null
    setFile(null)
    setMedia(UNKNOWN_MEDIA)
    setProblem(null)
    setStage('discarded')
    if (inputRef.current !== null) inputRef.current.value = ''
    chooseRef.current?.focus()
  }

  const mediaLine =
    media.status === 'ready'
      ? `${formatDuration(media.durationMs)} · ${media.width ?? '?'}×${media.height ?? '?'}`
      : media.status === 'loading'
        ? 'Reading local metadata…'
        : 'This browser could not read the duration. The file itself is unchanged.'

  const spaceLine =
    space === undefined
      ? 'Checking local space…'
      : space === null
        ? 'Local space is not reported by this browser.'
        : `${formatBytes(Math.max(space.quota - space.usage, 0))} free of ${formatBytes(space.quota)} for this local origin.`

  return (
    <div className={styles.studio}>
      <section className={styles.step} aria-labelledby="import-choose">
        <h2 id="import-choose" className="ff-heading">
          1 · Choose a recording
        </h2>
        <p className={`ff-body ff-secondary ${styles.copy}`}>
          One supported file stays on this device until you make a separate decision. Nothing is uploaded
          while you preview it.
        </p>
        <input
          ref={inputRef}
          id="import-file"
          type="file"
          accept={`${ACCEPTED_TYPES.join(',')},${ACCEPTED_EXTENSIONS.join(',')}`}
          className="ff-sr-only"
          data-testid="import-input"
          onChange={(event) => choose(event.target.files?.[0] ?? null)}
        />
        <div className={styles.actions}>
          <Button ref={chooseRef} variant="primary" onClick={() => inputRef.current?.click()}>
            {file === null ? 'Choose a recording' : 'Choose another recording'}
          </Button>
          <span className={`ff-label ${styles.helper}`}>{spaceLine}</span>
        </div>
        <p className={`ff-label ${styles.error}`} data-testid="import-error" role="alert" aria-live="polite">
          {problem === null ? null : <TextTransition text={problem} />}
        </p>
      </section>

      <section className={styles.step} aria-labelledby="import-preview">
        <h2 id="import-preview" className="ff-heading">
          2 · Preview and decide
        </h2>
        {file === null || previewUrl === null ? (
          <div className={styles.emptyPreview} data-testid="import-empty">
            <p className="ff-body ff-secondary">
              {stage === 'discarded'
                ? 'Discarded. The preview and its object URL are gone; nothing was sent.'
                : 'No recording chosen yet.'}
            </p>
          </div>
        ) : (
          <div className={styles.previewBlock}>
            <div className={styles.player} data-surface="media">
              <video
                className={styles.video}
                src={previewUrl}
                controls
                preload="metadata"
                playsInline
                data-testid="import-video"
                onLoadedMetadata={(event) => {
                  const element = event.currentTarget
                  setMedia({
                    status: 'ready',
                    durationMs: Number.isFinite(element.duration) ? Math.round(element.duration * 1000) : null,
                    width: element.videoWidth || null,
                    height: element.videoHeight || null,
                  })
                }}
                onError={() =>
                  setMedia({ status: 'unavailable', durationMs: null, width: null, height: null })
                }
              />
            </div>
            <dl className={styles.meta}>
              <div>
                <dt className="ff-label">File</dt>
                <dd className="ff-mono" data-testid="import-filename">
                  {file.name}
                </dd>
              </div>
              <div>
                <dt className="ff-label">Size</dt>
                <dd className="ff-mono">{formatBytes(file.size)}</dd>
              </div>
              <div>
                <dt className="ff-label">Media</dt>
                <dd className="ff-mono" data-testid="import-media">
                  {mediaLine}
                </dd>
              </div>
            </dl>
            <div className={styles.actions}>
              <Button variant="secondary" onClick={discard}>
                Discard preview
              </Button>
            </div>
            <p className={`ff-label ${styles.helper}`}>
              Seeking here reads the local file only. No frame, thumbnail or byte has been sent.
            </p>
          </div>
        )}
      </section>

      <section className={styles.step} aria-labelledby="import-send">
        <h2 id="import-send" className="ff-heading">
          3 · Send to this local installation
        </h2>
        <p className={`ff-body ff-secondary ${styles.copy}`}>
          Sending is a separate, affirmative step. The file is sliced into bounded parts, each part is
          hashed and retried on failure, and a missing part is re-sent before the import is sealed.
        </p>
        <div className={styles.actions}>
          <Button
            variant="primary"
            onClick={() => void startUpload()}
            loading={phase === 'running'}
            disabled={file === null || busy || phase === 'verified' || phase === 'discarded'}
          >
            {phase === 'verified'
              ? 'Sent and verified'
              : phase === 'running'
                ? 'Sending…'
                : 'Send to this installation'}
          </Button>
          {progress === null ? null : (
            <span className={`ff-label ${styles.helper}`} data-testid="upload-progress">
              {progress.sentParts} of {progress.totalParts} parts ·{' '}
              {percentOf(progress.sentBytes, progress.totalBytes)}%
              {progress.retries === 0 ? '' : ` · ${progress.retries} retries`}
            </span>
          )}
        </div>
        {phase === 'running' && progress !== null ? (
          <progress
            className={styles.progressBar}
            value={progress.sentBytes}
            max={progress.totalBytes}
            aria-label="Uploaded bytes"
          />
        ) : null}

        {asset !== null ? (
          <dl className={styles.meta} data-testid="verified-block">
            <div>
              <dt className="ff-label">State</dt>
              <dd className="ff-mono" data-testid="verified-state">
                {phase === 'discarded' ? 'discarded' : 'verified'}
              </dd>
            </div>
            <div>
              <dt className="ff-label">Source SHA-256</dt>
              <dd className="ff-mono" data-testid="verified-hash">
                {asset.sha256}
              </dd>
            </div>
            <div>
              <dt className="ff-label">Verified bytes</dt>
              <dd className="ff-mono">{formatBytes(asset.bytes)}</dd>
            </div>
            <div>
              <dt className="ff-label">Parts</dt>
              <dd className="ff-mono" data-testid="verified-parts">
                {asset.parts} · {asset.receipts} receipts
              </dd>
            </div>
          </dl>
        ) : null}

        {purge === null ? null : (
          <p className={`ff-label ${styles.helper}`} data-testid="purge-state">
            Purge {purge.state} · {formatBytes(purge.bytes)} removed
          </p>
        )}

        <div className={styles.actions}>
          <Button
            variant="destructive"
            onClick={() => void discardRecordingNow()}
            disabled={asset === null || busy || phase === 'discarded'}
          >
            Discard recording
          </Button>
          <span className={`ff-label ${styles.helper}`}>
            Discard revokes the approval, withdraws consent and journals the cleanup.
          </span>
        </div>

        <p className={styles.commandLine} data-tone={command?.tone ?? 'info'} role="status" aria-live="polite">
          {command === null ? null : <TextTransition text={command.message} />}
        </p>
      </section>

      <section className={styles.step} aria-labelledby="import-approve">
        <h2 id="import-approve" className="ff-heading">
          4 · Approve the preview
        </h2>
        <p className={`ff-body ff-secondary ${styles.copy}`}>
          Approval is stored separately and names the verified sanitized original. This release approves
          only that immutable source; editable renders arrive later.
        </p>
        <div className={styles.actions}>
          <Button
            variant="primary"
            onClick={() => void approve()}
            disabled={phase !== 'verified' || approval === 'active' || busy}
          >
            {approval === 'active' ? 'Preview approved' : 'Approve preview'}
          </Button>
          <span className={`ff-label ${styles.helper}`} data-testid="approval-state">
            {approval === 'active'
              ? 'Approved. Reads are checked again on every request.'
              : approval === 'revoked'
                ? 'Approval was revoked by the discard.'
                : 'Not approved yet, so nothing is readable.'}
          </span>
        </div>
      </section>

      <section className={styles.step} aria-labelledby="import-playback">
        <h2 id="import-playback" className="ff-heading">
          5 · Play the approved original
        </h2>
        {approval === 'active' && asset !== null ? (
          <div className={styles.player} data-surface="media">
            <video
              className={styles.video}
              controls
              preload="metadata"
              playsInline
              data-testid="asset-player"
              src={contentUrl(workspaceId, asset.id)}
            />
          </div>
        ) : (
          <p className={`ff-body ff-secondary ${styles.copy}`} data-testid="playback-blocked">
            Playback needs an approved preview. Every read re-checks membership, the source and the
            approval, so a discarded or withdrawn source cannot be played.
          </p>
        )}
      </section>

      <section className={styles.step} aria-labelledby="import-analysis">
        <h2 id="import-analysis" className="ff-heading">
          6 · Allow analysis
        </h2>
        <label className={styles.checkRow}>
          <input
            type="checkbox"
            checked={consent === 'active'}
            disabled={approval !== 'active' || busy}
            aria-describedby="import-analysis-note"
            data-testid="consent-checkbox"
            onChange={(event) => void consentAction(event.target.checked ? 'grant' : 'withdraw')}
          />
          <span className="ff-body">Allow local analysis of this recording</span>
        </label>
        <p className={`ff-label ${styles.helper}`} data-testid="consent-state">
          {consent === 'active'
            ? 'Analysis consent is active as a separate decision.'
            : consent === 'withdrawn'
              ? 'Analysis consent is withdrawn; the next protected read is refused.'
              : 'No analysis consent yet. A submission or approval never grants it.'}
        </p>
        <p id="import-analysis-note" className={`ff-label ${styles.helper}`}>
          Consent can be withdrawn at any time and is checked at every analysis handoff. No model runs in
          this build, so preview stays available without one.
        </p>
      </section>
    </div>
  )
}
