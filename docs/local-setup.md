# Local service setup · LOCAL_ZERO

FlowForge runs on your own machine: loopback-only ports, local Supabase for
application state, a self-hosted Temporal dev server for durable jobs, local
models, and no paid or hosted service. `npm run doctor` inspects the host and
never changes it; `npm run services:start` starts only what is missing.

## Inspected on this host · 17 December 2026

| Tool | Found | Pin or requirement |
| --- | --- | --- |
| Node.js | 24.21.0 | `>=24.0.0 <25.0.0` (workspace manifest) |
| npm | 11.19.0 | `>=11.0.0 <12.0.0` |
| Python | 3.14.4 | 3.11 or newer (FastAPI arrives with B04) |
| Git | 2.54.0.windows.1 | any recent version |
| Docker runtime | 29.10.2 | Docker Desktop or a compatible runtime with the daemon answering; start it before a service run |
| Supabase CLI | 3.6.0 (scoop) | 1.0.0 or newer |
| Temporal CLI | 1.10.2 (winget) | 1.0.0 or newer |
| FFmpeg | missing | 6.0.0 or newer, needed by B11; the doctor defers it until then |
| Optional local model | not running | deferred to B12 |

Free disk was measured on the workspace volume, not assumed: keep at least
25 GB free, and the doctor fails below 10 GB. No WSL distribution is installed
on this host, so native Windows tooling is the supported path here.

## Install the core prerequisites

Install with the official Windows packages, then reopen the terminal so PATH is
fresh. Do not install the Supabase CLI globally through npm; the scoop package
or the official release binary is the supported path on this host.

```powershell
winget install Docker.DockerDesktop      # then start Docker Desktop so the daemon answers
scoop install supabase                   # official Windows binary; needs the Docker daemon
winget install Temporal.TemporalCLI      # official Temporal CLI for Windows
```

Manual alternatives: the `supabase_windows_amd64` release from
`github.com/supabase/cli/releases`, or the `temporal_cli_*_windows_amd64`
archive from `github.com/temporalio/cli/releases`, each extracted with the
binary placed on PATH. FFmpeg is `winget install Gyan.FFmpeg` and is not
required until B11, so the doctor only defers it.

Confirm with:

```powershell
npm run doctor
```

The doctor prints PASS, WARN, FAIL or DEFER per check, an install action for
every failure, and the measured free space. It exits 1 while a core tool is
missing.

## Ports and private storage

| Service | Address | Notes |
| --- | --- | --- |
| Next.js web | `127.0.0.1:3000` | reserved for the UI batches |
| FastAPI service | `127.0.0.1:8000` | reserved for B04 |
| Supabase API | `127.0.0.1:54321` | gateway |
| Supabase Postgres | `127.0.0.1:54322` | avoids a local 5432 conflict |
| Supabase Studio | `127.0.0.1:54323` | local admin UI |
| Supabase mail | `127.0.0.1:54324` | Inbucket |
| Supabase analytics | `127.0.0.1:54327` | analytics service |
| Temporal gRPC / UI | `127.0.0.1:7233` / `8233` | dev server |
| Optional model | `127.0.0.1:11434` | optional until B12 |

Every port can be overridden with the `FFLOCAL_PORT_*` variables in
`.env.example`. The host cannot be changed: it is fixed at `127.0.0.1`.
`supabase/config.jsonc` (or `config.toml` on older Supabase CLIs) must use the
same Supabase ports you choose. The Temporal
dev database lives at `data/temporal/temporal-dev.db`, service state and logs at
`data/run/`; all of `data/` is ignored by Git and private to this machine.
Supabase keeps its own Docker volumes per project.

## Loopback publication

The local stack publishes every port through an explicit `127.0.0.1` mapping in
the project's own Compose definition, `supabase/compose.yaml`, so containment
does not depend on the engine honouring anything. `services:start` renders the
env files, runs `docker compose up -d --wait`, then reads the real `HostIp` of
every published project port before it reports a stack as ready. A port published
on `0.0.0.0`, `::`, an unknown address, or not published at all is a failure:
`services:start` stops the stack it just started, keeps every volume, and exits
non-zero. `npm run services:status` and `npm run doctor` show the same verdict,
and `node scripts/local/verify-bindings.mjs` writes the sanitized binding table
plus a non-loopback reachability probe to `evidence/v4.1/R01/bindings-live.json`.

The stack is deliberately small: Postgres, Auth, PostgREST, the API gateway and a
mail catcher. Realtime, Storage, Analytics, Studio, Edge Runtime and the log
shipper are not started, which keeps the footprint near 350 MB on a 16 GB machine.
Container names and the `com.supabase.cli.project` label are preserved, so
`supabase status -o json` still reports `API_URL`, `DB_URL` and the local keys.

Key material lives in `supabase/.env.local`, which Git ignores. The first
`services:start` creates it with a random JWT secret and a fresh ES256 key pair
and then reuses it forever, so users, sessions and RLS keep working across
restarts. Nothing secret is committed, and `data/run/supabase/` holds only the
derived per-service env files.

Rollback: `npm run services:stop`, then revert `supabase/compose.yaml`,
`supabase/init/db-init.sh`, the Compose wiring in
`scripts/local/services.mjs`/`profile.mjs` and the new
`scripts/local/supabase-env.mjs`; `supabase start` then resumes the previous path
against the same `supabase_db_FlowForge` volume, so no data migration is needed.

Historical note (measured, not assumed) — this is why the CLI path was replaced:


| Engine / CLI | Per-network loopback default | Result |
| --- | --- | --- |
| Docker Desktop 29.10.2 (Linux engine) + Supabase CLI 3.6.0 | ignored | published ports stay on `0.0.0.0` and `::` |
| Same engine, explicit `docker run -p 127.0.0.1:PORT:PORT` | supported | binds `127.0.0.1` only |

The engine accepts the network option and still publishes on every interface,
while an explicit loopback mapping is honoured. The Supabase CLI publishes with
an empty `HostIp` and exposes no flag for the host address, so **this CLI cannot
move its own publications to loopback on this engine**. The measured consequence
on 18 December 2026 was that `54321`, `54322`, `54323`, `54324` and `54327` were
reachable on this machine's own non-loopback IPv4 addresses (10 of 10 probes
answered). A loopback client URL, a hosts entry or the Windows firewall is not a
substitute for the binding itself.

Until the engine honours the per-network default, or a supported project-level
mapping exists, `services:start` refuses to leave an exposed stack running. The
remediation, in order of preference:

1. Update Docker Desktop and the Supabase CLI to a pair that honours
   `com.docker.network.bridge.host_binding_ipv4`, then re-run
   `npm run services:start` and `node scripts/local/verify-bindings.mjs`.
2. Ask for a project-scoped compose override with explicit
   `127.0.0.1:PORT:PORT` mappings, if a supported CLI path appears for it. This
   needs its own authorization; it is not part of R01.
3. Keep the stack stopped while it cannot be contained. `npm run services:stop`
   preserves every volume, and the Temporal dev database is never deleted.

Never edit the global Docker network configuration, the daemon defaults or the
Windows firewall to work around this, and never leave an exposed stack running
"just for now".

## Daily commands

```powershell
npm run doctor            # read-only preflight with actions
npm run services:start    # start what is missing, keep what is healthy
npm run services:status   # health, pid and the dev database size
npm run services:stop     # stop what this profile started, keep all data
npm run verify -- B02     # the real checks, including the restart probe
```

`services:start` is idempotent. It runs `supabase init` only when neither
`supabase/config.jsonc` (Supabase CLI 3.x) nor `supabase/config.toml` (older
CLIs) exists, starts Temporal detached with
`--db-filename`, then waits for both to answer before reporting success.
`services:stop` kills only the pid it recorded and never runs
`supabase db reset`, so a restart preserves data.

## Offline preparation

Prepare once while the network is available, then the local loop can run
without it:

1. `docker pull` the Supabase images that `supabase start` names on its first
   run (the CLI prints them). They stay in the local Docker image store.
2. Keep the Temporal CLI archive next to the extracted binary so a rebuild does
   not need a download.
3. `npm ci` once, and keep the npm cache; the workspace has no runtime
   dependencies beyond Node built-ins today.
4. Model weights are never pulled by a test. B12 owns that deliberate step, and
   weights stay outside Git.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| `EADDRINUSE` or "already in use" from the doctor | Find the holder with `Get-NetTCPConnection -LocalPort <port>` and stop it, or move the port with `FFLOCAL_PORT_*` plus `supabase/config.toml`. |
| Doctor says the Docker daemon is not answering | Start Docker Desktop and wait for "Engine running", then re-run `npm run doctor`. |
| `temporal --version` fails | The CLI is not on PATH; reopen the terminal after installing, or add the folder that holds `temporal.exe`. |
| Optional model unreachable | Expected until B12. The app must show a real message; never fabricate a model result. |
| Disk below threshold | Free space before starting containers; the doctor prints the measured value. |
| Supabase start fails on a missing config | Run `supabase init` in the repository root (it writes `supabase/config.jsonc` on CLI 3.x), set the ports from the table above, then `npm run services:start`. |

Never run `supabase db reset` or delete `data/` to "fix" a start problem: that
destroys real local work. Read `evidence/README.md` before adding proof that
touches media or credentials.
