# B10 · Bounded import and durable parts

## Scope

Admission, assets, one recording epoch, checked part writes, receipt listing, close
and verified completion with a reservation-backed local volume. Bytes live on disk
and never in Postgres. Edits, redaction plans and worker leases have admitted
shapes but no routes yet (they belong to later batches).

## Changed paths

- `supabase/migrations/20261217120009_tenant_media_assets_and_parts.sql` — nine
  tables (`volumes`, `storage_usage`, `assets`, `upload_sessions`,
  `recording_epochs`, `media_parts`, `capacity_reservations`,
  `media_write_intents`, `redaction_plans`, `worker_leases`), seeded volumes,
  forced RLS, API/worker grants only.
- `services/api/app/media.py` — admission under a volume lock, staged part writes,
  tiling/manifest sealing, reconstruction, hashing and FFprobe probing.
- `services/api/app/routers/media.py`, `services/api/app/main.py` — the eight
  contract routes.
- `services/api/app/config.py` — `media_root`, part size and `ffprobe_path`.
- `services/api/tests/test_media.py` — F-067 and F-074 with a temporary media root.
- `packages/contracts/...` — regenerated.
- `scripts/checks/registry.json` — four B10 checks.
- `docs/bounded-import.md`, `evidence/B10/` — documentation and proof.

## Commands and results

| Command | Result |
| --- | --- |
| `npm run verify -- B10` | PASS run=135a517aad7a66ab, 4 checks, 2 counted TAP tests, 0 skipped |
| `npm run api:test` | 67 passed (including F-067 and F-074) |
| `npm run db:migrate` | 9 migrations apply twice, 23 tables, 56 policies, 9 functions |
| `npm run db:tenant-tests` | 17 passed |
| `npm run contracts:check` | match |

## Manual evidence

- F-067: `GET upload-limits` reports the real counters and destinations; shrinking
  the declared capacity makes `POST assets` answer 507 with a recoverable message,
  no asset row, no reservation and an unchanged counter; restoring capacity admits
  two assets with distinct locators and the reserved counter rises by exactly the
  two declared sizes.
- F-074: parts written out of order (2, 0, 1) are accepted; an identical replay
  returns the same receipt marked duplicate; different bytes at the same ordinal
  answer 409; a range beyond the declared size answers 409; an oversized part
  answers 413; a wrong digest answers 400; a missing middle reports
  `missing [{start:1280,length:1280}]` and refuses close with `range_gap`; close
  with all parts returns a 64-hex manifest; a stray `.tmp` from a simulated crash
  is ignored; completion reconstructs exactly 3840 bytes with the expected SHA-256,
  is idempotent on replay, and leaves `used >= 3840` with the unfinished asset's
  reservation intact.
- Storage layout: `<media_root>/ws/<workspace>/assets/<asset>/gen1/epoch-1/NNNNNN.part`
  plus `source.bin` after completion. Part files are staged as `NNNNNN.<receipt>.tmp`,
  flushed, fsynced and atomically renamed before the row exists.

## Known limitations and next handoff

- FFprobe is optional on this machine (FFmpeg was deferred in B02). The probe result
  is recorded honestly: `{"available": false, "reason": "ffprobe_missing"}` when the
  binary is absent. Verification of the source hash never depends on the probe.
- One epoch per recording, as scoped. Retention deadlines are stored but no sweeper
  runs yet; expired reservations are not auto-released.
- The upload UI still stays unavailable: this batch is the durable boundary; wiring
  the browser uploader is later work.
- `media_write_intents`, `redaction_plans` and `worker_leases` exist with policies
  and no routes; their behavior tests belong to the batches that use them.
- Next batch: B11 (verified upload and private playback) — needs D04, already bound
  as `spec` for B09, so its design row is settled.
