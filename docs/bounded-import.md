# Bounded import · B10

Bytes live on the local media volume; Postgres stores identity, ordering, digests
and counters. One recording means one asset, one session, one epoch and ordered
parts.

## Layout

```
data/media/ws/<workspace_id>/assets/<asset_id>/gen1/epoch-1/
  000000.part            # one durable part per accepted ordinal
  000001.part
  source.bin             # written only by completion
```

A part is written to `NNNNNN.<receipt>.tmp`, flushed, fsynced, and renamed before
its row is inserted. A crash between flush and commit leaves a `.tmp` file that no
later step reads; completion ignores it.

## Tables

| Table | Purpose |
| --- | --- |
| `assets` | one tenant-scoped recording: declared bytes, state, locator, verified hash |
| `upload_sessions` | the uploader, generation, part size and open/closed state |
| `recording_epochs` | codec, state (`open`/`sealed`/`verified`/`failed`), totals, manifest and probe |
| `media_parts` | ordinal, offset, length, SHA-256 and a durable receipt per position |
| `capacity_reservations` / `storage_usage` / `volumes` | declared capacity, reservations, used bytes and the database reserve |
| `media_write_intents`, `redaction_plans`, `worker_leases` | admitted shapes for later edit/worker batches |

All are forced-private with API-only grants; the worker sees epochs, parts and
leases for its own tenant only.

## Routes

| Method and path | Behaviour |
| --- | --- |
| `GET /workspaces/{id}/upload-limits` | counters, available bytes, part size, eligible destinations |
| `POST /workspaces/{id}/assets` | reserve capacity (`507` recoverable when full), create asset/session/path |
| `GET /workspaces/{id}/assets/{asset}` | state, declared and verified bytes, session and epoch |
| `POST /workspaces/{id}/assets/{asset}/epochs` | open epoch 1 with a codec |
| `PUT .../epochs/{e}/parts/{n}?offset&length&sha256` | raw part body; `201` new, `200` identical replay, `409` conflict, `413` oversized |
| `POST .../epochs/{e}/close` | verify tiling, seal and store the manifest |
| `GET .../parts?epoch=` | accepted parts and exact missing ranges |
| `POST .../complete` | reconstruct, hash, verify and return the source SHA-256 |

## Invariants

- Admission takes one `pg_advisory_xact_lock` per volume (in volume order) and proves
  two separate inequalities before any row exists. A refusal creates no asset and no
  reservation.
- **Logical quota:** `usable_bytes >= used + outstanding reservations + new charge`.
  `usable_bytes` is the configured quota (initially 8 GiB) and is never silently grown.
- **Physical floor:** measured free space on the domain `>= unwritten commitments +
  new bytes + scratch + media floor + database floor`. The media floor is
  `max(512 MiB, 120 s x conservative rate)` (960 MiB at 8 MiB/s); the database floor is
  never below 2 GiB. Volumes on one `physical_device` are measured once and their floors
  summed once, so the default shared disk needs 3,008 MiB before new commitments. A
  database volume on its own device must keep its own floor; an unavailable measurement
  refuses admission with `capacity_unmeasured` instead of guessing.
- Physical free space already excludes materialized bytes, so they are never subtracted
  a second time. A shared disk counts once.
- A reservation lives for six hours of database time. Every accepted part renews it;
  before a part is written the measurement is refreshed. After an expiry the writer
  settles the old reservation and reacquires only the remaining declared bytes with a
  new `fence_generation`. A bounded sweeper releases only the unspent remainder once,
  moves already-materialized orphan bytes into `used_bytes` for later reconciliation,
  and never deletes a part or a source file. Expiry is not deletion.
- Parts must tile `[0, declared)` exactly before an epoch can seal; a gap refuses
  with `range_gap`.
- Accepted bytes are not verified media. An asset becomes `verified` only after the
  reconstructed SHA-256 matches the expected source hash; a mismatch fails the epoch
  and deletes the reconstruction.
- Completion is idempotent and settles the reservation once. Completion and the sweeper
  take the same volume locks and the reservation row lock, so a commit cannot be
  reclaimed twice and an expiry cannot be charged twice.


## Proof

`services/api/tests/test_media.py` contains F-067 and F-074; `npm run verify -- B10`
registers four checks including migrations, tenant isolation and contracts.
