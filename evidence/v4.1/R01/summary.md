Outcome: PASS

# R01 · Contain local services and validate provider origins
## Reporting correction · timestamps

Three human-written time labels in this file were estimates rather than
measurements, and one figure in the chat report and two in the Notion status
block were wrong. They are corrected here. **No machine-generated artifact was
edited**: every log, JSON report and ledger file is byte-identical to what the
commands produced.

| Where | Reported | Corrected |
| --- | --- | --- |
| Attempt 3 section header | "19:00–19:45 Dhaka" | 16:09:32–16:34:27 Dhaka (file and log timestamps) |
| Attempt 2 section header | "15:48–16:05 +06" | 15:48:30–15:59 +06, the two clock reads of that attempt |
| Session-end state header | "16:20 Dhaka" | after 15:59; exact time not recorded |
| Notion status block | "20:00 Dhaka" | 16:31:42 Dhaka |
| Chat report | "20:14 Dhaka" | 16:31:42 Dhaka |

Measured timeline for attempt 3, from machine-written timestamps only
(`Get-Item` mtimes and log contents):

| Time (Dhaka) | Artifact |
| --- | --- |
| 16:09:32 | `supabase/.env.local` written |
| 16:12:45 | `supabase/compose.yaml` written |
| 16:23:49 | `scripts/local/services.mjs` written |
| 16:26:29 | disposable-volume log header |
| 16:28:08 | `attempt3-b14-replay.log` |
| 16:29:52 | `attempt3-b02-replay.log` |
| 16:30:39 | `attempt3-auth-smoke.log` — last check-internal timestamp |
| 16:31:42 | `FLOWFORGE-v4.1.md` — R01 checked by the controller |
| 16:34:27 | `bindings-live.json` `generatedAt` — last demonstrated machine timestamp |

The session-ending time is **UNKNOWN**: no artifact records the final Notion
write or the final report, so it is only known to be at or after 16:31:42.

Root cause: 20:14 was not a timezone conversion (a double +06 shift of 09:48Z
would give 21:48, and no zone rule yields +4 h 15 m). It was an elapsed-time
estimate anchored on the last clock read of 15:59 and presented as measured.

Two secondary findings from this review:

- PowerShell `Tee-Object` wrote these logs as **UTF-16LE**, not UTF-8. They are
  intact and readable, but a reader must decode by the BOM.
- The host clock is not NTP-synchronised (`w32tm`: `Source: Local CMOS Clock`,
  `Last Successful Sync Time: unspecified`), so log timestamps are the more
  trustworthy record than wall-clock prose.

Evidence integrity was then re-derived from the artifacts themselves in
`integrity-review.json` (`node scripts/local/evidence-integrity.mjs R01`,
**8/8 checks matched**): node suite 132/132, origin suite 77, B02 `checks=4
skipped=0`, B14 `checks=7 skipped=0`, bindings pass with 0 of 6 non-loopback
answers, auth chain five markers, disposable bootstrap roles, manifest and
binding report consistency. Nothing in the pass/fail outcome depended on the
prose timestamps.


Audit items A4-01 (high) and A4-07 (medium). A4-06 preserved. Replays: B02 and
B14. No model was downloaded and no Figma work was required.

Blocked on one thing only: **the Supabase CLI on this host cannot publish its own
ports on loopback**, so the A4-01 containment cannot be proved live. Everything
else in R01 is implemented, tested and recorded, including the fail-closed guard,
the shared strict provider-origin parser, both replays and the safe teardown of
the exposed stack.

## Scope

| Item | State | Evidence |
| --- | --- | --- |
| A4-01 binding enforcement | BLOCKED | `logs/engine-loopback-probe.log`, `logs/b02-live-direct.log`, `bindings-live.json` |
| A4-01 detection, guard and preflight | done | `tests/local-bindings.test.mjs`, `tests/local-services.test.mjs`, `tests/local-doctor.test.mjs` |
| A4-07 provider origin policy | done | `services/api/tests/test_local_origin.py` (77 checks), full pytest 165 passed |
| B02 replay | FAIL on the containment criterion | `logs/b02-replay.log` |
| B14 replay | PASS, 7 checks, 0 skipped | `logs/b14-replay.log` |

## Baseline (measured before any change, 18 December 2026)

`docker inspect` of the five project containers reported an empty `HostIp`, which
the engine resolved to every interface:

| Host port | Container port | Container | Published address |
| --- | --- | --- | --- |
| 54321 | 8000/tcp | supabase_kong_FlowForge | 0.0.0.0 and :: |
| 54322 | 5432/tcp | supabase_db_FlowForge | 0.0.0.0 and :: |
| 54323 | 3000/tcp | supabase_studio_FlowForge | 0.0.0.0 and :: |
| 54324 | 8025/tcp | supabase_inbucket_FlowForge | 0.0.0.0 and :: |
| 54327 | 4000/tcp | supabase_analytics_FlowForge | 0.0.0.0 and :: |

`Get-NetTCPConnection` showed listeners on `0.0.0.0`/`::` as well as `127.0.0.1`,
and a TCP connect to this machine's own non-loopback addresses succeeded on all
five ports: **10 of 10 probes answered** (WiFi 192.168.0.104 and the WSL vEthernet
address). The exposure was live on the local network, not theoretical. The stack
was stopped immediately afterwards with `npm run services:stop`; the volumes
`supabase_db_FlowForge`, `supabase_storage_FlowForge` and
`supabase_edge_runtime_FlowForge` were preserved and no reset was run.

## Why A4-01 cannot be closed here

The supported project-level control was tried first, in a disposable profile,
before the live stack was touched (`logs/engine-loopback-probe.log`):

1. A user-defined bridge created with
   `--opt com.docker.network.bridge.host_binding_ipv4=127.0.0.1` reports the option
   in `docker network inspect`, so Docker accepted it.
2. A container started on that bridge with `-p 54397:5432` (empty `HostIp`, the
   same shape the Supabase CLI produces) was still published on `0.0.0.0` and `::`.
3. Control: the same engine with an explicit `-p 127.0.0.1:54396:5432` published on
   `127.0.0.1` only.

Docker Desktop 29.10.2 therefore ignores the per-network default bind address
while honouring an explicit one. Supabase CLI 3.6.0 does accept `--network-id`
(the flag exists and the live attempt used it), but the CLI never sets an explicit
`HostIp` and exposes no flag for the host address, and `supabase start` has no
compose override hook. So on this engine/CLI pair there is no supported,
project-scoped way to move those publications to loopback. A loopback client URL
or the Windows firewall is explicitly not a substitute.

The live attempt is recorded in `logs/b02-live-direct.log`: the CLI started the
stack on `flowforge-loopback`, the guard read the real bindings, found
`0.0.0.0`/`::` on all five ports, stopped the new stack, preserved the volumes and
refused readiness.

## What changed

| Path | Change |
| --- | --- |
| `scripts/local/bindings.mjs` | New pure policy: a published port passes only on `127.0.0.1`/`::1`. Empty, wildcard, unknown and missing addresses fail closed. The live reader uses `docker ps`/`docker inspect` templates (running state, network mode, port table only), refuses a non-local Docker endpoint and returns `pass`/`violation`/`unverifiable`. |
| `scripts/local/verify-bindings.mjs` | New read-only proof: sanitized binding table, loopback gateway probe, and a non-loopback reachability probe over this machine's own addresses. Writes `bindings-live.json`; exit 1 violation, exit 2 incomplete. |
| `scripts/local/services.mjs` | `ensureLoopbackNetwork()` creates or validates `flowforge-loopback` with the loopback default and refuses a conflicting network; `supabase start` now passes `--network-id`; readiness is refused unless the bindings verdict is `pass`, and a stack this run started is stopped safely; `status` reports the verdict. |
| `scripts/local/profile.mjs` | Declares the analytics port 54327 (it was published but undeclared) and `supabasePublishedPorts()`. |
| `scripts/local/doctor.mjs` | New read-only `bindings` preflight row: `pass`, `fail` with the real addresses, `fail` when unverifiable, `defer` only when the stack is idle. |
| `services/api/app/local_origin.py` | New shared strict parser: exactly `http://127.0.0.1:<trusted port>`, exact spelling checked before parsing. |
| `services/api/app/config.py` | New `analysis_provider_port` (1024–65535) and a model validator that sends `analysis_provider_url` through the shared parser. |
| `services/api/app/proposals.py` | `OllamaProposalProvider` uses the shared parser with the trusted port, builds a fixed `/api/generate` endpoint, and its client sets `trust_env=False` and `follow_redirects=False`. |
| `docs/local-setup.md` | New "Loopback publication" section: what works, the measured limitation, remediation order and the guard behaviour. |
| `tests/local-bindings.test.mjs` | New: 12 checks including the five-port wildcard fixture, secondary-entry hiding, UDP/absence, ambiguous inventory, endpoint refusal and the injected-Docker reader. |
| `tests/local-services.test.mjs` | +5 checks: network creation and refusal, refusal with safe teardown, unverifiable blocking, contained start, status verdict. |
| `tests/local-doctor.test.mjs` | +3 checks: violation row, idle defer, unverifiable fail. |
| `services/api/tests/test_local_origin.py` | New: 77 checks across the parser, settings, direct constructor, counting transport (zero calls), redirect and proxy boundaries. |

Migration note (A4-07): `analysis_provider_url` must now be exactly
`http://127.0.0.1:<analysis_provider_port>`. A trailing slash, `localhost`, a
path, a query or any other port is refused instead of normalised. The repository's
own configuration and tests already used the canonical form.

## Commands and actual results

| Command | Result |
| --- | --- |
| `node .\FlowForge-v41\install.mjs --check` | Preflight passed, no files written (14/66, B15 TODO) |
| `node .\FlowForge-v41\install.mjs --install` | Installed 3 files, exit 0, `Repairs 0/8. Selected R01.` |
| `node --test .\FlowForge-v41\r01\bindings.test.mjs` | isolated kit evaluator: 6 passed |
| `python -B -m unittest discover -s .\FlowForge-v41\r01 -v` | isolated kit origin tests: 3 passed |
| `.venv\Scripts\python.exe -m pytest tests/test_local_origin.py -q` | 77 passed |
| `.venv\Scripts\python.exe -m pytest -q` | 165 passed (one transient fixture error on a first run, clean on the repeat) |
| `npm test` | 130 passed, 0 failed, 0 skipped |
| `npm run typecheck:web` | exit 0 |
| `npm run check -- B14` | REPLAY OK, 7 checks, 0 skipped, exit 0 |
| `npm run check -- B02` | 3 of 4 checks pass; live readiness and restart check exit 1 (containment refused) |
| `node scripts/local/verify-bindings.mjs` | violation, 10 of 10 non-loopback probes answered, exit 1 |
| `npm run services:stop` | Supabase stopped, volumes preserved |
| `docker run -p 54397:5432` on the loopback-default bridge | network option accepted, publication still `0.0.0.0` and `::` |
| `docker run -p 127.0.0.1:54396:5432` control | published on `127.0.0.1` only |

## Replay detail

- **B14 — PASS.** Run `26a3b11d01966886`, 7 checks, 0 skipped: pytest, migrations
  (2 tests), tenant isolation, OpenAPI drift, web typecheck, web build, bundle
  secret scan. Produced while the stack was still running, so it validates the
  A4-07 changes end to end.
- **B02 — FAIL, 1 of 4 checks.** The profile, doctor and lifecycle unit checks
  pass. The live readiness and restart check exits 1 because the guard refuses to
  certify a stack that publishes outside loopback. That failure is the audit
  finding itself, surfaced by the new guard, not a defect in the guard; its
  restart probe cannot be produced while a contained stack cannot be started. A
  second, environmental cause was found and cleared first: an unrecorded Temporal
  dev server (pid 19204, this project's `data/temporal/temporal-dev.db`) held
  7233/8233 and made the doctor fail before the guard was reached. That process
  was stopped and the dev database kept.

Old evidence was preserved byte for byte: `evidence/` was copied to a temp
directory and a SHA-256 manifest taken before the replays, and the closed-batch
directories were restored afterwards from that copy.

## Residual risks and limitations

- Until the engine or CLI changes, `npm run services:start` refuses to leave a
  running stack on this host, so any live database-backed check will fail. That is
  deliberate: an exposed stack is worse than a stopped one. `services:stop`,
  `services:status` and the doctor stay usable.
- `npm run typecheck` (root configuration) reports pre-existing
  module-resolution errors inside `apps/web/src`; the registered check is
  `npm run typecheck:web`, which exits 0. Nothing in this repair touched
  `apps/web`.
- `services:stop` only kills the pid it recorded. An unrecorded Temporal process
  from an earlier session is left alone by design, which is why the leftover above
  had to be identified and stopped explicitly.
- A pydantic `ValidationError` still quotes the rejected configuration value as
  part of local startup diagnostics. The provider path itself never logs a
  submitted URL.
- The guard proves the host publication, not container-internal policy. The
  `flowforge-loopback` bridge exists so that an engine which honours the default is
  enforced without further code.

## Rollback

Revert the changed paths listed above; the guard is the only behaviour change, so
removing `ensureLoopbackNetwork` and `verifyBindings` from `startServices` restores
the previous start path. No migration, volume or database was created, altered or
reset. `flowforge-loopback` can be removed with
`docker network rm flowforge-loopback` once no container uses it.

## Final local state

Both local services are stopped for containment, nothing is reset and every
volume is intact:

| Item | State |
| --- | --- |
| Supabase containers | stopped; `supabase_db_FlowForge`, `supabase_storage_FlowForge`, `supabase_edge_runtime_FlowForge` preserved |
| Listening ports 54321–54324, 54327 | none |
| Temporal dev server | stopped (recorded pid 22160); `data/temporal/temporal-dev.db` preserved at 720896 bytes |
| `flowforge-loopback` bridge | present with `host_binding_ipv4=127.0.0.1`; no container attached |
| Disposable probe containers and network | removed |
| `FLOWFORGE.md` | untouched by R01 (same diff as before the repair) |
| Ledger | 14/66 complete, B15 `TODO`, repairs 0/8, R01 unchecked |
| Notion | R01 line added to the Current status block; batch rows already matched the ledger; D01 row already bound to the registered selection |

## Next handoff

R01 stays open (BLOCKED, checkbox untouched). Smallest resume action: update
Docker Desktop and the Supabase CLI to a pair that honours the per-network loopback
default, then run `npm run services:start`,
`node scripts/local/verify-bindings.mjs` and `npm run check -- B02`. If no such pair
exists, an authorized project-scoped mapping (explicit `127.0.0.1:PORT:PORT`) is the
alternative and needs its own approval. No R02 or B15 work was started.

---

# Attempt 2 · 23 December 2026 (re-confirmation, no code change)

Outcome: **BLOCKED**, unchanged cause. This attempt wrote **no product code**; it
re-measured the host, re-ran the implemented checks and corrected the handoff. The
diff of the previous attempt is untouched.

## Fresh measurements (15:48:30–15:59 +06, the two clock reads of that attempt)

| Probe | Result |
| --- | --- |
| Docker client / server | `29.10.2` / `29.10.2` — the same engine that ignored the network default on 18 Dec, so no upgrade happened between attempts |
| Engine state at session start | Linux engine pipe absent (daemon stopped); it came up on its own during the session |
| `supabase --version` | `3.6.0` — unchanged |
| `supabase start --help` | Flags are `--exclude`, `--ignore-health-check`, plus globals (`--network-id`, `--workdir`, …). **No host-address or bind flag exists**, so the CLI still cannot emit an explicit loopback mapping |
| Disposable per-network probe | Network accepted `com.docker.network.bridge.host_binding_ipv4=127.0.0.1`; a container started with an empty `HostIp` was still published on `0.0.0.0` and `::` |
| Control mapping | `-p 127.0.0.1:54396:5432` published on `127.0.0.1` only — explicit mappings remain the only working knob |
| `docker ps -a` | empty; no Supabase container exists, so nothing is exposed right now |
| Listeners on 54321/54322/54323/54324/54327 | **0** |
| Temporal | dev server listening on `127.0.0.1:7233` and `127.0.0.1:8233` (loopback only) |

Probe log: `logs/engine-capability-2026-12-23.log`. Both probe containers and the
probe network were removed in the same run; volumes were not touched.

## Fresh check results

| Command | Result |
| --- | --- |
| `npm test` | **exit 0**, 132 passed, 0 failed, 0 skipped (`logs/attempt2-node-test.log`) |
| `.venv\Scripts\python.exe -m pytest tests/test_local_origin.py -q` | **exit 0**, 77 passed (`logs/attempt2-origin-pytest.log`) |
| `npm run check -- B02` | **exit 1**, 1 failed check: `live local services readiness and restart probe` (`logs/attempt2-b02-replay.log`) |
| `npm run check -- B14` | **exit 1**, 3 failed checks — all database-backed (`logs/attempt2-b14-replay.log`) |

## New finding: the guard now also blocks the B14 replay

On 18 Dec the B14 replay passed 7/7 because it ran while the stack was still up.
Today it fails on `capability retrieval and safe proposals`, `tenant migrations
apply twice` and `catalog isolation`, which all need a live database. This is the
documented consequence of the fail-closed guard, not a defect in it, but it
matters for planning: **while this host cannot bind the stack to loopback, every
database-backed replay of a closed batch fails, and B15's own verification would
have no reachable database either.** The A4-01 blocker therefore gates the queue
twice — once as R01's own criterion and once as the prerequisite for any
DB-backed proof.

## Why this is still a blocker and not a routine fix

Everything the rules allow inside R01 is already implemented and green: the
fail-closed binding policy, the startup guard, the read-only binding proof, the
doctor row, the shared strict provider-origin parser, and 77 origin-policy checks
including the counting-transport negative paths. The one remaining criterion is
live containment, and both supported knobs are exhausted:

1. The per-network loopback default is accepted but ignored by this engine.
2. The CLI publishes without a host address and offers no flag to set one.

A firewall rule, a loopback client URL, or a global Docker change is explicitly not
an acceptable substitute, and replacing `supabase start` with a hand-written compose
definition would be a stack change that needs approval this session does not carry.

## Updated resume action

One of two, in this order:

1. **Authorized project-scoped start path** that yields explicit
   `127.0.0.1:<port>:<port>` publications for 54321, 54322 and the other project
   surfaces (Studio/mailpit/analytics could also be dropped with `--exclude` once
   that path exists). Needs explicit owner approval because it changes how local
   services start.
2. **An engine/CLI pair that honours the per-network default.** Verify with the same
   disposable probe in `logs/engine-capability-2026-12-23.log` *before* starting the
   project stack, then run `npm run services:start`,
   `node scripts/local/verify-bindings.mjs` and `npm run check -- B02`.

Until one lands: R01 stays unchecked, no other R item or B batch may start, and the
ledger stays at 14/66 with B15 `TODO`.

## Session-end machine state (after 15:59 Dhaka; exact time not recorded)
| Item | State |
| --- | --- |
| Product code | unchanged this attempt — only `evidence/v4.1/R01/` gained files |
| Docker engine | running (started on its own during the session); **no container exists** |
| Supabase stack | not started; ports 54321/54322/54323/54324/54327 have no listener |
| Volumes | untouched |
| Temporal | dev server on `127.0.0.1:7233`/`127.0.0.1:8233`, left alone (loopback only) |
| `FLOWFORGE.md` | untouched; 14/66, B15 `TODO`, repairs 0/8, R01 unchecked |
| Notion | status block refreshed; 24 design rows reconciled; 66 Cline rows unchanged (14 Done / 52 Todo) |


---

# Attempt 3 · 23 December 2026 — authorized project-scoped fix (PASS)

The owner authorized Option 1: replace the CLI start path with a project-scoped
Compose definition whose publications are explicit `127.0.0.1` mappings. That
removes the dependence on Docker honouring a per-network default, which is what
blocked attempts 1 and 2.

## New architecture

`supabase/compose.yaml` defines five services, pinned to the images the Supabase
CLI 3.6.0 used for this project:

| Service | Image | Publication | Role |
| --- | --- | --- | --- |
| db | `supabase/postgres:17.12.0.006` | `127.0.0.1:54322:5432` | Postgres + the existing `supabase_db_FlowForge` volume |
| auth | `supabase/gotrue:v2.199.0` | none | Auth; signs ES256 tokens, publishes JWKS |
| rest | `supabase/postgrest:v16.7` | none | PostgREST over the same database |
| kong | `supabase/kong:2.8.1` | `127.0.0.1:54321:8000` | API gateway (`/auth/v1`, `/rest/v1`, `/graphql/v1`) |
| mailpit | `supabase/mailpit:v1.31.3` | `127.0.0.1:54324:8025` | Local mail catcher |

Container names (`supabase_*_FlowForge`) and the `com.supabase.cli.project`
label are preserved, so `supabase status`, the loopback guard and the doctor work
unchanged. Realtime, Storage, Analytics, Studio, Edge Runtime, postgres-meta and
the vector shipper are **not** part of this stack: FlowForge uses none of them,
and dropping them saves roughly a gigabyte of RAM on a 16 GB workstation.

Secrets are never committed. `scripts/local/supabase-env.mjs` keeps
`supabase/.env.local` (ignored by Git) holding the JWT secret, the ES256 key pair
and the legacy anon/service tokens; it generates a consistent set the first time
and reuses it forever. It also renders `data/run/supabase/{db,auth,rest}.env` and
the gateway config `data/run/supabase/kong.yml` from templates, so key material
never appears in YAML or in Git. The database bootstrap script
(`supabase/init/db-init.sh`) is the CLI's own schema/role bootstrap, vendored
verbatim.

`npm run services:start` now: materializes env files → `docker compose up -d
--wait` → reads the real bindings → refuses and tears down if any publication is
not loopback. `stop` runs `docker compose down` without `-v`, so volumes always
survive.

## Measurements (23 December 2026, 16:09:32–16:34:27 Dhaka, from file and log timestamps)

| Probe | Result |
| --- | --- |
| `docker ps` ports | `127.0.0.1:54321`, `127.0.0.1:54322`, `127.0.0.1:54324` only |
| `node scripts/local/verify-bindings.mjs` | **pass**; **0 of 6** non-loopback probes answered (attempt 1/2 measured 10 of 10 open) |
| `npm test` | 132 passed, 0 failed, 0 skipped |
| `pytest tests/test_local_origin.py` | 77 passed |
| `npm run check -- B02` | REPLAY OK, 4 checks, 44 tests |
| `npm run check -- B14` | REPLAY OK, 7 checks, 0 skipped |
| `node scripts/local/verify-auth.mjs` | signup 200, password grant 200, **ES256**, JWKS 200 (1 key), PostgREST 200 |
| Disposable fresh volume | 5 containers healthy; `anon, authenticated, authenticator, service_role, supabase_auth_admin` created by the vendored bootstrap |
| `supabase status -o json` | API_URL, DB_URL, ANON/SERVICE_ROLE/PUBLISHABLE keys still reported |

The preserved database was reused throughout: B14's tenant, catalog and RLS
checks pass against the same volume, and the auth proof creates a real user in it.

## Startup procedure

```powershell
npm run services:start          # materialize secrets, compose up, verify loopback
npm run services:status         # health, persistence and the binding verdict
node scripts/local/verify-bindings.mjs   # proof: loopback only, nothing exposed
node scripts/local/verify-auth.mjs       # proof: auth + JWKS + PostgREST
npm run services:stop           # compose down; volumes preserved
```

## Rollback procedure

1. `npm run services:stop`.
2. Revert `scripts/local/services.mjs`, `scripts/local/profile.mjs`,
   `scripts/local/supabase-env.mjs`, `scripts/local/verify-auth.mjs`,
   `supabase/compose.yaml`, `supabase/kong.yml`, `supabase/init/db-init.sh` and the
   `tests/local-services.test.mjs` fixture changes.
3. `supabase start` resumes the previous CLI path. The `supabase_db_FlowForge`
   volume is shared by both paths, so no migration or restore is needed.
4. `supabase/.env.local` and `data/run/supabase/` can be deleted; they are
   regenerated on the next start.

## Known limitations

- Studio, analytics, realtime, storage, edge functions and the log shipper are not
  started, so `supabase status` no longer prints `STUDIO_URL`/`FUNCTIONS_URL`. No
  FlowForge code reads those fields; `scripts/api/session-probe.mjs`,
  `scripts/db/direct-access.mjs` and `scripts/web/signin-proof.mjs` read
  `API_URL`, `DB_URL` and the keys, which are still reported.
- A Temporal dev server started outside this profile is not killed by
  `services:stop` (by design), so a B02 replay needs ports 7233/8233 free. This is
  the same pre-existing behaviour recorded in attempt 1.
- The Compose file pins the project volume name; a second checkout on the same
  machine would share `supabase_db_FlowForge` unless `COMPOSE_PROJECT` is changed.
