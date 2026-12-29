# Private import · B09

One sanitized recording moves through four separate decisions. Only the first
two exist today; the last two are visible and unavailable, and no bytes leave the
device anywhere in this batch.

| Step | What happens | What is real today |
| --- | --- | --- |
| 1 · Choose | File picker; the browser states name, size and local space | Yes |
| 2 · Preview | Local object URL in a 16:9 player; discard revokes it | Yes |
| 3 · Send | Metadata to `POST /api/v1/workspaces/{id}/imports/submissions` | Disabled in the UI; the boundary exists |
| 4 · Allow analysis | Separate explicit authorization | Disabled; no inference route exists |

## Acceptance rules (`apps/web/src/components/import/import-rules.ts`)

- MP4, WebM or MOV by content type or extension; anything else is refused
  before the file is decoded.
- 1 byte to 250 MiB; an empty or oversized file is refused with the reason.
- Byte and duration formatting never invents a value: an unreadable duration is
  shown as unknown.

## Preview behaviour (`ImportStudio`)

- The chosen file becomes one object URL; the previous URL is revoked on
  replacement, on discard and on unmount.
- Discard clears the file, revokes the URL, resets the player and returns focus to
  the chooser.
- No `fetch` runs during choose, preview or seek; `navigator.storage.estimate()`
  is used for the real free-space line, with an honest fallback.
- A cancelled chooser and a refused file both leave the empty state untouched.

## Submission boundary

`POST /api/v1/workspaces/{workspace_id}/imports/submissions`

- Body: `filename`, `size_bytes`, `duration_ms?`, `content_type`, `decision`
  (`send` or `discard`), `authorized`, `purpose`.
- `extra="forbid"`, so a `content`, `bytes` or thumbnail key is refused with 422.
- `decision: discard` answers 200 with `submitted: false` and never reaches the
  sink.
- `decision: send` requires `authorized: true`, otherwise 403
  `authorization_required`.
- Builder or above only; a viewer is refused, a foreign workspace answers the
  neutral 404.
- Receipts land in an in-process `DevSink` (metadata only, not durable). The route
  answers 404 when `settings.env == "production"`.
- The response always states `inference_state: "not_requested"`, and no inference
  route exists.

## Proof

- `services/api/tests/test_imports.py::test_f011_private_discard`
- `apps/web/tests/import-rules.test.mjs`, `apps/web/tests/import.spec.ts`
- `npm run verify -- B09` registers seven checks including the browser proof.
