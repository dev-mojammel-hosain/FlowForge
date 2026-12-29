<!-- Before publishing: place the project cover at docs/assets/cover.png and the supplied animation at docs/assets/flowforge-workflow.gif. Keep the evidence screenshots in their original repository locations. -->

<div align="center">

# FlowForge

**Show the work. Understand the process. Build the automation.**

A video-to-workflow platform that turns demonstrated business processes into evidence-linked, reviewable and testable automations.

![FlowForge project cover](docs/assets/cover.gif)

<p align="center">
  <img src="https://skillicons.dev/icons?i=nextjs,react,ts,nodejs,python,fastapi,supabase,postgres,docker,git" alt="Next.js, React, TypeScript, Node.js, Python, FastAPI, Supabase, PostgreSQL, Docker and Git">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Temporal-0f172a?style=flat-square&logo=temporal&logoColor=white" alt="Temporal">
  <img src="https://img.shields.io/badge/FFmpeg-286b32?style=flat-square&logo=ffmpeg&logoColor=white" alt="FFmpeg">
  <img src="https://img.shields.io/badge/Ollama-planned-555555?style=flat-square&logo=ollama&logoColor=white" alt="Ollama planned">
  <img src="https://img.shields.io/badge/n8n-export%20planned-ea4b71?style=flat-square&logo=n8n&logoColor=white" alt="n8n export planned">
</p>

![Development](https://img.shields.io/badge/Status-Active%20development-2563eb?style=flat-square)
![Product](https://img.shields.io/badge/Product-AI%20Workflow%20Platform-0f172a?style=flat-square)
![Architecture](https://img.shields.io/badge/Architecture-Local%20first-0f766e?style=flat-square)
![Target](https://img.shields.io/badge/Export-n8n%20(planned)-ea4b71?style=flat-square&logo=n8n&logoColor=white)

[How it works](#how-it-works) · [Features](#product-functionality) · [Interfaces](#user-interfaces) · [Architecture](#system-architecture) · [Setup](#local-development) · [Progress](#development-progress)

</div>

## What is FlowForge?

Imagine showing a colleague how to process an invoice, transcribe customer information into a spreadsheet, or complete a recurring administrative task. Usually, automating that task means writing an explanation, identifying every step and business rule, selecting integrations, building a workflow, and testing it manually.

FlowForge is designed to shorten that journey. A user demonstrates a real process through a screen recording. The system extracts timestamped observations, proposes a structured workflow, asks the user to confirm unclear rules, and validates the result in a controlled environment. The intended final experience also includes exporting compatible workflows as editable n8n JSON.

> **Project status:** The product design specifies the complete journey described here. Development is active, with B01–B18 passed as of 28 December 2026. The local upload, evidence review, editable draft and simulation foundations are implemented. Real-model end-to-end demonstration, graph editing and n8n export remain upcoming. This README distinguishes verified foundations from intended capabilities.

## The problem and the solution

| Traditional automation development | FlowForge's approach |
| --- | --- |
| A process must be explained from scratch. | Demonstrate the process once through a recording. |
| An engineer manually identifies actions and decisions. | Extract evidence and propose typed workflow steps. |
| Important business rules are easy to miss. | Ask explicit clarification questions and retain unresolved items. |
| Automations can behave unpredictably with edge cases. | Run scenarios against expected outcomes before enabling real actions. |
| Workflows can become difficult to inspect or transfer. | Keep structured drafts, evidence links and a planned portability/export path. |

## How it works

![Animated concept: recording, private upload, AI analysis, human review and testing, then n8n export](docs/assets/flowforge-workflow.gif)

*Illustration of the intended full product journey. This is a conceptual animation, not a live recording of currently implemented n8n export.*

```mermaid
flowchart LR
    A["1. Demonstrate task"] --> B["2. Approve and upload video"]
    B --> C["3. Extract observations"]
    C --> D["4. Propose workflow"]
    D --> E{"5. Confirm rules"}
    E -->|Unclear| F["Ask questions"]
    F --> E
    E -->|Confirmed| G["6. Simulate and test"]
    G --> H{"Tests pass?"}
    H -->|No| E
    H -->|Yes| I["7. Export compatible workflow"]
```

| Stage | What the user gets |
| --- | --- |
| Capture | A recording of an existing repeatable activity; the planned capture tools include privacy controls. |
| Submit | Private, consent-aware media upload and playback with discard controls. |
| Understand | Timestamped media observations and structured candidate instructions; a true local-model demonstration is pending. |
| Review | An evidence-linked draft, editable steps, clarification questions and business rules. |
| Validate | Controlled inputs, scenarios, expected outcomes, simulation results and recovery information. |
| Deliver | Planned versioned release and supported-node export, with credential rebinding rather than embedded secrets. |

## Example: invoice processing

A finance operations team records itself opening an invoice, reading the amount and entering information in a spreadsheet. It wants to send a notification only when an invoice is worth at least USD 1,000.

```mermaid
flowchart TD
    A["Invoice input"] --> B["Extract invoice fields"]
    B --> C["Simulate adding a spreadsheet row"]
    C --> D{"Amount >= $1,000?"}
    D -->|Yes| E["Simulate finance notification"]
    D -->|No| F["Finish without notification"]
    E --> G["Record simulated outcome"]
    F --> G
```

The system should not guess whether the rule is inclusive. The user confirms the threshold, then checks boundary cases. The implemented B18 simulation evidence covers the following example:

| Test input | Expected result with confirmed inclusive rule |
| --- | --- |
| $999.99 | One simulated spreadsheet row; no notification |
| $1,000.00 | One simulated row; one simulated notification |
| $1,000.01 | One simulated row; one simulated notification |

A strict greater-than rule correctly produces no notification at exactly $1,000.00. Recovery after a committed simulated row is also tested to avoid duplicate rows. These are local simulated effects, not actual messages or spreadsheet operations.

## Who is it for?

| User | Intended benefit |
| --- | --- |
| Business operations teams | Turn recurring administrative work into documented process drafts. |
| Automation specialists | Begin with structured observations instead of a blank workflow canvas. |
| Finance and support teams | Review conditional rules, exceptions and evidence before execution. |
| Technical teams | Inspect typed actions, contracts, test results and supported integration boundaries. |

## Product functionality

The complete product scope is organized below. **Implemented** means a verified foundation is present; **in progress** means a staged capability is being developed; **planned** means it is specified but not yet delivered.

| Area | Capabilities | Status |
| --- | --- | --- |
| Workspace | Sign-in, tenant-scoped access, dashboard, flow drafts and sample reset | Implemented |
| Media input | Private preview and bounded multipart upload, approved playback, discard and purge | Implemented |
| Capture and privacy | Assisted recording, trimming, redaction, mute/mask controls and longer media handling | Planned |
| Analysis | Durable jobs, FFmpeg observations, timestamped evidence and deterministic proposal foundations | Implemented foundation |
| AI interpretation | Local multimodal inference, OCR/transcription, evidence retrieval and model evaluation | In progress |
| Workflow generation | Capability catalog, structured workflow representation and typed compiler | Implemented foundation |
| Human review | Evidence studio, clarification questions, confirmed and unresolved rules | Implemented |
| Workflow editor | Editable list, action parameters and boundary scenario definitions | Implemented foundation |
| Visual graph | Node canvas, branching graph, inspector and richer interaction | Planned |
| Testing | Persistent simulation, expected outcomes, safe simulated effects and recovery | Implemented backend |
| Test experience | Full interactive execution and scenario comparison interface | In progress |
| Release and export | Version approval, supported n8n mapping, compatibility report and credential rebinding | Planned |
| Team operations | Team approvals, connector policies, run history, receipts, audit and retention settings | Planned |

## User interfaces

### Screen journey

```mermaid
flowchart LR
    A["Sign in / Workspace"] --> B["Workflow dashboard"]
    B --> C["Import or capture"]
    C --> D["Evidence studio"]
    D --> E["Workflow editor"]
    E --> F["Scenario testing"]
    F --> G["Release and export"]
    B --> H["Team and settings"]
    G --> I["Runs and receipts"]
```

### Actual development screenshots

Screenshots below are repository batch evidence, not promotional mockups.

<table>
  <tr>
    <td width="50%"><b>Workspace and saved drafts</b><br><img src="evidence/B08/workspace-drafts-1440.png" alt="FlowForge workspace and drafts" width="100%"></td>
    <td width="50%"><b>Private media import and preview</b><br><img src="evidence/B09/import-preview-1440.png" alt="FlowForge private video import" width="100%"></td>
  </tr>
  <tr>
    <td><b>Evidence review and clarification</b><br><img src="evidence/B16/review-1440.png" alt="FlowForge evidence review" width="100%"></td>
    <td><b>Workflow editor and test scenarios</b><br><img src="evidence/B17/editor-1440.png" alt="FlowForge editable workflow and scenario interface" width="100%"></td>
  </tr>
</table>

<details>
<summary>Responsive and media evidence</summary>

| Interface | Repository evidence |
| --- | --- |
| Authentication | [Desktop sign-in](evidence/B07/signin-1440.png) · [Mobile sign-in](evidence/B07/signin-390.png) |
| Private playback | [Approved playback](evidence/B11/playback-approved-1440.png) |
| Evidence review | [Tablet](evidence/B16/review-768.png) · [Mobile](evidence/B16/review-390.png) |
| Workflow editor | [Tablet](evidence/B17/editor-768.png) · [Mobile](evidence/B17/editor-390.png) · [Reduced motion](evidence/B17/editor-reduced.png) |

</details>

### Complete interface design scope

| Screen | Purpose | Delivery |
| --- | --- | --- |
| Sign-in / Workspace | Identity, workspace context and navigation | Verified foundation |
| Dashboard | Create, resume and manage drafts | Verified foundation |
| Capture / Import | Record or import approved media | Import verified; capture planned |
| Media privacy review | Preview, trim, mute and redact sensitive intervals | Playback verified; editing planned |
| Analysis timeline | Show job progress, observations and evidence | Partial |
| Evidence studio | Inspect observations, answer questions and confirm rules | Verified foundation |
| Editor | Edit steps, branching, configuration and evidence references | List verified; canvas planned |
| Scenario lab | Define cases and inspect expected versus actual results | Forms and backend verified; full UI upcoming |
| Release / Export | Approve versions, inspect compatibility, export JSON | Planned |
| Approvals inbox | Route decisions to authorized reviewers | Planned |
| Runs / Receipts | Inspect execution timeline, outcomes and failures | Planned |
| Workspace settings | Manage members, policies, usage, retention and audits | Planned |

## System architecture

FlowForge separates the interface, durable orchestration, evidence processing, workflow compilation and execution controls. This prevents a model response from directly becoming an unrestricted external action.

```mermaid
flowchart TB
    U["User"] --> UI["Next.js / React"]
    UI --> API["FastAPI API"]
    API --> DB[("Supabase Auth + PostgreSQL")]
    API --> MEDIA[("Private media storage")]
    API --> TEMP["Temporal durable jobs"]
    TEMP --> EX["FFmpeg evidence extraction"]
    EX --> EV["Timestamped observations"]
    MODEL["Local multimodal AI - planned"] -.-> EV
    EV --> IR["Typed workflow proposal"]
    IR --> R["Human confirmation"]
    R --> COMP["Capability catalog + compiler"]
    COMP --> SIM["Controlled simulator"]
    SIM --> DB
    SIM -.-> EXPORT["n8n exporter - planned"]
    EXPORT -.-> N["Editable workflow JSON"]
```

| Engineering layer | Responsibility |
| --- | --- |
| Identity and persistence | Workspace-scoped data, authentication, row-level isolation, migrations and durable history. |
| Media and evidence | Private media lifecycle, bounded extraction and links from observations to source timestamps. |
| AI and compilation | Propose structured actions grounded in evidence; validate against supported capabilities and types. |
| Orchestration | Persist asynchronous analysis jobs and coordinate controlled execution. |
| Testing and recovery | Reproducible scenario simulation, outcomes, idempotency and recovery after interruption. |
| Portability | Planned mapping of compatible workflow steps to n8n JSON; unsupported steps are reported rather than silently omitted. |

## Technology stack

<p align="center">
  <img src="https://skillicons.dev/icons?i=nextjs,react,ts,nodejs,python,fastapi,supabase,postgres,docker,git" alt="Next.js, React, TypeScript, Node.js, Python, FastAPI, Supabase, PostgreSQL, Docker and Git">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Temporal-0f172a?style=flat-square&logo=temporal&logoColor=white" alt="Temporal">
  <img src="https://img.shields.io/badge/FFmpeg-286b32?style=flat-square&logo=ffmpeg&logoColor=white" alt="FFmpeg">
  <img src="https://img.shields.io/badge/Ollama-planned-555555?style=flat-square&logo=ollama&logoColor=white" alt="Ollama planned">
  <img src="https://img.shields.io/badge/n8n-export%20planned-ea4b71?style=flat-square&logo=n8n&logoColor=white" alt="n8n export planned">
</p>

| Layer | Technology | Role / delivery |
| --- | --- | --- |
| Frontend | Next.js, React, TypeScript, Motion | Responsive application and editing experience |
| Runtime | Node.js 24, npm | Monorepo tooling, web server and verification |
| Backend | Python, FastAPI | APIs and typed domain operations |
| Database and identity | Supabase Auth, PostgreSQL, RLS | Persistent state and tenant isolation |
| Jobs | Temporal | Durable local workflows and recovery |
| Media | FFmpeg, local private storage | Media processing and evidence |
| Local infrastructure | Docker, Supabase CLI, Temporal CLI | Reproducible services on loopback |
| AI | Local model runtime (Ollama), OCR and transcription | Planned true inference and richer observations |
| Retrieval | PostgreSQL vector retrieval | Planned evidence retrieval |
| Object storage | Cloudflare R2 | Optional planned deployment storage |
| Automation portability | n8n JSON | Planned compatible workflow export |
| Verification | pytest, browser checks, database tests | Regression and security evidence |

## Requirements and safeguards

### Functional requirements

- Users must be able to manage private recordings and their associated workflows.
- Proposed actions must refer back to evidence and use validated capabilities.
- Ambiguous conditions must remain unresolved until a user confirms them.
- Draft editing must preserve the workflow's structured representation.
- Test scenarios must check business boundaries without invoking real external effects.
- Export must identify unsupported mappings and require destination credentials to be configured securely.

### Non-functional requirements

| Requirement | Design approach |
| --- | --- |
| Privacy | Approved private media; bounded storage and discard controls. |
| Security | Authenticated access, tenant-scoped policies, local loopback services; no exported secrets. |
| Reliability | Durable jobs, replayable verification and recovery without duplicate simulated effects. |
| Explainability | Human-visible observations, evidence references and explicit confirmation. |
| Maintainability | Typed workflow contracts, schema migrations, modular services and testable components. |
| Usability | Responsive interfaces, reduced-motion support and a clear review-to-test path. |

## Local development

**Prerequisites:** Node.js 24 LTS and npm, Python 3.11+, Docker with Compose, Supabase CLI, Temporal CLI and FFmpeg. A compatible local model runtime and weights are additionally needed for planned real-inference proof.

Follow [local setup](docs/local-setup.md) and [API setup](docs/api-setup.md) for platform-specific dependencies, environment configuration and storage checks.

```bash
git clone https://github.com/dev-mojammel-hosain/FlowForge.git
cd FlowForge
npm ci
npm run doctor
npm run services:start
```

Install the Python API requirements in the documented virtual environment. With the services running, use separate terminals:

```bash
npm run api:dev
```

```bash
npm run dev:web
```

Keep development services private. Configure only local development credentials using the repo instructions; do not commit environment files, recordings or secrets.

## Testing and engineering evidence

```bash
npm run api:test
npm run build:web
npm run db:tenant-tests
npm run contracts:check
npm run check -- B18
```

The B18 verification record contains evidence of:

| Check | Recorded result |
| --- | --- |
| API regression tests | 217 passed |
| Tenant-isolation tests | 17 passed |
| Migration replay | 23 migrations applied twice with matching catalogs |
| Focused simulation tests | 6 passed |
| Threshold behavior | Inclusive and strict boundary cases verified |
| Recovery | Resumed simulation without duplicating the committed row |
| External effects | No real provider calls in the demonstrated simulation |

These are batch-level verification results, not claims of complete product acceptance, production reliability or real-model accuracy. See [B18 evidence](evidence/B18/summary.md).

## Development progress

Snapshot: **28 December 2026**. 18 of 66 development batches passed; 6 of 8 repair batches passed.

| Stage | Scope | Status |
| --- | --- | --- |
| B01–B18 | Foundation, private media, evidence review, compiler, scenarios and persistent simulation | Passed |
| B19–B20 | Real local-model demo and first end-to-end gate | Next |
| B21–B28 | Capture, redaction and longer media | Planned |
| B29–B34 | Workflow graph, portability, n8n export and evaluation | Planned |
| B35–B62 | Team pilots, connector support, release and operations | Planned |
| B63–B66 | Optional extensions | Planned |

**Current limitations:** Real multimodal inference has not yet passed the end-to-end gate. n8n workflow generation is not yet shipped. The project is currently a local development platform, not a publicly hosted production service. Only supported workflow mappings are intended for export, with human confirmation and destination-side credential configuration.

## Project documentation

- [Development ledger and evidence](FLOWFORGE.md)
- [Software blueprint](FlowForge-Software-Blueprint.md)
- [UI redesign specification](FlowForge-UI-Redesign.md)
- [Local setup](docs/local-setup.md)
- [API setup](docs/api-setup.md)
- [Tenant database](docs/tenant-database.md)
- [Flows and drafts](docs/flows-and-drafts.md)
- [Workflow intermediate representation](docs/flow-ir.md)

---

**Developed by Mojammel Hosain Jesan** · [GitHub](https://github.com/dev-mojammel-hosain)

