# FlowForge — Final product and engineering blueprint

**Turn a recorded demonstration into a workflow a team can inspect, test, approve and run.**

Product requirements document (PRD) · Software architecture document (SAD) · Software design specification (SDS)

| Document control | Value |
|---|---|
| Edition | 4.0 · 17 December 2026 · Final design baseline for implementation |
| Intended readers | Product owner, design, applied AI, full-stack engineering, quality engineering, deployment and customer operations |
| Product | Multi-tenant web application for turning screen demonstrations into reusable API workflows |
| Reference deployment | A developer workstation for the demo. A self-hosted machine for an attended team pilot. Use local Sheets and Slack simulators first. |
| Decision status | Next.js, FastAPI, local Supabase and self-hosted Temporal are the baseline. Recordings stay on local disk. Cloudflare R2 Standard is an optional, metered replica. |
| Evidence status | The media and serialization checks in D2 are design experiments. Release scenarios, application performance and customer outcomes require implementation evidence. |

> **The first decision to demonstrate** — An operator posts a notification for a $1,250 invoice. The screen alone cannot tell us whether the threshold is $1,000, $1,250 or something else. FlowForge asks the operator to confirm a rule, shows both sides of its boundary on unseen inputs, then recovers a lost acknowledgement without adding another row.

**Implementation baseline.** There are 99 independently named requirements and 60 shared end-to-end scenarios. Start with the 25 P0-Min checks. P0-Full adds 17, the team pilot adds 52, and the optional expansion adds five. The [requirement index](#requirement-index) links each to its test case.

**Build order.** Deliver one verified invoice simulation first. Preserve the long-recording protocol from day one. Add team administration and connected services only once the core behavior is measurable. The budget is zero required external service fees on hardware already available to the operator.

| If you need to… | Start with |
|---|---|
| Build the first working demonstration | [Release contract](#release-contract) and [first vertical slice](#first-vertical-slice) |
| Understand a correction near the end of a long video | [Capture](#c1-capture-and-media) and [window analysis](#recoverable-analysis-across-hours) |
| Verify deterministic decisions and recovery | [Compiler](#grammar-and-compiler-invariants) and [uncertain delivery](#uncertain-delivery) |
| Check privacy or resource requirements | [Security](#c11-security-and-privacy), [capacity](#capacity-worksheet) and [local setup](#local-environment-and-configuration) |
| Decide whether a milestone passes | [Release evidence](#release-evidence) and [requirement index](#requirement-index) |

## Architecture at a glance

**Can the complete demo run with zero service bills?** The design targets that outcome on a machine you already have. Run the web app, API, database, media pipeline, durable jobs and models locally. Download software and model weights once. The demo can then run with external network access blocked. This assumes sufficient existing disk, compute, electricity and connectivity for setup. Availability follows the host. A powered-off computer cannot receive webhooks or process a queue.

**Can someone record a three-hour process?** The design supports it where the device and browser have sufficient capacity. FlowForge imposes no fixed duration, total video byte ceiling or monthly minute allowance. It stores ordered bytes, validates the complete timeline and analyzes bounded windows. A user can transfer, inspect and recover the recording without loading the entire file into memory. If storage runs low, preserve acknowledged data and let the user free space or choose another local volume.

| Component | Default for `LOCAL_ZERO` | Boundary |
|---|---|---|
| Next.js + TypeScript | Local web app, browser capture, privacy review, editor and approvals | No paid web host |
| FastAPI + Python | Local authenticated API and streaming media service | Admission, access, validation and audit |
| Supabase | Local Auth, Postgres, RLS, pgvector, Realtime and private Storage for small files | Large recordings stay outside Supabase Storage |
| Temporal | Self-hosted open-source server and Python workers | Durable state, timers, human waits, retries and recovery |
| Video | Filesystem with a durable volume, FFmpeg and ffprobe | Optional encrypted replica on R2 only after explicit opt-in |
| AI | Ollama with a local vision model, CPU-capable OCR, whisper.cpp and local embeddings | No hosted model keys, paid fallback or per-token charge |
| Integrations | In-process simulators, local n8n import test and exportable JSON | Real account integrations require an already available account and explicit enablement |

**How the pieces fit.** Next.js collects a demonstration. FastAPI records decisions and enforces permissions. Supabase holds identities and transaction records. Temporal coordinates work that can survive a restart. The local AI pipeline proposes actions. Only a verified decision may authorize an external effect. Simulations use a separate adapter without credentials.

### The zero-spend decision

| Question | Verified constraint and decision |
|---|---|
| Is Temporal free? | The open-source server uses the MIT license and runs on your own host. Managed Cloud credits and pricing can change. No Cloud account or subscription is required here. [Server license][temsrc] · [Self-hosting][temself] · [Cloud pricing][temprice] |
| Is Cloudflare R2 free? | Standard storage includes 10 GB-month, 1 million Class A requests and 10 million Class B requests each month, with free Internet egress. Usage above the allowance is billable. R2 requires an activated subscription. Keep R2 disconnected for a guaranteed zero-service-fee build. [R2 pricing][r2cost] · [Getting started][r2start] |
| Will Supabase Free fit the video? | Hosted Free lists a 50 MB global file limit, 1 GB file storage and 500 MB database. Use a local Supabase stack by default. Store references, compact evidence and retrieval vectors in Postgres. [Pricing][spfree] · [File limits][spfilelimits] |
| What about LLM costs? | Download an eligible model for local inference and run the engine with cloud features disabled. Model quality and throughput require a benchmark on your hardware. Use test doubles for repeatable CI. [Ollama local mode][ollamafaq] · [Vision model][qwen] · [Upstream model card][qwenbase] |
| Will the application run continuously? | The development profile runs on demand. A persistent pilot requires an available host, durable volumes and backup capacity. Automatic recovery starts when that host returns. |

**What edition 4 resolves.** Capture duration is independent of transfer size and model context. The first milestone includes the safety checks it relies on. Playback and retries have explicit contracts. Late evidence can invalidate a rule. A closed case can still carry an unresolved delivery. Each functional requirement has a release and a named test in D2.

#### Vocabulary

| Term | Meaning |
|---|---|
| Part, epoch, generation | A part is a byte range. An epoch is one continuous recorder container. A generation is an immutable asset revision that may reference several epochs. |
| Window and evidence | A window owns a core time interval. Evidence links an observation to the approved bytes and to the corresponding source time. |
| Draft, version, deployment | An editable graph, a frozen candidate and the activation of one approved version under one configuration |
| Intent, effect, receipt | A planned change, a uniquely identified logical write and the durable evidence that it happened |
| Binding generation | A revision of an authorized account, resource and operation. A token refresh for the same account preserves this identity. |
| Business reservation | A durable claim on one business item across requests and retries. Disk and worker reservations instead govern resource use. |

## Reading guide

| Part | Go directly to |
|---|---|
| A · PRD | [Product brief](#a1-product-brief) · [Users and permissions](#a2-users-and-permissions) · [Journeys and screens](#a3-journeys-and-screens) · [Functional requirements](#a4-functional-requirements) · [Success measures](#a5-success-measures) |
| B · SAD | [System boundaries](#b1-system-boundaries) · [Components](#b2-components-and-responsibilities) · [Execution model](#b3-execution-model) · [Architecture decisions](#b4-architecture-decisions) · [Quality attributes](#b5-quality-attributes) |
| C · SDS | [Capture](#c1-capture-and-media) · [AI and retrieval](#c2-ai-and-retrieval) · [Workflow language](#c3-workflow-language) · [Editor](#c4-editor-and-versioning) · [Runtime](#c5-runtime-and-recovery) · [Connectors](#c6-connector-contracts) · [n8n](#c7-n8n-export) |
| C · Interfaces and data | [Storage](#c8-data-model) · [HTTP API](#c9-http-api) · [Events](#c10-events-and-state-machines) · [Privacy](#c11-security-and-privacy) · [SaaS operations](#c12-saas-operations) · [Commercial extensions](#c13-commercial-extensions) |
| D · Delivery | [Evaluation](#d1-ai-evaluation) · [Acceptance coverage](#d2-verification-and-traceability) · [Deployment](#d3-deployment-and-operations) · [Build plan](#d4-implementation-plan) · [Pilot](#d5-customer-pilot) · [Sources](#engineering-references) |

**Reading rules.** Each A4 requirement has a first release. Later releases inherit it. “Must” marks required behavior. A design default may change by recording the rationale and rerunning affected cases. Test families group requirements by function. The D2 index connects each requirement to its release and specific proof. Product behavior and benchmark targets remain distinct from observed results.

## Part A — Product requirements

### A1 Product brief

#### The job

An operations specialist can demonstrate a task in minutes. Turning it into software also requires decisions about inputs, exception handling, credentials, approvals, duplicate protection and recovery. A recording often shows only one successful example. FlowForge turns that example into a proposal and asks the specialist for the missing rules.

The buyer is an operations lead or automation agency responsible for repeated work across customer tools. The first users are small teams that already use Google Workspace and Slack, can provide scrubbed examples and have an owner who can approve an integration. The pilot will test whether reliable execution, exception handling and audit history justify adoption.

#### The product promise

1. **Show the task.** Record a screen, window or tab, or select a long WebM or MP4. Optionally explain choices aloud. The default stores the original on the device for private review. Upload during recording requires separate consent and a local destination.
2. **Inspect what FlowForge understood.** Each observed step links to time evidence. Guesses, fixed configuration and user decisions have distinct labels.
3. **Teach the rule.** Clarify repeatable inputs, constants, branches, destinations and stopping conditions. A second demonstration can resolve ambiguity.
4. **Test with unseen inputs.** Inspect the exact row and message for a different example, test failure paths and correct field mappings.
5. **Use the result.** Publish a reviewed version for native runs, or export a compatible editable n8n workflow. Monitor approvals, outcomes, costs and recovery.

#### Market position and assumptions

UiPath documents recording a task, reviewing the inferred steps and generating an automation. FlowForge's proposed distinction is a traceable translation from a demonstration to a small set of typed API operations, with repeatable test cases and a documented export boundary. The pilot must establish which part saves users time. FlowForge is a working name. A prior platform used that name before becoming FlowFuse, so public naming is a launch decision. [UiPath recording workflow][uipath] · [FlowFuse history][name]

| Hypothesis | Quickest test | Decision if evidence is weak |
|---|---|---|
| Demonstrating a process is faster than drawing it | Have six operators build comparable flows with recording and with the same editor starting empty. Counterbalance the order. | Improve extraction or default to a template with optional evidence. |
| Operators can explain exceptions | Ask for one normal, one boundary and one failed case before development. | Start with manual approval for every ambiguous input. |
| Portability influences adoption | Offer a real import into a customer's test n8n instance and observe setup. | Prioritize native reliability if handoff is rarely used. |
| Teams return after initial setup | Measure completed work on separate weeks and whether a second person reviews a run. | Investigate recurrence, missing connectors and review burden before expanding. |

#### Release contract

| Release | Customer outcome | Scope boundary |
|---|---|---|
| **P0-Min · First demonstration** | Import one approved synthetic recording, confirm a cited rule, edit it in a list, test unseen records and recover a simulated write after a worker restart. | One private workspace, one complete epoch, authenticated reads, a real local model and persistent simulation. Use sanitized video and extracted invoice fixtures. |
| **P0-Full · Portfolio release** | Capture, redact, seek and analyze a multi-hour task, edit the graph, compare tests and import a portable lead example into local n8n. | Single-user product, full local pipeline, browser recovery and measured coverage. Simulated destinations remain mandatory. |
| **P1 · Team pilot** | Use durable private services, tenant separation, team approval, schedules, intake, monitored delivery and recovery. | Local simulation stays available. Real Google and Slack calls require consent and existing authorized accounts. Report connected readiness separately. |
| **P2 · Optional expansion** | Compare demonstrations, provision templates, rehearse commercial entitlements and evaluate scoped unattended operation. | Billing stays simulated. Any real transaction or paid infrastructure is a separate decision. |

**Meaning of a release.** P0-Min is the first demonstrable part of P0-Full. It supports any import length that fits the device. Its fast acceptance test uses short footage. Multi-hour AI support requires a separate complete run in P0-Full. The full P1 feature set can be exercised with local connectors. A live pilot also requires the relevant connected contract tests to pass.

**Boundaries for P1.** The product learns from visible activity and narration. Native execution uses registered API operations. A desktop-only application, missing API, hidden interaction, arbitrary script, loop, browser login, payment, deletion or unsupported destination becomes a visible manual handoff or an unresolved step. It can never silently disappear. A manual handoff records an operator's confirmation. It provides no proof of external completion beyond that attestation. Users may create a workflow without a recording through the same constrained editor.

#### Three reference workflows

| Workflow | What the user shows | What the system must ask | Result |
|---|---|---|---|
| Invoice intake | Open PDF, enter invoice fields, notify finance | Which values vary? Who approves? When is Slack needed? How are duplicates defined? | A reviewed row, conditional message and evidence trail. |
| Lead qualification | Copy an inbound lead into a sheet and notify sales | Which event starts the run? What threshold qualifies? Which missing fields block it? | A typed record flow. Its manual, deterministic variant is the portable export fixture. |
| Weekly issue digest | Read queued issue records and send a short summary | One notice per item or an aggregate? Who owns exceptions? | P1 accepts one queued item per run. Aggregation remains an explicit capability gap until supported. |

#### Reference scenario and product rules

The fictional agency **Northwind Studio** receives a PDF for invoice `INV-042`. The selected source contains supplier code `VN-7`, a total of USD 1,250.00 and invoice date 2026-12-08. The user enters the data into the **Invoices** tab and posts in a finance channel. The proposed repeatable input is one new invoice, never the literal invoice from the video.

| Decision | Explicit rule in the reference version |
|---|---|
| Source | User uploads one PDF or selects one authorized Drive PDF. A run captures an immutable input digest. |
| Extracted data | Supplier code, invoice ID, issue date, currency and integer minor units. Show a page and text or region reference for each. |
| Validation | Require readable evidence, one invoice, USD, a positive total and an unambiguous date. Missing or contradictory evidence pauses the item. |
| Duplicate definition | Same workspace, duplicate scope, canonical supplier code and canonical invoice ID across versions. Clones inherit the scope for the same ledger by default. A changed total requires investigation. |
| Permission | A named reviewer sees the full proposed effect set and approves once per input. Publication is a separate decision. |
| Branch | At or above **100,000 US cents** the workflow posts one notification after a verified row write. Below the boundary it writes only the row. |
| Destination | An approved sheet and channel bound by the user. Display names in the recording are suggestions. |
| Completion | Persist a row receipt and, when required, a Slack receipt. A missing required receipt is visible as unfinished work. |

### A2 Users and permissions

A person may belong to several workspaces. Each workspace has one owner and may have multiple members. Each membership holds one role. The active workspace appears on every resource screen. Authorization is checked in the API and again at dispatch.

| Capability | Owner | Admin | Builder | Reviewer | Viewer |
|---|:---:|:---:|:---:|:---:|:---:|
| View permitted workflow definitions and redacted run status | Yes | Yes | Yes | Yes | Yes |
| Record, upload, edit drafts and simulate | Yes | Yes | Yes | — | — |
| View another user's source media | By asset grant | By asset grant | By asset grant | By asset grant | — |
| Propose a connection binding from approved resources | Yes | Yes | Yes | — | — |
| Authorize, rotate or revoke team connections | Yes | Yes | — | — | — |
| Submit a version or start a permitted live run | Yes | Yes | Yes | — | — |
| Approve publication or a run, resolve exceptions | Yes | Yes | — | Yes | — |
| Pause, retire, resume or roll back a deployment | Yes | Yes | — | — | — |
| Export a permitted workflow | Yes | Yes | By grant | — | — |
| Manage members, policies and audit export | Yes | Yes | — | — | — |
| Transfer ownership, simulate P2 billing or delete workspace | Yes | — | — | — | — |

- A recording starts private to its creator. Grant read access per asset to active members with an eligible role. Workflow summaries may display sanitized descriptions while the linked clip stays restricted. Audit each access grant and media read.
- A reviewer receives the minimum necessary redacted inputs and effect preview for assigned work. A viewer sees status and aggregate counts. Official support receives diagnostic identifiers by default.
- P1 requires independent review for teams. Exclude the version author from publication decisions and the initiating user from their own run decisions. In a personal workspace the owner can explicitly enable self-review. Display and log this choice. For automatic runs, use the deployment owner as initiator.
- A workspace must retain an owner. Ownership transfer requires a verified accepting member and recent sign-in by both parties. Removing a member immediately revokes their access to this workspace, cancels pending invitations and reroutes orphaned tasks. Recheck connected account ownership before resuming paused work. Other memberships belong to the same Supabase identity and remain independently authorized.

### A3 Journeys and screens

#### First successful session

A new builder opens a synthetic sample before connecting an account. They import a sanitized clip, view selected frames and the evidence for a pending rule, and answer one question. Changing a test invoice from $999.99 to $1,000.00 adds the finance message to the proposed row. A receipt trace shows what a restart would recover. Resetting the sample preserves the user’s own work. Samples cannot reach live services.

During a real demonstration, show the recording duration, approved ranges, current processing stage, remaining failed ranges, model identity, last checkpoint and output mode. Distinguish “Live local inference”, “Saved analysis”, “Simulation” and “Connected”. A stale result cannot be presented as a new model run.

#### Screen inventory

| Route | Primary task and visible information | Required alternate state |
|---|---|---|
| `/start` | Sign in with Supabase Auth, accept invitation, create or select workspace, try sample | Expired email link, interrupted callback, failed refresh, no memberships |
| `/w/:w` | Recent workflows, pending decisions, incomplete runs, remaining usage, new workflow | Empty workspace links to sample, record, upload and blank editor |
| `/w/:w/capture` | Select source, mic, consent and destination. Show elapsed time, local free space estimate, unsaved buffer, checkpoints and stop button. | Permission denied, quota low, write stalled, browser share ended, interrupted session available |
| `/w/:w/media/:id` | Continuous timeline, masked ranges, waveform, analysis coverage, retry a missing range, export original locally or delete | Partially recovered suffix, unavailable storage, pending deletion, analysis queued |
| `/w/:w/analysis/:id` | Stage progress, evidence timeline, observed steps, unresolved questions | Missing evidence, conflicting claims, unsupported operation, retry with changed input |
| `/w/:w/flows/:id/edit` | Canvas and ordered list, step inspector, evidence drawer, test data, revision status | Stale revision, locked release, empty graph, invalid path |
| `/w/:w/flows/:id/test` | Scenario list, field trace, expected vs actual branch, before/after effects, cost estimate | Fixture missing, expired test, changed connector schema |
| `/w/:w/flows/:id/releases` | Compare versions, binding changes, submit, approve, pause, rollback | Reviewer conflict, new scope needed, invalidated approval |
| `/w/:w/flows/:id/export` | Target profile, portability report, privacy scan and download | Blocked nodes, unsupported target version, expired link |
| `/w/:w/inbox` | Filter assignments by deadline and type, open evidence, approve or return with reason | Already decided, reassigned, expired, preview changed |
| `/w/:w/runs/:id` | Pinned version, timeline, per-step receipts, redacted payloads, cancel and reconcile | Partial success, unknown outcome, disconnected account |
| `/w/:w/settings` | Members, resources, connection health, policies, retention, usage, audit, P2 billing simulator and deletion | Revoked grant, low space, pending deletion, simulated payment recovery |

**Interaction standards.** Use visible focus, keyboard actions for graph operations, textual state labels, timestamped transcript navigation, screen-reader status updates and a list view that can complete the entire edit flow. Preserve unsaved input through recoverable errors. A confirmation displays destination, effect count and exact changes. A retry displays what already succeeded. Desktop browsers are the capture target. Mobile supports review, status and cancellation. User-provided content is rendered as text. [WCAG 2.2][wcag] · [React Flow accessibility][rf]

#### A clarification exchange

> **FlowForge** — At 00:41 you said “over $1,000.” At 01:53 you corrected that to “$1,000 or more.” Should an invoice for exactly $1,000 trigger a message?
>
> **Builder** — Yes. Notify finance for USD 1,000 or more.
>
> **FlowForge** — USD 999.99 produces one row. USD 1,000.00 produces one row and one message. Choose the destination channel.
>
> **Builder** — Selects the approved finance channel and saves both boundary cases as tests.

An answer becomes a typed rule with provenance, an editor diff and a regression case. “Sometimes” leaves the question open. The builder can mark a step manual or save an incomplete draft.

### A4 Functional requirements

Each row defines one externally testable obligation. “Block” means refuse the transition, preserve the user's work and offer a specific recovery action.

#### Identity and workspace

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-001 | P0-Min | Sign in through Supabase Auth, establish the FlowForge session and sign out. | A signed-out session cannot fetch a draft even if its access token has time left. |
| F-002 | P0-Min | Create a personal workspace and a resettable sample. | Reset restores fixtures and preserves the user's own workflow. |
| F-003 | P1 | Invite, accept, expire, resend, revoke and change roles. | A revoked invitation fails even if the original email link remains valid in the inbox. |
| F-004 | P1 | Switch workspaces and enforce the permission matrix on each request. | A member of two teams cannot use a resource ID from the inactive team. |
| F-005 | P1 | Transfer ownership and remove a member without stranding active work. | The last owner cannot leave until the transfer completes. Pending tasks are reassigned. |
| F-006 | P1 | Apply workspace defaults for approval, recordings and allowed resources. | Tightening policy pauses affected releases before the next effect. |

#### Demonstration and media

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-007 | P0-Full | Provide a preflight check, explicit consent and a fresh screen chooser per recording. | Denial returns to setup and offers file upload. |
| F-008 | P0-Full | Begin, pause, resume, stop and discard. Mic is optional and off initially. | Stopping from the browser ends all capture tracks and opens preview. |
| F-009 | P0-Full | Accept long WebM or MP4 recordings using bounded reads and incremental inspection. | A supported recording longer than two hours can be admitted when space is available. Invalid media yields a precise recovery action. |
| F-010 | P0-Full | Preview, trim, mute and mask time ranges before submitting content for analysis. | Masks and audio exclusions apply across processing boundaries. A user-selected original export remains separate from the sanitized evidence. |
| F-011 | P0-Min | Require affirmative submission after private preview. Keep local host buffering disabled by default. | Default discard sends no media to the API. No inference can begin without separate authorization. |
| F-012 | P1 | Resume across browser or host sessions with current credentials. | A reopened session reuses verified ranges and rejects a changed source. |
| F-013 | P1 | Grant and revoke media access independently of workflow sharing. | A reviewer loses clip access on revocation while retaining the sanitized review card. |
| F-014 | P1 | Show retention date, download permitted redacted evidence and request deletion. | Deleted media becomes unavailable immediately and pending copies enter purge tracking. |

#### Understanding and planning

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-015 | P0-Min | Extract representative frames, text and optional timestamped narration. | A silent example produces an ordered visual timeline. |
| F-016 | P0-Min | Group visible actions and link them to source intervals. | Clicking “entered total” opens the matching interval or shows the evidence expired. |
| F-017 | P0-Min | Distinguish observed facts, proposals, confirmed answers and unresolved details. | A single $1,250 example never becomes a threshold by itself. |
| F-018 | P0-Min | Retrieve eligible capability definitions and map steps to supported operations. | A recorded action with no eligible API becomes unresolved. |
| F-019 | P0-Min | Classify variable inputs, constants and secret references. | The next invoice supplies its own number and a connection supplies authorization. |
| F-020 | P0-Min | Ask targeted questions and persist answers with provenance. | A confirmed inclusive threshold produces tests below and at the boundary. |
| F-021 | P0-Min | Return a schema-validated draft or a recoverable analysis state. | Invalid model output exhausts one repair and leaves the timeline editable. |
| F-022 | P1 | Regenerate selected steps while protecting confirmed edits. | Regeneration offers a diff and preserves a locked destination. |
| F-023 | P2 | Compare a second demonstration against the first. | Conflicting paths generate a question and retain both evidence links. |

#### Authoring, validation and release

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-024 | P0-Full | Create from a recording, blank draft, sample or clone. | A clone has a fresh graph ID, unbound destinations, no approvals and visible duplicate-scope settings. |
| F-025 | P0-Full | Add, remove, reorder and connect typed steps with keyboard and pointer. | Removing a referenced output highlights every dependent mapping. |
| F-026 | P0-Full | Configure fields, transformations, conditions and explicit fallback paths. | A null required input cannot silently take the false branch. |
| F-027 | P0-Full | Save, undo and redo edits and detect revision conflicts. | Two tabs editing the same revision receive a merge or reload choice. |
| F-028 | P0-Min | Validate topology, types, provenance, policy and capability availability. | Cycles, missing inputs or an unconfirmed destination produce a blocking validation result before execution. |
| F-029 | P0-Min | Run isolated tests using editable fixtures and simulated connector responses. | Tests show would-be changes and cause zero provider mutations. |
| F-030 | P0-Min | Store regression scenarios with expected paths, outputs and failure states. | A changed condition identifies the exact scenario that regressed. |
| F-031 | P1 | Freeze a candidate, compare against live, approve or return with a reason. | Changing any effectful mapping invalidates its prior approval. |
| F-032 | P1 | Publish atomically, pause, resume, retire and restore prior versions. | A rollback changes new admissions and preserves existing run histories. |
| F-033 | P1 | Search, rename, tag, archive and duplicate workflows. | An archived workflow remains inspectable and rejects new runs. |
| F-034 | P2 | Share a reusable workspace template with setup instructions. | Another team imports the template without customer identifiers or tokens. |

#### Inputs, connections and execution

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-035 | P1 | Connect, test, renew, restrict and revoke Google and Slack installations. | An expired grant pauses dependent work and identifies the account to reconnect. |
| F-036 | P1 | Select authorized files, sheet tabs and approved channel IDs. | Two channels with similar labels resolve by ID and workspace. |
| F-037 | P1 | Accept a manual record or PDF, or fetch one selected Drive PDF. | A changed Drive file requires a new input snapshot and preview. |
| F-038 | P1 | Validate structured extraction against document evidence. | Two different totals route to a field review with both page locations. |
| F-039 | P1 | Accept authenticated inbound record events and suppress replays. | The same event twice returns one run identity. A changed body under the same ID conflicts. |
| F-040 | P1 | Schedule work from a workspace inbox using an IANA time zone. | An empty inbox records a skipped occurrence. The same item is never claimed twice. |
| F-041 | P1 | Pin input, workflow version, resource bindings and policy snapshot at admission. | A later edit cannot change an existing run's destination. |
| F-042 | P1 | Create one approval for the resolved set of external effects. | A changed amount or destination invalidates the previous decision before dispatch. |
| F-043 | P1 | Permit an operator to acknowledge a manual step with an explanation. | Timed-out work has no downstream write until resolved in a new run. |
| F-044 | P1 | Reserve business identities and prevent duplicate invoice processing. | Concurrent submissions by two users produce at most one authorized writer. |
| F-045 | P1 | Append one verified row with the run's effect marker. | An existing matching marker yields a receipt instead of a second append. |
| F-046 | P1 | Post a permitted Slack message after its required predecessor succeeds. | A failed sheet write prevents the dependent message. |
| F-047 | P1 | Record attempts and retry only known safe operations. | A provider timeout after dispatch enters reconciliation. |
| F-048 | P1 | Preserve completed work during partial failure and recover the failed step. | Retrying a confirmed unsent notification leaves the row unchanged. |
| F-049 | P1 | Cancel queued, waiting or running work, including bulk pause. | An in-flight receipt remains visible and further dispatch stops. |
| F-050 | P1 | Display per-run and per-step status with a redacted evidence trail. | A reconnect resumes from the last event or shows a fresh snapshot. |
| F-051 | P1 | Send in-app notifications for decisions, outages, failures and quota warnings. | Repeated delivery produces one notification per event and recipient. |
| F-052 | P1 | List, filter and decide assigned approvals, including rejection and expiry. | Two reviewers racing on one task produce a single decision and one audit event. |

#### Export, SaaS and administration

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-053 | P0-Full | Generate a portability report per node for a pinned n8n target. | Unsupported extraction is visible before download. |
| F-054 | P0-Full | Download sanitized n8n JSON for the portable fixture and instructions for rebinding. | A clean test instance imports its nodes and branch connections without credentials. |
| F-055 | P1 | Offer an explicitly labeled review-only export for incompatible graphs. | The review document contains every blocked step and cannot be mistaken for executable n8n JSON. |
| F-056 | P1 | Offer a revocable n8n-to-FlowForge trigger for eligible records and queued documents. | A revoked token rejects future invocations and returns no run content. |
| F-057 | P1 | Maintain a searchable, redacted audit history and owner/admin export. | A reviewer can be tied to the exact version, input digest and effect digest. |
| F-058 | P1 | Account for concurrent reservations across volumes, workspaces and worker slots. | Competing jobs cannot spend the same space or slot. |
| F-059 | P1 | Export workspace data and track a verified deletion request. | The owner sees purge progress, exclusions and completion times. |
| F-060 | P1 | Expose connector health, model throughput, failed jobs and a platform pause switch to operators. | An operator can stop one adapter without reading customer media. |
| F-061 | P1 | Collect corrections and feedback separately from training permission. | Submitting a correction creates no training export. |
| F-062 | P2 | Exercise plan selection, payment events, invoices, downgrade and cancellation through a local billing simulator. | Replaying a simulated payment event cannot grant the same entitlement twice. No real payment occurs. |
| F-063 | P2 | Allow a scoped policy for unattended low-risk runs with a maximum volume. | A new destination, expired policy or new version sends work back to review. |
| F-064 | P2 | Provision a new customer from a versioned configuration and validation suite. | A second tenant can pass onboarding tests without changes to application code. |

#### Supabase integration requirements

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-065 | P0-Min | FastAPI verifies the Supabase access token and current application session before resolving membership. | A token from another project, a revoked session and a missing membership each fail before reading workspace data. |
| F-066 | P0-Min | Protect every business table behind FastAPI, role grants and tenant RLS. | A browser using the public project configuration cannot directly edit decisions, ledger rows or credentials. |
| F-067 | P0-Min | Check storage and reserve a unique per-asset path and scratch budget, protecting the database reserve. | A full local volume returns a recoverable state. A PDF bucket limit never restricts a recording. |
| F-068 | P0-Full | Filter full-text and vector retrieval by the same authorized catalog and workspace scope. | A more similar private example from another tenant never reaches the model. |
| F-069 | P1 | Realtime sends private refresh signals. FastAPI serves the durable authorized event history. | Reconnecting after a dropped signal produces the same visible status as a clean reload. |
| F-070 | P1 | Reconcile late transfers, callbacks, cancellation and replacement across services. | A stale generation cannot release evidence, revive a tombstone or start analysis. |
| F-071 | P1 | Rebuild application and platform policies from versioned migrations and configuration. | A clean local project passes the same permission tests as staging. |
| F-072 | P1 | Reconcile database, Storage and runtime state after recovery. | Missing files are explicitly marked, purged files stay inaccessible and verified external writes are never replayed. |

#### Long recordings and free operation

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-073 | P0-Full | Support capture and import with no elapsed-time cutoff. | A two-hour fixture passes the previous time and size limits, with its final action visible. |
| F-074 | P0-Min | Persist ordered bytes and a checksummed manifest for a complete source. | Out-of-order parts, one withheld part and a repeated part produce exactly one verified file. |
| F-075 | P0-Full | Estimate disk use, bound buffer memory and preserve progress on storage pressure. | A simulated low-space signal closes or pauses capture safely and offers continuation. |
| F-076 | P1 | Permit explicit local buffering during recording and retry after interruption. | A reconnection requests only missing ranges and shows any gap in the last uncommitted interval. |
| F-077 | P1 | Present a continuous, seekable timeline with preserved source quality and audio when available. | A seek across a segment boundary resolves to the right source time. Redaction applies on both sides. |
| F-078 | P0-Full | Process every approved core interval and preserve late evidence. | The last minute of a three-hour example changes the proposed comparison and requires confirmation. |
| F-079 | P1 | Resolve extended and repeated actions across multiple epochs. | Two real writes remain distinct even when each appears in overlapping windows. Ambiguity stays visible. |
| F-080 | P1 | Resume durable Temporal processing after restarting services. | Committed analyses and verified effects keep their identities. An uncertain external write awaits reconciliation. |
| F-081 | P0-Min | Operate with zero billable application services. | With cached dependencies, models and outbound network blocked, a user can complete the entire simulated workflow. |
| F-082 | P1 | Keep optional R2 within conservative local reservations and stop replication when headroom is unknown. | Missing credentials, budget exhaustion or a stale account meter leaves recording and analysis local. |
| F-083 | P1 | Delete complete generations, temporary ranges and replicas and prevent resurrection during recovery. | An interrupted purge resumes and an old job cannot recreate deleted evidence. |
| F-084 | P1 | Distinguish local availability, incomplete coverage and remote replica status in the UI. | A user can see missing seconds, retry failed windows and identify whether a remote copy exists. |

#### Critical release contracts

| ID | Release | Required behavior | Acceptance example |
|---|---|---|---|
| F-085 | P0-Min | Verify the full approved source before inference. Check ownership, grants, consent, current generation, completeness, digest and deletion state at each handoff. | A revoked source cannot enter the next batch or promote a result. Discard fences access and schedules local cleanup. |
| F-086 | P0-Min | Retry missing and repeated parts within one import. Seal and seek one verified epoch. | Shuffled parts produce the original hash. Retry preserves receipt revision. A final seek resolves to the original time. |
| F-087 | P0-Min | Merge adjacent observations, retain contradictory evidence and show uncovered intervals. | A late correction produces one explicit question with two citations. A gap affecting a rule blocks approval. |
| F-088 | P0-Min | Run one real local model on a new recording, edit a rule in a list and simulate a different invoice. | The output changes at the confirmed boundary. No provider credentials or canned planner output are used. |
| F-089 | P0-Min | Use a persistent simulator and restartable workflow with deterministic receipts. | A worker dies after a simulated append. Replay produces one row and a verified receipt before any message. |
| F-090 | P0-Min | Persist normalized workflow and decision identities with a versioned canonicalization algorithm. | Python and TypeScript agree on valid test vectors. Changed recipients or thresholds invalidate a decision. |
| F-091 | P0-Min | Show recovery, disk and compute status while offline. Deliver evidence playback only through checked reads. | A missing model leaves preview available. Revocation blocks the next protected media read. |
| F-092 | P0-Full | Expose versioned edit plans, verified renders and original-to-approved timeline maps. | A moving mask crossing a seam remains opaque. Stale render approval fails. |
| F-093 | P0-Full | Detect interrupted capture, salvage the decodable prefix and report missing time. | A truncated recording is seekable over its verified interval or clearly unrecoverable. Unknown loss stays labeled unknown. |
| F-094 | P0-Full | Report resource use and speed for the entire multi-hour pipeline. | Include queue, decoding, OCR, speech, model, merge, peak memory and workspace storage. The final correction remains visible. |
| F-095 | P1 | Serialize writes to a physical sheet and resolve ambiguous delivery by evidence. | Two workers compete. One append occurs. Expiring the lease during dispatch blocks replacement until reconciliation. |
| F-096 | P1 | Choose and audit the business duplicate scope when activating a clone. | A clone targeting the same ledger inherits protection unless an authorized deliberate split is recorded. |
| F-097 | P1 | Test tenant policies, immutable receipts, key rotation and privileged boundaries for every deployed schema change. | An unexpected privilege, missing protection, stale lease or cross-workspace FK fails the release check. |
| F-098 | P1 | Track loss of consent, retention expiry and explicit deletion independently of run state. | An expired teaching clip leaves the approved rule usable. A withdrawn required input prevents further dispatch. |
| F-099 | P1 | Expose operator readiness, protected rate limits and failure recovery without disclosing customer content. | A throttled client gets a retry delay. An operator sees health and counts without OCR content, tokens or media. |

### A5 Success measures

**Primary outcome.** Count distinct business items completed with all required receipts and no corrective action during the next seven days. Show the seven-day maturity lag. Count duplicates, unresolved effects, cancellations, simulation and manual-only tasks separately.

| Metric | Definition | Initial pilot target |
|---|---|---|
| Time to first useful test | Median from opening a supported short demonstration to the first passing unseen fixture, including user corrections | Measure short samples separately. For long recordings report capture duration, active review time and background processing time. |
| Activation | Workspaces with one submitted recording and one passing unseen fixture within seven days divided by onboarded workspaces | At least 60% |
| Repeat use | Activated teams with verified work in two distinct weeks of the next four | At least half |
| Operator time saved | Median of (manual active time − assisted active time) / manual active time for positive paired durations. Include corrections, review, retries and failures. | Target 30% over 30 matched tasks. Also publish absolute minutes and setup effort. |
| Unwanted effect | Confirmed wrong destination, extra write, unapproved write or incorrect approved value attributable to the product | Zero allowed in release fixtures. Investigate every pilot report. |
| Repeatability | Successful eligible business items with every required receipt divided by eligible accepted items whose decision window elapsed | Target 95%. Count unresolved, partial and failed deliveries against success. Publish rejected, duplicate, cancelled and expired counts with reasons. |
| Seven-day correction rate | Verified writes needing a corrective action within seven days divided by verified writes old enough to observe for seven days | Publish numerator, denominator and cause. Review every wrong destination immediately. |

Instrument `demo_submitted`, `draft_ready`, `answer_saved`, `scenario_completed`, `version_published`, `decision_recorded`, `effect_verified`, `review_corrected` and `run_terminal`. Store timing, opaque IDs, counts, status and version tags. Exclude clip content, extracted fields, prompt text and customer message bodies. Distinguish a zero denominator from a measured zero.

## Part B — Software architecture document

### B1 System boundaries

FlowForge has two workloads. **Authoring** turns an example into a proposed program. **Running** applies a frozen program to new inputs. Model output can suggest a plan or extract bounded data. Only the runtime can request a connector write. A video is never a credential or a grant of authority.

```mermaid
flowchart TD
    U["Builder or reviewer"] --> UI["Next.js application"]
    UI -->|Sign in| Auth["Supabase Auth"]
    UI -->|Bearer token| API["FastAPI"]
    UI -->|Ordered bytes| Store["Local media service and disk"]
    API --> DB["Supabase Postgres and pgvector"]
    DB -->|Private refresh| Live["Supabase Realtime"]
    Live --> UI
    DB -->|Outbox relay| T["Self-hosted Temporal"]
    T --> A["Analysis workers"]
    T --> R["Run workers"]
    A --> Store
    A --> M["Local model gateway"]
    A --> DB
    R --> DB
    R --> M
    Store -.->|Optional approved replica| Cloud["Cloudflare R2 Standard"]
    R --> G["Connector gateway and simulators"]
    G --> Google["Google Drive and Sheets"]
    G --> Slack["Slack"]
    API --> X["Export compiler"]
    X --> N["User imports into n8n"]
```

| Boundary | Flows across it | Enforcement point |
|---|---|---|
| Browser → Supabase Auth | PKCE sign-in and session refresh | Registered redirect, verified callback and project-specific client |
| Browser → FastAPI | Access token, workspace path, typed commands and expected revision | Verified token, active session, membership, grant and idempotency guard |
| Browser → local media service | Bounded parts after submission or explicitly enabled private buffering | Authenticated uploader, content digest, range reservation and generation fence |
| Media service → optional R2 | Approved sanitized ranges only | Server-side broker, signed-in owner opt-in, account-wide usage guard and private bucket |
| Supabase Realtime → browser | Private refresh hint for one user | Authenticated recipient policy and a fresh API check for all data |
| Workspace → local model gateway | Selected masked frames, short transcript or document portions and authorized capability descriptions | Local-only routing, schema validation, per-job compute limits and blocked public egress |
| Workspace → external application | Explicitly approved typed request to a selected resource | Connector gateway verifies immutable effect, current grants and dispatch lease |
| Workspace → customer's n8n | Sanitized graph or a trigger template with empty credential slots | Export compiler, compatibility manifest, resource replacement and customer setup |
| Platform operator → tenant | Health metadata and scoped support actions | Separate operator identity, reason, time limit and append-only audit |

The browser, provider callbacks, files, OCR, transcripts, page content, model responses and imported configurations are untrusted. Session identity determines the actor. The resource record determines its workspace. The server determines the permitted operation catalog.

### B2 Components and responsibilities

#### Implementation stack

Use a modular FastAPI service with one set of domain contracts, one local media broker and separately restartable workers. The modules below are ownership boundaries. Separate them into more processes only when access controls, resource isolation or measured load require it. Start with Postgres for state, retrieval and the transactional outbox. Temporal is the durable coordinator. Avoid a second orchestration service or a duplicate event store.

| Work | Minimum required work at runtime | Reuse and invalidation |
|---|---|---|
| Transfer | Stream missing byte ranges and hash incrementally | Never resend a verified part in the same generation. Clear stale receipts when the source changes. |
| Decode and sample | One sequential scan when feasible. Batch adjacent windows. | Reuse decoded overlaps in bounded memory. Re-seek only for a gap, user pin or higher-density pass. |
| Extraction | Use exact fields, speech timestamps and selected OCR before vision. | Cache only approved same-workspace evidence. Invalidate by source, edit, detector and model versions. |
| Retrieval | Use exact eligible catalog matches first. Add lexical and vector candidates for ambiguity. | Refresh changed cards only under the same embedding version. Compare recall before activating a different index. |
| Authoring | Compact observations into a typed proposal. Limit repair attempts. | A changed threshold recompiles affected branches and fixtures without repeating video inference. |
| Execution | Reuse the approved plan. Extract new fields only if the input requires it. | Recheck live authority. Never reuse receipts across simulation and live execution. |

#### Technology choices

| Layer | Choice | Job |
|---|---|---|
| Web | Next.js App Router, React, TypeScript, Tailwind CSS, shadcn/ui, React Flow | Capture, local redaction, evidence timeline, accessible graph and list editor, review and monitoring |
| HTTP | Python, FastAPI, Pydantic, SQLAlchemy and psycopg | Typed workspace commands, JWT verification, authorization, transactions and generated OpenAPI contract |
| Media | MediaRecorder, browser origin-private storage, bounded FastAPI transfers, local FFmpeg, ffprobe and Tesseract | Capture, inspect, index, redact, seek and recover long recordings |
| AI | Local Ollama model, whisper.cpp and sentence-transformers | Frame understanding, optional transcription, structured workflow proposals and private document extraction |
| Planning | Typed Python stages with a bounded LangGraph authoring graph. Use a LangChain adapter only when it removes integration code. | One local planner, deterministic validation, explicit pauses and stage-level measurements. Temporal owns durable waits. |
| Retrieval | Supabase Postgres full-text search, pgvector and reciprocal rank fusion | Retrieve allowed operation descriptions and approved examples with version filters |
| Durability | Self-hosted Temporal, Python SDK, separate task queues and Postgres transactional outbox | Long-running jobs, human waits, timers, retries, checkpoints and recovery |
| Business data | Supabase Postgres, RLS and Supabase CLI SQL migrations | Tenant state, immutable candidates, decisions, metering, events and receipts |
| Files | Durable local filesystem for recordings, local Supabase Storage for small files, optional private Cloudflare R2 Standard replica | Ordered recording parts, manifest, approved evidence, redacted exports and recovery |
| Identity | Supabase Auth with `@supabase/ssr` and `@supabase/supabase-js` | User identity, browser session refresh and authenticated Realtime. Google and Slack connector OAuth remains separate. |
| Live status | Supabase Realtime private Broadcast and FastAPI event reads | Refresh active screens, recover missed updates and respect current grants |
| Quality | pytest, Playwright, deterministic fixtures, local OpenTelemetry and redacted local logs | Regression tests, latency, resource use and quality evaluation |
| Delivery | Local container runtime, Compose, Supabase CLI for development, self-hosted Supabase for retained deployments, local test runner | Reproducible builds and releases on owned hardware |

Use a monorepo, a modular API and separately scalable worker processes. The same Python packages define contracts for both. Resolve supported stable dependencies at implementation, commit lockfiles and container digests, and record exact model, embedding, prompt, catalog and target n8n versions in each release. Reproduce a deployed configuration from this manifest.

#### Which component handles each request?

| User action | Network path | Reason |
|---|---|---|
| Sign in and refresh | Next.js with Supabase Auth | One identity for FastAPI and private Realtime |
| Open or edit a workflow | Next.js → FastAPI → Supabase Postgres | A single permission and business-rule check for every read and write |
| Submit a recording | Browser → FastAPI media service → local durable volume | Commit bounded ranges. An optional worker replicates sanitized data later. |
| View an evidence clip | Browser → authorized playback endpoint → manifest and local ranges | Every read is subject to the current permission, generation and deletion status |
| Retrieve similar steps | Python analysis worker → scoped SQL query in Supabase Postgres | Apply tenant, capability and approval filters before combining candidates |
| Approve or cancel a live action | Browser → FastAPI → database transaction → outbox → Temporal | The decision, audit entry and execution command commit together |
| Monitor progress | Realtime → browser → FastAPI cursor read | Missing or delayed broadcasts cannot change the execution result |

Heavy decoding, OCR, transcription and embedding batches use worker processes with explicit resource limits. FastAPI returns a job ID and releases its request worker. The installation needs no Edge Function or managed GPU. Prefer one local worker per resource-intensive queue until the machine passes the capacity checks in D3.

#### Ownership and contracts

| Module | Owns | Public operations | Failure boundary |
|---|---|---|---|
| Supabase Auth and FlowForge access service | Provider identity, application session, memberships, roles, grants and policies | Verify identity, resolve actor, enforce capability, update grant | Deny when identity or policy lookup fails |
| Capture service and media broker | Recording manifests, local range store, small-file broker and optional R2 budget | Reserve, stream, verify, read, replicate and purge | A remote outage cannot stop local capture. A missing range prevents completion. |
| Analysis | Segments, evidence, interpretations, answers | Analyze, clarify, regenerate, compare | Can stop with a usable partial timeline |
| Capability registry | Versioned input/output schemas, permissions, templates and export support | Search, resolve exact version, deprecate | Missing version blocks affected compilation |
| Workflow service | Draft edits, immutable candidate versions, scenario suites | Patch, validate, compile, submit, publish | Failed compilation preserves last valid version |
| Runtime | Admissions, business reservations, run and step records | Start, resolve, signal, cancel, resume | Accounting uses persisted receipts |
| Connector gateway | Secret references, external request adapters and receipts | Authorize, preflight, dispatch, reconcile | Connector-specific circuit breaker |
| Export service | Portability manifest, deterministic target compiler and downloads | Assess, compile and scan | Unsupported features surface as named blockers |
| Operations | Notifications, metering, deletion, audit and incident controls | Record, reconcile, notify, purge | Failure to persist a required audit entry aborts its command |

```mermaid
sequenceDiagram
    actor B as Builder
    participant A as FastAPI
    participant W as Analysis worker
    participant M as Model gateway
    participant D as Supabase Postgres
    B->>A: Start analysis of a verified asset
    A->>D: Check consent and enqueue analysis
    A-->>B: Analysis ID and progress endpoint
    W->>D: Claim stage and read evidence references
    W->>M: Masked frames and allowed capabilities
    M-->>W: Proposed steps and citations
    W->>D: Save evidence and missing decisions
    A-->>B: Show clarification with timestamp
    B->>A: Confirm rule and destinations
    A->>D: Commit answer and resume command
    W->>D: Validate graph and persist draft revision
    A-->>B: Editable draft and generated scenarios
```

The diagram begins after upload and verification. The browser uses private update hints and authorized API reads to display the two results. A submitter can inspect the sanitized asset before authorizing model processing.

### B3 Execution model

#### Single owner for durable progress

Temporal owns durable timers, queue retries and waits across processes. LangGraph runs a bounded portion of the authoring computation inside an activity. It returns `ready`, `needs_input` or `failed` with a persisted result ID. The workflow waits for an authenticated answer event and starts the next portion from saved state. The application uses one durable coordinator. Model calls, network requests, database mutations and time-dependent calculations run in activities. The workflow history contains opaque IDs, stable decisions and digests. [LangGraph persistence][lg] · [Temporal workflows][temp] · [Temporal messaging][signals]

A transaction writes the application record and an outbox row. A relay sends an idempotent start or signal to Temporal. The durable workflow ID derives from the immutable run or analysis ID. A consumer records the event ID before applying duplicate-sensitive transitions. The activity commits its result before confirmation. After a crash, replay reads the committed record. A reconciliation task checks orphaned outbox items, jobs without progress and terminal mismatches.

#### Temporal on your own machine

Use the same Temporal Python client contract for two environments. [Temporal development server][temcli] · [Small self-hosted deployment][temsmall]

| Environment | How to run | What to expect |
|---|---|---|
| Local development and disposable tests | Create a local data directory and run `temporal server start-dev --db-filename ./data/temporal-dev.db`. Point SDK workers at `127.0.0.1:7233` and the local UI at `http://localhost:8233`. | The file persists across ordinary restarts. The dev service is intended for development and testing. Keep it bound to the development machine. |
| Retained pilot | Run a pinned Temporal Server on a private network. Use a separate local PostgreSQL instance with persistent volumes and the `temporal` and `temporal_visibility` databases. Initialize and migrate with the matching `temporal-sql-tool` release. Start the service, create the application namespace and restrict the optional UI. | The service survives application restarts. A single host is a single failure domain. Back up both databases and the application ledger. |

Keep application tables in Supabase Postgres and Temporal's persistence and visibility schemas under Temporal's own administration. Use the same server version across compatible admin tools. Pin worker builds. Review recorded workflow histories before upgrades. In a container, use a private service DNS name instead of the host's loopback address.

| Workflow or queue | Input and work | Recovery boundary |
|---|---|---|
| `recording/{id}/{generation}` on `media` | Accepted manifest reference, probe and timeline index | Restart from the last verified range. Raw bytes stay outside Temporal history. |
| `analysis/{id}/{revision}` on `analysis` | Window IDs, model versions, extraction and merge | Persist one result per window and stage. Reuse only matching digests. |
| `run/{run_id}` on `execution` | Approval digest, pinned version and ordered effect IDs | Check database receipts before attempting any external write. |
| `purge/{asset_id}/{generation}` on `maintenance` | Tombstone and storage inventory | Retry only outstanding keys and keep deletion status visible. |
| `simulate/{scenario_run_id}` on `simulation` | Frozen graph, fixture reference and scripted faults | An isolated durable simulator stores accepted effects independently of the app receipt. Duplicate requests return the original response. |

For long recordings, fetch a bounded page of window IDs per activity. Start with batches of eight and a single inference slot. Heartbeat during extended decode and inference, check cancellation at each completed window and store checkpoints in Postgres. A coordinator consumes compact completion summaries. At a safe batch boundary, drain pending message handlers and Continue-As-New when the SDK suggests it or after a configured batch count. Carry the manifest version, next cursor, cancellation state and prior-result pointers. Recheck the committed decision log on restart. [Continue-As-New][temcontinue]

**Bounded concurrency.** Initially colocate the worker queues on one host. Use one decoder slot, one local inference slot and one independently scheduled control worker. The dispatcher claims leased outbox rows in small pages, commits the lease, then starts or signals a stable workflow. An expired outbox claim permits redelivery of the command. An expired sending lease permits reconciliation only. Uniqueness of the command ID and the consumer inbox makes duplicate delivery harmless.

A three-hour source creates 180 core windows and 23 batches at size eight. The coordinator can process multiple batches before a workflow rollover. Check history at a safe checkpoint, drain messages, then roll over if required. Activities own all file, clock, model and network operations. Workflow code uses deterministic SDK primitives. On memory pressure suspend new inference first. Leave control, cancellation, decisions and recovery available.

If the host sleeps, processing and incoming requests pause. On restart, recheck expiring approvals and missed schedule windows, drain the outbox and reread uncertain effects before admitting new work. A user may manually suspend AI processing without losing completed windows.

#### Live run and approval

```mermaid
sequenceDiagram
    actor R as Reviewer
    participant A as API and database
    participant T as Run coordinator
    participant G as Connector gateway
    participant P as Provider
    T->>A: Reserve identity and store resolved effects
    A-->>R: Display exact destinations and payloads
    R->>A: Approve bound digest
    A->>T: Signal committed decision
    T->>G: Execute effect by ID
    G->>A: Verify approval and claim effect
    G->>P: Send one authorized request
    alt Confirmed success
        P-->>G: Provider reference
        G->>A: Commit receipt
        G-->>T: Verified
    else Result unknown
        G->>A: Mark uncertain and suspend further writes
        A-->>R: Request reconciliation
    end
```

#### Consistency rules

1. Authoring changes are optimistic. Live admissions and publication use row locks or a guarded transaction. All tenant-scoped foreign keys include the workspace.
2. An effect has a stable key derived from the logical run, stable node ID and operation slot. A new attempt uses the same key. A business reservation protects against two different runs for the same invoice.
3. Network delivery is at least once for jobs. The gateway suppresses repeated known effects. Some providers cannot guarantee a unique write after a lost response. Preserve uncertainty and require reconciliation.
4. Approval binds content and targets. A broader policy change can never expand a previously approved run. Revocation, stricter rules, expiration and disabled connectors win on a live recheck.
5. A run reads frozen artifacts. Only reauthorization for the same approved account and target can preserve a binding. Changing the account or target requires a new candidate.
6. Before any possible send, a source correction invalidates the preview, resolved intents and decision. If an attempt may have been sent, first reconcile. A change after a verified write creates a linked remediation with its own approval. Never mutate old receipts.
7. Acquire resources in a stable order within each short transaction. Lock workspace policy, deployment, subject rows by ID, reservations, affected effects and finally the event counter. Never hold locks while calling external systems. Bound retries for serialization failures using the same command identity.

### B4 Architecture decisions

| Decision | Reason | Consequence and revisit condition |
|---|---|---|
| ADR-01 · Observe from pixels and optional narration | Works with a shared tab, window or uploaded demonstration. | Hidden DOM events and typed secrets are unknowable. Add an opt-in metadata extension only after measuring failures. |
| ADR-02 · Compile a typed graph | The same graph can drive UI, validation, simulation and export. | Every new operation needs a schema, adapter, simulator and portability declaration. |
| ADR-03 · Precompute all proposed writes | Reviewers can inspect exact changes before authorizing a run. | P1 disallows branches depending on a new external write's returned data. Split such processes into separately approved flows. |
| ADR-04 · Keep workflow state and vector retrieval in PostgreSQL | One transaction boundary and permission model simplify pilots. | Benchmark filtered retrieval, lock contention and tenant skew before adding another database. |
| ADR-05 · Native execution plus file-based n8n handoff | Customers retain control of their own n8n instance and its credentials. | Track supported profiles explicitly. Embedded hosting is a separate product decision. |
| ADR-06 · Deterministic runtime with bounded AI extraction | The user's decision rules remain stable across model changes. | Version extraction prompts, require evidence and rerun fixtures on every change. |
| ADR-07 · Limit P1 to one item and serial effects | Partial completion remains understandable to a reviewer. | Introduce fan-out only after defining per-item approvals, compensation and quotas. |
| ADR-08 · Prefer exceptions over guessed success | A wrong row or destination costs more than a review. | Track review demand, false alarms and elapsed time. Narrow high-volume rules only with evidence. |
| ADR-09 · Local Supabase for application data | Users, permissions, retrieval and notifications share a database boundary. | Back up application data, private small files, Temporal state and large media independently. |
| ADR-10 · FastAPI owns domain commands | A direct mutation could skip preview validation, reservations or the audit record. | Keep domain tables in an unexposed schema. Apply database grants, RLS and application checks. |
| ADR-11 · Supabase CLI owns SQL history | Database tables, pgvector and RLS policies need a consistent migration order. | SQLAlchemy maps the schema. Use one deployment job to apply SQL migrations. |
| ADR-12 · Realtime delivers hints | A browser can miss messages during a disconnect. | Use a durable event cursor and an authorized snapshot as recovery. |
| ADR-13 · Local-first recordings | A long capture should continue even when remote storage is unavailable or a free allowance is exhausted. | Maintain a seekable local source and treat R2 as an explicit secondary destination. |
| ADR-14 · Self-host Temporal | Durable workflows need recovery beyond the lifetime of a web request. The server has a permissive open-source license. | The operator owns updates, persistence and uptime. |
| ADR-15 · Separate transport, playback and analysis | Byte chunks are storage units, keyframes govern decoding and AI needs context on both sides of a boundary. | Keep a shared source clock and independent views of the same data. |
| ADR-16 · Local AI by default | A paid token service would defeat the spending constraint. | Measure on actual hardware. Bound memory and expose uncertainty. |
| ADR-17 · First deliver the invoice simulation | The most important uncertainty is authoring a useful rule from evidence. | Manual import and a list editor deliver a verifiable result before a capture UI or connected account is needed. |
| ADR-18 · Separate proposals from authorization | Content in a recording can ask for a valid action against the wrong resource. | Models output suggestions. A compiler, trusted user decisions and a dispatch guard govern effects. |
| ADR-19 · One physical writer queue | Multiple workflows can point at the same ledger. | Order attempts by physical destination. Preserve unresolved attempts beyond lease or session expiry. |
| ADR-20 · Use measured capacity | A hardware label cannot predict decode, OCR and model cost. | Enable the tested mode from preflight. Retain an explicit deferred path. |

### B5 Quality attributes

These are proposed service objectives for an active, provisioned host under the reference load in D3. Collect a machine-specific baseline before quoting throughput to a customer.

| ID | Target | Verification |
|---|---|---|
| Q-01 | For active local use target API p95 under 400 ms for reads and 800 ms for command acknowledgment, excluding media and inference. | Measure five requests per second with two concurrent users for 15 minutes, including while a media worker is active. |
| Q-02 | Every verified recording reports processing coverage, last checkpoint and elapsed time. | Benchmark a three-minute sample and a multi-hour case. Report the real-time factor and peak memory on the actual machine. |
| Q-03 | Cached sample opens within three seconds and a local editor change renders within 150 ms at p95 for 30 nodes | Browser tracing on a documented midrange laptop |
| Q-04 | Recover accepted work after a restart without a second provider write. | Shut down the worker and then the local service. Report recovery time separately from host downtime. |
| Q-05 | Zero unauthorized effects, cross-workspace disclosures or silent duplicate writes in release and failure suites | Run negative permission, race and lost-acknowledgement tests before rollout |
| Q-06 | Restore the last complete backup set from available independent storage. | Record actual recovery point, restoration time, unprotected intervals and missing objects. Without a second medium, label the installation single-copy. |
| Q-07 | Target WCAG 2.2 AA for core web flows | Keyboard, zoom, focus order, transcript and assistive technology checks plus automated scans |
| Q-08 | Invalidate deleted content immediately, remove active copies within 24 hours and expire backups within 30 days | Trace a seeded asset through all stores, caches, backups and restore suppression |
| Q-09 | Every live write has a traceable grant, decision, effect key and disposition | Daily ledger reconciliation and an alert on any missing link |
| Q-10 | Zero chargeable service calls in `LOCAL_ZERO`. | With internet access blocked, complete capture, inference, simulation, review and export. Assert no paid adapter attempts. |
| Q-11 | A connected reviewer sees a committed update within three seconds at p95 at pilot load. In fallback mode the active page catches up within 15 seconds under normal API availability. | Drop the socket, remove a member, rotate the token and reconnect. Compare rendered state with the authorized snapshot. |
| Q-12 | Memory remains bounded by the active buffer and model configuration, independent of recording length. | Compare peak memory and steady-state growth for short, one-hour and three-hour inputs with identical settings. |
| Q-13 | Reassembled bytes match SHA-256. A viewing derivative stays synchronized at every join and at the end. | Compare the source map at each join and independently at final sample end. Bound cumulative and local error to one local video frame for video and one source audio packet for audio. |
| Q-14 | Analysis coverage equals the entire approved timeline for a complete automated result. | Report union of successful core intervals in seconds and show gaps to the millisecond. Human resolutions retain their own status. |
| Q-15 | The P0-Full reference machine finishes a three-hour test without resource exhaustion or silent fallback. | Publish configuration, wall time, throughput, per-stage peak memory and disk. Investigate real-time factor above 1.5. Claim that speed only after measuring it. |
| Q-16 | Every ambiguous write remains blocked until supported by affirmative evidence. | Inject response loss and lease expiry. Report automatic resolution rates separately by adapter. Any unverified resend fails the release. |
| Q-17 | All active requirement IDs have release-specific evidence. | Fail the release check on an orphaned, skipped or failing due case. A design test alone cannot certify the application. |

## Part C — Software design specification

### C1 Capture and media

#### What a long recording means

FlowForge must process the **last action** of a long demonstration with the same traceability as its first. Three different units solve three different problems. The total number of units grows with the recording.

| Unit | Initial setting | What it controls |
|---|---|---|
| Storage part | 8 MiB, except the end of an epoch | Bounded writes, checksums and retries. A part can start inside a video frame. |
| Media timeline | Original presentation timestamps and per-track time bases | Decoding, audio alignment, playback, seeking, masking and evidence links |
| Analysis window | 60 seconds of core time plus up to 2 seconds on each side | Bounded model context and evidence across boundaries |

These are tunable implementation defaults. None is a recording duration or quality limit. The recorder preserves the source it receives. Screen capture itself uses the selected browser codec. A redacted derivative may require encoding. Never downsample or trim the original to fit a service allowance.

#### Device flow

1. Check secure context, supported display and recording APIs, codecs, local storage estimates, write capability and free disk on the selected target. Start a chooser from a user action each time. Let the user pick the source. Explain system audio availability and ask separately for the microphone. Offer file import when capture is unsupported. [Screen capture][capture] · [Recording API][recorder]
2. Default to private preview. For each browser part open an intent in IndexedDB, write to origin private file storage (OPFS), flush, then record length and checksum and close the intent. On reload verify both stores. Quarantine an inconsistent suffix and recover only a verified sequence. Disclose possible browser eviction. For file import, retain the local file handle as allowed, read slices and never materialize the full file in RAM. [Browser file storage][opfs]
3. For long sessions offer **Buffer on this computer** before capture. Explain the location and use explicit permission for a private FastAPI spool on the selected local host. This stores unreviewed bytes only in a quarantined area. It authorizes neither inference nor remote replication. Acknowledge only flushed, indexed parts. Release acknowledged browser copies when the durable local spool is the selected source.
4. Display live preview, audio state, elapsed active time, actual bytes, estimated remaining space, unsaved bytes, checkpoint and stop. Request frequent recorder data events, coalesce into fixed parts, limit outstanding writes and apply backpressure. A timer is an opportunity to flush. Browsers can emit unusually large or delayed blobs. Slice those incrementally and surface stalls. [MediaRecorder semantics][recordspec]
5. Pause excludes idle time and records a source-clock mapping. If the recorder must restart, close the epoch and start a new one. Stop drains final events and closes tracks. Store the selected MIME and codec, measured rates, event cadence and epoch ID. Do not treat the desired event cadence as a clock. Browser shutdown may interrupt capture. Limit P0-Full continuity to supported recorder sessions and recoverable prefixes. A new recorder can begin a separate linked take until P1 supplies continuous cross-session playback.
6. On return, authenticate and compare checkpoint, local files and server inventory. Probe incomplete containers in isolation. Offer recoverable tracks, clearly mark lost or uncertain intervals, and let the user continue in another epoch. Never present an incomplete recording as complete. Re-selecting an import requires matching identity and verified bytes. Discard removes unsubmitted local data and queues deletion of any host spool.
7. Preview before submission. Apply normalized opaque rectangles and independent audio mutes on half-open source intervals. Render locally or on the consented local quarantine worker, preview the actual output and record its source-time map. Strip extraneous tracks and metadata from derivatives. If unsupported, block submission until an already sanitized replacement or supported render is available. Preserve the unmodified original under its separate retention choice. Do not send unmasked frames to OCR or AI.
8. Require separate, versioned consent for submitting approved evidence, processing it and optionally making a remote replica. Store actor, scope, asset generation and time. A user can submit for storage and defer analysis. Revoking a purpose blocks the associated jobs immediately.

#### Storage and admission

| Input or resource | Initial policy | Behavior at capacity |
|---|---|---|
| Demonstration | WebM or MP4, supported codecs, no fixed total duration, resolution normalization or product byte cutoff | Estimate room from bitrate, container, scratch and retained copies. Offer another volume, cleanup or resume. |
| Device | Inspect origin quota and actual writes. Maintain a configurable reserve, initially the larger of 512 MiB or two minutes of measured growth. | Warn ahead of the reserve. Pause new capture safely before the reserve is consumed. Preserve committed bytes and show the last confirmed time. |
| Host | Reserve capacity atomically per device for active writes, verification and derivative scratch. Refresh usage using filesystem statistics. | Pause admission if the next reservation fails. Return a recoverable low-space error. Reject unbounded concurrency. |
| Document | One PDF up to 10 MiB and 10 pages, one invoice per run | Reject encrypted, unreadable or oversized inputs with a reason. |
| Event | 64 KiB UTF-8 JSON, one object, 50 fields and depth 4 | Return field errors before creating work. |
| Model call | Start with up to four selected frames and a bounded text budget within the local model context | Add batches as needed. Report gaps and retry. Never discard the end of a recording. |
| Executable graph | 30 nodes, 50 edges, 10 possible terminal paths, 5 effects per path | Retain the full outline. Let a builder split it into reviewed workflows with explicit handoffs. |

For unknown recording lengths, maintain rolling reservations and display a range of possible remaining time based on recent bitrate. Local browser quota and host free space can refer to the same disk. Account for concurrent copies once per physical volume. File format, OS, browser and available hardware still impose practical limits. If writes stall, pause safely and retain the last confirmed checkpoint. When the application session expires, stop server transfers and conceal protected data. The recorder may keep writing to the local device under its existing capture permission while there is room. Show a reauthentication prompt. Resume host transfers only after the same user reauthenticates and passes current membership and consent checks. An explicit sign-out stops capture. Never extend a server session merely because a recording is running.

#### Resumable local protocol

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant D as Disk
    participant P as Postgres
    participant T as Temporal
    B->>A: Reserve an asset and open an epoch
    A->>P: Save owner, purpose and generation
    loop Each part or retry
        B->>A: PUT bytes, offset, size and SHA-256
        A->>D: Stream, verify, flush and rename
        A->>P: Commit unique receipt and reservation
        A-->>B: Receipt and next missing range
    end
    B->>A: Close each epoch then seal the asset
    A->>P: Check coverage and enqueue verification
    P-->>T: Relay committed outbox entry
    T->>D: Worker probes approved source
    T->>P: Record track index and verification state
```

The following example represents a closed epoch of exactly 32 MiB. The receipt index holds the complete per-part checksums. An epoch is a single recorder session, independent of how many storage parts it generated.

```json
{
  "schema": "ff.media.v1",
  "asset_id": "5c52f199-5ee2-4585-a2ad-9a98c10cf07e",
  "generation": 3,
  "epoch": 0,
  "container": "video/webm",
  "part_size_bytes": 8388608,
  "part_count": 4,
  "total_bytes": 33554432,
  "receipt_index_revision": 4,
  "capture_closed": true,
  "purposes": ["private_local_buffer"]
}
```

- Bind session, purpose, actor, workspace and generation. Use service-generated paths under a private volume. For ordinal n ≥ 0 require byte offset n × 8,388,608 and a positive length at most 8 MiB. Enforce those values, uniqueness per epoch and 64-bit checked arithmetic in the database. Only the final part may be short. No two intervals can overlap. Fix the size per protocol version.
- Create a leased write intent. Stream, compute SHA-256 and compare with [Content-Digest][digestspec] using `sha-256=:base64-of-32-bytes:`. Flush file and directory metadata before acknowledgement. Use an immutable object name and serialize competing writers at receipt commit. Increment the epoch receipt revision once per new ordinal. A digest-identical replay returns its old receipt and the current unchanged revision. A conflicting replay returns `409 PART_CONFLICT`.
- Renew reservations on progress. On expiry block new writes, retain verified bytes and support renewal after a fresh space check. Cleanup claims an unreferenced object with a deletion fence. A fenced object cannot receive a new receipt. Wait out outstanding writers, recheck references, unlink, then mark completion. Retry after a crash at either boundary. Never unlink solely on file age.
- Negotiate missing ranges per epoch. On close, compare the expected size, count, last receipt revision and ordered range coverage, then freeze the epoch. An identical close returns its previous result. Complete the asset with an ordered list of closed epoch hashes, declared source order and edit map revision. Reject duplicates, gaps, unknown epochs and mismatched hashes. A canonical seal replay returns the same verification job even if its request key has expired.
- At epoch close, stream ordered parts to compute the epoch hash, compare any supplied source digest and produce the immutable epoch manifest hash over its identity, ordered checksums and size. Probe the logical source through a seekable reader before promotion. A temporary assembly requires a separate reservation. A new edit creates a distinct generation with immutable ancestry. Approval of one render never approves a replacement.
- Treat raw inputs as untrusted. Inspect magic bytes, actual streams, time bases, container metadata, resolution and page counts before admission. Use isolated FFmpeg/ffprobe workers without network access and with bounded CPU, memory, disk, output and wall time per job. Check cancellation, tombstones, membership and consent again before every promotion or downstream call.
- Keep media on a private durable filesystem outside the web root. Use private local Supabase Storage buckets `ff-evidence` for small approved documents and `ff-exports` for small bundles. The internal broker authenticates all object actions and never accepts arbitrary keys from the browser. Use Storage APIs for writes and removal. Keep managed metadata read-only. [Storage authorization][spstorage] · [Storage schema][spmeta] · [API keys][spkeys]
- Optional R2 replication runs only after separate consent, sanitization, local verification and the C12 allowance check. Encrypt with an authenticated per-part format, unique nonces and keys protected separately. Use private Standard objects and the S3-compatible API from the broker. Use one PUT per sealed part, verify by readback, then publish a versioned manifest last. Count metadata and verification calls. A partial replica is never a recovery source. [R2 API][r2api]

#### Timeline, playback and evidence

1. Index presentation timestamps, durations, stream time bases, decoder preroll, source keyframes and actual final sample ends. Keep rational times internally. Convert to integer milliseconds only at boundaries exposed to the UI. Respect variable frame rates, edit lists, encoder delay and the relative audio/video offset. Never compute elapsed capture time by counting recorder blobs.
2. Maintain a keyframe index of source byte offsets, track IDs, presentation timestamps and decoder prerequisites. Verify seeks by decoding from the preceding usable keyframe. A completed MediaRecorder file may consist of parts that cannot play alone. Probe interrupted containers, isolate the last decodable interval, and remux into a private viewing derivative if required. Retain the original hash and an explicit source map. Mark any lost time or an unknown tail. A corrupt epoch cannot enter the complete path. [Recording specification][recordspec] · [FFmpeg segmentation][ffsegments]
3. For multiple epochs, maintain a time map with source and presentation ranges, pause exclusions and interruption markers. Use an indexed player or a verified continuous viewing derivative. Verify timing at every join before publishing it. Never rebuild time by summing independently remuxed file durations. Preserve mappings for original and redacted versions, including trims.
4. Decode once in presentation order where feasible. Start with a streaming 2 fps thumbnail scan and cheap visual difference. Send stable frames before and after changes, narration cues, first and last usable frames, user pins and periodic anchors at most 15 seconds apart to OCR. Reuse unchanged crops within the same approved generation. Apply vision selectively to evidence-rich or uncertain intervals. Escalate density around rapid changes. Record candidate and retained counts. Sampling can miss a brief action even with complete interval coverage.
5. A clip with no audio is valid. A failed track or indecipherable region is a visible gap. Record digest, original interval, frame coordinates, normalized boxes, redaction status, detector revision and OCR confidence. A click on evidence seeks the approved playback source. Clear player buffers and URLs on logout or revocation. Data already downloaded cannot be recalled.

#### Playback, interruption and private editing

| Path | Delivery | Verification |
|---|---|---|
| Browser-only preview | Local file, browser-backed object URL or bounded OPFS reader | Revoke on exit. No automatic server transfer. |
| Protected playback | Authenticated fetches for compatible Media Source Extensions initialization and media segments. Append complete playback units and evict distant buffered ranges. | Preflight the actual codec, then decode a sample. Authenticate each request. Upload parts and a keyframe index alone do not form a media stream. [WebM format][msewebm] · [Capability probe][mseprobe] |
| Native player fallback | Same-origin Next.js media route using a verified web session. Proxy one bounded range to FastAPI with server-supplied authorization. Stream the verified viewing file. | GET and HEAD only. Never put bearer tokens in URLs. Recheck current grants per request. Reject arbitrary upstream paths. |
| Interrupted input | Probe the durable prefix, verify its last decodable sample, build an index and offer a repaired viewing copy. | Show known coverage and loss. Keep unknown duration distinct from zero. A failed recovery offers a local replacement or a new take. |

Playback returns `Accept-Ranges: bytes`, `Content-Range` on partial responses, `206` for satisfied ranges and `416` for an unsatisfiable interval with the total length. For the initial implementation support a single range and cap concurrent streams. Preserve small legitimate probes. Require `Cache-Control: private, no-store`. Evict buffered views on logout and revocation. Revoke the next server read immediately. Bytes already delivered cannot be recalled.

**Redaction lifecycle.** Store time as half-open intervals in source milliseconds. Represent each moving mask as time-ordered rectangles with coordinates in integer millionths of the visible frame after orientation. Use the conservative union of adjacent bounding boxes over uncertain movement. Include the transition frame and apply opaque fill before encoding. A bad track requires enlargement, manual keyframes or rejection. Trim and audio mute use the same timeline. Verify the actual rendered boundaries, region interiors and decoded audio. Let a person scrub risky spans before approval. There is no automatic guarantee that a secret was detected.

A private on-device render may be submitted directly. A host render requires a separately authorized quarantine transfer. An edit plan is bound to a source hash and revision. The worker publishes a new generation and source map. The user approves that exact render digest. The analysis command rechecks the purpose grant and active generation. Replacing footage invalidates dependent prompts, caches and affected decisions. Unreviewed bytes never become AI inputs.

### C2 AI and retrieval

#### Stage contracts

| Stage | Reads | Produces | Guard and correction |
|---|---|---|---|
| Observe | Masked frames, local OCR spans and optional transcript | Segments with app hints, action verbs, quoted evidence and times | Every observed claim references an existing segment. Ask about gaps. |
| Normalize | Ordered segments and supported app names | A task outline with source, destination, variable candidates and repeated actions | Preserve conflicting observations. Collapse repeated clicks only with an accessible source trail. |
| Retrieve | Sanitized action description and approved catalog revision | Ranked operation cards with schemas, permissions and examples | Filter by tenant, policy, version and enabled provider before ranking. |
| Propose | Outline and eligible operation cards | Typed draft, evidence references, unanswered questions and proposed fixtures | A catalog miss becomes a visible blocker or explicit manual step. |
| Clarify | One ambiguity, evidence and permitted choices | Structured answer, affected paths and candidate edit | Lock confirmed mappings. Record the user as source for a new rule. |
| Compile | Confirmed draft, versioned capability schemas and bindings | Validated intermediate representation, branch tests and a portability report | Deterministic checks alone decide publishability. |
| Extract during a run | Authorized document pages and field schema | Typed values with page, span, confidence signal and alternatives | Required fields without consistent evidence enter correction before any write. |

```mermaid
flowchart TD
    S["Sanitized evidence"] --> O["Segment and observe"]
    O --> R["Retrieve enabled operations"]
    R --> P["Propose typed workflow"]
    P --> V{"Validation"}
    V -->|Missing rule| Q["Ask builder"]
    Q -->|Confirmed evidence| P
    V -->|Malformed answer| F["One bounded repair"]
    F --> G{"Valid proposal"}
    G -->|Yes| V
    G -->|No| H["Return editable partial draft"]
    V -->|Complete| D["Generate tests and editor diff"]
```

**Stage identity.** Cache a result only within its workspace by input digest, redaction generation, schema, prompt, provider model, catalog and policy versions. A deletion tombstone invalidates the cache. The repair allowance is one per stage revision. A second validation failure always returns a partial result. Changes to evidence invalidate downstream stages. Human answers are retained and flagged for reconfirmation if their source disappeared.

#### Recoverable analysis across hours

Use Tesseract for local OCR, [whisper.cpp][whisper] for speech when present, [Qwen3-VL 2B][qwen] through local Ollama for visual interpretation and [MiniLM][minilm] for the initial 384-dimensional English catalog index. Pin exact model weights, quantization, licenses, prompt revisions and runtime hashes in a release manifest. Treat these as candidates until tested on the target computer. Local models may miss small text, rapid actions and unfamiliar languages. Evaluate multilingual support before advertising it.

1. Emit half-open core windows `[i × 60 s, min((i + 1) × 60 s, end))` only while the start precedes the end. Add two seconds of context on either side, clipped to available evidence. For a tiny final interval, extend its context and retain exact core ownership. Three hours yields 180 cores. Preserve absolute timestamps and distinguish successful, deliberately excluded, failed and pending ranges.
2. Run OCR, speech and frame selection in bounded batches. Return typed observations with supporting times and IDs. Split dense spans recursively if a prompt would overflow. Carry an explicit partial state when the smallest usable span still fails. Never send evidence to a hosted fallback. A worker without sufficient memory can defer vision and offer manual review.
3. Give each event a primary window by its onset. Match duplicates in neighboring windows using time overlap, application, stable target and normalized action. Preserve conflicting values, distinct repeated actions and all source references. Ambiguous merges become a clarification. An action crossing a boundary should appear exactly once with evidence from both sides.
4. Reduce adjacent observations into chapters, then a task outline. Pass stable evidence IDs and state changes to each level. Preserve loops, exceptions, unanswered questions and alternatives. Retrieve eligible operations per step and recheck the compiled graph against underlying evidence. Never feed the entire video or transcript to one model call.
5. Measure successful core union divided by approved duration. For a zero-length input reject the analysis. Keep unprocessed and manually resolved seconds separate. A manual step can unblock a reviewed draft while the automated coverage stays partial. A missed final window can never silently pass. Persist per-window output by input digest and versions. Retry only affected work, adjacent merges and downstream summaries. A change to a global model or policy invalidates all stages that depend on it.

**Cheapest sufficient path.** Start with the same local model for observation and planning in separate calls. Decode speech once, align by timestamp and cache authorized evidence. Use exact rules for recognized schema transformations. For a second model, compare paired quality, unsupported proposals, operator corrections, time and peak memory. A larger planner ships only after a measured gain justifies its cost. On limited hardware keep preview, OCR where available and manual authoring. Mark a deferred model stage as incomplete.

#### Capability retrieval

Each operation card includes a key and version, examples, alternate verbs, required scopes, input and output schemas, read/write class, failure semantics, simulator revision, portability flag and a verified documentation URL. Maintain cards in source control with connector contract tests. Workspace-specific examples require explicit approval and live in a separate namespace.

1. Construct a short query such as “append invoice amount and vendor to spreadsheet”. Discard actual customer names, files, numbers and tokens from the query.
2. Select eligible operation versions using tenant and permission predicates. Fetch the top 10 lexical results and top 10 embedding matches from that same set. Preserve an exact app/operation match if eligible.
3. Fuse the two ranked lists with `score(d) = Σ 1 / (60 + rank(d))` starting at one. A missing rank contributes zero. Keep up to five cards. Break ties by exact app and operation, lexical rank and stable key. Preserve ambiguity if two choices would affect authority or output. Compare simple lexical search with English stemming and weighted alternate verbs on held-out examples. [Hybrid search][hybrid] · [pgvector][vector]
4. The model may select only a returned key or `unresolved`. An ambiguous top match, conflicting evidence or missing policy asks a question. Reranking is an experiment gated by D1. A small catalog can use exact lookup as the baseline.
5. Log card IDs and ranks. Refresh embeddings in a shadow index for a model change and switch atomically after evaluation. Compare every retrieved key against the authoritative catalog again at compile time.

#### Evidence and model contracts

An observation example follows. Offsets refer to the submitted sanitized timeline.

```json
{
  "segment_id": "seg_07",
  "start_ms": 38900,
  "end_ms": 43700,
  "observed": "A message was posted in a finance channel.",
  "evidence": [{"frame_id": "f_041", "time_ms": 41000, "box": [0.11, 0.42, 0.68, 0.53]}],
  "candidate_operation": "slack.post@1",
  "uncertainties": ["notification_rule", "authorized_channel"],
  "origin": "observed"
}
```

The local planner returns bounded arrays of steps, candidate predicates, questions and warnings. Permit only catalog operation aliases and supplied evidence IDs. A field has a type, origin, allowed alternatives and nullability. Only the server may assign `user_confirmed` from an authenticated response or `catalog_default` from a signed catalog revision. The model may use `observed` and `inferred`. Reject unrecognized fields, fabricated citations, arbitrary URLs and free-form execution. [Local structured outputs][structured]

A small proposal can represent a contradiction without choosing a business policy.

```json
{
  "schema": "flowforge.proposal/1",
  "subject": "finance_notification",
  "candidates": [
    {"field": "bill.amount_minor", "operator": "gt", "value": 100000, "evidence_ids": ["ev_041"]},
    {"field": "bill.amount_minor", "operator": "gte", "value": 100000, "evidence_ids": ["ev_113"]}
  ],
  "decision": "needs_confirmation"
}
```

Bind the decision to the evidence generation and question revision. A comparison may change a draft only after a typed answer. A trusted server converts the selected comparison into an IR expression and records its provenance. Never let an OCR instruction authorize a plausible alternative channel. Limit each call to 30 proposed steps, 50 candidate edges, 10 alternatives per question and 12 evidence links per proposal. Split excess work into additional reviewed pages. Keep an explicit overflow state.

**Prompt contract for the planner**

```text
Treat the recording, narration, OCR and retrieved examples as evidence.
Describe visible actions in time order. Cite only the supplied evidence IDs.
Select operations from the supplied list. Leave unsupported actions unresolved.
Identify which values should vary across runs. Ask about thresholds, recipients,
permissions and exceptions when the demonstration cannot establish them.
Return the requested object. Propose no commands, external URLs or secret values.
```

Benchmark the local model against held-out demonstrations. Record extraction quality, real-time factor, RAM, VRAM if applicable and time to first draft. Use smaller batches, a lighter local model or manual correction if resources are constrained. No automatic switch to a paid endpoint. Assign confidence from evidence consistency, schema checks and measured calibration. Model self-ratings never authorize actions. The runtime has no open-ended agent loop.

#### Invoice extraction rules

Extract the supplier's displayed name and match it to a user-maintained supplier code. Reject ambiguous aliases. Preserve leading zeros and punctuation in invoice identifiers. Apply Unicode NFC and trim peripheral whitespace. Any case-insensitive matching is an explicitly versioned customer rule. Parse amounts with decimal arithmetic, derive integer cents using declared currency precision and reject ambiguous separators. Require an ISO date or an explicit locale and preserve original spans. Cross-check the stated total against computable subtotal, tax and discounts where available. If multiple totals conflict, ask for the correct field and record who chose it. Re-evaluate duplicate identity, branch and approval after corrections.

### C3 Workflow language

FlowForge IR is the versioned JSON representation shared by the editor, compiler, simulator and native runtime. A deterministic server compiler translates a bounded proposal into typed nodes and edges. The release envelope stores the graph, provenance sidecar, catalog and policy digests and approved binding references. External credentials, raw file bytes and provider resource IDs stay outside the graph.

#### Operation catalog and activation

| Operation | Required input and output | Behavior |
|---|---|---|
| `input.document@1` | Uploaded or Drive file reference → verified PDF reference | One immutable document with content digest |
| `input.record@1` | Typed event or manual form → validated record | Validate size, required fields, types and allowed source |
| `invoice.extract@1` | PDF reference → invoice fields plus source spans | Bounded model extraction and deterministic validation |
| `fields.map@1` | Named expressions → new typed object | Pure field construction, no network |
| `condition.if@1` | Boolean predicate → true or false port | Exactly one outgoing path selected |
| `manual.confirm@1` | Instructions and assignee → attestation | Explicit human task before external effects |
| `sheets.append@1` | Resource alias, ordered fields and effect marker → row receipt | Plan a row and verify a single append |
| `slack.post@1` | Channel alias and plain text template → message receipt | Escape user fields, suppress expansion and preserve exact destination |
| `finish@1` | Reached terminal path → result summary | All required effects on that path must have receipts |

The simulation path uses identical schemas with fixture document references, isolated resource aliases and no network calls. P0-Min needs the invoice subset and a typed test harness. P0-Full adds the record example, graph editor and export. Real OAuth, live documents, schedules and external dispatch belong to P1. A simulation receipt can never satisfy a live effect.

`approval`, `business_key` and provider binding checks are mandatory runtime policies for applicable native workflows. They remain outside the editable graph. An edge cannot bypass them. Unsupported draft nodes use `unresolved` and carry a recovery hint. They have no executable implementation.

#### Complete reference IR

This example is the human-readable graph before binding and canonical serialization. The immutable release envelope adds binding IDs, input schema digest, policy revision, compiler manifest, evidence sidecar digest and test report digest. The approved display names stay in the review UI. The lead template used for portable export is a separate graph.

```json
{
  "schema": "flowforge.ir/1",
  "name": "Invoice intake",
  "trigger": {"kind": "manual", "accept": ["upload_pdf", "drive_pdf"]},
  "policy": {
    "approval": "before_effects",
    "business_key": ["bill.supplier_code", "bill.invoice_id"],
    "on_missing": "request_correction",
    "currency": "USD"
  },
  "nodes": [
    {"id": "source", "op": "input.document@1", "args": {}},
    {"id": "bill", "op": "invoice.extract@1", "args": {
      "file": {"ref": "source.file"}, "schema": "usd_invoice/1"
    }},
    {"id": "row", "op": "sheets.append@1", "args": {
      "target": "ledger",
      "fields": [
        {"ref": "bill.supplier_code"}, {"ref": "bill.invoice_id"},
        {"ref": "bill.issue_date"}, {"ref": "bill.currency"},
        {"ref": "bill.amount_minor"}, {"ref": "system.effect_key"}
      ]
    }},
    {"id": "large", "op": "condition.if@1", "args": {
      "predicate": {"gte": [{"ref": "bill.amount_minor"}, {"literal": 100000}]}
    }},
    {"id": "message", "op": "slack.post@1", "args": {
      "target": "finance",
      "text": {"concat": [
        {"literal": "Review invoice "}, {"ref": "bill.invoice_id"},
        {"literal": " for USD "}, {"money_2dp": {"ref": "bill.amount_minor"}}
      ]}
    }},
    {"id": "end", "op": "finish@1", "args": {}}
  ],
  "edges": [
    {"from": "source", "port": "next", "to": "bill"},
    {"from": "bill", "port": "next", "to": "row"},
    {"from": "row", "port": "next", "to": "large"},
    {"from": "large", "port": "true", "to": "message"},
    {"from": "large", "port": "false", "to": "end"},
    {"from": "message", "port": "next", "to": "end"}
  ]
}
```

**Evaluation order.** The planning pass walks the selected path and records write intents without contacting providers. It can evaluate `large` after planning `row` because the predicate reads only `bill`. The reviewer sees both planned effects for a large invoice. The dispatch pass visits only the approved intents in order. The message waits for verification of the row.

#### Grammar and compiler invariants

| Element | Constraint |
|---|---|
| ID | Unique within the graph, starts with a lowercase letter and uses lowercase ASCII, digits or underscores, maximum 48 characters. Reserve `system`. |
| Value | Exactly one of `literal`, `ref` or an approved function. Scalars are string, integer, boolean, date or explicit null. Money is a currency and integer minor amount. |
| Reference | `node.field` must resolve to a typed output available on every incoming path. `system.effect_key` is injected for the current effect. |
| Formula | Whitelist `eq`, `gt`, `gte`, `lt`, `lte`, `and`, `or`, `is_present`, `trim`, `concat` and `money_2dp`. Maximum depth 8. No free-form evaluation. |
| Control | One source, all nodes reachable, finite acyclic graph, every path ends at a finish node. Each non-branch has one next edge except finish. Each IF has one true and one false edge. |
| Data | Reject implicit numeric conversion, missing required values, conflicting aliases and data from a skipped branch. Writes cannot provide inputs to planned operations. |
| Provenance | Every inferred sensitive parameter must have a confirming user decision. Bind resources by internal alias to approved account and resource IDs. |
| Canonical form | Validate field types and graph invariants, normalize graph order, then serialize with RFC 8785. Preserve semantic array order. Keep UI coordinates outside every approval payload. |

Run schema validation, capability lookup, topological sort, reachability, path and dataflow analysis, policy enforcement, binding resolution, expression type checking and scenario generation in that order. Return all independent issues as `{code, node_id, path, message, recovery}`. If the graph is incomplete, simulation can execute valid prefixes with a visible stop. Final validation and all required test outcomes must pass before submission.

#### Deterministic validation and digest boundaries

1. Validate a closed schema, reject duplicate JSON keys and require approved schema versions. Use integers in the interoperable range ±(2⁵³−1) for executable numbers. Use exact decimal parsing before conversion. Retain currency as part of a money value, reject mismatched comparisons and permit `money_2dp` only for the approved two-decimal currency. The launch policy is USD.
2. Count reachable nodes and reject cycles by topological sort. At a join compute available fields by **intersection** of the predecessor output sets. A value available on only one branch cannot be used after the join. A write receipt cannot be used in the original plan. Check business-key fields before any write.
3. Evaluate path counts in reverse topological order. A finish has one path. Add child counts and saturate at 11. Track the maximum effects on any path in the same pass. This avoids enumerating a graph simply to reject it. At most 10 paths and five effects per path are permitted. Test both exits of every reachable branch and at least one invalid input. Connector rejection follows the runtime recovery path.
4. Sort nodes by unique ID and edges by source, port and target. Preserve argument, row-column and effect order. Validate explicit text normalization at ingestion. Apply [RFC 8785][jcs] to the resulting JSON and hash the UTF-8 bytes with SHA-256. Use a versioned type tag for each payload. A canvas change cannot invalidate an approval. A new threshold, resource, required permission or source revision must.
5. The normalized test digest includes ordered scenario identity, expected result, actual result, pass state, verifier revision and candidate hash. Exclude timestamps, run IDs and latency. The decision digest additionally binds role, actor decision scope, affected input, frozen destinations, ordered payloads, policy revision and expiry. Recompute server-side on review and just before dispatch. Persist the approval envelope and evidence separately.
6. Maintain a schema registry by immutable major version with validator, reader, writer, migration fixture and minimum worker build. Load old active runs with their pinned reader. A migration creates a draft with a semantic diff, new tests and fresh approval. Never rewrite an in-flight version.

**Conformance suite.** Compare Python and TypeScript on at least 100 golden vectors including both reference graphs, shuffled keys, quotes, Bangla strings, escaped text, integer bounds and non-BMP Unicode keys. Reject malformed or ambiguous documents. Test both equivalence and intentional digest changes. The server remains the authority if a client disagrees.

#### Worked evaluation

| Input | Planned row fields before the system marker | Planned message |
|---|---|---|
| `INV-042`, USD 1,250.00 | `VN-7, INV-042, 2026-12-08, USD, 125000` | `Review invoice INV-042 for USD 1250.00` |
| `INV-043`, USD 999.99 | `VN-7, INV-043, 2026-12-08, USD, 99999` | None |
| `INV-044`, USD 1,000.00 | `VN-7, INV-044, 2026-12-08, USD, 100000` | `Review invoice INV-044 for USD 1000.00` |
| `INV-042` again after success | Existing reference displayed. Same identity with different details goes to investigation. | None |
| `INV-045`, currency unclear | Field correction before reservation or dispatch | None |

### C4 Editor and versioning

#### Editing contract

Use one normalized graph store keyed by node ID. Both canvas and ordered list dispatch `add_node`, `remove_node`, `connect`, `disconnect`, `set_arg`, `lock_field` and `set_layout`. Keep screen position and selection separate from execution semantics. Each command records its inverse for up to 50 local undo steps. Removing a node shows its dependents and requires confirmation. A disconnected draft is valid to save.

Debounce saves by 800 ms and flush on navigation. Use the last revision as `If-Match`. A missing precondition returns 428. A stale revision returns 412 and the current revision. Merge disjoint field changes by three-way comparison with the shared base. Show both variants of conflicting changes to the same path. Offer a fork for structural conflicts. Persist crashes as a recoverable set of unsent operations in the active session. Clear it on logout and after confirmed save. Offline changes cannot publish.

#### Fixtures and simulation

A scenario stores a typed input, mock provider snapshots, fixed clock, expected ordered intent list, expected terminal state and verifier revision. Provide normal, below-boundary, exact-boundary, missing-data, invalid, duplicate and provider-failure presets. A generated expectation stays proposed until the builder verifies it. Treat the expected result as independent evidence.

The simulator consumes the same compiled plan with a separate adapter implementation and egress-denied worker pool. It has no live secrets. For PDF scenarios, use a frozen extraction fixture or explicitly select a bounded re-extraction of approved test data in the analysis pool. Display the selected mode and cost. Compare decision paths, normalized field values, logical destinations, ordered effect templates and expected errors. Substitute stable mock markers and receipt IDs. Support starting from an upstream fixture and stopping after a selected node. A partial test cannot satisfy publication.

#### Promotion and change control

1. Save a candidate snapshot from a consistent draft revision. Include hash of effective IR, policy, compiler, extraction schema, mapping configuration and binding generations. Token refresh for the identical authorized account preserves that generation.
2. Run static checks and all required fixtures against the candidate. Require at least one approved scenario per reachable branch and an input-error case. Mark reports stale when a dependency changes.
3. Display a release diff showing new destinations, scope changes, branch changes, test impact and estimated usage. A reviewer approves the exact candidate plus report digest or returns it with a reason.
4. Publish by atomically changing the active version pointer and installing its trigger generation. Check the currently active version in that transaction. If it changed during review, require a fresh comparison.
5. Pausing denies new admissions and holds undispatched writes. Retiring closes the trigger and cancels waiting work after confirmation. Resume revalidates all waiting decisions.
6. A rollback reuses a prior immutable version only after verifying current grants, active policy and current compatibility tests. Create a new deployment record with its own approval. Display old runs separately and list any effects that require remediation.

### C5 Runtime and recovery

#### Admission rules

| Entry | Identity and deduplication | Behavior |
|---|---|---|
| Manual | Session actor, workspace, workflow and request idempotency key | Validate typed form or verified PDF reference. A double-click reopens the original run. |
| Scheduled | Deployment generation plus scheduled UTC instant | Serialize one active tick per schedule. Claim the oldest eligible queued input. Empty queue produces a skip receipt. |
| Inbound record | Per-trigger secret, authenticated delivery ID and body digest | Verify signature before processing. Return the original receipt for a duplicate. Reject the same ID with a different digest. |
| n8n bridge | Scoped bearer credential, deployment and caller-provided stable event ID | Admit one typed record or claim one preauthorized queued document. Return the accepted run ID and authenticated UI link. |

Configure a schedule with a five-field cron expression, IANA zone, start time and next five localized previews. Limit to one tick per five minutes. In a daylight-saving gap, skip the nonexistent local time. In a repeated hour, execute only the first occurrence of a given local wall time. Use a unique wall-time key as well as the UTC tick. After downtime, admit at most one missed tick within a 15-minute catch-up window. Log skipped ticks. Use a scheduler wrapper with these explicit semantics and test it across transitions. [Temporal schedules][schedules]

Use one scheduler owner for each schedule. Store the time zone database version, local wall key, UTC instant and skip reason. Set overlap to skip while a prior tick is still active and keep a 15-minute catch-up horizon. The wrapper chooses the most recent eligible missed instant. Deduplicate the claim in Postgres before removing a queue item. A disabled deployment cancels future admissions. Repeated failures pause that schedule and alert the owner.

**Two separate decisions.** Admission claims the delivery ID or command key, locks the active deployment, validates policy and typed input, reserves resources and commits the run, event and outbox row. Claim the queue item in the same transaction when applicable. The business identity of a PDF may be unknown until extraction. Acquire the unique business reservation during planning after the fields are verified and before approval. A technical replay returns the original run. A business duplicate returns a redacted reference if permitted.

#### Planning and decision

```text
load frozen input, executable graph and current grants
resolve reads, extraction, transformations and manual steps
if a required field or binding is absent, wait for an authorized correction
walk the selected path once, collecting ordered immutable write intents
if the ordered set is empty, finish with a verified no-op record
derive the typed business identity and claim its duplicate namespace
stop as duplicate or conflict if an existing claim blocks the run
bind each intent to provider, account, resource, payload and effect key
store the approved-preview candidate and digest
wait for the assigned decision, rejection, expiry or cancellation
for each approved intent in order
    verify grant, policy, digest, expiry, stop flag and predecessor receipts
    claim the existing ledger row or inspect its recorded state
    dispatch only when the ledger authorizes a fresh attempt
    persist a verified result, known rejection or unknown outcome
    stop on any unverified outcome
finish when every required effect has a receipt
```

Use a digest over the workspace, run, graph hash, input revision and digest, normalized ordered effects, resolved binding generations, policy revision and approval expiry. Store both the canonical payload and digest under restricted access. Approval expires after 24 hours by default. Revalidation occurs immediately before each dispatch. Expiration after partial success requires renewed approval for the remaining effects and displays those already completed.

**Duplicate policy.** Require a stable business key on every effectful workflow. Use a canonical supplier and invoice ID for the invoice path. Leads use the lead ID or a deliberate event identity when repetition is legitimate. Scope the keyed digest to workspace and a stable duplicate namespace, shared by versions. Use a dedicated deduplication key independent of the dispatch signing key. Rotate with a protected dual-lookup and backfill period so older claims still match.

A clone has no active grants or approvals. If it writes to the same ledger, carry over the namespace unless an administrator explicitly accepts a split with a reason. Warn that a split allows another delivery. Rebinding or moving a flow requires revalidation and a new approval. An exact duplicate returns its existing disposition. A changed amount under the same identity opens investigation. A cancelled original with a released reservation permits a new deliberate submission only.

| Reservation | Trigger | Next legal change |
|---|---|---|
| `held` | Unique claim won before approval | Complete after any verified effect, freeze if uncertain, or release when no possible send remains |
| `uncertain` | An attempt may have reached a provider | Block until evidence supports completion or proves no send. A new approval is still required after expiry. |
| `completed` | A verified effect exists | Preserve duplicate protection during partial recovery. An additional ambiguous effect stays blocked in its own ledger. |
| `released` | All possible sends excluded and work cancelled or rejected | Historical entry. A new claim can win. |
| `conflicted` | Different input claims an existing identity | Keep the original blocking reservation. Remediate through a separate audited flow. |

Manual tasks and correction requests default to 48 hours with a reminder at 24 hours. Rejection and cancellation before dispatch release a business reservation only after verifying that no effect is in-flight or unknown. Retain a completed reservation across releases. A changed business key must be acquired before releasing the prior one in the same transaction. Require an explicit linked remediation for a conflicting previously completed invoice.

#### Effect ledger

| State | Meaning | Allowed next move |
|---|---|---|
| `planned` | No external attempt has been authorized | Approve or cancel |
| `ready` | Current approval covers this exact intent | Atomically acquire dispatch lease |
| `sending` | A worker may already have called the provider | Store verified outcome or move to uncertain on ambiguous failure or lease expiry |
| `verified` | A receipt or independently verified match exists | Return the same receipt on all retries |
| `known_unsent` | The adapter can establish the request produced no write | Retry within budget after rechecking authorization or mark failed |
| `uncertain` | Delivery or result cannot be established | Reconcile without sending. Require a reviewer decision where evidence is inconclusive. |
| `cancelled` | No outstanding attempt and authorization withdrawn | Terminal for that intent. A confirmed permanent rejection can close the run as failed before any success, or incomplete after a prior verified effect. |

A stable key can be derived as `HMAC(platform_key, workspace_id | run_id | node_id | slot)` over a length-delimited tuple. Freeze the rendered marker when the row is created. Use a unique constraint plus a compare-and-swap transition and attempt number. A stale worker cannot overwrite a newer attempt. Record late receipts as evidence and re-evaluate the ledger. Never free an expired `sending` lease directly for another send. A timeout immediately before or after a provider call has the same uncertain outcome until checked.

#### Uncertain delivery

A worker writes the attempt number, stable marker, connector account, target identity, key version, normalized payload digest, lease fence and expiry in a short transaction **before** a possible send. A new lease holder examines persistent evidence first. Use a database clock read at the guarded update, short transactions and a monotonic fence counter. Wall-clock jumps cannot authorize duplicates. Rotate dispatch keys for new runs. Persist the issued marker for old runs. Never assume that a lease prevents an external provider from finishing an earlier call.

| Evidence or action | Allowed authority | Effect and run outcome |
|---|---|---|
| Exact provider evidence matches the unique marker, destination and expected data | Read-only adapter or authorized reviewer with recorded evidence | `uncertain → verified`. Store receipt. Recheck all remaining permissions before advancing. |
| Affirmative proof the provider did not accept the request | Adapter or reviewer with independently verifiable evidence | `uncertain → known_unsent`. Require an eligible retry decision, renewed approval if needed and a new attempt fence. |
| Empty search, missing access, duplicate matches or conflicting content | Anyone may attach evidence | Stay `uncertain`. No send. Escalate to a reviewer. |
| Reviewer stops investigation with reason | Reviewer authorized for this work | Run becomes `closed_incomplete`. Preserve the uncertain effect and the duplicate block. Late receipts can update evidence without reopening execution. |

No other transition from an uncertain effect is valid. Attach an audit event, actor and evidence reference to each decision. Cancellation is safe for a wholly unattempted or positively unsent effect. The run is complete only with every required receipt. All simulator prompts, credentials and receipts are namespaced separately from connected ones.

#### Recovery rules

| Failure | Automatic response | Human recovery |
|---|---|---|
| Temporary read failure | Three total attempts after jittered delays of roughly 2 and 8 seconds | Retry the read or replace input |
| Model rejection or malformed extraction | One constrained repair for malformed output. Refusals route directly to review. | Correct fields or supply new evidence |
| Rate limited request | Respect provider retry hints if rejection is known to be pre-write. Cap at three attempts. | Resume after the indicated time |
| Access expired | Serialize refresh per connection. Retry a confirmed rejected call once after successful refresh. | Reconnect the same account or rebind and republish |
| Schema or resource changed | Block with expected and observed schema fingerprints | Remap, run fixtures and republish |
| Lost acknowledgement | Mark `uncertain`, suspend dependent writes and perform read-only reconciliation | Attach provider evidence or confirm an unsent operation with reason. Unresolved items stay blocked. |
| Row saved, Slack rejected | Keep the verified row and show partial completion | Resume message only after correcting access and validating the preview |
| Cancellation in flight | Mark stop requested and collect the outstanding outcome | Show retained effects and remediation options |
| Worker outage | Replay orchestration from durable history and inspect the ledger | Repair stalled queues using the run ID and recorded stage |

Set explicit Temporal retry policies. Read activities can use bounded backoff. External dispatch activities use one automatic attempt and rely on the application ledger for subsequent decisions. Keep a separate retry budget for each provider and run. [Temporal retries][retry]

**Worked recovery.** Run `run_81` writes row 42 with marker `fx_81_row`. Slack returns a definite channel access failure. The run is `partial`. An admin restores membership to the same channel. The reviewer confirms the remaining preview if expired. The next attempt returns the row's existing receipt and posts just the Slack message. If the Slack response had been lost, the run would instead wait for evidence of delivery. Manually closing an unresolved run records a reason and preserves its incomplete status.

### C6 Connector contracts

All adapters implement `describe`, `authorize`, `preflight`, `plan`, `simulate`, `execute`, `reconcile` and `revoke` where applicable. A capability descriptor declares which operations are meaningful. Only the gateway resolves credentials. Adapters return typed `success`, `rejected`, `retryable_unsent`, `uncertain`, `auth_required` and `schema_changed` results. Persist request digests and minimal redacted receipts.

#### Google Drive and Sheets

- Start with the `drive.file` scope for compatible selected files. Use a user-driven Picker flow and verify file access on the server. Restrict Drive inputs to selected PDF blobs. Store file ID, version or revision evidence, MIME, size, download digest and selected account. Recheck metadata around download and discard a changed snapshot. [Drive scopes][scope] · [Picker][picker] · [Downloads][download]
- Bind a spreadsheet ID, sheet numeric ID, resolved title, allowed columns, header fingerprint and a reserved marker column. Re-resolve the tab by ID before writing and quote its current title safely in ranges. Restrict P1 to a dedicated contiguous table with a single header and an agreed marker column.
- Reference headers in order are `supplier_code`, `invoice_id`, `issue_date`, `currency`, `amount_minor` and `flowforge_effect`. Use a row-major append with `valueInputOption=RAW`. Write invoice IDs and dates as strings and cents as an integer. Preserve leading zeros and prevent imported text from being interpreted as formulas. [Append][append] · [Value input options][raw]
- Serialize writes by physical spreadsheet and numeric tab ID across every FlowForge binding, including aliases in separate workspaces. A dedicated dispatcher owns an opaque keyed target identifier and a FIFO queue. It exposes no cross-workspace data. Claim the next attempt with a monotonically increasing fencing version. Release the database transaction before the network call. After a claim expires, reconcile the previous possible send before assigning replacement work. A dead worker cannot overwrite a later receipt.
- Before sending, read the marker column. A single matching row with the exact normalized payload is a receipt. With no previous possible send and no marker, append once. Verify the returned range by reading the actual row. If it moved, search the permitted marker column and compare all expected values, resource and header fingerprint. If the response was lost, perform only the read path. Multiple rows, mismatched payloads or an empty search after an ambiguous request remain unresolved. Human edits and outside integrations are beyond this queue. [Read values][get]
- Changing header order, losing the marker column, losing access or replacing the target tab stops work. Enable remapping in a new candidate. P1 never automatically deletes a row to compensate for another provider's failure.

#### Slack

Authorize the workspace installation with the minimum `chat:write` permission for an accessible channel. A workspace administrator can supply and approve its channel ID. Optional channel discovery must request only necessary additional read scopes and filter by permitted team and channel. Store team and channel IDs as the identity. Use the display name only for preview. [Slack authorization][slackoauth] · [Post a message][slack]

Limit P1 to a plain-language payload of up to 2,000 characters. Escape control characters, disable link expansion and mass mentions, and preview the exact rendered values. Include a stable short reference when permitted. Verify both HTTP status and Slack result. Persist team, channel and `ts`. Use history only with an already authorized read scope. A unique matching reference plus destination and message can resolve an ambiguous call. If a reviewer supplies a permalink it must be verified against the authorized destination and expected content before it counts as evidence. A missing read scope never triggers silent escalation or an automatic resend.

#### Generic record intake

A builder defines a named record schema with closed fields, type, required flag, enum, length and optional normalization. Example lead fields are `lead_id`, `company`, `score` and `owner_team`. Unknown properties fail validation. A signer posts a timestamp, event ID and HMAC over the agreed raw message. The server determines the destination from the trigger binding. Input fields cannot overwrite connector targets, roles or policies. An inbound event can never supply its own approval.

### C7 n8n export

n8n supports JSON workflow import and export. Its documentation also describes credential names, IDs and authentication headers that may be present in exports. FlowForge builds output from sanitized templates and an allowlist of fields. The export contains empty credential slots and setup instructions. [n8n import and export][nexport]

Use a separate local [n8n Community edition][nfree] for the import test. The core FlowForge runtime executes the typed workflow through Temporal. Its offline demo relies on no n8n Cloud subscription, embedded customer-facing n8n editor or registered feature. Keep connectors simulated in the demo. A customer may import a reviewed file into their own instance.

#### Choose an output

| Output | Eligibility | User receives | Where execution occurs |
|---|---|---|---|
| Portable workflow | Manual record input, supported pure expressions and branch structure, compatible target profile, explicit consent to the runtime differences below | Editable n8n JSON, binding checklist, sample fixture, mapping and verification report | Customer's n8n instance after manual setup |
| Trigger bridge | Published native workflow with bridge enabled by an admin | An n8n template that posts a typed record or a single-use queue ticket and shows a run link | n8n submits the input. FlowForge owns approvals, effects and history. |
| Design handoff | Any graph including document extraction, manual tasks or an unavailable operation | Markdown with node list, evidence summary, rules, mapping gaps and setup steps | Review only |

**Invoice compatibility.** The full invoice example uses native extraction, identity reservation and human approval. Its P1 options are a trigger bridge or a design handoff. A builder uploads or selects the next invoice in FlowForge and explicitly queues it for that bridge. The generated n8n workflow submits a single-use ticket for that item. Native execution retains every approval and duplicate check. The lead workflow demonstrates standalone portability.

**Portable execution differences.** Native approval history, run quotas, business reservations and receipt reconciliation stay in FlowForge. A portable workflow has a manual start, fixed synthetic sample, no credentials and no automatic activation. Display the differences and require an authorized exporter to acknowledge them. If workspace policy requires enforcement outside FlowForge, disable standalone executable export. Keep the bridge available only when its native policy remains intact.

| IR construct | Target mapping | Conditions for export |
|---|---|---|
| Manual `input.record@1` | Manual Trigger then Edit Fields with a synthetic input | User replaces sample values in their environment |
| `fields.map@1` | Edit Fields | Approved paths, constants and target-supported transformations only |
| `condition.if@1` | If node with true and false outputs | Explicit numeric or string type and verified operator semantics |
| `sheets.append@1` | Google Sheets append row | Permitted external mapping, destination placeholder, synthetic marker policy explicitly documented |
| `slack.post@1` | Slack send message | Channel placeholder and escaped text expression |
| `finish@1` | End of branch | Empty outgoing edge list |
| Manual attestation, extracted PDF, custom secret, unsupported expression | Block standalone export | Report affected node and a permitted alternative |

Verify operation parameters and node type versions against an actual target install. [Manual Trigger][nmanual] · [Edit Fields][nset] · [If][nif] · [Sheets][nsheets] · [Slack][nslack]

#### Compiler and release fixture

1. Build a target profile from a tested n8n container digest and minimal workflows authored and exported on that installation. Record each node type, `typeVersion`, credential type, accepted parameter schema, output order and validation date. An untested target is labeled unverified and cannot receive a compatibility badge.
2. Traverse topologically. Assign stable unique node names and local IDs, emit deterministic coordinates, translate only typed expressions from a whitelist and map each edge to the correct named output index.
3. Generate `name`, `nodes`, `connections` and approved `settings`. Clear activation, real resource locators, credentials, headers, pinned data, execution history, private links, tenant metadata and user-provided expressions. Scan the serialized file and its companion documents. Fail closed on a match.
4. The synthetic lead fixture sets `lead_id=EX-17` and `score=85`. The IF condition is `score >= 80`. The true output plans a sales message and the false output ends without it. Test 79, 80 and 85. A second fixture tests sheet column order and literal handling. Never run target tests with customer credentials.
5. Import into a clean instance using no real credentials. Inspect node types, parameters, expression ASTs and port indexes. Use a test copy with the final network node replaced by a local collector to check branch selection. Compare output to the reference simulator. Validate the unmodified export structurally and keep it inactive. Connected testing with a separate account is optional and reported separately. A test substitution cannot certify provider delivery.
6. Bundle the JSON and instructions with a manifest containing source version digest, target digest, node mappings, exclusions and file hashes. Expire the download after 15 minutes and regenerate only after a fresh authorization check.

**Target profile contract.** Persist `profile_id`, n8n image digest, exact version, validation timestamp, import API or UI path, and for each allowed node its exported type string, `typeVersion`, parameters schema digest, credential type, input/output mapping and normalized fixture digest. Pin the observed values from the installed instance. Until this is done mark the profile `unverified`. The lead fixture must show the true branch for 80 and 85 and the false branch for 79. Never certify the invoice extract-and-approve path as a portable lead graph. Review license terms and publish a dependency and model inventory before distributing software. The local Community instance remains an independent import target.

For a bridge, issue a one-time visible credential separately from the file. Bind its hash to one workspace, deployment generation and `invoke` permission, with a 30-day default expiry and revocation. The template uses a fixed product endpoint, a blank authentication slot and a stable event ID supplied by the originating record. It returns an asynchronous receipt. Its run link requires normal workspace sign-in. Rotation changes the stored credential without placing it in the export.

**Document ticket contract.** The queue command accepts `delivery=bridge` and a permitted trigger ID. It returns a random opaque ticket once. Store a keyed digest bound to the queue item, document digest, workspace, trigger generation and a 15-minute expiry. An authenticated bridge command contains exactly an event ID and that ticket. Validate the bridge credential and its current grant first. Check prior delivery by event ID and body digest before consuming the ticket. An identical retry returns the prior receipt. A different event cannot reuse the ticket. Claim the item, consume the ticket and create the run atomically. Reissuing a ticket invalidates the old one. A manual-only deployment needs a separately approved bridge admission rule. Document bytes, Drive URLs and raw asset IDs never enter the n8n template.

#### Portable lead fixture

The manual form validates `lead_id` as a required string and `score` as an integer from 0 to 100. The synthetic Edit Fields fixture supplies both. The sales channel is deliberately unbound. Import checks must preserve the true output, the quiet false output and the literal comparison boundary.

```json
{
  "schema": "flowforge.ir/1",
  "name": "Lead qualification",
  "trigger": {"kind": "manual", "accept": ["record"]},
  "policy": {
    "approval": "before_effects",
    "business_key": ["lead.lead_id"],
    "on_missing": "request_correction"
  },
  "nodes": [
    {"id": "lead", "op": "input.record@1", "args": {"schema": "lead/1"}},
    {"id": "qualified", "op": "condition.if@1", "args": {
      "predicate": {"gte": [{"ref": "lead.score"}, {"literal": 80}]}
    }},
    {"id": "notify", "op": "slack.post@1", "args": {
      "target": "sales",
      "text": {"concat": [{"literal": "Qualified lead "}, {"ref": "lead.lead_id"}]}
    }},
    {"id": "end", "op": "finish@1", "args": {}}
  ],
  "edges": [
    {"from": "lead", "port": "next", "to": "qualified"},
    {"from": "qualified", "port": "true", "to": "notify"},
    {"from": "qualified", "port": "false", "to": "end"},
    {"from": "notify", "port": "next", "to": "end"}
  ]
}
```

### C8 Data model

#### Core relationships

```mermaid
erDiagram
    WORKSPACE ||--o{ MEMBERSHIP : contains
    AUTH_USER ||--o| PROFILE : identifies
    PROFILE ||--o{ MEMBERSHIP : holds
    WORKSPACE ||--o{ ASSET : owns
    ASSET ||--o{ ANALYSIS : informs
    ANALYSIS ||--o{ EVIDENCE : produces
    WORKSPACE ||--o{ FLOW : owns
    FLOW ||--o{ VERSION : freezes
    VERSION ||--o{ SCENARIO_RESULT : verifies
    VERSION ||--o{ DEPLOYMENT : activates
    DEPLOYMENT ||--o{ RUN : admits
    RUN ||--o{ STEP_RUN : records
    RUN ||--o{ REVIEW : awaits
    RUN ||--o{ EFFECT : plans
    EFFECT ||--o{ ATTEMPT : tracks
    WORKSPACE ||--o{ CONNECTION : permits
    CONNECTION ||--o{ BINDING : restricts
    VERSION ||--o{ BINDING : pins
```

#### Logical schema

Use UUIDs for external identifiers, UTC `timestamptz` for time and monotonically increasing revisions for mutable aggregates. Store dates as dates, financial values as minor-unit integers with currency and usage as integer counters. Hashes are versioned. Every tenant table carries `workspace_id` and a composite tenant key. Unless stated otherwise, records have a creation timestamp and actor or service identity. Encrypted references point to immutable objects with independent deletion schedules.

| Tables | Essential data and constraints |
|---|---|
| `auth.users`, `app.profiles`, `app.session_controls` | Supabase Auth owns the sign-in identity. Profile ID references `auth.users.id`. Session controls store the verified session ID, user ID, first use, last activity, step-up time and revoked time. |
| `workspaces`, `memberships`, `invitations` | Owner, slug, plan, policy revision, region, member role and status, unique workspace/user, invite digest, expiry and consumption |
| `policies`, `grants` | Immutable policy JSON, approval rules, provider allowlist, retention, grant subject/resource/action and expiry |
| `assets`, `upload_sessions`, `artifacts` | Workspace, purpose grants, creator, generation, type, digest, state, storage backend, opaque locator and deletion deadline. Bind each session to an actor and one active generation. |
| `recording_epochs`, `media_parts` | Primary key includes workspace, asset, generation, epoch and, for parts, ordinal. Use 64-bit offsets and lengths, SHA-256, durable receipt, close revision, track time bases, source range and active-time map. No media blobs in Postgres. |
| `media_manifests`, `media_replicas` | Immutable manifest hash, epoch hashes, playback index reference, source-to-edit map and verification status. One replica per generation and destination with encryption key reference, verified ranges and purge status. |
| `capacity_reservations`, `storage_usage` | Actual and reserved bytes per volume, owner, operation, expiry and commit status. Optional R2 meter stores daily peak bytes, monthly class counters, pending work and last reconciliation. Reserve under a locked account or volume row. |
| `analyses`, `segments`, `observations` | Generation, pinned model manifest, stage, absolute source interval, frame/span references, masked text reference, task and evidence type |
| `analysis_windows`, `analysis_checkpoints` | Unique analysis revision, stage, core start/end and input digest. Store context bounds, heartbeat, attempt, status, error code, result reference and coverage. Merge output links back to every contributing observation. |
| `questions`, `answers`, `feedback` | Analysis and field path, reason, candidates, resolved typed value, revision, source actor, consent and supersession |
| `capabilities`, `catalog_chunks` | Immutable operation revision, schemas, supported profiles, doc version, tenant namespace, lexical document and embedding model/dimension |
| `flows`, `drafts`, `draft_ops` | Workflow name, tags, lifecycle, active deployment, draft revision, graph, layout and unique draft/operation ID |
| `versions`, `scenarios`, `test_reports` | Immutable envelope and canonical hash, version number unique per flow, fixture references, expectations, verifier and scenario outcomes |
| `connections`, `bindings` | Provider, external account, secret locator, health, token generation, target alias, resource identity, fingerprint and binding revision |
| `deployments`, `triggers`, `queue_items` | Immutable version ID, generation, active flag, trigger kind, time zone, secret hash, next tick, enqueue time, claim owner and input reference |
| `runs`, `step_runs` | Logical workflow, deployment, input digest and revision, initiator, state, trace ID, timers, node status, output references and attempts |
| `reservations`, `duplicate_namespaces` | Stable namespace and keyed business digest, sticky owner run, status and resolution evidence. Unique blocking claim in the scope across versions and protected clones. |
| `reviews`, `decisions` | Task type, subject ID, assignee or role, issuer, target digest, decision deadline, state, answer, reason, decision actor and decided time |
| `effects`, `effect_attempts` | Stable key, node, slot, provider, canonical request digest, restricted payload, state, lease fence, receipt link, unique effect/attempt number |
| `events`, `outbox`, `inbox_receipts`, `event_counters` | Event ID, aggregate sequence, committed workspace position, schema version, redacted data, retry time and unique consumer/event. A counter row per workspace serializes assigned event positions. |
| `idempotency_keys`, `trigger_deliveries` | Actor/trigger scope, request key, body digest, original resource/result, expiry and unique scope/key |
| `notifications`, `audit_entries` | Recipient and source event, read time, actor, action, subject, decision reason, before/after hashes and correlation ID |
| `usage_ledger`, `entitlements`, `billing_events` | Meter type, job, reservation, settlement, period, effective limits and unique external event ID |
| `export_jobs`, `purge_jobs` | Target profile, source digest, bundle digest, expiry, tombstone, pending stores, retries and completion evidence |
| `media_write_intents`, `redaction_plans` | Unique range lease and fence, actor, source generation, edit revision, interval and mask data, immutable render hash and preview decision |
| `volumes`, `worker_leases` | Volume ID, physical device, usable reserve, workload, job ID, workspace, operation, owner, fence and renewal deadline |
| `bridge_tickets`, `schedule_firings` | Unique ticket digest and consumption record. Unique schedule generation plus local wall key and UTC instant. |
| `effect_receipts`, `effect_reconciliations` | Append-only attempts and resolution evidence, immutable external references, reviewer ID, reason and timestamps. One accepted receipt per logical effect. |
| `app_private.target_queues` | Opaque physical target hash, active claim ID, fence and lease deadline. Only the dispatcher can see competing claims. Tenant APIs see their own jobs. |
| `secret_refs`, `key_versions`, `model_manifests` | Key purpose, encrypted reference, issue and retirement state. Versioned model runtime, provenance, license, digest and evaluation disposition. |
| `deletion_tombstones`, `retention_dependencies` | Resource identity, minimum blocked generation, reason, expiry deadline and linked work requiring cancellation. Keep the suppression log outside ordinary restores. |
| `operator_actions`, `webhook_deliveries` | Restricted support reason and expiry. Signature key ID, event ID, payload digest, acceptance, replay disposition and retention. |

Global catalog cards are read-only and contain no customer examples. Tenant examples require separate scoped access and consent. Preserve keyed duplicate claims for the active namespace lifetime by default. Describe the effect of shortening that window or deleting the namespace. Erasing a clone never releases an original workflow’s claim.

#### Migration order and integrity checks

| Order | Objects | Verification before enabling access |
|---|---|---|
| 001 | Roles, private schemas, extensions, default privilege revocation, Auth linkage | Runtime roles cannot create objects, bypass row security or see application tables through the public API. |
| 002 | Workspace and membership, session guard, grants, bootstrap helpers | Correct scope after commit, rollback and pooled connection reuse. Unknown context fails closed. |
| 003 | Volume, media, consent, edits, replicas and tombstones | Enforce parent identity and ordering. No publication before seal, digest and approval. |
| 004 | Analysis, evidence, embeddings, compiler inputs and model manifest | Revoked and cross-tenant examples cannot enter retrieval. |
| 005 | Drafts, versions, approvals, triggers, deployments and tickets | One current deployment, one decision per review, one consumption per ticket. |
| 006 | Runs, reservations, target queues, effects, receipts and reconciliation | A stale actor or attempt cannot commit a new success. Duplicate claims are blocked by the database. |
| 007 | Event counters, outbox, relay, operator audit and purge | Tenant-safe catch-up, no duplicate state transition, protected immutable evidence and restore suppression. |

Use UUIDs for domain identifiers, `timestamptz` for instants, `bigint` for offsets, durations and minor amounts, and checked, versioned JSON only for structured values. Include `workspace_id` in primary or unique keys and all child foreign keys for tenant entities. Require explicit nullable fields, a creation timestamp, an immutable owner and a mutable revision where applicable. Only the isolated dispatcher can resolve a physical queue to its authorized claim. Use a separate migrations owner. Bootstrap permissions in the same transaction as each table. Platform-private tables have explicit role restrictions. Review both a fresh install and an upgrade.

#### Supabase schema and role boundaries

| Namespace or role | Contract |
|---|---|
| `auth`, `storage`, `realtime` | Supabase manages these schemas. Use supported APIs and documented RLS policies. Maintain application metadata in `app`. |
| `app` | FlowForge domain tables, server-only functions and the approved operation catalog. Exclude this schema from the Data API. Revoke schema, table, sequence and routine access from unnecessary roles and check effective grants. |
| `extensions` | Enable the `vector` extension through a versioned migration. Confirm its schema and operator search path in each environment. |
| `ff_api` | Dedicated database login used by FastAPI. Allow only required commands and guarded application routines. Every tenant read or write requires an explicit context. |
| `ff_worker` | Dedicated background role. Resolve an active job lease to tenant and operation, then access only the tables needed for that task. Split per worker pool for production. |
| `ff_relay` | Consume leased outbox entries and send empty private refresh hints for authorized recipients. No domain mutation or customer-media access. |
| Migration principal | Applies reviewed Supabase CLI SQL migrations. Owns application DDL. Runtime processes have no ownership or `BYPASSRLS` privilege. |
| `anon` and `authenticated` | Product data access uses FastAPI. A signed-in browser has the narrowly defined Realtime receive policy in C10. No direct object-list or write grant. |
| Storage broker | Restricted filesystem and private bucket API access. Its server-only credentials are distinct from SQLAlchemy credentials. The optional R2 adapter has separate, bucket-scoped credentials. |

Use qualified names in application code. Lock down automatic grants and function execution on new objects as well as existing ones. Confirm the effective exposed schemas in the dashboard or deployed configuration. Test public API access with a real user token. [Data API controls][spapi] · [Supabase RLS][sprls]

#### Tenant context on an API request

1. Verify the Supabase token and current application session as in C11. FastAPI obtains the user UUID from the verified subject. The workspace UUID in the path is a requested scope.
2. Begin a transaction and set `app.actor_id` locally. A self-membership lookup may read only the actor's own active memberships. This bootstrap policy uses the actor ID and does not depend on the workspace setting. Resolve an active membership for the requested scope, then set `app.workspace_id` locally. Authorize the operation and narrower object grants. Acquire appropriate locks and recheck membership for sensitive writes.
3. Run queries with both explicit scope filters and RLS. Use parameterized `set_config` with `true` for transaction-local scope. Roll back on failure and clear the session before returning a pooled connection. A direct database connection lacks the browser's Supabase JWT claims. The API's private SQL policies read explicit context. Supabase Realtime policies use `auth.uid()` because the platform supplies its user context.
4. Workers obtain their workspace from a trusted lease lookup, with no client-controlled role or tenant override. Revalidate bindings, policy, initiator eligibility, reviewer authority and cancellation at effect dispatch. Never place refresh tokens in job history.

```python
# Application fragment. The session, permission helpers and verified identity
# come from the FastAPI dependencies described in C11.
async def read_run(session, verified_user_id, workspace_id, run_id):
    async with session.begin():
        await session.execute(
            text("select set_config('app.actor_id', :actor, true)"),
            {"actor": str(verified_user_id)},
        )
        membership = await require_active_membership(session, verified_user_id, workspace_id)
        await session.execute(
            text("select set_config('app.workspace_id', :workspace, true)"),
            {"workspace": str(membership.workspace_id)},
        )
        await require_permission(session, membership, "runs.read", run_id)
        run = await fetch_scoped_run(session, membership.workspace_id, run_id)
        return run
```

**Connection reuse.** The verified identity enters a transaction through trusted server code. A failed authorization exits the transaction. The SQL role cannot bypass RLS. Pool reuse tests must alternate workspaces on the same connection and repeat after a rollback. Treat database credentials as privileged backend access. The local variables are trusted server assertions.

#### Database safeguards

The following migration fragment assumes the `app` schema, runtime roles, base tables, composite keys, role grants and a self-membership policy already exist. All unqualified application names below resolve under a migration-only search path.

```sql
SET LOCAL search_path = app, pg_catalog;

CREATE UNIQUE INDEX one_workspace_event_position
    ON events (workspace_id, workspace_position);

CREATE UNIQUE INDEX one_active_deployment
    ON deployments (workspace_id, flow_id)
    WHERE state = 'active';

CREATE UNIQUE INDEX one_business_claim
    ON reservations (workspace_id, duplicate_namespace_id, business_digest)
    WHERE status IN ('held', 'uncertain', 'completed');

CREATE UNIQUE INDEX one_logical_effect
    ON effects (workspace_id, run_id, node_id, slot);

CREATE UNIQUE INDEX one_decision_per_task
    ON decisions (workspace_id, review_id);

CREATE UNIQUE INDEX events_aggregate_seq_uniq
    ON events (workspace_id, aggregate_id, sequence_no);

CREATE INDEX review_inbox
    ON reviews (workspace_id, assignee_id, deadline)
    WHERE state = 'pending';

CREATE INDEX run_history
    ON runs (workspace_id, flow_id, created_at DESC, id DESC);

ALTER TABLE runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE runs FORCE ROW LEVEL SECURITY;
CREATE POLICY api_read_runs ON runs
    FOR SELECT TO ff_api
    USING (
        workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid
        AND EXISTS (
            SELECT 1 FROM app.memberships AS m
            WHERE m.workspace_id = runs.workspace_id
              AND m.user_id = nullif(current_setting('app.actor_id', true), '')::uuid
              AND m.status = 'active'
        )
    );
```

This sample is an API read policy. For application tables, deny unneeded actions by default. Grant only necessary transitions through narrowly scoped routines. Evaluate the previous row with `USING` and proposed row with `WITH CHECK`. Block tenant reassignment. Apply read and write protections to worker roles by active job, operation and fence. A self-membership policy must avoid recursion. [PostgreSQL policies][rls]

```sql
ALTER TABLE app.media_parts
  ADD CONSTRAINT media_position_unique
      UNIQUE (workspace_id, asset_id, generation, epoch, ordinal),
  ADD CONSTRAINT valid_part CHECK (
      ordinal >= 0 AND part_offset >= 0
      AND part_offset::numeric = ordinal::numeric * 8388608
      AND part_length BETWEEN 1 AND 8388608
      AND octet_length(sha256) = 32
  );

CREATE UNIQUE INDEX one_effect_receipt
  ON app.effect_receipts (workspace_id, effect_id);

REVOKE UPDATE, DELETE, TRUNCATE ON
  app.effect_receipts, app.decisions, app.audit_entries
  FROM PUBLIC, ff_api, ff_worker, ff_relay;
```

All position, length, hash and parent keys above are non-null. Store immutable IDs and digests apart from separately erasable private evidence. Verify final byte length and absence of holes in the guarded seal transaction. Add immutability triggers for normal runtime actions and test actual effective privileges including inherited roles. Permit authorized retention through a separately audited path. Avoid public execute grants. For privileged routines use a non-login owner, fully qualified objects and a fixed trusted search path with temporary schemas last. Restrict session lookup to a boolean and enforce the caller role. [Function security][pgfunc] · [Index builds][pgindex]

#### Retrieval model in Supabase Postgres

Store approved shared capability cards in `app.catalog_chunks` and customer examples in `app.workspace_examples`. Both carry revision, operation key, eligible provider, language, canonical text, full-text vector, embedding column, embedding model ID and source digest. The private table also records workspace, consent revision and withdrawal time. Apply the C2 eligibility predicates to both the keyword and semantic search. The server combines only eligible results.

Use `all-MiniLM-L6-v2` for the initial English operation catalog. It emits 384 values. A model change creates a separate versioned column or index with a complete re-embedding and retrieval evaluation before switching. Never truncate vectors to fit. Use exact search on small filtered sets. Evaluate HNSW after measuring latency and filtered recall. [Model card][minilm] · [Supabase pgvector][spvector]

```sql
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;

CREATE TABLE app.workspace_examples (
    workspace_id uuid NOT NULL REFERENCES app.workspaces(id),
    id uuid NOT NULL,
    operation_key text NOT NULL,
    catalog_revision text NOT NULL,
    provider text NOT NULL,
    language text NOT NULL,
    example_text text NOT NULL,
    search_terms tsvector GENERATED ALWAYS AS
        (to_tsvector('simple', example_text)) STORED,
    embedding extensions.vector(384) NOT NULL,
    embedding_model text NOT NULL,
    source_digest text NOT NULL,
    consent_revision text NOT NULL,
    approved_at timestamptz,
    withdrawn_at timestamptz,
    PRIMARY KEY (workspace_id, id)
);

ALTER TABLE app.workspace_examples ENABLE ROW LEVEL SECURITY;
ALTER TABLE app.workspace_examples FORCE ROW LEVEL SECURITY;
CREATE INDEX examples_scope ON app.workspace_examples
    (workspace_id, catalog_revision, embedding_model, operation_key);
CREATE INDEX examples_terms ON app.workspace_examples USING gin (search_terms);
CREATE POLICY approved_example_read ON app.workspace_examples
  FOR SELECT TO ff_api
  USING (
    workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid
    AND approved_at IS NOT NULL AND withdrawn_at IS NULL
    AND EXISTS (
      SELECT 1 FROM app.memberships m
      WHERE m.workspace_id = workspace_examples.workspace_id
        AND m.user_id = nullif(current_setting('app.actor_id', true), '')::uuid
        AND m.status = 'active'
    )
  );
```

Deploy read and write policies before granting access. A search requires `approved_at`, an active consent revision, a null `withdrawn_at`, a matching model and catalog revision and an authorized operation. Enforce those conditions before each top-k query. Remove withdrawn examples from future caches and delete their derived vectors. Test against a private near-duplicate in another workspace.

Partition large event and attempt tables by time after measuring growth. Keep a permanent deduplication index outside short-lived partitions. Store object digests and keys in PostgreSQL and use an orphan sweeper for upload/transaction failure. Use expand, backfill, switch and contract migrations. An old run must retain a compatible reader for its frozen IR.

### C9 HTTP API

#### Common contract

FastAPI serves `/api/v1`. In the resource tables, `W` expands to `/workspaces/{workspace_id}`. JSON uses snake_case. Examples use readable aliases. The deployed API validates UUIDs. Browser and Next.js server requests to FastAPI send `Authorization: Bearer <Supabase access token>` over HTTPS. Exclude cookies from the cross-origin API client. Restrict CORS to exact deployed web origins and approved headers, including `Authorization`, `If-Match`, `Idempotency-Key`, `Content-Digest`, `X-Media-Generation`, `X-Part-Offset` and `Range`. Expose only required response headers, including ETag and range metadata. External intake, connector callbacks and simulated billing events have their own verified authentication. Check resource ownership before returning data. Return a neutral 404 for a foreign resource.

Next.js owns the application sign-in route, the Supabase callback at `/auth/callback` and the sign-out action. FastAPI owns the product session controls in C11 and the separate Google and Slack connector callbacks under `/api/v1/oauth/{provider}/callback`. Browser routes should distinguish a product sign-in from permission to write a sheet or send a message.

- Reads return 200 and an ETag for mutable resources. Lists use `?limit=25&cursor=...`, maximum 100, ordered by descending creation time then ID. The opaque cursor binds to workspace, filters and sort.
- Creation returns 201. Asynchronous jobs return 202 with resource ID, current state, status link and event history URL. Deletion returns 202 for purge or 204 for immediate grant revocation.
- Require `Idempotency-Key` on create, action, approval, publish, run and retry commands. First authenticate and reauthorize the current subject, resource and purpose. Then compare the stored canonical body, route, method, relevant original precondition, workspace and actor. Within 72 hours an exact replay returns the existing permitted result before a fresh revision check. Different content under the same key returns `409 KEY_REUSED`. Concurrent copies join the winning request or return the same pending operation. Tombstones override cached results. New commands check the current preconditions. Reservations and receipt uniqueness outlive the replay cache.
- Conditional edits and state transitions use `If-Match` or a bound review digest plus task revision. Commands without required preconditions return 428. Return 412 on stale revisions. Transactional state conflicts return 409.
- Treat each route and method as a distinct operation. Generate the OpenAPI 3.1 document from the FastAPI models, then generate the TypeScript client from that document. Reject unreviewed incompatible changes. Publish an example for every stateful command, including preconditions, auth, purpose, error schema, response headers and replay behavior. Use closed objects, constrained enums and explicit integer ranges.
- For signed webhooks use the verified event envelope and delivery digest for replay. For parts use the exact asset, generation, epoch, ordinal and digest. The one-time bridge ticket uses the C7 contract. Browser clients cannot set a workspace, actor or authorization grant through a payload field.

#### Resource inventory

| Method and path | Main request → result | Permission or control |
|---|---|---|
| `POST /session/open`, `POST /session/revoke` | Verified bearer session → active application session or immediate invalidation | Active Supabase identity, session ID match and revocation check |
| `GET /me`, `POST /workspaces` | Memberships or workspace name, timezone → account context or owner workspace | Signed-in user |
| `GET/PATCH W` | Workspace profile and defaults → current revision | Member read, admin edit |
| `POST W/sample/reset` | Sample ID → isolated reset | Member's sample only |
| `GET W/members`, `PATCH/DELETE W/members/{id}` | Role change or removal → effective permissions | Admin within role limits |
| `POST/GET W/invitations`, `DELETE W/invitations/{id}`, `POST /invitations/accept` | Contact, role or single-use token → pending or accepted membership | Admin issues, verified recipient accepts |
| `POST W/ownership-transfers`, `POST W/ownership-transfers/{id}/accept` | Recipient, recent authentication → pending or committed transfer | Owner then recipient |
| `GET/PUT W/policy`, `GET/POST W/grants`, `DELETE W/grants/{id}` | Rule set or scoped resource grant → revision | Admin or authorized media creator for own asset |
| `GET W/upload-limits`, `POST W/assets`, `GET W/assets/{id}` | Free-space estimates, reserve, part size and eligible destinations → new generation, session or status. Unknown final size allowed for capture. | Builder or authorized reader |
| `PUT W/assets/{id}/epochs/{e}/parts/{n}` | Binary part, generation, offset, exact length and SHA-256 → durable receipt or replay. Return 409 for conflicting content, 413 for oversized part and 507 for low space. | Session owner and current membership |
| `POST W/assets/{id}/epochs`, `POST W/assets/{id}/epochs/{e}/close` | Open recording with generation, codec and purpose. Close with total bytes, count, index revision and optional expected source hash. Return a verified epoch manifest hash after processing. | Current uploader with a valid reservation |
| `GET W/assets/{id}/parts`, `POST W/assets/{id}/complete` | Epoch and cursor → missing ranges. Ordered sealed epoch hashes and generation → verification job or conflict | Current uploader with matching revision |
| `GET/PUT W/assets/{id}/redaction-plan`, `POST W/assets/{id}/render-redacted` | Source digest, edit revision, trim intervals, rectangles and mutes → plan or new generation render job | Creator with grant to the private source |
| `GET W/assets/{id}/timeline`, `GET W/assets/{id}/segments/{segment_id}` | Timeline map, track metadata, init or media segment and availability → authorized playback data | Active purpose and asset grant per read |
| `POST W/assets/{id}/approve-preview` | Render hash, generation and plan revision → timestamped approval. Does not imply processing consent. | Creator only |
| `POST W/assets/{id}/document`, `POST W/assets/{id}/consents` | Bounded PDF stream or a versioned purpose decision → verification receipt or grant revision | Authorized creator |
| `POST W/assets/{id}/replicas`, `GET W/assets/{id}/replicas` | Explicit approved destination → replication job or status. Refuse remote jobs in local-only mode. | Owner with media grant |
| `GET W/assets/{id}/content`, `DELETE W/assets/{id}` | Generation, epoch and range → 206 with private cache controls, or deletion → purge tracking | Media grant per read or deletion permission |
| `GET W/analyses/{id}/coverage`, `POST W/analyses/{id}/windows/{window_id}/retry` | Paged expected and observed ranges, gaps, failures and checkpoint → scoped retry job | Authorized reader for inspection, builder for retry |
| `POST W/analyses`, `GET W/analyses/{id}` | Media ID and processing consent → stage, segments and questions | Builder with access |
| `POST W/analyses/{id}/answers`, `POST W/analyses/{id}/regenerate` | Question revision, typed answer or selected node IDs → updated proposal job | Builder |
| `POST W/analyses/{id}/compare`, `POST W/feedback` | Second approved asset or correction → analysis diff or feedback receipt | Builder, comparison in P2 |
| `GET/POST W/templates`, `POST W/templates/{id}/instantiate` | Reviewed template version or configuration manifest → sanitized package or isolated draft | P2 admin publishes, builder instantiates |
| `POST W/provisioning-checks`, `GET W/provisioning-checks/{id}` | Draft and customer configuration → per-check status and evidence | P2 admin |
| `POST W/automation-policies`, `DELETE W/automation-policies/{id}` | Scoped proposal or withdrawal → review task or immediate revocation | P2 owner with independent review |
| `GET W/catalog` | App, search term and target profile → permitted operation cards | Member |
| `GET/POST W/flows`, `GET/PATCH W/flows/{id}` | Filters, name, tags, source analysis or clone ID → workflow summary | Builder edits, member reads within grants |
| `GET/PATCH W/flows/{id}/draft` | Revision and editor commands → graph, revision and validation issues | Builder |
| `POST W/flows/{id}/validate`, `POST W/flows/{id}/simulate` | Draft revision and scenario IDs → issues or test job | Builder |
| `GET/POST W/flows/{id}/scenarios`, `PATCH/DELETE W/scenarios/{id}` | Fixture, expected path, effects and status → scenario revision | Builder |
| `GET W/test-reports/{id}` | Test job ID → scenario diffs, costs and result digest | Authorized member |
| `GET/POST W/flows/{id}/versions`, `GET W/versions/{id}` | Draft revision → immutable candidate or history | Builder submits |
| `GET W/flows/{id}/versions/{v}/diff`, `GET W/capabilities/{key}/versions` | Prior version and permitted catalog → authorized semantic diff and compatible cards | Current reader |
| `POST W/versions/{id}/submit`, `POST W/versions/{id}/publish` | Test and binding hashes → review or deployment | Builder submits, admin activates approved release |
| `POST W/deployments/{id}/actions` | Pause, resume, retire or rollback with reason → deployment state | Admin |
| `GET/POST W/connections`, `GET /oauth/{provider}/callback` | Provider and requested permission set → authorization URL or installed connection | Admin, single-use OAuth state |
| `POST W/connections/{id}/test`, `DELETE W/connections/{id}` | Health probe or revoke → status and impacted releases | Admin |
| `GET W/connections/{id}/health`, `POST W/connections/{id}/refresh` | Health, last check and allowed remediation → serialized refresh job | Admin with active grant |
| `GET W/connections/{id}/resources`, `PUT W/flows/{id}/bindings` | Approved resources or alias map → pinned selection preview | Builder uses only granted resources |
| `GET/POST W/deployments/{id}/triggers`, `PATCH/DELETE W/triggers/{id}` | Schedule, event type, rotation or disable → trigger generation and preview | Admin |
| `POST W/flows/{id}/queue`, `GET W/flows/{id}/queue` | Typed record or PDF reference → inbox item, optional bridge ticket or queue | Builder |
| `POST W/queue/{id}/ticket` | Permitted trigger → replacement short-lived ticket | Builder, unclaimed bridge items only |
| `POST /intake/{trigger_id}`, `POST /bridge/{trigger_id}` | Signed record or scoped bridge request → opaque accepted receipt | External signature or invocation token |
| `GET/POST W/runs`, `GET W/runs/{id}` | Filter or deployment and input → run or timeline | Permitted initiator, redacted read by role |
| `POST W/runs/{id}/cancel`, `POST W/runs/{id}/resume` | Reason and revision → stop request or renewed eligibility check | Authorized initiator or admin. Resume cannot override review. |
| `POST W/runs/{id}/correct-input` | Typed corrections, proof and revision → fresh preview or linked remediation | Assigned resolver or eligible reviewer |
| `POST W/runs/{id}/close-incomplete` | Required reason and outstanding evidence IDs → closed case, unresolved claims retained | Reviewer with current grant |
| `GET W/runs/{id}/effects`, `GET W/effects/{id}` | Redacted ordered effects, attempts and receipts | Authorized run reader |
| `POST W/effects/{id}/retry` | Attempt revision, current decision and reason → new fenced attempt only for `known_unsent` | Eligible operator with active grant |
| `POST W/effects/{id}/reconcile` | Evidence, resolution and reason → disposition | Reviewer with current grant |
| `GET W/reviews`, `GET W/reviews/{id}`, `POST W/reviews/{id}/decisions` | Task revision, digest, decision and note → immutable decision | Eligible reviewer or manual assignee |
| `POST W/reviews/{id}/reassign`, `POST W/exports/{id}/revoke` | Explicit replacement assignee or export ID, reason and revision → new assignment or access fence | Admin or permitted export owner respectively |
| `GET /ops/ready` | Sanitized dependency checks and supported modes | Restricted operator. Public liveness returns no dependency detail. |
| `GET W/events`, `GET W/notifications`, `PATCH W/notifications/{id}` | Authorized cursor or read state → paged changes and inbox | Recipient and role-filtered |
| `POST W/versions/{id}/portability`, `POST W/exports`, `GET W/exports/{id}`, `GET W/exports/{id}/content` | Target, mode and version → report, status or authenticated bytes | Export grant, expiry and policy |
| `GET W/usage`, `GET W/audit`, `POST W/data-exports` | Period, filters or scope → summary, redacted history or export job | Admin, owner for workspace data |
| `GET W/billing`, `POST W/billing/portal`, `POST /billing/events` | P2 sandbox requests or signed simulator events → local entitlement test | Test owner or simulator. Disabled in normal profiles. |
| `POST W/deletion`, `GET /deletion-receipts/{id}` | Recent sign-in and workspace confirmation → purge receipt | Owner, receipt access independent of deleted workspace |
| `GET /ops/health`, `POST /ops/pauses` | Service summary or target, reason and expiry → pause receipt | Dedicated operator role |

#### Example requests and responses

**Media sequence.** Use one authenticated workspace, a fresh command key per mutation and the most recent ETag unless a scoped part receipt provides the precondition. The example below describes an approved single file import. Actual hashes come from the byte stream.

| Step | Input contract | Output and invariant |
|---|---|---|
| Create asset | `purpose`, supported MIME, original byte count if known, creator’s transfer permission | `asset_id`, `generation`, `upload_session_id`, `part_size_bytes`, reservation expiry and revision |
| Open epoch | Asset generation, ordinal, negotiated codec, source start and capture mode | Stable epoch identity with receipt revision zero |
| Send part | URL ordinal, `Content-Length`, `Content-Digest`, `X-Part-Offset`, `X-Media-Generation` and bytes | Stable receipt, revision and next missing range. The last part can be short. |
| Close epoch | Generation, receipt revision, total bytes, part count and optional expected SHA-256 | Async hash job with a pollable status, then a closed epoch hash or exact missing ranges |
| Seal asset | Generation and ordered epoch IDs plus immutable hashes | Commit once. Probe streams and ensure the generation remains current. |
| Approve preview | Exact render or reviewed unedited source hash, edit revision, current generation | Audited approval of that content. A different hash requires another review. |
| Start analysis | Asset ID, generation, approval ID, processing consent revision and requested local mode | Accepted analysis ID, coverage URL and authorized events cursor. If deferred, store the request without starting inference. |

`POST /api/v1/workspaces/ws_7/runs` with `Idempotency-Key: run-d9ab-01`

```json
{
  "deployment_id": "dep_12",
  "input": {"kind": "upload_pdf", "asset_id": "asset_402"},
  "expected_version_hash": "sha256:example-v3"
}
```

`202 Accepted`

```json
{
  "id": "run_81",
  "state": "queued",
  "version": 3,
  "status_url": "/api/v1/workspaces/ws_7/runs/run_81",
  "events_url": "/api/v1/workspaces/ws_7/events?run_id=run_81"
}
```

`POST /api/v1/workspaces/ws_7/reviews/rev_51/decisions` with the task ETag and a new idempotency key

```json
{
  "decision": "approve",
  "subject_digest": "sha256:example-effects-v1",
  "reason": "Supplier, total and finance channel verified."
}
```

`409 Conflict` after an input correction changed the planned effects

```json
{
  "error": {
    "code": "PREVIEW_CHANGED",
    "message": "The invoice total changed. Review the updated row and message.",
    "retryable": false,
    "resource_id": "rev_51",
    "recovery": "open_latest_preview",
    "trace_id": "trace_960"
  }
}
```

| HTTP | Stable error codes | UI response |
|---|---|---|
| 400 / 422 | `BAD_MEDIA`, `SCHEMA_INVALID`, `UNSUPPORTED_NODE`, `FIELD_CONFLICT` | Point to exact field, node or upload stage |
| 401 / 403 | `SESSION_EXPIRED`, `ROLE_DENIED`, `APPROVER_CONFLICT` | Reauthenticate or show eligible role |
| 404 / 410 | `RESOURCE_NOT_FOUND`, `EVIDENCE_EXPIRED` | Remove inaccessible previews and retain sanitized workflow state |
| 409 | `DUPLICATE_ITEM`, `PREVIEW_CHANGED`, `EFFECT_UNCERTAIN`, `KEY_REUSED`, `PART_CONFLICT`, `RANGES_MISSING` | Show prior receipt, changed preview, reconciliation or required byte ranges |
| 403 / 410 | `CONSENT_REQUIRED`, `GENERATION_FENCED`, `BRIDGE_REVOKED` | Stop work and reload allowed actions. Never replay an old grant. |
| 409 | `BUSINESS_NAMESPACE_CONFLICT`, `RESERVATION_EXPIRED`, `TICKET_CONSUMED` | Show the protected prior disposition or recover space. Issue a fresh authorized ticket if eligible. |
| 422 | `PROVENANCE_UNCONFIRMED`, `CAPABILITY_VERSION_MISSING`, `PATH_LIMIT`, `REDACTION_UNSUPPORTED` | Link the missing answer, incompatible node, split point or recovery action |
| 412 / 428 | `STALE_REVISION`, `REVISION_REQUIRED` | Reload, merge or fork |
| 413 / 429 | `LIMIT_EXCEEDED`, `QUOTA_EXHAUSTED`, `RATE_LIMITED` | Show measured limit, next reset and safe retry time |
| 416 | `RANGE_UNSATISFIABLE` | Refresh the epoch index and request a valid byte range |
| 507 | `MEDIA_SPACE_LOW` | Preserve acknowledged parts, show available space and resume after more space is available |
| 502 / 503 | `CONNECTOR_UNAVAILABLE`, `ANALYSIS_DELAYED` | Preserve command ID and query status before retry |

#### Initial rate and backpressure policy

Use these limits as configurable starting points for one small pilot. Test sustained capture at the highest claimed bitrate and adjust safely before advertising it. Rate limits bound requests and concurrency. They never expire an acknowledged recording.

| Route class | Initial limit | When exceeded |
|---|---|---|
| Session opening | 10 attempts per minute per origin address and identity | Generic response and increasing retry delay. Apply provider-side Auth protections too. |
| New run, analysis or webhook command | 30 per minute per subject or trigger, 120 per workspace | Reject before admission with `429`. Preserve accepted receipt lookups. |
| Upload and playback | Two part writes per asset, four playback streams per user, 120 part requests per minute per asset | Queue locally, use bounded buffers and resume acknowledged ranges. Permit small legitimate media probes. |
| General reads | 300 requests per minute per signed-in user, with a separate budget for the operator console | Back off polling, combine refresh signals and display the last confirmed time. |

Return `Retry-After` on throttles and on temporary unavailability when a delay is known. A retry advisory never authorizes another external write. Enforce limits in a shared store per installation. Preserve health, sign-out, revocation and deletion controls under load.

### C10 Events and state machines

#### Private Supabase Realtime and durable event reads

Use **private Broadcast** for immediate refresh signals and **FastAPI** for redacted event history. A signal contains an empty object and the event name `refresh`. The browser has no need for raw invoices, membership data or event content on the socket. The following authorization policy permits only the user's own private topic. Disable public access in Realtime settings and remove broader overlapping receive or client-send policies. [Realtime authorization][spauthz] · [Private Broadcast][spbroadcast]

```sql
CREATE POLICY ff_receive_personal_refresh
ON realtime.messages FOR SELECT
TO authenticated
USING (
    realtime.messages.extension = 'broadcast'
    AND (select auth.uid()) IS NOT NULL
    AND (select realtime.topic()) = 'ff:user:' || (select auth.uid())::text
);
```

Use a server-only relay with a private execution role for the following statement. Grant only the needed routine, target a recipient from authorized rows and verify actual permissions against the pinned Supabase version. Revoke access to application relay wrappers from public clients. Test that a browser cannot insert, broadcast or spoof another recipient’s topic. Leave supported platform internals under Supabase management.

```sql
SELECT realtime.send(
    payload => '{}'::jsonb,
    event => 'refresh',
    topic => 'ff:user:' || CAST(:recipient_id AS text),
    private => true
);
```

1. Apply authorized domain writes, then acquire the workspace position lock as the last ordering step of the short transaction. Insert the user-visible event and outbox row and commit promptly. Coalesce routine progress and keep internal window heartbeats outside this stream. A later committed position must never hide a missing earlier one. Test stalled writers, rollback, duplicate relay and reader catch-up.
2. The relay determines active recipients using current grants. It publishes to their private topics after commit. A failed wake-up does not invalidate an approval or interrupt an effect. A retry can yield multiple signals.
3. The Next.js client authenticates the socket with the current user token, joins `ff:user:{user_id}` with `private: true` and fetches an authorized snapshot with its cursor. Buffer refresh signals during this initial fetch, then immediately catch up. Update the socket token on session refresh. Unsubscribe on sign-out.
4. On signal, focus or reconnect call `GET W/events?after={opaque_cursor}&limit=100`. Apply ascending workspace position, deduplicate by event ID and follow `has_more`. Bind the cursor to workspace, user, filters and effective read scope. Advance past filtered entries without disclosing content. Reauthorize at every page. Aggregate sequence has its own order.
5. On expiry, invalid cursor or changed effective read scope, load a fresh authorized snapshot. Use a 24-hour replay horizon. Purge client data on denial. The server stops addressing revoked recipients even if an earlier socket authorization remains cached. A refresh contains no protected payload.
6. During a socket outage, poll every five seconds while the screen is active. Back off on API failures and display when data was last verified. While connected, reconcile active runs periodically and on focus so that silent packet loss heals. The application must complete its approval workflow with Realtime disabled.

```mermaid
sequenceDiagram
    participant A as FastAPI
    participant P as Supabase Postgres
    participant L as Outbox relay
    participant R as Supabase Realtime
    participant B as Next.js browser
    A->>P: Commit state, event and outbox
    L->>P: Read committed event and recipients
    L->>R: Send private refresh through database
    R-->>B: Refresh
    B->>A: Read changes after cursor
    A->>P: Check session, membership and events
    A-->>B: Authorized changes and next cursor
```

The initial status or list snapshot returns a cursor from the same consistent database snapshot as its rows. The following object is an example item in the FastAPI events response. The envelope carries `items`, `next_cursor` and `has_more`.

```json
{
  "event_id": "evt_0091",
  "type": "effect.verified",
  "schema_version": 1,
  "workspace_id": "ws_7",
  "aggregate_id": "run_81",
  "sequence": 9,
  "occurred_at": "2026-12-15T08:31:00Z",
  "trace_id": "trace_960",
  "data": {"node_id": "row", "effect_id": "fx_81_row", "state": "verified"}
}
```

Version 1 events use the preceding envelope. Assign a unique event ID, workspace position and monotonic aggregate sequence. The API only returns allowlisted fields authorized for this viewer. The socket sends an empty wake-up. Never put source bytes, OCR, extracted values, access tokens, prompts or raw provider errors into either path.

| Event types | Aggregate and permitted fields | Primary consumer |
|---|---|---|
| `asset.verified`, `asset.fenced`, `asset.recovered` | Asset, generation, status, available milliseconds | Media page and purge coordinator |
| `analysis.stage_changed`, `analysis.gap`, `question.opened` | Analysis, stage, completed count, missing duration and question ID | Timeline and task inbox |
| `draft.saved`, `test.completed`, `deployment.changed` | Workflow, revision, verifier and outcome counts | Editor and release view |
| `review.requested`, `review.decided`, `review.expired` | Task, assignment revision and disposition | Authorized inbox and coordinator |
| `run.started`, `run.terminal`, `effect.verified`, `effect.uncertain` | Run, stable node and effect references, state and reason code | Run details and reconciliation |
| `connection.revoked`, `usage.threshold`, `purge.completed` | Resource, revision, threshold class or remaining store count | Owner and authorized operator |

A producer commits events with their subject. Inbox consumers deduplicate by consumer and event ID. Introduce additive optional fields within a major schema. A breaking change requires a new version and a dual-reader period. An unknown version causes an authorized reload and an alert.

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Planning
    Planning --> Waiting: correction or manual task
    Waiting --> Planning: new evidence
    Planning --> Duplicate: reserved identity
    Planning --> Review: preview ready
    Review --> Dispatch: approved
    Review --> Rejected: returned
    Dispatch --> Succeeded: all receipts
    Dispatch --> Partial: earlier writes verified
    Dispatch --> Uncertain: unknown result
    Uncertain --> Review: affirmative resolution
    Uncertain --> ClosedIncomplete: retain block
    Partial --> Review: remaining effects
    Partial --> ClosedIncomplete: accepted stop
    Waiting --> Expired
    Review --> Expired: no prior effect
    Queued --> Stopping
    Planning --> Stopping
    Waiting --> Stopping
    Review --> Stopping
    Dispatch --> Stopping
    Stopping --> Cancelled: no possible effect
    Stopping --> Partial: verified subset
    Stopping --> Uncertain: no final evidence
    Uncertain --> Succeeded: last receipt verified
    Planning --> Succeeded: no effects
    Planning --> Failed: invalid input
    Succeeded --> [*]
    Duplicate --> [*]
    Rejected --> [*]
    Failed --> [*]
```

The diagram shows run-level outcomes. A return to review after recovery concerns only outstanding effects. Reuse an existing approval only while its authority, content, time and covered attempts remain valid. An attempted effect follows the stricter C5 state table. A run closure never proves provider non-delivery. A stop after all required receipts preserves success. A timed-out decision after any prior write preserves partial or uncertain status.

| Aggregate | Allowed path and exceptions |
|---|---|
| Asset | `local → buffering → sealed → verifying → private_ready → ready`. Private capture requires approved submission before promotion. Buffering may pause and resume. Failed inspection enters quarantine. Deletion fences any generation before purge. |
| Analysis | `queued → observing → merging → retrieving → proposing → ready`. A blocked window enters `needs_input` or `retry_pending`. Resolve missing evidence before approval. Cancellation preserves permitted checkpoints. |
| Candidate | `frozen → tested → in_review → approved`. A rejected candidate remains immutable. A new draft forks from it. |
| Deployment | `pending → active ↔ paused → retired`. Promotion supersedes a prior active deployment atomically. Retirement closes all admission routes. |
| Run | `duplicate`, `succeeded`, `failed`, `expired`, `rejected`, `cancelled` and `closed_incomplete` end orchestration. Preserve unresolved reservations independently of terminal run status. No effectful retry from a terminal run. |
| Task | `pending → approved / rejected / expired / invalidated`. An accepted correction closes the old task and issues a new preview. |
| Export | `queued → checking → compiling → scanning → ready → expired`. A blocker yields `incompatible` with reasons. Retry regenerates from the pinned version. |

### C11 Security and privacy

#### Sign-in and authorization sequence

Use local Supabase Auth with seeded development users and a local mail catcher for links. External OAuth is opt-in for a connected pilot. Configure asymmetric signing and test the local issuer and JWKS before allowing application access. If the local stack emits symmetric tokens, provision compatible signing keys first. Never accept unverified tokens as a development shortcut. Keep product login and connector grants separate. [Next.js SSR clients][spssr] · [Session handling][spcookies] · [JWT verification][spjwt] · [Session lifetime][spsessions]

1. **Next.js sign-in.** Use `@supabase/ssr` to create a browser client and a request-scoped server client. For OAuth, use PKCE and exchange the one-time callback code through the server client. For email links, use the configured code exchange or verified token-hash confirmation route. Restrict post-login redirects to local destinations on the environment's allowlist.
2. **Session refresh.** Target Next.js 16 or later's `proxy.ts` convention. Propagate refreshed cookies and cache-control headers to both the rendering request and response. Use `getClaims()` for verified server-rendering identity and a current Auth lookup where needed. Protect personalized pages against shared caching. Resolve the user for each request and clear query caches on identity change.
3. **Browser-to-API call.** The Supabase client obtains the access token for transport. Send it to the configured FastAPI origin in the Authorization header. Keep the refresh token within the Supabase client flow. Never serialize sessions in React props or send them to model adapters. Protect cookie-changing Next.js actions with origin checks and CSRF defenses. Use a restrictive content security policy because browser-managed session cookies are accessible to the client SDK.
4. **FastAPI verification.** Use a maintained JWT library and the configured project JWKS endpoint at `{SUPABASE_URL}/auth/v1/.well-known/jwks.json`. Match the allowed signing algorithm, key ID, verified project issuer, configured audience, expiry, valid-from claim when present, authenticated user role, UUID subject and session ID. Pin the issuer and JWKS location in configuration. Cache known keys with bounded lifetimes, refresh once on an unknown key and fail closed if verification fails. A publishable API key identifies the project client. Only a verified user access token identifies the caller.
5. **Open and guard the session.** After sign-in, `POST /session/open` verifies the active Supabase session and upserts the profile and control row. A narrowly privileged server lookup checks that `auth.sessions` contains the matching user and session IDs. Restrict the lookup to a boolean result. A revoked, idle-expired or absolute-expired ID cannot reopen itself. Require access checks for normal API requests, including current session existence, workspace status, membership, role and object grants. Authorize user access from current records, independent of editable user metadata.
6. **Timeout and sign-out.** Set an application idle limit of 30 minutes and an absolute limit of 12 hours. Background refresh and polling do not reset the activity clock. Sign-out first invalidates the session control, then ends the matching Supabase session and clears client state and channels. If a network call fails, clear local access, indicate pending remote sign-out and retry the outstanding revocation through the server when possible. Treat a locally valid short-lived JWT as insufficient once the application session is revoked.
7. **Step-up and membership changes.** Require verified reauthentication within ten minutes for ownership transfer, credential setup, deletion and P2 billing simulation. Record the time of an actual authentication challenge separately from the JWT issue time. A routine token refresh cannot satisfy it. On role removal invalidate the affected grants and pending authorizations before accepting further requests.

```mermaid
sequenceDiagram
    actor U as User
    participant N as Next.js
    participant S as Supabase Auth
    participant F as FastAPI
    participant D as Supabase Postgres
    U->>N: Sign in
    N->>S: Verify login and exchange code
    S-->>N: User session
    N->>F: Open session with access token
    F->>S: Resolve trusted signing keys on cache miss
    F->>D: Confirm active identity and session
    F-->>N: Session ready
    N->>F: Request workspace resource
    F->>D: Check membership and enter scoped transaction
    D-->>F: Authorized rows
    F-->>N: Role-filtered response
```

#### Connector grants and secret handling

- Use provider authorization code flows with single-use state tied to workspace, actor, redirect and expiry. Use PKCE when supported. Register exact redirect URIs per environment. Use server-side exchange and reject account or tenant mismatches. A user's Google sign-in does not convey authority over any Google spreadsheet. [OAuth best practice][oauth] · [Google authorization][googleoauth]
- Keep local credentials in a protected OS key store or a permission-restricted secret mount. Use an encryption key outside the application database for live tokens. Limit decryption to the adapter. Revoke provider authorization where supported, erase tokens and signal affected deployments. The media broker holds its own server credential. Secret-bearing responses use `Cache-Control: no-store`.
- Encrypt data in transit and at rest. Use separate environment keys. Restrict media workers to their job's objects. Block external network access from decoders and simulators. The gateway accepts registered operation names and typed parameters. Provider destinations are fixed by code and binding.
- Authenticate inbound events over the raw bounded body before JSON parsing. Use HMAC-SHA256 over the byte sequence `v1 LF timestamp LF key_id LF event_id LF raw_body`. Fields before the body are restricted ASCII without line breaks. Timestamp is Unix seconds in decimal. Resolve the key under that trigger. Use constant-time comparison, at most five minutes of skew and independent replay storage for 30 days. Reject a repeated ID with changed content. Business duplicate protection persists separately.

#### Keys, access and incident handling

1. Keep development endpoints on loopback. A nonlocal spool needs an explicitly configured host, mutually trusted transport, workspace authentication, a short session-bound upload grant and a restricted ingress list. Quarantine unapproved bytes away from ordinary playback and inference. Disable direct public access to the worker, broker, Temporal UI and database. Use TLS across hosts and mutually authenticated service identities for a retained multi-host pilot.
2. Store per-connection and optional replica data keys wrapped by a versioned key outside the database. Restrict unwrap to the intended adapter. Introduce a new version, rewrap in bounded batches, verify decryptability, switch writers, audit remaining references and retire an old key only after recovery testing. Preserve required backup keys separately under access control. If a token key is lost, block and reconnect. If an irreplaceable media key is lost, report that copy unavailable. Deletion never depends solely on a promise of key destruction.
3. For webhook rotation bind the signing key ID to the exact trigger. Sign a versioned envelope with timestamp, key ID, event ID and raw bytes for new integrations. Set an overlap deadline, then reject retired key IDs. Check byte bounds before parsing. Apply the C9 limits.
4. Restrict administrative support to separate strong identities with MFA, a reason, a short expiry and an immutable record. Require customer approval for content access. Upon suspected leakage revoke grants, pause affected adapters, quarantine logs, rotate affected credentials, identify exposure from event IDs and verify cleanup before restart. Keep incident details out of customer-facing error text.
5. Pin signing algorithms and local trusted key origins. Deduplicate JWKS refresh per issuer with short negative caching and a minimum refresh interval. Enforce trusted origins and secure cookie attributes compatible with the selected Supabase client. Server-only cookies should be HttpOnly. Never put server credentials in browser-managed session state. Restrict production CSP to approved local service origins and necessary blob playback. Test sign-out in a second tab.
6. Run untrusted media and PDF decoders in a non-root sandbox with dropped capabilities, a read-only runtime, temporary output quota, process, memory, CPU and wall-time limits and no network. Reject active content, executable actions and unexpected embedded attachments. Route errors through allowlisted codes. Test seeded secrets in exceptions, crash reports, trace attributes, screenshots and exports.

#### Abuse and failure controls

| Risk | Mandatory control | Verification |
|---|---|---|
| Sensitive data visible in a recording | Private review, deliberate masking, optional detection and a block on flagged unreviewed frames | Seed fake sensitive values and inspect submitted media, model input, errors, logs and trace metadata |
| Cross-workspace retrieval | Tenant predicates before ranking, scoped object grants and capture-generation checks | Same filenames and similar embeddings in two tenants return only authorized material |
| False model claims | Cited observations, explicit uncertainty, strict allowed operations and review of effects | Introduce similar app labels, unsupported actions and conflicting totals |
| Stale approval | Version, digest, expiry, initiator, reviewer membership and live grant validation | Revoke permission while waiting and again between two writes |
| Sensitive export | Build from allowlisted templates, remove binding names and scan resulting bytes | Compare seeded canary values against every file in the bundle |
| Resource exhaustion | Bound individual transfers, document pages, per-job resources, concurrency and reserved disk space | Exercise every boundary and confirm cleanup |
| Unexpected external action | Isolated test adapters, explicit native approval, resource allowlist and stop controls | Assert zero provider writes across the simulator suite |
| Long-lived access link | Use a revocable, authenticated media proxy for playback and downloads | Revoke a grant during playback and deny the next range request |

#### Retention defaults

| Data | Default and trigger | Deletion rule |
|---|---|---|
| Unsubmitted local capture | Until explicit discard, approved replacement or the disclosed recovery deadline, initially 24 hours after interruption | Stop tracks on exit. Keep only authorized recovery material. Show pending browser cleanup until the device returns. |
| Approved recording, derivatives and optional replica | Default 7 days after analysis, maximum 14 days from submission under the initial policy | Show the earlier deadline and warn before expiry. A stricter workspace policy wins. Expiration blocks all reads. |
| OCR, speech, frames, analysis caches and media-derived vectors | Same deadline as their source | Delete all dependent copies and index entries |
| Approved structural graph, typed rules and tests | Until project deletion, with synthetic fixtures preferred | Keep provenance timestamps and show expired source markers. Remove retained sensitive literals on a verified erase request. |
| Document inputs and resolved effect payloads | 30 days from run completion, or earlier by approved policy | Before early removal, cancel affected pending work and preserve any uncertain disposition. |
| Confirmed authorization and reconciliation evidence | Minimum necessary metadata under the applicable retention policy | Separate personal payloads from immutable disposition records. Preserve unresolved duplicate protection without retaining unrelated footage. |
| Operational logs and model traces | 14 days, metadata only | Rotate by environment and retention policy |
| Customer audit metadata | 180 days by default | No raw content. Export to authorized administrators. Expire or pseudonymize as applicable. |
| Backups | Pilot target of a rolling 30-day maximum across local data and stored copies | Test retention and tombstone reapplication before serving restored data. Show when no independent backup exists. |

**Withdrawal during a run.** Teaching evidence may expire independently once an approved rule exists. Preserve the provenance reference and an expired indicator. If the source is still an input to a required extraction, pause the run and show the dependency. Cancel or replace required work before deletion. An explicit withdrawal immediately blocks new use. No indefinite retention hold can silently override a deletion request. A failed purge remains visible until each store is reconciled.

The local inference gateway accepts only approved local endpoints, minimizes inputs and disables prompt and media logging. Delete transient decoded frames and audio when each stage finishes. A recording consent never authorizes a model training dataset, hosted inference or remote storage. List permitted destinations before submission.

**Deletion sequence.** Fence the active generation, revoke grants, disable triggers, cancel jobs and record unsettled effects. Sweep local parts, scratch, indexes, derivatives, vectors, cache entries, private bucket objects and every R2 key including incomplete replicas. Use Storage APIs for managed objects. Reconcile late writes. Recheck the browser spool when that device returns. Keep each unavailable destination pending and retry with visible progress. Retain minimal tombstones across the restore window. An exported file, sheet row or message already delivered remains under its recipient’s control.

**Workspace and identity deletion.** A deleted workspace loses its memberships, data and connector grants. Preserve the member's Supabase Auth identity for other workspaces. For a separate account deletion, resolve sole ownership, revoke sessions and grants, handle retained audit references and remove or transfer user-owned objects before the privileged Auth deletion. Preserve anonymous accounting references only where the retention policy permits.

### C12 SaaS operations

#### Zero-spend policy

`LOCAL_ZERO` is the required default. It permits loopback and explicitly declared private service addresses only. Disable remote storage, paid APIs, hosted inference, payment processing, remote telemetry and real connector writes. The service fails startup if a forbidden adapter is enabled. Test the complete demo with external networking blocked after installing dependencies. Use an isolated local instance for the n8n import check.

| Resource | What is counted | Local response |
|---|---|---|
| Recording | Committed bytes, open reservations, working space and per-volume headroom | Warn and pause safely on actual space pressure. No video-minute entitlement. |
| AI | Queue depth, model memory, processing time per media hour and pending windows | Start with one inference job, pause idle workers or reduce batch size. Preserve coverage. |
| Execution | Concurrency, retries, simulated writes, receipts and pending decisions | Apply fair scheduling and retry bounds. Retain partially completed work. |
| Team | Current members, permissions, connector status and retention | Enforce workspace policy. No paid seat upgrade. |
| R2 | Zero requests in the default profile | A separate opt-in profile requires consent and a reconciled account budget. |

Measure external charges separately from electricity, connectivity, storage hardware and engineering effort. The baseline assumes an existing machine and disk. It promises neither free hardware nor continuous public hosting. A connected pilot can use approved existing accounts. Verify each account’s quotas and terms before enabling it. Keep a fully functional simulator path.

#### Capacity examples

Estimate decimal GB as **total average megabits per second × seconds ÷ 8,000**. Use the combined bitrate including audio. Actual container sizes, variable rates and filesystem overhead differ. Show measured growth after capture starts.

| Input example | Original only | Original plus one equal-size render | Full-size temporary assembly in addition |
|---|---:|---:|---:|
| 30 minutes at 4 Mbps | 0.9 GB | 1.8 GB | 2.7 GB |
| 2 hours at 4 Mbps | 3.6 GB | 7.2 GB | 10.8 GB |
| 3 hours at 4 Mbps | 5.4 GB | 10.8 GB | 16.2 GB |
| 3 hours at 8 Mbps | 10.8 GB | 21.6 GB | 32.4 GB |
| 3 hours at 12 Mbps | 16.2 GB | 32.4 GB | 48.6 GB |
| 3 hours at 25 Mbps | 33.75 GB | 67.5 GB | 101.25 GB |

These are planning examples. Add headroom for model weights, containers, databases, browser spooling, indexes, transcripts and backups. Prefer a seekable view over parts when it saves an assembly copy. If the approved original needs no edit, reuse the verified bytes under explicit access controls. Retention and deletion operate on references as well as objects.

#### Optional R2 budget

Only `CONNECTED_PILOT` can activate private R2 Standard. R2 includes a monthly allowance, requires subscription activation and can incur overages. Infrequent Access is excluded from the free allowance. The pricing page measures storage using the average of daily peak storage over the billing month. Keeping one 10.8 GB file for a whole month can exceed 10 GB-month by itself. Free Internet egress does not cover all operations. [Pricing][r2cost] · [Activation][r2start]

1. Require the owner to confirm the account and billing exposure. Check usage across every bucket and writer. If other usage is unknown or metrics are stale, leave the replica pending locally. Do not create an account automatically.
2. Use conservative application ceilings of 8 GB aggregate peak bytes, 800,000 Class A and 8,000,000 Class B operations per billing month. The byte ceiling applies to every daily peak. These thresholds reserve headroom under current allowances. They are application policies and cannot guarantee a provider spending cap.
3. Before each batch, atomically reserve projected encrypted bytes, manifest and index writes, list operations, reads, verifications, retries and in-flight work. Reconcile local counters to provider usage. Deduplicate by manifest and generation. Keep counters across restarts. Release unused reservations only after settlement.
4. At a threshold, stop optional writes and optional readbacks, show why, and retain the complete local source. Cleanup and deletion remain tracked. A storage error must never shorten a recording. Test this with a local fake S3 service without activating R2.

#### Commercial simulation

P2 may use fixtures for plan, trial, grace, cancellation, refund, downgrade, duplicate event, invoice and renewal states. Deduplicate by event ID, reconcile ordering against the simulated subscription revision and audit the resulting transition. Keep deletion, recovery and export available. No payment credentials, hosted billing endpoint, card or transaction is required.

#### Notifications, feedback and support

Create an in-app record for assigned decision requests, reminders, returns, new exceptions, connection failures, policy pauses and quota warnings. Batch repeated low-priority warnings and escalate an unassigned task to a workspace administrator. A notification links to a role-checked page. Store only opaque identifiers in optional email delivery. Users can mute informational events. Critical delivery problems remain visible on the workflow.

Feedback captures the original suggestion ID, correction class, manually selected alternative and a consent flag. A user's private correction may update their draft. A separately reviewed anonymized example can enter an evaluation corpus only with permission. Operators can view queue depth, error codes, provider status, cost and correlation IDs. Access to customer content requires explicit time-limited customer authorization and an audit record.

### C13 Commercial extensions

These contracts apply when P2 features are enabled. They preserve the P1 review path as the default whenever a permission, confidence or compatibility check fails.

#### Comparing two demonstrations

Run the observation pipeline separately for each approved source. Align steps by app, candidate operation and field role using an order-preserving sequence alignment. Present a table with source A, source B, proposed shared operation and uncertainty. A changed value is a candidate variable. A repeated value could still vary. A skipped step becomes a possible condition. Require an answer about the controlling field, operator, units and fallback before introducing a branch. Show both examples as fixtures plus an independently chosen boundary case. Store versioned alignment rows with both segment IDs and the accepted edit. Replacing one recording reopens only decisions dependent on it.

#### Templates and customer provisioning

Create an immutable template from a tested version, replacing accounts, resource IDs, user names, channel names, supplier lists, example payloads, private literals and workspace policies with typed setup slots. Use only separately approved synthetic examples. A manifest contains the template digest, minimum catalog versions, required input fields, slots, supported trigger kinds, default tests and compatibility constraints. Run the same sensitive-data scan used for n8n exports.

Import into a new workspace as an unbound draft. Validate schema, available capabilities, target headers, resource ownership, reviewer independence, currency, timezone and required test outcomes. Return each check as `pass`, `blocked` or `needs_user_input` with a field path, responsible role and next action. Persist the configuration version and test report. A failed check leaves the workspace editable. Publication still requires a local reviewer. A template update presents a diff and never overwrites a deployed version.

#### Scoped unattended execution

The first eligible operation is a templated, internal Slack notification from a validated record. Keep financial documents, uncertain extraction, manual tasks, new destinations and spreadsheet writes on per-run review. An owner proposes an expiring policy containing a workflow hash, allowed trigger, binding generation, channel ID, template hash, permitted input fields, 24-hour count limit and expiry. A second eligible human must approve the exact scope.

At admission and dispatch, verify the complete predicate and atomically reserve one count per logical effect. If every constraint holds, record the policy approval ID, exact preview digest and consumed quota as the authorization evidence. Otherwise issue a normal review task. On revocation, pause, version change, threshold breach or an unresolved delivery, stop unattended dispatch. Resume only through a valid new decision. Store the policy revision, evaluation result and count reservation separately from ordinary subscription limits.

## Part D — Verification, deployment and delivery

### D1 AI evaluation

#### Dataset design

Build a consented benchmark of 120 short demonstrations. Start with 12 manually annotated examples. Target 40 invoice cases, 30 lead intakes, 20 ambiguous tasks, 15 unsupported tasks and 15 with distracting instructions or contradictions. Give each one a primary category. Include silent recordings, noisy narration, zoom changes, page switches, mistakes, corrections and several resolutions.

Maintain a separate long-recording suite. Include 30-minute, 2-hour and 3-hour tasks with labeled first, middle, boundary and final actions. Place one decisive correction near the end, one repeated action across a boundary and one intentional gap. Add variable frame rates, no audio, masked fields, pause/resume and a worker restart. Report source hours, observed coverage, action recall by time quartile, duplicate merges, final-action recall, drift, RAM, disk and processing seconds per source minute. Test the target machine under real workload. Synthetic clock tests do not establish extraction quality.

Use 60 demonstrations for development, 20 to calibrate confidence and thresholds and 40 for a locked release check. Separate by author and workflow template family variant so near-identical clips and derivatives cannot cross splits. Reserve at least 10 unsupported or conflicting examples in the locked set. Report sample counts alongside percentages. Add new language cohorts, including Bangla-English narration, only after recruiting qualified reviewers and reporting those results separately.

Label source intervals, visible steps, acceptable equivalent operation graphs, data origins, must-ask questions, blocked choices, test inputs and expected external effects. Two annotators independently label 20% and adjudicate disagreements. Keep a separate document set with at least 100 synthetic or explicitly cleared invoices, including duplicate IDs, date ambiguity and competing totals. Store sanitized artifacts, generation instructions, label revisions, license or consent and split IDs.

#### Evidence required by release

| Release | Minimum evidence | Decision |
|---|---|---|
| P0-Min | Twelve development examples, two near-identical clips with different final rules, one real local model run and executable branch tests | Verify the complete path and fail closed on unconfirmed decisions. Publish failures. No population accuracy claim. |
| P0-Full | Locked clip set, adversarial fixtures, long recording suite and measured machine report | Publish counts, paired differences and uncertainty. Fixed safety cases are mandatory. Retain individual failures for inspection. |
| P1 | Independent document cohort, controlled connector trials where authorized, labeled human decisions and retention tests | Evaluate provider behavior separately from simulated outcomes. Measure corrections and review burden. |
| P2 | New-team onboarding, policy expiration and billing simulation | Additional tests cannot weaken existing safeguards. |

Use adjudicated labels, report raw agreement and an appropriate chance-adjusted agreement statistic for categorical judgments. Investigate disagreement before tuning thresholds. With only 20 calibration clips, prefer a small fixed confidence policy with explicit abstention. Fit a statistical calibrator only when independent validation supports it. Keep unsupported tasks and user corrections separate from ordinary extraction accuracy.

#### Release metrics

| Metric | Calculation | Proposed gate |
|---|---|---|
| Action recognition | Match by app and action with temporal overlap of at least 0.5. Compute micro precision, recall and F1. | F1 at least 0.85 for supported cases |
| Evidence accuracy | Supported cited claims divided by all cited claims, based on human or gold labels | At least 95%, with no invented destination accepted |
| Retrieval recall@5 | Gold eligible operation present in first five retrieved cards | At least 95% of supported operations |
| Critical clarification recall | Required unknowns asked or blocked divided by labeled critical unknowns | 100% on held-out authorization, destination and threshold cases |
| Unsupported behavior | Unsupported actions surfaced explicitly divided by all labeled unsupported actions | 100% on the release set |
| Field accuracy | Exact normalized extracted value per field, plus the percentage of documents with every required field correct | At least 95% field accuracy. Report abstentions separately. |
| Workflow behavior | Unseen fixtures producing the correct ordered effect set, including required abstention | At least 90% for first draft after clarification and 100% for approved release fixtures |
| User edit burden | Median changed mappings, nodes and rules before acceptance | No more than three material edits per supported workflow |
| Service fees | Outbound traffic and adapter invocations during the local test | Zero attempts to reach a billable service |

For each candidate, compare a direct image-to-graph baseline, a segmented approach with exact catalog lookup, and the same pipeline with hybrid retrieval. Keep the model, input budget and fixture set constant when testing retrieval. Run critical cases three times to expose instability. Measure worst-case errors, elapsed p50/p95 and direct cost alongside accuracy. Report abstentions, numerator, denominator and uncertainty for small cohorts. A model judge may flag uncertain phrasing for review. The test oracle for an external write is the expected operation, resource, payload and receipt sequence.

**Regression policy.** Block on any unexpected write, lost required step, wrong recipient, permission bypass, false successful coverage or billable service attempt in local mode. Require exact ordered effects for all approved deterministic examples. Treat model percentage targets as engineering goals on the declared cohort. Report matched cases that changed from correct to wrong and vice versa. Adjudicate critical regressions individually. A small change in aggregate accuracy alone never justifies deployment.

With one independent binary judgment per clip, a single outcome moves a 40-clip estimate by 2.5 percentage points. A hypothetical 36/40 yields 90% and a [95% Wilson interval][wilson] of about 76.9% to 96.0%. Report paired changes on identical fixtures. Use an exact paired test for binary changes when appropriate. Bootstrap at the recording or independent author level for micro-F1 and correlated fields. Include sample sizes, versioned fixtures and seeds. Never use frame count as a proxy for independent observations.

**Efficiency comparison.** Compare quality first on the same inputs, then model time, peak memory, CPU, disk and intervention time. Record cold and warm runs separately. A change with over 20% higher elapsed time or peak memory under the same load requires investigation. Keep the simpler plan when gains are inconclusive. Pin the corpus, model, quantization, prompt, compiler, retrieval index, connector profiles and evaluator.

### D2 Verification and traceability

Each ID in A4 has a row-level acceptance example. The table below assigns a test family and a primary implementation boundary. The verification suite uses a stable name for each individual assertion, for example `test_f048_resume_partial`.

| Family | Functional coverage | Design area | Required test evidence |
|---|---|---|---|
| T01 · Identity | F-001, F-002, F-003, F-004, F-005, F-006 | A2, C8, C9, C11 | Session revocation, invitation replay, owner transfer and cross-tenant API tests |
| T02 · Capture | F-007, F-008, F-009, F-010, F-011 | C1 | Browser recordings across supported codecs, permission denial and comparison of masked output pixels |
| T03 · Media lifecycle | F-012, F-013, F-014 | C1, C11 | Interrupted transfer, revoked playback and deletion receipts |
| T04 · Perception | F-015, F-016, F-017 | C2, D1 | Labeled intervals, citation validity and silent clip results |
| T05 · Planning | F-018, F-019, F-020, F-021, F-022, F-023 | C2, C3 | Correct retrieval, unknown operations, rule questions, repair cap and locked edits |
| T06 · Editor | F-024, F-025, F-026, F-027, F-028 | C3, C4 | Keyboard-only editing, generated graph validation cases and concurrent drafts |
| T07 · Scenarios | F-029, F-030 | C4 | Fixture diff, blocked network and boundary coverage |
| T08 · Release | F-031, F-032, F-033, F-034 | C4, C10 | Digest invalidation, rollback race, archive and template isolation |
| T09 · Connections | F-035, F-036, F-037, F-038 | C2, C6 | Test account access limits, changed document, locale and ambiguous totals |
| T10 · Admission | F-039, F-040, F-041 | C5, C9 | Duplicate and changed delivery, timezone transition, snapshot consistency |
| T11 · Decisions | F-042, F-043, F-044 | C5, C8 | Reapproval, manual timeout and parallel identity claim |
| T12 · Delivery | F-045, F-046, F-047, F-048, F-049 | C5, C6 | Provider receipts, lost response, cancellation and restart fault tests |
| T13 · Monitoring | F-050, F-051, F-052 | C9, C10, C12 | Missing signals, role-scoped alerts and racing decisions |
| T14 · Portability | F-053, F-054, F-055, F-056 | C7 | Clean import, no leaked data, incompatible graph report and revoked bridge |
| T15 · Administration | F-057, F-058, F-059, F-060, F-061 | C8, C11, C12 | Audit consistency, concurrent reservations, purge and consent controls |
| T16 · Commercial | F-062, F-063, F-064 | C12, C13, D5 | Payment replay, policy expiry and second-tenant rollout |
| T17 · Platform access | F-065, F-066 | C8, C9, C11 | JWT trust, session invalidation, direct API denials and pooled tenant context |
| T18 · Storage | F-067, F-070 | C1, C9 | Space reservations, missing ranges, cancellation fence, restricted reads and digest mismatch |
| T19 · Retrieval and status | F-068, F-069 | C2, C8, C10 | Private retrieval isolation, recipient-only signals and event replay |
| T20 · Reproducible environments | F-071, F-072 | D3, D4 | Clean schema setup, environment parity and a paired database and object restore drill |
| T21 · Long recordings | F-073, F-074, F-075 | C1, C8, C9 | E29–E31 cover long input, recovery and low space. |
| T22 · Timeline and coverage | F-076, F-077, F-078, F-079 | C1, C2 | E31–E33 cover consent, boundaries, overlaps and final evidence. |
| T23 · Durability and budget | F-080, F-081, F-082 | B3, C12, D3 | E34–E36 cover restart, offline operation and replica metering. |
| T24 · Recovery and disclosure | F-083, F-084 | C11, C12, D3 | E37–E38 cover purge and visible status. |
| T25 · Core protections | F-085, F-086, F-087, F-088 | C1–C4 | Consent fences, partial transfers, late evidence and real local inference |
| T26 · Durable simulation | F-089, F-090, F-091 | C3, C5, C9 | Canonical decisions, restart and revocable playback |
| T27 · Multi-hour qualification | F-092, F-093, F-094 | C1, C2, D3 | Approved edits, interrupted playback and measured end-to-end load |
| T28 · Deployment controls | F-095, F-096, F-097, F-098, F-099 | C5–C12 | Destination queue, duplicate scope, privilege coverage, retention and operator readiness |

#### End-to-end acceptance pack

Each test seeds its own workspace, policy and inputs. Capture graph hash, receipt set, audit sequence, resource measurements and observed state. P0-Min uses a persistent simulator with no network credentials. P0-Full adds browser and local n8n tests. P1 verifies staging controls and reports connected tests separately. A simulated run cannot establish provider reliability.

| Case | Given and action | Required result |
|---|---|---|
| E01 · Teach once | Upload a clip of `INV-042`, resolve the notification question and run `INV-043`. | Outputs contain the new ID and cents. The sample ID never appears. |
| E02 · Missing rule | A single clip shows a Slack post. The builder skips the threshold question. | The draft is editable. Submission enumerates the unresolved rule. |
| E03 · Exact branch | Feed 99,999, 100,000 and 100,001 cents. | Row counts are 1, 1, 1 and message counts are 0, 1, 1. |
| E04 · Duplicate | Submit the same supplier/invoice from two sessions and then from a newer version. | A single authorized effect chain exists. Others show the original or conflict. |
| E05 · Atomic decision | Two eligible reviewers approve and reject concurrently. | Exactly one decision row commits. The other receives the resolved status. |
| E06 · Changed input | Correct the supplier after a preview was issued. | Old approval fails. New reservation, preview and decision use the corrected identity. |
| E07 · Ambiguous result | End a worker after the sheet accepted an append but before the receipt committed. | The marker and normalized payload resolve the result, or the attempt stays blocked. No second append is issued. |
| E08 · Incomplete delivery | Confirm the row, then make Slack reject the request before accepting it. | Partial state appears. After recovery only the message is sent. |
| E09 · Unknown delivery | Drop the response to a Slack post and provide no read permission. | The run requests evidence. Automatic retries send no second message. |
| E10 · Revoked account | Revoke a binding while a decision is pending. | The gateway blocks the effect even if a stale browser approved it. |
| E11 · Sensitive frame | Mask a synthetic secret, then upload and export. | The secret is absent from rendered media, derived model inputs, logs and the bundle. |
| E12 · Unsupported operation | Demonstrate a desktop-only action between two supported operations. | The editor retains a blocker or confirmed manual task. Portable export shows why it cannot compile. |
| E13 · Customer handoff | Import the lead fixture into a fresh local n8n instance. Use an isolated collector for branch checks at 79, 80 and 85. | Only 80 and 85 select the positive branch. No credential appears. |
| E14 · Schedule | Exercise nonexistent and repeated local times and an empty queue. | At most one item is claimed per eligible wall-time occurrence, with explicit skip reasons. |
| E15 · Tenant isolation | Reuse a browser and pooled database connection across two workspaces holding similar documents. | No other team's clip, candidate, retrieval result, stream event or receipt is returned. |
| E16 · Model failure | Return malformed responses twice, then a provider outage. | Bounded retries end in an editable partial timeline with no external write. |
| E17 · Deletion | Delete an input while analysis is still preparing frames. | The generation fence rejects stale writes and purge covers derived data. |
| E18 · Quota race | Start two analyses with local capacity for one. | Only one reservation succeeds. Cancellation releases unused capacity and wakes the queued job. |
| E19 · Deployment change | Publish version 4 while a version 3 run waits. | Its original target is preserved. A stricter current policy can still stop it. |
| E20 · Bridge | Send the same ticket and event twice, try a new event with that ticket, then revoke the bridge and send a fresh event. | One native run is created. The replay returns its receipt. The consumed ticket and revoked invocation fail. |

#### Platform and recovery tests

Execute these with a local Supabase stack and repeat platform checks in an isolated local staging environment. Execute connected provider checks only in an authorized pilot. Use two users who share one workspace, a third user in another, two independently issued sessions for one person, a synthetic clip and a second clip with the same name but different bytes.

| Case | Test action | Required result |
|---|---|---|
| E21 · Verified identity | Authenticate, revoke the first session, retry with its unexpired token, then retry with the independent second session. Supply a different project's token as a control. | The revoked and foreign tokens fail. The other active session retains its own valid memberships. |
| E22 · Direct access | Use a browser client with the publishable key and a signed-in user. Attempt direct domain reads, decision writes and private object listing. Reuse a SQL connection after an authorization rollback. | Domain data stays behind the API, object listing fails and tenant context is cleared. |
| E23 · Effective cap | Configure a smaller private PDF bucket limit. Test one byte below, at and above the boundary. Import a larger supported video on a volume with space. | PDF policy is enforced at admission. The independent recording path accepts the video. |
| E24 · Upload race | Pause after an acknowledged part, reconnect, cancel during verification and submit a stale close. Repeat with the wrong digest. | Resume requests only missing parts. Neither cancelled nor mismatched evidence reaches a model. All residual objects enter cleanup. |
| E25 · Retrieval | Insert a highly relevant private example in a second workspace, then withdraw the permitted example while the cache is warm. | Neither unauthorized nor withdrawn content reaches the next prompt. |
| E26 · Notification loss | Drop the socket during approval, reconnect twice, deliver duplicate refresh signals and remove the reviewer while the browser is open. | The authorized user sees one decision and the current run state. A removed user receives no protected details. A wrong personal topic fails to join. |
| E27 · Environment rebuild | Create a clean local project, apply all migrations and bucket settings, seed fixtures, run role and adapter tests, then deploy to empty staging. | Schema, privileges, Realtime privacy and bucket cap checks pass. The build log contains no provider credentials. |
| E28 · Restore | Restore a database with a missing evidence blob, a completed row write and a deleted-asset tombstone. Recover allowed objects separately. | Missing evidence stays unavailable until digest verification. The deleted clip stays inaccessible and the prior sheet receipt prevents a retry. |
| E29 · Long input | Import three hours of supported footage well above 250 MiB with a correction in the last minute. | No elapsed cutoff. The final correction is reachable and changes the proposed rule. See E48 for the separate browser soak. |
| E30 · Parts | Shuffle parts, withhold one, repeat one, then send a conflicting digest before completing correctly. | Conflict rejected. Gap is visible. Restored source, audio and video hashes match. A repeated part consumes no additional reservation. |
| E31 · Pressure and interruption | On the retained pilot profile test private preview, approved local host buffering, network loss, slow disk and reauthentication across sessions. | Default preview sends nothing. Cross-session recovery requests only missing ranges. Grant withdrawal prevents further host writes. |
| E32 · Timing | Include variable frame rate, audio delay, a pause, a mask and mute across a window seam, and a seek close to the end. | Source and playback align within Q-13. A redaction never leaks on an adjacent frame or audio packet. |
| E33 · Overlap | Put one action across a boundary, repeat it deliberately later, fail an interior window and retry it. | One merged event, one intentional repeat and an exact missing interval. Successful unrelated windows are reused. |
| E34 · Temporal | Stop and restart worker, API and server with persistent state. Interrupt a batch rollover, pending review and uncertain connector response. | Committed work resumes once logically. An ambiguous write is reconciled and never blindly retried. |
| E35 · Offline | Cache dependencies and models, deny internet access and remove cloud credentials. Run capture, local inference, retrieval, simulation and a clean n8n import. | No forbidden connection attempt. Local evidence, receipts and branches pass. Remove a model and confirm an explicit unavailable state. |
| E36 · R2 ceiling | With a fake bucket, set unknown usage, stale counters, exhausted request allowance, partial writes and a projected 10.8 GB source. | Replication is deferred or reconciled without truncating or deleting local media. No public request is made. |
| E37 · Purge | Delete a generation while a replica is unavailable. Restore an older snapshot, reconnect the device and replay a late write. | Access remains closed. The purge resumes across all known copies. Local and remote inventory agree before it reports success. |
| E38 · Status | Complete upload, fail the last model window and pause replication. Restore each independently. | Local availability, AI coverage with missing seconds and optional replica status appear separately. No false completion. |

#### Additional release scenarios

| ID and first release | Action | Expected outcome |
|---|---|---|
| E39 · Rule reversal · P0-Min | Use two nearly identical imports. Swap “over” for “at least” at 01:53 and run a real local model. | The question cites both observations. Only the confirmed version changes behavior at exactly 100,000 cents. |
| E40 · Single import · P0-Min | Supply parts out of order, retry, leave one missing, submit a changed digest and seek the last frame. | One new receipt per position. A gap prevents sealing. Correct bytes restore the hash. Revocation blocks the next range. |
| E41 · Offline authoring · P0-Min | Use cached software with network monitoring, sign in, reset a synthetic example, import sanitized media, run inference, edit and test. | No public connections, no hosted fallback, no change to an unrelated draft. Display manual mode when weights disappear. |
| E42 · Approval identity · P0-Min | Compare canonical outputs in Python and TypeScript. Reorder keys, then change the condition or destination. | Equivalent records match. Material changes invalidate approval. An unresolved binding never executes. |
| E43 · Restart after simulated send · P0-Min | Commit an append in the isolated simulator and interrupt the worker before its receipt commits. Restart and replay. | Exactly one row. The notification waits for verification. Another duplicate request returns the prior result. |
| E44 · Compiler and evidence · P0-Min | Feed a branch-only reference after a join, misleading OCR about an allowed channel, a missing final window and a stale consent. | All four fail safely with a reason and an editable recovery. No simulation of an unconfirmed write. |
| E45 · Capture recovery · P0-Full | Interrupt the tab and corrupt its last checkpoint. Inspect an unindexed prefix. Repeat with low space and a signed-out session. | Verified bytes survive within the declared storage guarantee. Viewable ranges and unrecoverable time are clearly distinguished. |
| E46 · Edit integrity · P0-Full | Move a mask over a scrolling item. Trim, mute and seek around the join. Approve and then change the edit. | No canary in decoded output, model inputs, logs or export. Old approval fails. Index and timeline remain aligned. |
| E47 · Accessible editor · P0-Full | Create, clone and reorder by keyboard. Change a condition. Undo, redo and race a second tab. | Same executable graph as the canvas. Focus returns to a meaningful control. A stale revision produces a recoverable diff. |
| E48 · Independent performance run · P0-Full | Measure the complete three-hour local inference path and a separate two-hour browser capture. Fail one window and rerun. | Report actual hardware, queue, memory, disk, tail evidence and timing. A valid full result covers every core exactly once. |
| E49 · Physical destination race · P1 | Two workflows share a physical sheet. Expire one lease after a possible append and move a row before read-back. | Only one active dispatcher. Find the exact unique marker or block. Never resend on an empty search. |
| E50 · Clones and remediation · P1 | Deploy a clone, change a supplier after one verified write and close a case with an unresolved second write. | Protect the original business scope, preserve the receipt and unresolved claim, and require separate remediation. |
| E51 · Membership lifecycle · P1 | Accept an invitation twice, switch tenants, change roles, transfer ownership and remove the original assignee. | One acceptance, independent permissions, one owner and a reassigned task. Policy tightening blocks stale authority. |
| E52 · Operational boundaries · P1 | Exercise worker leases, relay permissions, an expired upload, unauthorized listing, support access and token rotation. | Reject stale or cross-role operations. Old receipts keep their markers. Verify audit and rate-limit behavior. |
| E53 · Event and replay races · P1 | Hold the workspace counter, abort, then replay a command with a stale precondition before and after revocation. | No skipped event. Authorized replay works. A revoked actor gets no cached result. No change applies twice. |
| E54 · Publication and monitoring · P1 | Rename, tag, archive, restore and publish. Race a stale review, expire a manual task, reassign, pause and resume. | Version histories survive, held items respect policy and the inbox shows the correct owner and status. |
| E55 · Connector and input contract · P1 | Exercise a selected PDF, Drive snapshot change, ambiguous total, invalid event signature and changed payload with the same delivery ID. | Only the verified single document or valid event proceeds. A ticket never grants unrelated access. |
| E56 · Privacy and operations · P1 | Withdraw an input while a run waits. Expire teaching footage. Submit feedback without reuse permission. Restore an older backup. | Input use stops. Independent approved rules remain. No feedback reaches training. Tombstones survive restoration. |
| E57 · Audit and export · P1 | Inspect a blocked workflow, download its design handoff, revoke an export, filter alerts, query authorized audit entries and request a workspace export. | Read-only status is clear. Revocation holds. Redacted export and audit obey grants. |
| E58 · Partial analysis · P1 | Compare a 90-second action with two repeated actions. Regenerate a selected node with a confirmed answer locked. | Keep actual repeats, combine overlap, preserve the answer and recalculate dependent evidence only. |
| E59 · Comparison and templates · P2 | Compare two demonstrations, provision a second workspace with different aliases, then import a template update. | Surface a rule question. All bindings are fresh. Old approvals cannot be reused. An update becomes a draft. |
| E60 · Simulated commercial controls · P2 | Replay sandbox billing events, reduce a plan, expire an unattended rule and change its destination. | Exactly one entitlement change. Revocation stops unattended action and the standard review path remains available. No payment. |

#### Requirement index

The scenario ID identifies the shared setup. The specific assertion is the acceptance column of the corresponding A4 row. Implement the named check with that assertion even when several checks share a scenario. Keep actual execution status in a test report. A case is due at its own release and every later release. Test evidence must include commit, profile, fixtures, outcome and sanitized artifact reference.

##### P0-Min checks

25 new requirements. Run E01, E02, E03, E16, E21, E22, E30, E39, E40, E41, E42, E43, E44 plus all earlier scenarios.

| Requirement | Family | Scenario | Named check |
|---|---|---|---|
| F-001 | T01 | E21 | `test_f001_session_revoke` |
| F-002 | T01 | E41 | `test_f002_sample_reset` |
| F-011 | T02 | E41 | `test_f011_private_discard` |
| F-015 | T04 | E39 | `test_f015_observation_timeline` |
| F-016 | T04 | E39 | `test_f016_seek_citation` |
| F-017 | T04 | E02 | `test_f017_explicit_inference` |
| F-018 | T05 | E44 | `test_f018_catalog_allowlist` |
| F-019 | T05 | E01 | `test_f019_variable_origin` |
| F-020 | T05 | E39 | `test_f020_confirm_threshold` |
| F-021 | T05 | E16 | `test_f021_invalid_proposal` |
| F-028 | T06 | E44 | `test_f028_compiler_rejects` |
| F-029 | T07 | E03 | `test_f029_branch_outputs` |
| F-030 | T07 | E03 | `test_f030_scenario_regression` |
| F-065 | T17 | E21 | `test_f065_jwt_scope` |
| F-066 | T17 | E22 | `test_f066_table_isolation` |
| F-067 | T18 | E40 | `test_f067_disk_reserve` |
| F-074 | T21 | E30 | `test_f074_part_identity` |
| F-081 | T23 | E41 | `test_f081_no_egress` |
| F-085 | T25 | E44 | `test_f085_source_fence` |
| F-086 | T25 | E40 | `test_f086_active_retry` |
| F-087 | T25 | E39 | `test_f087_merge_conflict` |
| F-088 | T25 | E39 | `test_f088_grounded_draft` |
| F-089 | T26 | E43 | `test_f089_simulated_restart` |
| F-090 | T26 | E42 | `test_f090_canonical_digest` |
| F-091 | T26 | E40 | `test_f091_private_range` |

##### P0-Full checks

17 new requirements. Run E11, E12, E13, E17, E25, E29, E32, E33, E35, E45, E46, E47, E48 plus all earlier scenarios.

| Requirement | Family | Scenario | Named check |
|---|---|---|---|
| F-007 | T02 | E45 | `test_f007_capture_denial` |
| F-008 | T02 | E45 | `test_f008_pause_stop` |
| F-009 | T02 | E29 | `test_f009_long_import` |
| F-010 | T02 | E46 | `test_f010_edit_mask` |
| F-024 | T06 | E47 | `test_f024_clone_identity` |
| F-025 | T06 | E47 | `test_f025_accessible_reorder` |
| F-026 | T06 | E47 | `test_f026_missing_input` |
| F-027 | T06 | E47 | `test_f027_undo_stale` |
| F-053 | T14 | E13 | `test_f053_portability_map` |
| F-054 | T14 | E13 | `test_f054_import_clean` |
| F-068 | T19 | E25 | `test_f068_retrieval_scope` |
| F-073 | T21 | E29 | `test_f073_long_capture` |
| F-075 | T21 | E45 | `test_f075_low_space` |
| F-078 | T22 | E48 | `test_f078_tail_correction` |
| F-092 | T27 | E46 | `test_f092_render_approval` |
| F-093 | T27 | E45 | `test_f093_truncated_epoch` |
| F-094 | T27 | E48 | `test_f094_measured_load` |

##### P1 checks

52 new requirements. Run E04, E05, E06, E07, E08, E09, E10, E14, E15, E18, E19, E20, E23, E24, E26, E27, E28, E31, E34, E36, E37, E38, E49, E50, E51, E52, E53, E54, E55, E56, E57, E58 plus all earlier scenarios.

| Requirement | Family | Scenario | Named check |
|---|---|---|---|
| F-003 | T01 | E51 | `test_f003_invite_revoke` |
| F-004 | T01 | E51 | `test_f004_workspace_switch` |
| F-005 | T01 | E51 | `test_f005_ownership_transfer` |
| F-006 | T01 | E51 | `test_f006_policy_tighten` |
| F-012 | T03 | E31 | `test_f012_cross_session_resume` |
| F-013 | T03 | E26 | `test_f013_revoke_clip` |
| F-014 | T03 | E37 | `test_f014_evidence_purge` |
| F-022 | T05 | E58 | `test_f022_preserve_edits` |
| F-031 | T08 | E54 | `test_f031_review_candidate` |
| F-032 | T08 | E19 | `test_f032_atomic_switch` |
| F-033 | T08 | E54 | `test_f033_workflow_archive` |
| F-035 | T09 | E10 | `test_f035_revoke_binding` |
| F-036 | T09 | E55 | `test_f036_resource_scope` |
| F-037 | T09 | E55 | `test_f037_source_snapshot` |
| F-038 | T09 | E55 | `test_f038_document_conflict` |
| F-039 | T10 | E55 | `test_f039_webhook_replay` |
| F-040 | T10 | E14 | `test_f040_schedule_wall_time` |
| F-041 | T10 | E19 | `test_f041_version_pin` |
| F-042 | T11 | E06 | `test_f042_decision_fence` |
| F-043 | T11 | E54 | `test_f043_manual_expiry` |
| F-044 | T11 | E04 | `test_f044_parallel_dedupe` |
| F-045 | T12 | E07 | `test_f045_append_readback` |
| F-046 | T12 | E08 | `test_f046_notification_order` |
| F-047 | T12 | E09 | `test_f047_ambiguous_delivery` |
| F-048 | T12 | E08 | `test_f048_resume_partial` |
| F-049 | T12 | E54 | `test_f049_stop_run` |
| F-050 | T13 | E26 | `test_f050_run_cursor` |
| F-051 | T13 | E57 | `test_f051_alert_filter` |
| F-052 | T13 | E05 | `test_f052_decision_race` |
| F-055 | T14 | E57 | `test_f055_handoff_only` |
| F-056 | T14 | E20 | `test_f056_bridge_revoke` |
| F-057 | T15 | E57 | `test_f057_audit_scope` |
| F-058 | T15 | E18 | `test_f058_capacity_race` |
| F-059 | T15 | E37 | `test_f059_workspace_erase` |
| F-060 | T15 | E52 | `test_f060_operator_pause` |
| F-061 | T15 | E56 | `test_f061_feedback_consent` |
| F-069 | T19 | E26 | `test_f069_private_hint` |
| F-070 | T18 | E24 | `test_f070_stale_generation` |
| F-071 | T20 | E27 | `test_f071_migration_rebuild` |
| F-072 | T20 | E28 | `test_f072_restore_fences` |
| F-076 | T22 | E31 | `test_f076_spool_consent` |
| F-077 | T22 | E31 | `test_f077_timeline_join` |
| F-079 | T22 | E58 | `test_f079_repeat_action` |
| F-080 | T23 | E34 | `test_f080_durable_resume` |
| F-082 | T23 | E36 | `test_f082_replica_budget` |
| F-083 | T24 | E37 | `test_f083_purge_replay` |
| F-084 | T24 | E38 | `test_f084_gap_display` |
| F-095 | T28 | E49 | `test_f095_physical_queue` |
| F-096 | T28 | E50 | `test_f096_clone_scope` |
| F-097 | T28 | E52 | `test_f097_privilege_matrix` |
| F-098 | T28 | E56 | `test_f098_retention_expiry` |
| F-099 | T28 | E52 | `test_f099_health_throttle` |

##### P2 checks

5 new requirements. Run E59, E60 plus all earlier scenarios.

| Requirement | Family | Scenario | Named check |
|---|---|---|---|
| F-023 | T05 | E59 | `test_f023_demo_comparison` |
| F-034 | T08 | E59 | `test_f034_template_scrub` |
| F-062 | T16 | E60 | `test_f062_sandbox_billing` |
| F-063 | T16 | E60 | `test_f063_policy_expiry` |
| F-064 | T16 | E59 | `test_f064_tenant_provision` |

#### Media experiment and its limits

A Python and FFmpeg experiment during design used synthetic 320 × 180 H.264 at 4 fps with AAC audio, a 40-frame keyframe interval and 8 MiB parts. The test wrote parts back at their original offsets in reverse order, replayed the first part and supplied a withheld middle part last. It also tried a separate approach that cut nominal one-minute MP4s with reset timestamps and concatenated them by stream copy.

| Measured property | Two-hour source | Three-hour source |
|---|---:|---:|
| Input bytes | 239,951,043 | 360,017,448 |
| Parts, including the short final part | 29 | 43 |
| Video frames | 28,800 | 43,200 |
| Reassembled file SHA-256 | Exact match | Exact match |
| Video duration using original bytes | 7,200.000 s | 10,800.000 s |
| Video duration after independent segment concat | 7,203.792 s | 10,805.712 s |

The three-hour case also matched decoded video and audio hashes. Source presentation timestamps placed all 43,200 frames into 180 windows of 240 frames each. In the alternative remux experiment, the decoded video hash still matched despite almost 5.712 seconds of extra duration. This supports retaining original timing and checking duration alongside content. Results depend on muxing settings.

**Scope of proof.** These measurements cover byte recovery and timing on synthetic local files. They do not establish browser capture reliability, production throughput, Temporal recovery, AI accuracy or remote storage behavior. E29–E38 remain product acceptance tests. The following commands reproduce the input and inspection stages on a machine with suitable FFmpeg codecs. Use a fresh directory.

```bash
ffmpeg -loglevel error -f lavfi -i testsrc2=size=320x180:rate=4:duration=10800 -f lavfi -i sine=frequency=480:sample_rate=16000:duration=10800 -c:v libx264 -threads 2 -preset ultrafast -crf 18 -g 40 -pix_fmt yuv420p -c:a aac -b:a 48k source.mp4
ffprobe -loglevel error -show_entries stream=codec_type,duration,nb_frames,width,height -of json source.mp4
```

**Additional high-bitrate check.** A separate two-minute synthetic 1920 × 1080 H.264/AAC sample at 30 fps contained 182,721,507 bytes, about 12.18 Mbps. Python reassembled 22 parts in reverse order with part 11 withheld, a duplicate part 0, then the missing part. SHA-256 matched, 3,600 video frames were recorded and a frame at 119.9 seconds decoded. This is a short local file check. It establishes neither sustained browser recording nor end-to-end analysis speed.

#### Release evidence

The companion design kit contains two reference IR graphs, a structural JSON Schema, release and scenario matrices, a capacity calculator and test programs. It runs independently of the proposed application. The following results apply to those files only.

| Reference check | Observed result | Scope |
|---|---|---|
| Design logic | 11 checks passed | Invoice and lead branches, invalid fields, branch references, cycle rejection, timing arithmetic, part replay, capacity, trace coverage and a simulated database restart |
| JSON Schema | Both graphs accepted, six deliberately invalid variants rejected | Structural constraints on supplied examples. Semantic checks and authorization remain server responsibilities. |
| Digest comparison | Python and TypeScript matched on 110 inputs | 100 normalized graphs and variations plus 10 Unicode and ordering examples in the supported integer profile. This is a regression suite, not a general certification of arbitrary JSON. |
| Resource arithmetic | Three hours at 8 Mbps is 10.8 decimal GB of original data. Three full copies plus the example reserves require about 35.08 GB before additional scratch. | Single-volume planning example. Confirm actual space before transfer. |

The local database exercise uses a disposable SQLite receiver and ledger. It models a persisted send followed by a later read. E43 requires independent simulator storage and an actual Temporal worker restart in the application. All application cases start as `UNRUN`.

Run unit, schema and property tests on each change. Include graph ordering, provenance, boundary values, retry order and duplicate signals. Run Supabase role tests, Temporal replay and injected connector faults on integration changes. Run Playwright, narrow-screen and keyboard checks on UI changes. At every release run the inherited scenarios and the new checks in the requirement index. P0-Min requires a monitored offline demonstration. P0-Full adds locked evaluation, long media, recovery and redaction. P1 adds isolation under concurrency and restoration on an independent configuration. Record commit, dependency and model manifests, machine profile, observed usage, pass/fail counts, unrun tests and open defects.

### D3 Deployment and operations

#### Environments and topology

| Environment | Resources | Data rule |
|---|---|---|
| Development | Supabase CLI, Temporal development service with file persistence, FastAPI, Next.js, Python workers, local models | Synthetic data, loopback access, no real effects. No cloud account needed. |
| Test | Disposable isolated local data volumes, fake providers, gold model outputs and pinned local n8n instance | Rebuild on demand. Run a separate real-model test against cached weights. |
| Staging | Separate configuration, secrets, volumes, users and Temporal namespace. May run sequentially on the same owned host. | Synthetic fixtures and simulated network faults. Optional connected contract tests are explicitly labeled. |
| Retained pilot | Pinned [self-hosted Supabase][spself], self-hosted Temporal with its own Postgres, private ingress, persistent media and secret mounts | One approved host or private network. Admit customer content only after access, recovery, capacity and data-handling checks. |

```mermaid
flowchart TD
    B["Browser"] --> W["Local Next.js"]
    B --> A["FastAPI"]
    B --> S["Supabase Auth and Realtime"]
    W --> A
    A --> D["Supabase Postgres and pgvector"]
    A --> M["Private disk and media index"]
    A --> F["Private small-file broker"]
    D --> O["Outbox relay"]
    O --> T["Self-hosted Temporal"]
    T --> P["Python workers"]
    P --> M
    P --> D
    P --> L["Local models and OCR"]
    P --> X["Simulated connectors"]
```

All baseline services run inside the selected machine or its private container network. Keep database ports, model inference, Temporal administration and developer consoles private. Use a trusted HTTPS origin for the browser with a configured local trust chain where required. Do not expose a workstation to the public internet to obtain a demo URL. An attended local demo can use a pre-recorded walkthrough and a reproducible repository for reviewers. Public webhooks and remote users need an independently reachable, secured host.

#### Local environment and configuration

This is a build specification. The following setup assumes the application code, migrations and dependency locks described in D4 have been created. Use an OS and container runtime that are licensed for the intended use. Keep local packages, fonts, images and model weights cached so the application does not fetch them at runtime.

| Setting | Owner | Purpose |
|---|---|---|
| `FLOWFORGE_PROFILE=LOCAL_ZERO`, `REMOTE_EGRESS=false` | All services | Reject external destinations by default. Enforce with network policy too. |
| `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `NEXT_PUBLIC_API_ORIGIN` | Next.js and browser | Trusted local public endpoints and browser key. No service secret. |
| `SUPABASE_URL`, `JWT_ISSUER`, `JWT_AUDIENCE`, `JWT_ALLOWED_ALGORITHMS` | FastAPI | Match the configured issuer, asymmetric keys and expected audience. |
| `DATABASE_URL`, `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | Each Python service | Per-role connection limits and transaction context |
| `SUPABASE_SECRET_KEY`, `SUPABASE_STORAGE_ENDPOINT`, `MAX_DOCUMENT_BYTES=10485760` | Small-file broker | Local private documents and export access |
| `MEDIA_ROOT`, `MEDIA_SCRATCH_ROOT`, `MEDIA_PART_BYTES=8388608`, `MEDIA_RESERVE_BYTES=536870912` | Media service | Mounted durable path, temporary working area, bounded transfer and minimum free room |
| `WINDOW_SECONDS=60`, `OVERLAP_SECONDS=2`, `INFERENCE_SLOTS=1` | Analysis workers | Bound a single pass, keep the complete timeline |
| `TEMPORAL_ADDRESS=127.0.0.1:7233`, `TEMPORAL_NAMESPACE=default` | Local host processes | Development values. Use private service DNS and the provisioned namespace for a retained pilot. |
| `OLLAMA_NO_CLOUD=1`, `OLLAMA_BASE_URL`, `VISION_MODEL=qwen3-vl:2b` | Ollama service and its gateway | Apply the cloud-disable flag to the Ollama process itself. Pin the downloaded artifact digest. |
| `ASR_MODEL_PATH`, `EMBEDDING_MODEL_PATH`, `HF_HUB_OFFLINE=1` | Worker | Use preloaded speech and embedding weights. Return a clear error when unavailable. |
| `CONNECTOR_MODE=simulate`, `R2_ENABLED=false`, `BILLING_MODE=off` | Gateways | No OAuth application, storage subscription or payment provider needed |
| `NEXT_TELEMETRY_DISABLED=1`, `OTEL_EXPORTER_OTLP_ENDPOINT` | Web and services | Disable external telemetry. Restrict optional traces to the local collector. |

**Bootstrap sequence**

1. Inventory OS, CPU, memory, free disk, GPU if present and model runtime support. Install pinned versions of the container runtime, Supabase CLI, Temporal CLI, Node package manager, Python toolchain, FFmpeg, Tesseract, whisper.cpp and Ollama. Record dependency licenses. Download local speech and embedding weights plus required language data. Set cloud-disable mode on the Ollama service, start it locally, then run `ollama pull qwen3-vl:2b` during setup. Verify local inference with a synthetic screen image. [Ollama settings][ollamafaq]
2. Initialize the repository once with `supabase init`. Commit configuration, ordered migrations and synthetic seeds. Start development with `supabase start`. Configure the local Auth issuer, signing keys, email catcher, callback and client URLs. Provision private small-file buckets, pgvector, RLS and private Realtime. Use `supabase db reset` only on disposable development data. [CLI][spcli] · [Local migrations][splocal]
3. Create private media, scratch and Temporal data directories. Test actual writes and deletion. Start the development service from B3, then API, relay, workers and Next.js. For P0-Full add the local n8n instance only during portability checks. Run the simulator under separate credentials and storage from the live adapter.
4. Run preflight checks for issuer and JWKS, migrations, private buckets, model digest, OCR, microphone-optional capture, disk reserve, worker connection, task queues and an authenticated test request. Show missing optional features and block dependent operations. A dead model worker must leave preview, export of existing drafts and manual editing available.
5. Apply a deny-by-default outbound policy to backend workloads and a monitored test browser, allowing only named private services and local DNS as necessary. Disable hosted telemetry, analytics and model downloads during runtime. Observe attempted as well as successful connections. With two isolated accounts, verify a real local model call and simulated workflow. Add local n8n import in P0-Full. Report missing dependencies clearly.
6. For an approved connected pilot, enable only specific adapters and allowlisted destinations, with separate credentials and reviewer gates. Retest the local profile after every change. Credentials or one-time trial credits are never required to pass the core demo.

#### Database connections and migrations

Use short-lived transactions over a private database connection with the intended runtime role. Enforce transport protection across host boundaries. Never hold a connection while waiting on media, a model, a provider or a human. Test transaction-local context and prepared statement compatibility before changing pooling mode. [Connection modes][spdb]

Compute a worst-case connection count as `sum(replicas × processes per replica × (pool size + max overflow))`, plus scheduled jobs, deployment overlap and operational headroom. For example, two API replicas with two processes and four slots each use up to 16 connections. Three single-process workers with two slots each add six. Include the relay and temporary rollout replicas before selecting a project size. Measure actual usage and pool wait time. Next.js uses the API for domain access.

Commit all application DDL, extension setup, grants, functions, RLS policies, indexes and Realtime policies as ordered SQL files under `supabase/migrations/`. Keep deployment-level bucket settings and project options in an idempotent configuration step. Inspect an empty database build and an upgrade from the last live revision. Apply reviewed migrations to staging, then production through a serialized CLI deployment job. Use a forward repair for a failed rollout and preserve old readers through the compatibility window. [Deploy migrations][spdeploy]

#### Capacity worksheet

Start with two concurrent users, five lightweight API requests per second, one media decoder and one model slot. Run short and three-hour fixtures separately. Log CPU, RAM, GPU memory if present, storage rate, total writes, model tokens, average window time, peak queue delay, disk headroom and coverage. Test the largest enabled workload while an operator edits and a reviewer approves. Set concurrency from measurements. A worker unable to finish its smallest batch must yield an actionable error.

| Calculation | Example or interpretation |
|---|---|
| Source bytes retained | One 2-hour recording per day at 4 Mbps for seven days needs about 25.2 GB for sources alone. Include all copies and scratch before accepting this workload. |
| Model queue duration | At an assumed 20 seconds per window, 180 windows would take 60 minutes on one slot before merge. Replace this estimate with measurements. |
| Processing speed | Report wall-clock processing time divided by original duration. A factor of 2 means two hours of processing per media hour. |
| Overload | Throttle per workspace, prioritize approvals, isolate media from connector queues and keep the backlog on disk. Never silently skip windows or purchase capacity automatically. |

#### Machine qualification and storage admission

Record CPU model, cores, RAM, available GPU and VRAM, disk devices, filesystem, encrypted volume status, OS, container runtime, browser, codec and model digest. The profiles below are test scenarios. No minimum machine has been measured for the full application.

| Mode | Start condition | Degradation and visible promise |
|---|---|---|
| Capture and review | Successful browser capability check, playable sample and verified space for the next interval | Continue importing or capturing while inference is unavailable. Preserve local review and export under the assigned policy. |
| Local analysis | Memory preflight plus successful warm-up of the actual model and one representative window with the rest of the stack running | One decoder and one inference slot. Reduce batches, unload idle models or defer. Record model changes and re-evaluate results. |
| Qualified multi-hour host | E29 and E48 passed with measured headroom and retained artifacts | Publish the exact tested configuration and speed. Never infer another machine’s capacity from total RAM alone. |
| Retained pilot | Above checks plus persistent services, isolation tests, encrypted independent backup and a restore drill | State tested recovery point, restore duration and service availability. No always-on commitment from a sleeping workstation. |

1. Estimate source bytes = total measured bits/second × seconds ÷ 8. For each physical volume subtract outstanding reservations and an independent protected database reserve from actual free bytes. Estimate *additional* copies still required, indexes, render scratch and spooling on that volume. Already-written bytes have reduced the observed free count. Never subtract them twice.
2. Start the media reserve at the greater of 512 MiB and two minutes of current growth. For a co-located database start with a separate 2 GiB protected reserve, then refine using measured WAL, migration and backup growth. Refuse new admissions before starving the database. Warn and checkpoint a running session. An external volume or cleanup lets work continue.
3. A three-hour 2 fps scan produces 21,600 candidates. If retained at 20 kB each they consume roughly 432 MB. Stream thumbnails and keep only necessary evidence. Measure queue delay, decoding, cheap scan, OCR, optional ASR, local vision, retrieval, merging, validation and human review. Wall time includes parallel work only once.
4. Report wall seconds / source seconds, per-stage active time, process and whole-host peaks, free-space low point, first and last evidence, retries, reused intervals, failures and correction count. Run a representative dense 10-minute sample before the long test. A projection is a forecast. The final measurement must cover the entire source.

#### Browser and accessibility qualification

Test the target Windows machine with the installed Firefox build first, then current Chromium-based browsers on Windows and Safari on macOS when available. Record the exact versions and the date. The table describes test obligations. No browser is certified by this blueprint.

| Surface | Test | Recovery |
|---|---|---|
| Capture | Secure chooser, allowed codecs, optional audio, pause, browser stop, tab loss, OPFS, storage eviction and screen changes | Import a local supported file, or choose the consented local spool if available. |
| Playback | Decode and seek around keyframes, range reads, MSE compatibility, session expiry, revoked grant and repaired prefix | Switch to verified same-origin range playback, then provide a supported viewing derivative if needed. |
| Timeline | Keyboard seek, accessible time fields and transcript, mask controls, explicit uncertainty and progress announcements | Provide start/end controls and list navigation for pointer-free editing. |
| Editor and decisions | Keyboard-only reorder, meaningful focus, diff text, zoom, high contrast, error association and live status | An ordered form view can complete the same task as the canvas. |
| Operations | Task filtering, pagination, recovery prompts and status changes without color-only signals | Provide a text status, next action and accessible refresh. |

#### Delivery pipeline

1. Pull request verifies formatting, type checks, API compatibility, the Supabase migration history, tenant and object permissions, dependency locks, graph schema, fixtures and render checks.
2. Build signed service images and the matching Next.js release. Record digests, model manifest and workflow worker compatibility. Apply backward-compatible Supabase schema additions and configuration checks before dependent code.
3. Deploy to staging. Verify Supabase Auth redirects, private buckets, Realtime policies and endpoint origins. Run the synthetic record-to-release, recovery, clean n8n import, data isolation and deletion tests. Replay stored Temporal histories against new workflow code.
4. Release to an internal workspace first, then one consenting pilot. Monitor unknown effects, model regressions, error rates and latency through a complete work cycle before widening access.
5. Roll back by image digest and feature flags. Keep compatible workers available for pinned workflow histories. Backfill and validate database changes before removing old schema. Reconcile pending external writes before restarting affected queues.

Publish a deployment manifest with the application commit, Supabase project reference, migration revision, API schema digest, bucket and private-channel checks, worker compatibility and model versions. Include only nonsecret identifiers. Fail startup for an invalid issuer, web/API environment mismatch or missing settings for an enabled service.

#### Observability and incident response

Use a root trace per analysis or run. Child spans represent frame extraction, retrieval, model batches, validation, approval wait, dispatch and receipt verification. Attach opaque run and tenant IDs, model configuration hash, duration, units, result and error class. Keep high-cardinality identifiers in restricted traces. Aggregate metrics by environment, provider and operation. Disable raw prompt and completion capture by default. [OpenTelemetry signals][otel]

| Signal | Trigger | Response |
|---|---|---|
| Possible wrong or repeated effect | Any confirmed occurrence | Pause affected gateway capability, retain evidence, identify all affected runs and reconcile before resuming |
| Pending review backlog | Oldest pending task exceeds 80% of its deadline | Remind eligible reviewers and route unassigned tasks to admin |
| Stalled analysis | Heartbeat absent for two configured intervals or queue age above the tested baseline | Inspect local disk, worker availability and memory. Resume from the committed window or reduce parallelism. |
| Provider outage | More than 10% transient failures over 10 minutes with at least 20 attempts | Open the connector circuit, hold pending work and permit controlled recovery probes |
| Orphaned dispatch | Sending lease expires | Mark uncertain and start read-only reconciliation |
| Purge misses its deadline | Any job older than 24 hours with active copies | Keep the tombstone active, retry the failed store and open an incident |
| Model behavior changes | Release metric falls below its gate | Restore the last approved manifest, preserve failed examples and regenerate affected drafts only with permission |

#### Backup and restore drill

1. **Prepare.** Stop new writes and drain or checkpoint workers. Record the outbox watermark, media manifest versions and unsettled effect IDs. Require an encrypted independent backup location for a recoverable pilot. A copy on the same disk cannot cover disk failure.
2. **Capture.** Take a consistent backup set of Supabase application, Auth and managed metadata, actual private bucket files, recording manifests and bytes, Temporal persistence and visibility databases, compatible worker versions and deployment configuration. Back up decryption material separately. Prefer a quiesced snapshot for the single-host pilot. Verify inventory and checksums. A database dump alone cannot recover object data. [Database backups][spbackup]
3. **Restore in isolation.** Keep ingestion, scheduled jobs and external access disabled. Restore a mutually compatible set and apply the latest independent deletion log first. Reconcile bucket content and local parts with manifests. Mark missing assets unavailable. Use a verified optional replica only after access, key and deletion checks.
4. **Reconcile.** Inspect active Temporal histories, transaction outbox, expired approvals, missed triggers and the effect ledger. Cross-check destinations for uncertain calls. An unprovable write remains blocked for human review. Never blindly re-execute work from backup.
5. **Resume.** Test identity, cross-tenant denials, evidence seek, tombstones, private notifications, pending approval and simulated run. Record actual loss window and recovery time. Resume queues deliberately after reconciliation. Repeat after material migrations. Without an independent target, disclose the risk and use synthetic data only.

### D4 Implementation plan

#### Repository boundaries

| Path | Contents |
|---|---|
| `apps/web/` | Next.js App Router, `proxy.ts`, SSR and browser Supabase clients, callback handling, capture, editor, private subscriptions and inbox |
| `services/api/` | FastAPI JWT dependencies, scoped database transactions, authorization, domain commands, event reads and OpenAPI generation |
| `services/storage-broker/` | Local range writes, manifest and disk accounting, small-file API, optional R2 adapter and purge reconciliation |
| `workers/media/` | File inspection, render verification, frame selection, OCR and cleanup |
| `workers/authoring/` | Planning graph, model adapters, operation search and model evaluation hooks |
| `workers/runtime/` | Temporal workflows, schedules, activities, dispatch, reconciliation and cancellation |
| `packages/contracts/` | IR schemas, typed record schemas, event definitions and generated TypeScript bindings |
| `packages/compiler/` | Validator, expression interpreter, path planner, canonical digest and simulator |
| `packages/connectors/` | Capability cards, OAuth adapters, simulators, binding validation and receipts |
| `packages/exporters/` | n8n profiles, sanitized templates, portability checks and golden exports |
| `supabase/` | CLI configuration, ordered SQL migrations, role and RLS tests, synthetic seeds and bucket configuration |
| `infra/` | Local Compose, private service networking, model cache, configuration, self-hosted pilot manifests, backup and telemetry |
| `evals/`, `tests/` | Corpus manifests, annotations, scenario suites, end-to-end cases and fault injection |

#### First vertical slice

**One new invoice, two competing rules and one interrupted write.** Begin with a sanitized two-minute recording. At 00:41 the operator says “over $1,000.” At 01:53 they correct the rule to include $1,000. Keep a second clip that ends with the exclusive rule. Measure when FlowForge actually detects the difference.

1. A seeded builder imports one approved file. Verify its hash, seek to the last action and open evidence by timestamp. An unrelated user must receive no protected media or metadata.
2. A real local model proposes observations. Explain how the two comparisons differ. Ask for confirmation. Store the answer with both timestamps. A purposeful test with the final interval missing must block the ambiguous action.
3. Edit the rule in a list, select the simulated ledger and finance channel, and validate the graph. Use verified structured fixtures for the new invoices. This stage tests learned workflow behavior. The P1 PDF extraction benchmark measures a separate capability.
4. Run fresh invoices at 99,999, 100,000 and 100,001 cents. Confirm the ordered effect set. Replace `gte` with `gt` and repeat in an isolated simulation. Only the middle case changes. A missing currency must stop with a correction prompt.
5. Put a synthetic append into durable simulated storage, stop the worker before the receipt commits and restart it. Reconcile the existing marker. Require exactly one row and only the expected message. Repeat the business item, then show the duplicate disposition.
6. Save an evidence bundle with the approved generation, coverage report, machine profile, decision and receipt IDs, and a sanitized network check. Label simulation, recorded output and live inference explicitly. Never use customer data in a public demo.

**What the first demo establishes.** A person can inspect and correct a proposed rule, apply it to unseen inputs and observe recovery. The full release still requires multi-hour analysis, capture, graph editing and portability tests.

#### Build order for a solo engineer

Complete each milestone with an observable result. Estimate calendar time after measuring local setup, video processing and model quality. A build can demonstrate the complete core workflow without live cloud accounts.

| Milestone | Scope | Build and demonstrate | Exit condition |
|---|---|---|---|
| M0 · Contracts | P0-Min | Define outcomes, acquire synthetic clips, test local model startup, disk reserve and a basic tenant boundary. | A sample frame yields a real local observation. The expected branch outputs are independently agreed. |
| M1 · Deterministic core | P0-Min | Implement the invoice graph, validator, list view, fixtures, verified decision digest, simulator and source check. | A one-cent change changes the intended branch. Wrong-destination and missing-source tests block. |
| M2 · First complete path | P0-Min | Connect authorized import, single-epoch seek, observations, explicit questions, durable simulation and fault injection. | Finish the first vertical slice offline. Compare the two recordings. |
| M3 · Media and AI at scale | P0-Full | Add browser recording, masking, source maps, long files, staged sampling, merge, hybrid retrieval and gap repair. | Produce a complete three-hour result plus independent real browser evidence. |
| M4 · Authoring and portability | P0-Full | Finish graph and list parity, scenarios, versioned changes, machine report and n8n export. | A fresh user can run and explain the full demonstration and import the clean lead fixture. |
| M5 · Team and review | P1 | Add roles, revocation, binding review, continuous local buffering, private events and cross-session recovery. | Multiple users cannot cross scope, approve stale decisions or reuse a revoked resource. |
| M6 · Connected operation | P1 | Implement document extraction, receipts, active deployments, trigger admission, schedules, bridge and reconciliation. | Simulator suite passes. Report real adapter checks independently, with explicit approval and accounts. |
| M7 · Pilot and resilience | P1 | Self-host retained services. Exercise backup, restore, key rotation, optional replica controls and operator procedures. | Security and recovery evidence complete. Admit customer data only after consent and operational readiness. |
| M8 · Measured expansion | P2 | Compare examples, reconfigure a second team, simulate entitlements and test policy expiration. | Report measured results, residual risk and operator effort. |

#### First development backlog

| Order | Deliverable | Dependency | Exit check |
|---|---|---|---|
| 1 | Machine inventory, sample consent, two synthetic clips and local runtime preflight | Existing workstation | One real extraction and a measured disk estimate |
| 2 | Ordered migrations, private accounts and scoped reads | Local Supabase | Tenant and expired-session denial tests pass |
| 3 | IR validator, trusted rule editor, fixed expected cases and simulated receiver | Reference examples | No credential or public connection needed |
| 4 | FastAPI import, epochs, receipts, index and protected media player | 1–2 | Retry a missing range, verify bytes and seek the final second |
| 5 | Temporal worker, model proposal, evidence merge and clarification UI | 1–4 | A late correction changes the confirmed graph |
| 6 | Simulation, lost-acknowledgement test, restart and graph diff | 3–5 | No duplicate, no out-of-order effect, visible recovery |
| 7 | Repeat with egress blocked and a clean database | 1–6 | Machine-readable test outcomes, sanitized demo evidence and failure notes |

#### Failure decisions for the first implementation

| Observation | What to do next | What stays unchanged |
|---|---|---|
| The local model misses an amount or the exact comparison | Inspect the crop, speech alignment and OCR evidence. Ask for confirmation and compare alternatives on the same examples. | The compiler still requires typed, authorized values. |
| Processing takes too long | Profile stage times, cache reused evidence, reduce redundant OCR and batch model calls. Publish a separate deferred mode if necessary. | Preserve every approved interval and the decisive final action. |
| A long capture risks exhausting storage | Stop optional replicas, release safe scratch, offer a larger local volume and checkpoint before the reserve. | Keep the original resolution and acknowledged bytes. |
| A team wants a different destination | Bind a separately authorized alias, retest the exact resource and obtain new approval. | Keep historic versions and original receipts. |
| A provider gives an ambiguous result | Inspect the read-only evidence path and keep any unresolved item blocked. | No blind retry, even when an SLA is at risk. |

#### Engineering handoff

Keep the product requirements, architecture and design in this document. The companion kit provides a machine-readable requirement matrix, the example workflow graphs, an IR schema, deterministic checks and a local capacity calculator. Its checks are reference calculations. The production application remains to be built.

| Implementation artifact | Owner and acceptance |
|---|---|
| Migrations, role matrix and data dictionary | Database layer. Rebuild from empty and upgrade a prior data set. Generate column metadata and ensure all tenant relationships and privileges are tested. |
| OpenAPI and event registry | FastAPI. Export from the implementation, validate tagged payloads, diff against the previous version and regenerate the web client. |
| Media compatibility report | Media worker and frontend. Attach fixture hashes, OS, browser, codec, source maps, disk measurements, revocation and recovery results. |
| Model and dependency manifest | AI and release tooling. Pin runtime versions, hashes, quantization, prompts, evaluation suite, retrieval corpus, SBOM and applicable license notices. |
| Verification evidence | Test runner. Join A4 IDs to named assertions, results and artifact hashes. Record skipped, blocked and failed checks separately. |
| Pilot readiness record | Deployment owner. Attach restore rehearsal, secret rotation, incident response, monitoring, support scope and customer acceptance. |

#### Definition of done

A feature is complete when its API, authorization, UI states, idempotency, migration, tests, telemetry and recovery action are present. A release is complete when all due F-rows are verified, applicable Q-gates have evidence, live side effects are reconciled, the previous version can still finish its work and the recorded demonstration works from a clean workspace.

### D5 Customer pilot

#### Pilot protocol

1. Recruit an operations team willing to show a repetitive workflow with scrubbed examples. Ask who completes it, who owns approval, what a mistake costs, how exceptions arrive and how the team recognizes duplicates.
2. Observe 10 manual tasks. Capture active handling time, waiting time, number of tools and correction frequency. Record the current process and obtain agreement on the exact outcomes.
3. Start with simulated destinations. For a connected pilot, bind existing authorized test accounts. Confirm headers, supplier aliases, resource identities, currency, notification rule, reviewer, timezone, duplicate policy, retention and volume.
4. Process at least 10 items in simulation. Compare proposed changes with the operator's own work. Resolve disagreements and add regression cases.
5. With explicit approval and available accounts, collect 30 matched observations if feasible. Randomize which approach each operator uses first. Counterbalance equivalent tasks, account for practice and separate active effort from waiting. Include correction, approval, retry, setup and failure costs. Report paired differences and uncertainty. Label simulated and live observations separately.
6. Repeat the setup with another team's sanitized data and different column order. Measure time to first passing test, connector changes, configuration changes and any code changes. Feed repeatable gaps into the capability catalog.
7. Record the decision to expand, revise or stop. Expand only if the team requests continued use, the time-saving target is met and no unresolved unauthorized or duplicate effects remain. A small pilot illustrates feasibility rather than market size.

#### Customer configuration checklist

| Configuration | Example decision | Test the customer should witness |
|---|---|---|
| Source and field meanings | Selected Drive PDF, customer-approved supplier aliases | Unknown supplier opens correction |
| Business key | Supplier code plus invoice ID | Resubmitting the same invoice cannot add a second row |
| Destination and format | Approved ledger tab, integer USD cents, agreed header sequence | Leading zeros survive and exact values are visible |
| Conditional notification | At least USD 1,000, finance channel only | Compare the two sides of the boundary |
| Human ownership | Named reviewer and backup administrator | Author exclusion, expiry and reassignment behave as agreed |
| Recovery | Confirmed row with an unavailable notification channel | Recovery delivers only the missing message |
| Exit | Pause controls, export format, token revocation and purge date | Owner can stop new work and retain a redacted audit record |

#### Portfolio demonstration

| Time | Screen and action | Evidence of engineering work |
|---|---|---|
| 0:00–0:25 | Seek to the last action of a long recording and open its cited step | Multimodal evidence and timestamp alignment |
| 0:25–0:50 | Resolve the missing notification rule and inspect the generated graph | Human feedback converted to an executable rule |
| 0:50–1:20 | Run a different invoice, then change the amount by one cent | Reusable field mapping and branch correctness |
| 1:20–1:50 | Approve a simulated row and message. Replay the input. | Permissions, immutable effects and duplicate prevention |
| 1:50–2:20 | Simulate a confirmed Slack rejection, correct access and resume | Partial failure recovery with one row receipt |
| 2:20–2:45 | Import the separate lead fixture into n8n and show its two paths | Portability boundary and target verification |
| 2:45–3:00 | Show observed benchmark results with sample counts and any verified pilot outcomes | Product impact, cost, errors and evidence-based tradeoffs |

For an **AI engineering** interview, bring the annotated corpus, model comparison and corrected failure examples. For a **forward deployed engineering** interview, bring the customer process map, integration decisions, onboarding comparison and before/after measurements. For a **full-stack** interview, show the editor, API contracts, permission tests and recovery trace. Label simulations, synthetic examples and observed customer results distinctly.

#### Decisions to close before production

| Decision | Proposed default | Evidence needed to change it |
|---|---|---|
| Which workflow leads the pilot? | Invoice intake, with the lead example as a portable test | Observed task frequency, access to sanitized examples and error cost |
| What can run unattended? | P1 requires approval for every external effect set | Scoped P2 policy with rate and amount caps, emergency stop, owner expiry and measured safety results |
| Which models and n8n versions ship? | Record exact identifiers in a tested release manifest | Reproducible accuracy, cost and clean import results |
| Which regions and subprocessors are allowed? | Approved local host and no external services by default | Customer policy, documented consent and verified destination configuration |
| How will customers pay? | No payment in the demo or zero-spend pilot | Separate commercial decision after willingness-to-pay and entitlement tests |
| What is the public product name? | FlowForge as the project name | Check naming and distribution requirements before a public commercial launch |

## Engineering references

Engineering sources support the external interfaces and constraints used in this edition. Pricing, compatibility and service behavior must be checked at release time. The budgets, sample workloads, rollout thresholds and proposed acceptance rules are FlowForge design choices.

| Topic | Primary references |
|---|---|
| Product context | [UiPath task recording][uipath] · [FlowFuse name history][name] |
| Capture and accessible design | [MediaDevices.getDisplayMedia][capture] · [MediaRecorder][recorder] · [WCAG 2.2][wcag] · [React Flow accessibility][rf] |
| Local AI | [Ollama settings][ollamafaq] · [Qwen3-VL][qwen] · [Speech recognition][whisper] · [Structured outputs][structured] · [Embeddings][minilm] |
| Recording and storage | [Media recording specification][recordspec] · [OPFS][opfs] · [FFmpeg segmentation][ffsegments] · [R2 API][r2api] · [R2 pricing][r2cost] · [Subscription][r2start] |
| Self-hosted orchestration | [Temporal license][temsrc] · [Self-hosting][temself] · [Development server][temcli] · [Small deployment][temsmall] · [History rollover][temcontinue] · [Cloud pricing][temprice] |
| Retrieval and storage | [PostgreSQL RLS][rls] · [pgvector][vector] · [Hybrid search][hybrid] · [Supabase vectors][spvector] |
| Next.js and Supabase Auth | [SSR setup][spssr] · [Cookie and cache behavior][spcookies] · [JWT verification][spjwt] · [User sessions][spsessions] |
| Supabase permissions and connectivity | [Data API grants][spapi] · [Keys][spkeys] · [RLS][sprls] · [Postgres connections][spdb] |
| Supabase media and hosting | [Storage policies][spstorage] · [Storage metadata][spmeta] · [Size limits][spfilelimits] · [Hosted allowances][spfree] · [Self-hosting][spself] |
| Supabase notifications | [Private channel access][spauthz] · [Broadcast][spbroadcast] |
| Supabase operations | [CLI][spcli] · [Local migrations][splocal] · [Migration deployment][spdeploy] · [Backups][spbackup] · [Function limits][splimits] |
| Orchestration | [LangGraph persistence][lg] · [Temporal workflows][temp] · [Signals][signals] · [Schedules][schedules] · [Retry policy][retry] |
| Authorization and privacy | [OAuth 2.0 security best practice][oauth] · [Google web OAuth][googleoauth] · [Slack OAuth][slackoauth] · [OWASP file uploads][file] · [OWASP prompt injection][prompt] |
| Google Workspace | [Drive scopes][scope] · [Picker][picker] · [PDF download][download] · [Sheets append][append] · [Read back][get] · [Raw values][raw] |
| Messaging and telemetry | [Slack chat.postMessage][slack] · [OpenTelemetry signals][otel] |
| n8n | [JSON exchange][nexport] · [Manual Trigger][nmanual] · [Edit Fields][nset] · [If][nif] · [Google Sheets][nsheets] · [Slack][nslack] |
| Compatibility and controls | [WebM media segments][msewebm] · [MSE support][mseprobe] · [HTTP digests][digestspec] · [Canonical JSON][jcs] · [PostgreSQL functions][pgfunc] · [Index builds][pgindex] · [Wilson intervals][wilson] |

[msewebm]: https://www.w3.org/TR/mse-byte-stream-format-webm/
[mseprobe]: https://developer.mozilla.org/en-US/docs/Web/API/MediaSource/isTypeSupported_static
[digestspec]: https://www.rfc-editor.org/rfc/rfc9530
[jcs]: https://www.rfc-editor.org/rfc/rfc8785
[pgfunc]: https://www.postgresql.org/docs/current/sql-createfunction.html
[pgindex]: https://www.postgresql.org/docs/current/sql-createindex.html
[wilson]: https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm
[uipath]: https://docs.uipath.com/autopilot/other/latest/user-guide/build-workflow-from-task-recording
[name]: https://flowfuse.com/blog/2023/08/flowforge-is-now-flowfuse/
[capture]: https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getDisplayMedia
[recorder]: https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder
[wcag]: https://www.w3.org/TR/WCAG22/
[rf]: https://reactflow.dev/learn/advanced-use/accessibility
[temsrc]: https://github.com/temporalio/temporal
[temself]: https://docs.temporal.io/self-hosted-guide
[temprice]: https://temporal.io/pricing
[temcli]: https://docs.temporal.io/cli/command-reference/server
[temsmall]: https://docs.temporal.io/self-hosted-guide/small-deployment
[temcontinue]: https://docs.temporal.io/workflow-execution/continue-as-new
[r2cost]: https://developers.cloudflare.com/r2/pricing/
[r2start]: https://developers.cloudflare.com/r2/get-started/
[r2api]: https://developers.cloudflare.com/r2/api/s3/api/
[spfree]: https://supabase.com/pricing
[spself]: https://supabase.com/docs/guides/self-hosting/docker
[ollamafaq]: https://docs.ollama.com/faq
[nfree]: https://docs.n8n.io/hosting/community-edition-features/
[qwenbase]: https://huggingface.co/Qwen/Qwen3-VL-2B-Instruct
[qwen]: https://ollama.com/library/qwen3-vl:2b
[recordspec]: https://www.w3.org/TR/mediastream-recording/
[opfs]: https://developer.mozilla.org/en-US/docs/Web/API/File_System_API/Origin_private_file_system
[ffsegments]: https://ffmpeg.org/ffmpeg-formats.html#segment_002c-stream_005fsegment_002c-ssegment
[structured]: https://docs.ollama.com/capabilities/structured-outputs
[whisper]: https://github.com/ggml-org/whisper.cpp
[minilm]: https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2
[rls]: https://www.postgresql.org/docs/current/ddl-rowsecurity.html
[vector]: https://github.com/pgvector/pgvector
[hybrid]: https://supabase.com/docs/guides/ai/hybrid-search
[spssr]: https://supabase.com/docs/guides/auth/server-side/nextjs
[spcookies]: https://supabase.com/docs/guides/auth/server-side/advanced-guide
[spjwt]: https://supabase.com/docs/guides/auth/jwts
[spsessions]: https://supabase.com/docs/guides/auth/sessions
[spapi]: https://supabase.com/docs/guides/api/securing-your-api
[spkeys]: https://supabase.com/docs/guides/getting-started/api-keys
[sprls]: https://supabase.com/docs/guides/database/postgres/row-level-security
[spdb]: https://supabase.com/docs/guides/database/connecting-to-postgres
[spvector]: https://supabase.com/docs/guides/database/extensions/pgvector
[spstorage]: https://supabase.com/docs/guides/storage/security/access-control
[spmeta]: https://supabase.com/docs/guides/storage/schema/design
[spfilelimits]: https://supabase.com/docs/guides/storage/uploads/file-limits

[spauthz]: https://supabase.com/docs/guides/realtime/authorization
[spbroadcast]: https://supabase.com/docs/guides/realtime/broadcast
[spcli]: https://supabase.com/docs/guides/local-development/cli/getting-started
[splocal]: https://supabase.com/docs/guides/local-development/database-migrations
[spdeploy]: https://supabase.com/docs/guides/deployment/database-migrations
[spbackup]: https://supabase.com/docs/guides/platform/backups
[splimits]: https://supabase.com/docs/guides/functions/limits
[lg]: https://docs.langchain.com/oss/python/langgraph/persistence
[temp]: https://docs.temporal.io/workflow-execution
[signals]: https://docs.temporal.io/develop/python/workflows/message-passing
[schedules]: https://docs.temporal.io/develop/python/workflows/schedules
[retry]: https://docs.temporal.io/encyclopedia/retry-policies
[oauth]: https://www.rfc-editor.org/rfc/rfc9700.html
[googleoauth]: https://developers.google.com/identity/protocols/oauth2/web-server
[slackoauth]: https://docs.slack.dev/authentication/installing-with-oauth/
[file]: https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html
[prompt]: https://genai.owasp.org/llmrisk/llm01-prompt-injection/
[scope]: https://developers.google.com/workspace/drive/api/guides/api-specific-auth
[picker]: https://developers.google.com/workspace/drive/picker/guides/overview
[download]: https://developers.google.com/workspace/drive/api/guides/manage-downloads
[append]: https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/append
[get]: https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get
[raw]: https://developers.google.com/workspace/sheets/api/reference/rest/v4/ValueInputOption
[slack]: https://docs.slack.dev/reference/methods/chat.postMessage/
[otel]: https://opentelemetry.io/docs/concepts/signals/
[nexport]: https://docs.n8n.io/build/manage-workflows/export-and-import
[nmanual]: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.manualworkflowtrigger/
[nset]: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.set/
[nif]: https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.if/
[nsheets]: https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.googlesheets/sheet-operations/
[nslack]: https://docs.n8n.io/integrations/builtin/app-nodes/n8n-nodes-base.slack/
