# B13 · Timestamped observation pipeline

## Scope

A window is decoded by real local FFmpeg with reported presentation timestamps.
Scene changes plus regular anchors choose a bounded, deduplicated frame set, and
each frame becomes an ordered visual segment with an absolute source interval,
its core bounds, a frame reference and an observation. OCR runs only when a
local command is configured and is stored masked with a raw-reference sidecar.
A silent clip reports an empty speech track; a clip with audio but no whisper.cpp
reports speech unavailable instead of inventing narration. An audio-only or
undecodable source stops visibly. The source, approval and consent are rechecked
before decoding and again before promotion, and both timeline reads repeat that
guard.

## Changed paths

- `supabase/migrations/20261217120012_tenant_segments_and_observations.sql` —
  ordered segments and observations, worker reads for the source and both
  decisions, analysis model and availability columns.
- `services/api/app/decoder.py` — FFmpeg resolution, stream and duration probe,
  scene detection, bounded frame planning, PTS-preserving frame extraction and
  deterministic text masking.
- `services/api/app/observation.py` — window processing, guarded promotion,
  stable segment/observation ids, timeline and segment reads.
- `services/api/app/analysis.py` — pipeline adapter, measured-duration fallback,
  checkpoint hook for adapter-specific observation.
- `services/api/app/routers/timeline.py`, `app/main.py` — timeline and segment
  routes.
- `services/api/tests/test_observation.py` (new), `decoder` coverage,
  `scripts/checks/registry.json`, `packages/contracts/*` (regenerated),
  `services/api/offline-assets.lock.json` (FFmpeg digest pinned),
  `tests/offline-assets.test.mjs`.

## Commands and results

- Provisioned `imageio-ffmpeg==0.6.0`, copied the build to
  `data/offline/bin/ffmpeg.exe` and pinned its SHA-256 in the manifest;
  `npm run offline:setup` now reports ffmpeg ok and four assets still missing
  (Tesseract, whisper.cpp, local model, embedding asset).
- `node scripts/db/migrations.mjs` — 12 migrations applied twice with identical
  catalogs (34 tables, 102 policies, 10 functions).
- `node scripts/db/run-tenant-tests.mjs` — 17 passed.
- `node scripts/api/run-tests.mjs` — 83 passed, including the six observation
  tests and F-015.
- `node --test tests/offline-assets.test.mjs` — 5 passed.
- `node scripts/contracts/generate.mjs --write` then check — snapshot and client
  match.
- `npm run typecheck:web` — clean; `node scripts/web/build.mjs` — built.
- `node scripts/web/secret-scan.mjs` — clean.
- `npm run verify -- B13` — **PASS run=b0af2d6d848ae788**, 8 checks, 7 counted
  TAP tests, 0 skipped.

## Manual evidence

- `evidence/B13/verification.json` — registered check results.
- `evidence/B13/metrics.json` — a real decode of the nine-second synthetic clip:
  scene cuts exactly at 3000 ms and 6000 ms, planned frames at 0/3000/6000/8700
  ms, reported PTS equal to each requested time, four PNG frames (2,152 bytes
  total), 163 ms warm decode latency, no model weights loaded and zero simulated
  outputs.
- `evidence/B13/frames/` — the four extracted frames referenced by that metric
  run (synthetic colour cuts, no customer media).
- The acceptance tests also prove a narrated clip reports speech unavailable, an
  audio-only source stops as `unsupported_stream` with no segments, an
  undecodable file is refused before a job, frame references exist on disk, the
  timeline is ordered and paged, a foreign workspace is a neutral 404, and a
  withdrawn consent blocks the next read.

## Known limitations

- No accepted model manifest, Tesseract, whisper.cpp or embedding asset is
  provisioned; text extraction in the acceptance run used an explicitly local
  fixture OCR command and the evidence says so. Visual tracks are deterministic
  frame evidence, not model inference.
- Speech segments are not produced in this batch; whisper.cpp is unavailable and
  narration is optional by the brief.
- Frames are written under the asset directory for later review; no route serves
  frame or raw-text bytes yet, so references are relative identifiers only.
- The timeline reads the latest analysis revision for one asset; multi-revision
  comparison and review corrections belong to later batches.

## Next handoff

B14 follows the ledger. `segments`, `observations`, the guard in
`observation.guarded_source` and the adapter boundary are the seams to extend;
do not restyle unrelated screens.
