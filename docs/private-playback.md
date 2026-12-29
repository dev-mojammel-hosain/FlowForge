# Verified upload and private playback

B11 turns a verified source into something a creator may actually watch, without
making watching or analysis automatic.

## Decisions are stored, not implied

- `POST /api/v1/workspaces/{workspace_id}/assets/{id}/approve-preview` — creator
  only. The body names the current generation, a plan revision and the digest of
  the verified original. A wrong digest (`render_mismatch`) or generation
  (`generation_mismatch`) is refused, and no request re-uses an earlier approval
  implicitly. Re-approval updates the same row and its timestamp.
- `POST /api/v1/workspaces/{workspace_id}/assets/{id}/consents` — a versioned
  `grant` or `withdraw` for `analysis` only. A grant requires an active preview
  approval and the creator role; withdrawal is immediate and bumps the revision.
  A submission, an approval or a successful upload never grants consent.

`app.preview_approvals`, `app.consent_grants` and `app.purge_jobs` are tenant
tables with forced row level security, `flowforge_api` grants and no browser
grants. `GET /assets/{id}` returns both decisions so a page can show their real
state instead of guessing.

## Reads are checked every time

`GET /api/v1/workspaces/{workspace_id}/assets/{id}/content` runs the guard on
every request: membership, verified state, current generation, an active
approval and a present file. A revoked session, a withdrawn consent or a
discarded asset refuses the next request even if an earlier read succeeded.

- One byte range only: `bytes=start-end`, `bytes=start-`, `bytes=-suffix`.
- `206` with `Content-Range`, or `200` for a whole read.
- An impossible range answers `416` with `Content-Range: bytes */size`.
- Headers are `Cache-Control: private, no-store, max-age=0`,
  `Accept-Ranges: bytes`, `X-Content-Type-Options: nosniff`,
  `Content-Disposition: inline`.
- The body streams from disk in 64 KiB chunks; nothing is read whole, and the
  database transaction closes before streaming starts.

## Discard is a fence plus a journal

`DELETE /api/v1/workspaces/{workspace_id}/assets/{id}` marks the asset deleted,
revokes the approval, withdraws an active consent and writes a `purge_jobs` row
`reason=discard`. The route then removes the recording directory and records
`state=done` with the real `bytes_removed`, or `state=failed` with the error
name. Cleanup is never claimed without being performed.

## The browser never holds a token

`app/api/media/[...path]/route.ts` is a same-origin, no-buffer proxy. It checks
the cookie session, allows only `workspaces/<uuid>/assets|upload-limits/...`
paths, forwards `Range`, `If-Match`, `Idempotency-Key`, `Content-Type` and
`Content-Length`, streams the request body with `duplex: 'half'` and streams the
response body straight back. Every hop is `no-store`; no upstream token, public
URL or signed link reaches the page.

## Slicing and retry

`src/components/import/upload-client.ts` slices at the part size reported by
`/upload-limits` (8 MiB by default), hashes each slice with SHA-256 in the
browser and retries a failed part after 300, 900 and 2000 ms. A network abort is
retried the same way. After the first pass the client re-reads `/parts` and
re-sends any gap within the same import before sealing and completing. Memory is
bounded by one part at a time; the whole file is never buffered.

## Known limitations

- This Windows host's single-worker API stops accepting loopback connections
  after a long uninterrupted Playwright run (~45 tests). The browser proof runs
  the regression suite and the upload suite as two invocations with a real API
  restart between them. The root cause is a follow-up defect, not a stub.
- Approval covers the verified original only. Editable renders, derivative
  approval and the analysis handoff itself belong to later batches.
- The player needs a file the browser can decode; the proof uploads synthetic
  bytes and proves byte-exact ranges instead of frames.
