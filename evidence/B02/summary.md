# B02 · Local service profile and preflight

## Scope

Local profile, doctor, service lifecycle and setup documentation for
LOCAL_ZERO, completed with the real live proof on this host. No screens, no
connector writes, no real external service, no database reset.

## Changed paths

- `scripts/local/profile.mjs` — real pins recorded from this host (docker
  29.10.2, supabase 3.6.0, temporal 1.10.2) and official install lines that do
  not use a global npm package.
- `scripts/local/detect.mjs`, `doctor.mjs`, `services.mjs`,
  `verify-services.mjs` — host probes, read-only preflight, idempotent lifecycle
  and the live readiness and restart check.
- `scripts/local/services.mjs` — accepts `supabase/config.jsonc` (CLI 3.x) or
  `config.toml` (older CLIs) so a start never re-initialises an existing project.
- `docs/local-setup.md`, `.env.example` — official Windows install methods
  (scoop supabase, winget Temporal.TemporalCLI), inspected versions, config
  naming and the never-reset rule.
- `tests/local-*.test.mjs` — 36 real `node:test` checks.
- `scripts/checks/registry.json` — 4 registered B02 checks.

## Commands and results

| Command | Result |
| --- | --- |
| `node --version` / `npm --version` | v24.21.0 / 11.19.0 |
| `supabase --version` / `temporal --version` | 3.6.0 / 1.10.2 |
| `npm run doctor` | 8 pass, 1 warn (stack not running yet), 0 fail, 3 deferred |
| `npm run services:start` | Started: temporal, supabase (exit 0) |
| `npm run verify -- B02` | PASS run=97cd20c1f77b7d1b, 4 checks, 36 tests, 0 skipped |

## Manual evidence

- Live probe: the Supabase gateway and the Temporal UI answered after start and
  after a restart. The Temporal dev database at
  `data/temporal/temporal-dev.db` grew from 675840 to 679936 bytes across the
  restart, so persistence is real and nothing was reset.
- Doctor failure modes are proved in tests: missing core tool, stopped Docker
  daemon, busy port, unavailable optional model, low or unmeasured disk and an
  outdated tool.
- Measured free disk on the workspace volume: 37.4 GB of 50.0 GB (10 GB hard
  threshold, 25 GB warn).
- Services were stopped at the end of the probe; volumes and the dev database
  were preserved.

## Known limitations and next handoff

FFmpeg stays deferred to B11 and the optional local model to B12; neither is a
B02 requirement, and the doctor reports them as DEFER rather than FAIL. Next
batch B03 starts the FastAPI boundary and shared contracts.

## Evidence files

- `evidence/B02/verification.json` — run-bound check report (token 97cd20c1f77b7d1b).
- `evidence/B02/live-services.json` — sanitized live readiness and restart proof.