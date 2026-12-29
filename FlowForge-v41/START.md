# FlowForge v4.1 · Start here

Use this kit in your existing Windows project at the next safe batch boundary. It contains the full supplemental playbook, an installer and two small R01 components. Your original playbook still owns the 66 implementation batches. The supplement tracks eight repairs separately. **Do not overwrite the live project with a starter.**

## One message for Cline

Place the ZIP in the project root. Paste this into the existing Cline task in Act mode. If Cline is idle, use a new task in the same workspace.

```text
Finish the active batch safely or record its actual blocker. Start no further B batch. At an idle boundary, extract FlowForge-v4.1-Setup.zip in the project root without overwriting anything. If FlowForge-v41 already exists, verify the contents against the ZIP first. Read FlowForge-v41/START.md. I authorize the additive v4.1 install and R01 only. Follow the install and R01 sections, preserve all existing work, verify real outcomes and stop. Never reset data, change global settings, download models or start another item.
```

## Install for Cline

1. Use the live repository root as the current directory, with the folder `FlowForge-v41` directly beneath it. The kit can also live in a separate directory if commands reference that location. Review the user's existing rules, `git status --short`, Node version, local controller and installation script. This installer is for an existing v4 project that has passed B14. Confirm no concurrent writer. A new authorization to install does not authorize a commit, push or deployment.
2. Check whether the live head has advanced. Verify at least the last handoff if it has. If a batch remains active, a lock exists or the root is ambiguous, stop. Do not clear a lock or use audit text to manufacture evidence. If a batch is BLOCKED, preserve its reason. Resolve an existing blocker only within the authorized repair.
3. Review the three target files using the preview. The package payload contains the original v4.1 supplement, including the two marked sections. The script verifies its digest and extracts those sections itself. Commands run from the existing project root.

```powershell
node .flowforge/batch.mjs status
node .\FlowForge-v41\install.mjs --check
```

4. Stop on any nonzero exit. Only if the preview matches the intended live project, run the commands below separately and check each result.

```powershell
node .\FlowForge-v41\install.mjs --install
node .flowforge/v41.mjs status
node .flowforge/v41.mjs next
```

5. The installer adds the following missing files. It preserves identical copies, checked repair rows and the existing B ledger. It refuses conflicts. Both common Cline rule paths are supported. The active 01 rule must be present in exactly one directory. Confirm the 03 rule is enabled if the editor exposes this state. Otherwise read and apply it explicitly and disclose the unverified editor setting. Never claim the installer enabled an editor switch.
   
| File | Purpose |
|---|---|
| `FLOWFORGE-v4.1.md` | Supplemental progress and selected work orders |
| `.flowforge/v41.mjs` | Eligibility and repair evidence checks |
| `03-flowforge-v41.md` beside the active 01 rule | Cline routing before new B starts |

6. If R01 is selected, execute R01 in this same session. If another item is selected, report it and stop. A repeated install must never advance work. The selector and rule do not intercept direct manual invocations of the old B controller. Use `node .flowforge/v41.mjs next` first in future sessions.

## R01 for Cline

Read the selected R01 work order in full. Inspect the actual local source, project-specific container inventory, CLI support, existing tests and configuration before any changes. The helpers below are reviewed starting points. They are not wired into the application by the installer.

### Run isolated checks first

Run the Python tests with the existing project's Python interpreter. Substitute its exact path for `python` if necessary. No pip install is required for these isolated tests.

```powershell
node --test .\FlowForge-v41\r01\bindings.test.mjs
python -B -m unittest discover -s .\FlowForge-v41\r01 -v
```

### A4-01 · Inspect actual Docker publications

- Derive the full list of containers from this project's identifiers and confirmed local context. Identify every expected published TCP service from the live configuration. Keep that inventory stable between restart checks, refreshing IDs when Docker recreates containers. Do not enumerate unrelated deployments in the evidence.
- The read-only Node helper accepts a comma-separated list of required TCP ports followed by the verified local container IDs. Supply IDs as separate arguments. In PowerShell the following example assumes Cline has populated `$expectedPorts` and `$projectContainerIds` from the actual stack. The latter must be a nonempty array of Docker IDs. Verify the active Docker endpoint points to the intended local engine first.

```powershell
node .\FlowForge-v41\r01\bindings.mjs ($expectedPorts -join ',') @projectContainerIds
```

- Status 0 means the supplied inventory has only permitted published addresses and all listed TCP ports are present. Status 1 means a binding violation or missing expected port. Status 2 means inspection was incomplete. Missing or malformed data must never pass. The helper gets only running state, network mode and port data. It does not edit Docker, start services, make network probes or infer which containers belong to this project.
- Keep a sanitized baseline. For this local-only profile, fix actual bindings with supported project-level options. Follow the R01 restart, Windows listener and negative reachability checks. Include the same policy in the project's own service preflight and regression suite. If supported private bindings cannot be proved, preserve the existing volumes and leave the repair open. No global firewall edits, Docker resets, remote probing or unapproved service changes.

### A4-07 · Validate the provider origin

- Review `r01/local_origin.py`. Integrate equivalent validation into the established FastAPI settings and every public provider constructor, sharing one implementation. Use the independently trusted configured port. Never derive the port allowlist from the submitted URL. If a change to existing supported origin syntax is necessary, document the migration and keep the strict policy.
- Use fixed internal endpoint paths. For HTTPX, disable environment proxy trust and automatic redirects. Test the actual settings, direct constructor and network boundary with an isolated counting transport. Test malformed authorities, credentials, look-alike names, forbidden ports, proxies and redirect responses. Verify accepted requests go only to the intended loopback target. Do not print raw provider URLs or secrets on failure.
- Move adapted source and regressions to the project's normal locations. No app import or CI command may depend on keeping this ZIP or extracted kit. Never substitute standalone helper outputs for proof that the installed application uses the guard.

### Finish one repair

Run the original read-only B02 and B14 regressions according to the supplement. Record actual results for both defects, including live startup and restart, negative tests, changed files, limits and next steps under `evidence/v4.1/R01/`. Existing B history stays untouched. Only report a completed R01 after all its conditions pass. If anything remains unverified, preserve the attempt and record a precise BLOCKED handoff. Never run the B controller with an R ID.

If fully verified, use `node .flowforge/v41.mjs done R01` once. Read back `node .flowforge/v41.mjs status`. Follow the existing Notion sync permissions and cadence. Stop here. Do not start R02 or any B item.

## Future sessions

```text
Run my FlowForge v4.1 session. Check node .flowforge/v41.mjs next first. Execute exactly one eligible item, verify it, record its actual outcome and stop.
```

## What was verified before delivery

The installer was exercised with disposable copies of the original v4 controller, simulated B14 progress and synthetic evidence. Checks included active work, stale or missing state, conflicts, repeat installation, existing repair progress, alternative rule folders and failure cleanup. The included Docker evaluator and Python origin tests used synthetic offline fixtures. The user's Windows environment, actual network bindings, live provider and application have not been verified by the kit author.

Relevant references include [Docker inspect](https://docs.docker.com/reference/cli/docker/inspect/), [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/), [Python URL parsing security](https://docs.python.org/3/library/urllib.parse.html#url-parsing-security) and [HTTPX environment variables](https://www.python-httpx.org/environment_variables/).
