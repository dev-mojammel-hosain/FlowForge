Outcome: PASS

# R02 · Restore capacity floors and reclaim abandoned reservations

Audit items **A2-02** (high) and **A2-05**. **A3-07 and A3-08 preserved**: no decoder,
observation, OCR or frame-sampling code was touched. Replays: **B10 PASS**; the
media-relevant **B11** checks pass; the B11 aggregate Playwright step is red on a
pre-existing, unrelated sign-in layout assertion, disclosed below and **not counted
as a passing check or as R02 evidence**.

## Baseline measured before the change

From `docs/reviews/flowforge-v4.1-audit.md` A2-02 and the code at the time:
`config.py` had `media_reserve_bytes = 268435456` (256 MiB); the migration seeded a
256 MiB media reserve, a 1 GiB database reserve and an 8 GiB usable quota; admission
subtracted only the media volume reserve and compared free disk against
`declared + used_bytes` (double-subtracting materialized bytes); `expires_at` was
written but no code released an expired reservation; the database reserve was never
consulted.

## Changes

| Path | Change |
| --- | --- |
| `services/api/app/capacity.py` (new) | physical domains from `physical_device`, measured once; `max(512 MiB, 120 s × rate)` media floor and `max(configured, 2 GiB)` database floor; checked integer bytes; both inequalities; per-volume advisory locks in volume order; reserve, renew, reacquire with `fence_generation`, settle-once, bounded sweeper, fenced completion |
| `services/api/app/media.py` | admission, part acceptance and completion routed through `capacity`; removed the double-subtracted disk check; a part refreshes measurement and renews; completion settles once; `available_bytes` is the logical quota (floors are physical) |
| `services/api/app/config.py` | media reserve 960 MiB, database reserve 2 GiB, growth rate 8 MiB/s, growth window, sweep batch; validators refuse undersized floors |
| `services/api/app/routers/media.py` | upload limits report the effective floor |
| `supabase/migrations/20261223120015_capacity_floors_and_reservation_lifecycle.sql` (new) | raises undersized reserves, preserves larger ones, adds `fence_generation`, a scratch volume/counter, `capacity_commitments(text)` and `sweep_expired_reservations(integer)`; definer-owned with pinned `search_path`, execute only for `flowforge_api`; never changes a quota, an asset or a byte on disk |
| `services/api/tests/test_capacity.py` (new) | F-R02-1…6 plus clean-install and upgrade migration proof |
| `services/api/tests/test_media.py` | F-067 setup aligned with the new quota semantics (see below); assertions unchanged |
| `docs/bounded-import.md` | invariants rewritten for quota, physical floors, domains, renewal and expiry |

## Verification (measured from the logs)

| Check | Result | Log |
| --- | --- | --- |
| Focused R02 regression | 9 passed in 5.79 s | `logs/r02-focused-pytest.log` |
| Full API suite (inside B10) | 174 passed | `logs/b10-replay.log` |
| B10 replay | REPLAY OK, checks=4, tests=2, skipped=0 | `logs/b10-replay.log` |
| B11 upload rules TAP | 6 pass, 0 fail, 0 skipped | `logs/b11-upload-rules.log` |
| B11 migrations apply twice | 15 files; 37 tables, 107 policies, 12 functions, identical | `logs/b11-migrations.log` |
| B11 tenant isolation | 17 passed in 2.35 s | `logs/b11-tenant-isolation.log` |
| B11 web strict typecheck | exit 0, no diagnostics | `logs/b11-typecheck-web.log` |
| B11 web production build | exit 0 | `logs/b11-web-build.log` |
| B11 OpenAPI/client drift | CONTRACTS OK | `logs/b11-openapi.log` |
| B11 bundle secret scan | 25 files, no secret material | `logs/b11-secret-scan.log` |

F-R02-1 proves one byte below the shared domain boundary refuses with `507
insufficient_disk`, no asset and no reservation, while exact equality admits;
F-R02-2 proves an unavailable measurement and a separate database device both refuse
with `507 capacity_unmeasured`; F-R02-3 proves two sweepers release one expired
reservation once (parts and files preserved, late completion adds nothing);
F-R02-4 proves renewal, reacquisition with `fence_generation` 2 then 3, a one-byte-tight
quota refusal with no bytes written, and a single final charge; F-R02-5 proves
completion versus reclaim; F-R02-6 proves two racing uploads yield exactly one `201`
and one `507` with non-negative counters. The migration test proves a clean install
gets 960 MiB / 2 GiB and an upgrade from the 14 legacy migrations raises undersized
values while preserving 5 GiB / 3 GiB custom reserves and a 7 GiB custom quota.

## Disclosed: stale B11 sign-in assertion (out of R02 scope)

`npm run check -- B11` ends with the Playwright aggregate. Its media checks pass, but
`apps/web/tests/shell.spec.ts:298` fails:
`Error: the sign-in column measures close to the drawn 420 px (400.0 px)`.
Measured artifact times: the spec was last written **2026-12-17 16:31:33Z** (B11 era);
the sign-in design was redesigned on **2026-12-22 17:02:32Z** and its own header reads
“D02 · A 400 px sign-in column” with `grid-template-columns: minmax(0, 400px)`;
`evidence/B11/browser.json` dates from **2026-12-17 19:40:09Z**. R02 changed no web
file, so this expectation is stale against the approved local design, not a capacity
regression. Per the rule against reusing a stale check, it is captured in
`logs/b11-browser-proof.log` and excluded from the pass claim. Smallest next action:
a separate UI-spec repair that changes the expectation to the D02 400 px column, then
rerun `npm run check -- B11`.

## Closed-check alignment

R02 makes the configured quota the logical limit (`usable >= used + reservations +
charge`) and moves the floors to the measured-disk inequality. F-067 previously filled
`usable` using `reserved + used + floor`, which encoded the old subtraction. Its setup
now fills the quota itself; every assertion is unchanged (507, no asset, no reservation,
unique locators once capacity returns, exact reserved increments). The replay above ran
after this edit and is green.

## Evidence integrity note

`scripts/local/evidence-integrity.mjs` is hard-coded to R01’s artifact names
(`attempt3-*`, `bindings-live.json`, B02/B14 counts) and cannot parse R02’s layout; it
exits with `ENOENT` on `bindings-live.json` before reading anything else. No correction
to a prior R02 statement was made. Every number in this summary was re-read from the
captured logs with `Get-Content` before writing it; the raw logs are unedited.

## Known limitations

- The growth estimate reads recent `media_parts` under the caller’s RLS, so a tenant’s
  measured rate can only raise that tenant’s own floor; the configured 8 MiB/s remains
  the baseline until two samples span 30 s.
- Docker’s backing volume is treated as the host disk by the seeded `physical_device`
  (`local-disk`). A deployment that moves Postgres to a distinct device without a
  measurable path is refused (`capacity_unmeasured`) rather than guessed.
- Scratch capacity is modelled (volume, counter, `additional_scratch`) but no capture
  writer exists yet; its reserved total is zero today.
- An expired reservation row is retained as history (`state = 'expired'`); materialized
  orphan bytes move to `used_bytes` for reconciliation and no file or part is deleted.
- Purge accounting after `finish_purge` (returning `used_bytes` to the volume) and
  enforcing `deletion_deadline` are **not** part of R02’s six numbered conditions; they
  remain for the A2-05 retention job and are recorded as residual.
- `upload-limits.reserve_bytes` now reports the effective floor and
  `available_bytes` no longer subtracts it; response models are unchanged (contract
  check green).

## Rollback

Revert the four Python files and the migration file, delete `test_capacity.py`, restore
the one F-067 line and the previous `docs/bounded-import.md` invariants. The new column
and two functions are additive; a code-only rollback can leave them in place. To restore
the prior reserve values manually: `UPDATE app.volumes SET usable_reserve_bytes =
268435456 WHERE id = 'local'` and `1073741824 WHERE id = 'database'`.

## Next handoff

R03 is the next eligible repair (gate 15). The stale sign-in spec should be handled by a
separate UI repair, not folded into capacity work.

