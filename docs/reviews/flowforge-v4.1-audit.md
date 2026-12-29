# FlowForge v4.1 engineering audit

**Audit date:** 18 December 2026 · **Repository:** `E:\workstation\Personal Projects\FlowForge`
**Latest completed batch (live ledger):** **B14 · Capability retrieval and safe proposals** (14/66 complete; B15 is the oldest open batch, Todo).
**Mode:** inspection only. No batch was started, no source or checkbox was changed, and no proposed correction was implemented.

## Method and evidence base

- Read the live controller ledger with `node .flowforge/batch.mjs status` and `status B14`.
- Inspected the actual source under `services/api/app`, `apps/web`, `supabase/migrations`, `scripts`, and the existing tests.
- Read verification artifacts in `evidence/B12/`, `evidence/B13/` and `evidence/B14/` and the earlier B10/B11 evidence summaries.
- Measured the host and the running local stack with PowerShell, `docker stats`, `docker ps` and `nvidia-smi`.
- Ran a bounded, read-only decode benchmark over the existing synthetic B13 clip (`data/tmp-b13-luma.mp4`) with a peak-memory probe in `data/audit-bench.py` (an ignored scratch path). No customer media was used.
- No model was installed, downloaded or started for this audit.

## Classification summary

| Classification | Count | Meaning in this report |
|---|---:|---|
| PASS | 12 | Implemented and backed by a real test or runtime measurement. |
| PARTIAL | 17 | Implemented, but coverage, scale or a safety property is incomplete. |
| FAIL | 3 | A confirmed implementation defect in completed work. |
| UNVERIFIED | 3 | Insufficient evidence, mainly because no local AI model is installed. |
| FUTURE | 1 | Assigned to a later batch; not a defect in completed work. |

Confirmed defects are **A2-02** (reserves below the stated floor and an unswept reservation TTL), **A4-01** (Supabase publishes its ports on all interfaces) and **A4-07** (prefix-only loopback check in the proposal provider). All other gaps are marked PARTIAL, UNVERIFIED or FUTURE and are not presented as failures of completed batches.

## Scope boundaries

- The latest completed work is B10–B14: bounded import, verified playback, durable analysis jobs, timestamped observation and safe proposals.
- Capture, narration, embeddings, multi-epoch continuity, model runtime management, confidence calibration and the full pipeline recheck are later batches. They are marked FUTURE or UNVERIFIED and are not defects in B10–B14.
- The repository contains uncommitted working-tree implementation and no commits were made by this audit.

---

## Audit Area 1 — Hardware and AI feasibility

### Measured host and stack (18 December 2026)

| Resource | Measured value | Source |
|---|---|---|
| CPU | Intel Core i5-10300H @ 2.50 GHz, 4 cores / 8 logical processors | `Get-CimInstance Win32_Processor` |
| RAM | 15.84 GiB total; 2.10 GiB free at sample | `Win32_ComputerSystem`, `Win32_OperatingSystem` |
| GPU | NVIDIA GeForce GTX 1650; 4,096 MiB VRAM, 0 MiB used, 3,935 MiB free; plus Intel UHD Graphics and a spacedesk adapter | `nvidia-smi -q -d MEMORY`, `Win32_VideoController` |
| Disk | C: 14.40 GiB free / 117.87 GiB; D: 763.74 GiB free; E: 36.41 GiB free (project drive) | `Get-PSDrive` |
| Docker VM limit | 7.677 GiB assigned to containers | `docker stats` |
| Supabase containers | 11 containers, ~2.09 GiB total RSS (largest: analytics 580 MiB, db 506 MiB, realtime 283 MiB, studio 281 MiB) | `docker stats --no-stream` |
| Temporal dev server | 134.8 MiB working set (162.1 MiB peak) | `Get-Process temporal` |
| Docker Desktop/backends | ~300 MiB across processes | `Get-Process` |
| Installed AI models | **None.** No Ollama executable, no torch/transformers/onnx/whisper/tesseract package, no model weights | `ollama list` (not found), `pip list`, `data/offline` |
| Provisioned tool | FFmpeg 7.1 (imageio-ffmpeg 0.6.0 build), `data/offline/bin/ffmpeg.exe`, SHA-256 `2ce797a0…af71a3` | `npm run offline:setup` |
| Other offline assets | Tesseract, whisper.cpp, local Ollama model and embedding asset all **missing** | `npm run offline:setup` |
| Python / runtime | CPython 3.14.4; temporalio 1.19.0; imageio-ffmpeg 0.6.0 | venv inspection |

### Bounded local benchmark (decode, not AI inference)

Command: `data/audit-bench.py` through the locked venv, over the four-frame synthetic clip used by B13.

| Metric | Result |
|---|---|
| Clip | 9,000 ms, 320×180, MPEG-4, 10 fps, no audio |
| Scene cuts | exactly 3,000 ms and 6,000 ms |
| Planned frames | 0 / 3,000 / 6,000 / 8,700 ms |
| Extracted frames | 4, reported PTS exactly 0 / 3,000 / 6,000 / 8,700 ms |
| Total frame bytes | 2,152 bytes |
| Decode pipeline latency | **173 ms** (probe + scene detection + 4 frame writes) |
| Peak Python working set | **26.4 MiB** |
| Peak FFmpeg child working set (9 s decode pass) | **6.4 MiB** |

This measures deterministic decoding only. It is **not** a model benchmark: no LLM, VLM, OCR model, ASR model or embedding model is installed.

### A1-01 · No local AI model or AI runtime is installed — UNVERIFIED
- **Severity:** High (for AI feasibility; not a code defect)
- **Batches:** B12, B13, B14 (all completed work explicitly records the absence)
- **Evidence:** `ollama` is not on PATH; `pip list` contains no torch/transformers/onnx/whisper/tesseract/sentence-transformers; `data/offline` contains only `bin/ffmpeg.exe`; `npm run offline:setup` reports 4 unavailable assets.
- **Implementation:** `analysis.build_adapter` (`services/api/app/analysis.py:1173-1194`) supports `simulated`, `pipeline` and `local`; `local` requires an accepted manifest and weights (`analysis.py:1038-1068`). `proposals.provider_for` returns `None` with no configured endpoint (`services/api/app/proposals.py:536-542`).
- **Existing test evidence:** F-081 uses the labelled simulated adapter (`services/api/tests/test_analysis.py:134`); B14 tests use labelled deterministic fixtures (`services/api/tests/test_proposals.py:144-425`).
- **Correction:** none required for completed batches. Provision and pin the reviewed artifacts before any AI acceptance claim, then record model name, version, quantization, digest and hardware.
- **Regression testing:** a setup check that every required asset exists with its pinned digest, plus a model-availability probe that fails closed. Do not mark AI inference as verified until a real model produces a recorded result.

### A1-02 · FFmpeg is provisioned with a pinned digest — PASS
- **Severity:** Low (positive finding)
- **Batch:** B13
- **Evidence:** `services/api/offline-assets.lock.json:8-15` pins the digest; `npm run offline:setup` reports `ok ffmpeg`; `tests/offline-assets.test.mjs:84-88` asserts the pin.
- **Implementation:** `decoder.resolve_ffmpeg` (`services/api/app/decoder.py:53-66`) resolves configured → provisioned → imageio-ffmpeg → PATH.
- **Gap:** the runtime does not re-verify the binary digest before execution (see A4-05).
- **Correction:** none for the setup step; add a runtime digest check if the binary can be replaced by a less trusted process.
- **Regression testing:** keep the offline-assets test in B13's registry; add a runtime check test if enforcement is added.

### A1-03 · Real FFmpeg PTS and frame extraction are accurate — PASS
- **Severity:** Low (positive finding)
- **Batch:** B13
- **Evidence:** `evidence/B13/metrics.json` and this audit's benchmark both report requested = reported PTS at 0/3000/6000/8700 ms; `services/api/tests/test_observation.py:190-206` validates frame files and ordered intervals.
- **Implementation:** `decoder.scene_cuts` and `decoder.extract_frame` (`services/api/app/decoder.py:105-164`).
- **Correction:** none.
- **Regression testing:** keep the hand-labelled 3 s/6 s scene assertions; add a variable-frame-rate fixture when VFR support is claimed.

### A1-04 · No real model inference result exists in the repository — UNVERIFIED
- **Severity:** High (feasibility uncertainty; not a defect)
- **Batches:** B12, B13, B14
- **Evidence:** `evidence/B12/summary.md:71-75`, `evidence/B13/summary.md:70-77` and `evidence/B14/summary.md` state the limitation; `evidence/B13/metrics.json` records `model_identity: none provisioned` and `simulated_outputs: 0`; the audit benchmark is decode-only.
- **Implementation:** model results are never invented; unavailable paths return `needs_manual` or `observation_unavailable` (`services/api/app/analysis.py:780-800`, `services/api/app/proposals.py:417-426`).
- **Correction:** provision a model and run a bounded prompt against synthetic evidence before claiming AI behaviour.
- **Regression testing:** a real-model smoke test with recorded model identity, prompt version, latency and output; until then keep the claim UNVERIFIED.

### A1-05 · Hardware headroom is workable but tight — PARTIAL
- **Severity:** Medium
- **Batches:** B12, B13 (runtime profile); B02 (host profile)
- **Evidence:** 2.10 GiB free RAM while the stack runs; Docker VM capped at 7.677 GiB; GTX 1650 has 4 GiB VRAM, sufficient for a small quantized VLM but not measured; C: has 14.4 GiB free for Docker/database while the project volume on E: declares only 8 GiB usable (`supabase/migrations/20261217120009_tenant_media_assets_and_parts.sql:166-169`).
- **Implementation:** one heavy worker slot (`services/api/app/temporal_worker.py:152-157`), no model runtime yet.
- **Correction:** measure a real quantized 2B VLM and 384-dim embedding model on this GPU before choosing them; keep model and database data off the nearly full C: drive or raise free space.
- **Regression testing:** record peak VRAM/RAM and tokens/second for the chosen model; fail the setup if free RAM or disk is below a documented floor.

---

## Audit Area 2 — Resource management

### A2-01 · Worker concurrency is deliberately serialized — PASS
- **Severity:** Low (positive finding)
- **Batches:** B12
- **Implementation:** one control worker with no activities and one heavy worker with `max_concurrent_activities=1` (`services/api/app/temporal_worker.py:145-157`); the workflow runs one window activity at a time (`services/api/app/analysis_workflow.py:20-44`); the dispatcher leases at most 10 jobs per workspace per pass (`temporal_worker.py:104`).
- **Evidence:** the worker registers both queues against the local Temporal dev server (`evidence/B12/temporal-worker-probe.txt`); F-081 completes four windows sequentially (`services/api/tests/test_analysis.py:134-237`).
- **Correction:** none for the current profile. Document the intended scale-out and keep decode and inference slots separate when a model is added.
- **Regression testing:** an assertion that the heavy queue keeps concurrency 1 and that no second heavy worker is silently registered.

### A2-02 · Disk and database reserves are below the stated floor, and reservations never expire — FAIL
- **Severity:** High
- **Batches:** B10 (admission); B02 (media guarantees)
- **File references:** `services/api/app/config.py:54-57` (`media_reserve_bytes = 268435456`, i.e. 256 MiB); `supabase/migrations/20261217120009_tenant_media_assets_and_parts.sql:160-169` (media reserve 256 MiB, database reserve 1 GiB, usable 8 GiB); `services/api/app/media.py:178-208` (admission uses only the media volume reserve); `media.py:232-239` (reservation inserted with `RESERVATION_TTL` of 6 h at `media.py:37`); `media.py:695-711` (only the commit path reduces the reservation).
- **Existing implementation:** admission takes a per-volume advisory lock and locked usage row, refuses over-capacity with `507 insufficient_space`, refuses low physical disk with `507 insufficient_disk`, and creates nothing on refusal. The completion path moves reserved bytes to used bytes once.
- **Confirmed defect:** (a) the media reserve is 256 MiB, below the brief's minimum `max(512 MiB, two minutes of measured growth)`; (b) the database reserve is 1 GiB, below the stated initial 2 GiB; (c) the database reserve is never consulted by admission, which only adds `row[3]` of the media volume; (d) `expires_at` is written but no code releases an expired reservation, so an abandoned upload permanently consumes declared capacity.
- **Verification evidence:** F-067 covers a full volume refusal and "nothing was created" (`services/api/tests/test_media.py:92-108`), but no test covers the reserve floor or an expired reservation.
- **Correction:** raise the media reserve to at least 512 MiB (and record measured growth), raise the database reserve to at least 2 GiB, include both in admission, and add a bounded sweeper that expires stale reservations and returns `reserved_bytes`.
- **Regression testing:** assert reserve constants and the database reserve in admission; create an expired reservation and prove capacity is reclaimed exactly once; re-run `npm run verify -- B10` plus the media checks after the fix.

### A2-03 · Queue depth and admission backpressure are unbounded — PARTIAL
- **Severity:** Medium
- **Batch:** B12
- **File references:** `services/api/app/analysis.py:942-962` (lease limit, `SKIP LOCKED`, no depth check); `services/api/app/analysis.py:331-362` (every analysis insert creates all windows and one outbox row in one transaction); `services/api/app/temporal_worker.py:98-135` (dispatcher loops once per second with a fixed batch).
- **Existing implementation:** retries are bounded (`attempts >= 5` in `analysis.py:989`; Temporal `maximum_attempts=3` in `analysis_workflow.py:33-38`) and the dispatcher survives transient database failures.
- **Gap:** there is no per-workspace cap on queued analyses, no pending-outbox depth check, no rate limit and no pause switch. A burst of analyses creates unbounded outbox and workflow queues; the single heavy slot becomes a long backlog without a visible backpressure signal.
- **Correction:** add an admission limit and queue-depth status to the analysis create path, and expose backlog in the progress snapshot.
- **Regression testing:** enqueue above the cap and assert a typed refusal or visible queued state; prove the dispatcher does not claim beyond its batch; test recovery after queue drainage.

### A2-04 · Model loading, unloading and keep-alive are not implemented — UNVERIFIED
- **Severity:** Medium
- **Batches:** B12, B13, B14 (future runtime work)
- **File references:** `services/api/app/analysis.py:1038-1100` (weights checked per observation call; a subprocess is started per window), `analysis.py:1197-1222` (manifest lookup), `services/api/app/proposals.py:489-534` (one HTTP call per proposal).
- **Existing implementation:** no model is loaded; the local adapter hashes weights on every call, and the proposal provider calls the local endpoint per request.
- **Gap:** no model residency policy, warm-up, unload, VRAM cap or per-job compute limit exists, so no claim about model memory behaviour can be verified.
- **Correction:** define a single local model gateway with explicit load/unload, a memory cap and a visible unavailable state; measure before enabling a real model.
- **Regression testing:** load/unload transitions, concurrent request behaviour and an out-of-memory refusal must be tested on the actual GPU.

### A2-05 · Resource-exhaustion recovery is partial — PARTIAL
- **Severity:** Medium
- **Batches:** B10, B12, B13
- **File references:** `services/api/app/media.py:194-208` (typed 507 refusal, no asset/reservation); `services/api/app/sources.py:363-424` (discard journals a purge before removing bytes); `services/api/app/analysis.py:886-912` (a failed window stops the run but leaves remaining windows pending); `services/api/app/sources.py:460-472` (directory removal returns measured bytes).
- **Existing implementation:** low-space admission is recoverable and creates nothing; a purge records the real removed byte count or a failure; analysis stops visibly on an unavailable activity.
- **Gap:** there is no disk monitor, no automatic purge of expired assets (`deletion_deadline` is written at `media.py:214-216` and never enforced), no expired reservation sweep (A2-02), and no automatic retry when free space returns.
- **Correction:** add a scheduled integrity/retention job that enforces `deletion_deadline`, expires reservations and reports free space; surface the state to the API.
- **Regression testing:** simulate low space, then free it and prove a new admission succeeds; advance time past a deletion deadline and prove the asset and bytes are purged; assert no double release.

### A2-06 · Window leases exist but are neither fenced nor reaped — PARTIAL
- **Severity:** Medium
- **Batch:** B12
- **File references:** `services/api/app/analysis.py:41` (`LEASE_SECONDS = 30`), `analysis.py:776-781` (claim sets `lease_owner`/`lease_until` without checking an existing unexpired lease), `analysis.py:675-686` (finish clears the lease), `supabase/migrations/20261217120011_tenant_analysis_jobs.sql:94-100` (columns).
- **Existing implementation:** checkpoints are unique per attempt and stage, and a restarted worker replays idempotently (`services/api/tests/test_analysis.py:243-334`).
- **Gap:** a second worker or a retry request can claim a window whose lease is still current (`retry_window` only requires `status <> 'succeeded'` at `analysis.py:557-578`); there is no stale-lease reaper and no owner/fence check on completion.
- **Correction:** require `lease_until < now()` or the same owner before claiming, and add a reaper that marks an expired running window reclaimable.
- **Regression testing:** two concurrent claims must produce one owner; a stale lease becomes reclaimable; a non-owner cannot finish another worker's window.

### A2-07 · Multi-hour recording scalability is bounded but weakly exercised — PARTIAL
- **Severity:** Medium
- **Batches:** B12, B13
- **File references:** `services/api/app/analysis.py:36-41` (60 s cores, 2 s context, `MAX_WINDOWS = 10_000`), `analysis.py:167-195` (all windows planned up front), `analysis.py:331-362` (one insert per window in one request transaction), `services/api/app/temporal_worker.py:104-121` (all window references go into one workflow request), `analysis_workflow.py:20-44` (one sequential activity per window).
- **Existing implementation:** a 10,000-window cap allows roughly 166 hours of cores, frames are bounded per window, and processing is resumable.
- **Gap:** only a 9-second clip and a 185-second synthetic analysis were exercised. A 10,000-window job means 10,000 inserts in one API transaction and a workflow payload of roughly 1 MB or more (near Temporal's default 2 MB payload limit), with one sequential activity per minute of media. The declared 8 GiB media volume also caps practical recording length.
- **Correction:** batch window inserts, chunk workflow windows (for example 100 per workflow), and add a long-media acceptance fixture with measured time and payload size.
- **Regression testing:** a bounded multi-hour synthetic run with payload-size and duration assertions; a resumed job after worker restart.

---

## Audit Area 3 — Media processing

### A3-01 · Analysis is incremental per window, but not incremental during capture — PARTIAL
- **Severity:** Medium
- **Batches:** B12, B13; capture is B21+
- **File references:** `services/api/app/analysis.py:167-195` (windows planned from measured duration), `analysis.py:740-860` (per-window claim/checkpoint/finish), `analysis_workflow.py:20-44` (one activity per window), `services/api/app/observation.py:216-275` (one window decoded at a time).
- **Existing implementation:** a restarted worker resumes at the next pending window; checkpoints are unique per attempt and stage; a failed window stops the visible run.
- **Gap:** ingestion is a complete verified file only; no recorder streaming, incremental part analysis or preview-of-incoming-media exists. Each window re-probes the source and re-runs scene detection within its bounds, which is bounded but not a single decode pass.
- **Correction:** keep the per-window model for analysis; add capture-time incremental ingestion and a shared decode pass only when B21/B23 define it.
- **Regression testing:** restart during a multi-window run; assert window order, no duplicate checkpoints and exact coverage.

### A3-02 · Frame sampling and visual change detection are bounded and testable — PASS
- **Severity:** Low (positive finding)
- **Batch:** B13
- **File references:** `services/api/app/decoder.py:24-28` (`ANCHOR_MS=15,000`, `SCENE_THRESHOLD=0.25`, `MAX_FRAMES=8`, `DEDUPE_MS=700`), `decoder.py:167-182` (four anchors plus four cuts plus a tail, deduped and capped), `decoder.py:105-133` (scene cuts inside the window).
- **Evidence:** `evidence/B13/metrics.json` and the audit benchmark detect cuts exactly at 3,000/6,000 ms and select 0/3,000/6,000/8,700 ms; `services/api/tests/test_observation.py:190-195` asserts ordering and both hand-labelled cut windows.
- **Correction:** none for the completed range; the blueprint's streaming 2 fps thumbnail scan is a later optimization.
- **Regression testing:** keep the synthetic black/white/dark clip; add a rapid-change and a static-screen fixture.

### A3-03 · OCR invocation frequency is one process per selected frame — PARTIAL
- **Severity:** Low
- **Batch:** B13
- **File references:** `services/api/app/observation.py:297-378` (OCR loop after each visual segment), `observation.py:102-114` (one subprocess per frame, 60 s timeout), `decoder.py:26` (up to eight frames per window).
- **Existing implementation:** OCR runs only when a command is configured; text is masked and a raw-text sidecar is referenced; a missing OCR tool reports the text track unavailable.
- **Gap:** up to eight OCR processes per window (about 480 per hour of media) with no batching, caching of unchanged crops or per-frame budget. On the audit host Tesseract is absent, so the path was exercised with a labelled fixture only.
- **Correction:** batch or cache frames, skip unchanged crops, and add a per-window OCR time budget.
- **Regression testing:** count process invocations in a two-window fixture; assert a configured budget stops cleanly and reports unavailable rather than inventing text.

### A3-04 · Presentation timestamps are preserved to the millisecond — PASS
- **Severity:** Low (positive finding)
- **Batch:** B13
- **File references:** `services/api/app/decoder.py:136-164` (exact seek, reported PTS plus seek offset), `decoder.py:24-28` (no seek-back bias), `services/api/app/observation.py:255-260` (absolute intervals clipped to the core), `observation.py:380-393` (track availability).
- **Evidence:** `evidence/B13/metrics.json`; audit benchmark requested = reported PTS at 0/3000/6000/8700; `services/api/tests/test_observation.py:190-195`.
- **Gap:** times are integer milliseconds only; rational time bases, VFR and audio/video offsets are not carried. That is acceptable at the UI boundary but not yet a full time map.
- **Correction:** retain rational source times and the audio offset when multi-track or VFR support is added.
- **Regression testing:** VFR fixture with known PTS; audio/video offset fixture.

### A3-05 · Seeking is accurate; there is no keyframe index — PARTIAL
- **Severity:** Low
- **Batch:** B13
- **File references:** `services/api/app/decoder.py:139-157` (`-ss` before `-i`, one output frame, PTS reported by `showinfo`); `services/api/app/media.py:639-654` (reconstructed source only; no keyframe index).
- **Existing implementation:** exact seek is proven at 3 s/6 s/8.7 s on the synthetic clip; each extracted frame starts from the requested time.
- **Gap:** seeking relies on FFmpeg's input seek per frame; long-GOP media will decode from the previous keyframe on each call. No keyframe index, preroll or frame-accurate boundary table exists.
- **Correction:** add a bounded keyframe index when long recordings are supported; keep the reported PTS authoritative.
- **Regression testing:** long-GOP fixture with measured seek accuracy and latency; frame-accurate boundary checks.

### A3-06 · Audio is not decoded and audio/video synchronization is not implemented — FUTURE
- **Severity:** Medium (future requirement)
- **Batches:** B13 (optional narration), B19/B21+
- **File references:** `services/api/app/decoder.py:118` (`-an` in scene detection), `decoder.py:136-164` (video frame only); `services/api/app/observation.py:380-384` (`speech` is `empty` without audio and `unavailable` with audio); `services/api/app/config.py:73` (`analysis_speech_command` is defined but never read).
- **Existing implementation:** silent media is valid; audio present without whisper is reported unavailable; no narration is invented.
- **Gap:** no audio extraction, transcription, narration segments or offset mapping. `analysis_speech_command` is dead configuration, which is misleading.
- **Correction:** implement the speech adapter in its scheduled batch, or remove the unused setting until then; record the audio offset with the source time map.
- **Regression testing:** silent, tone-only and narrated fixtures with known word timings; assert the offset and an unavailable path when whisper is absent.

### A3-07 · Interrupted-upload recovery is proven; interrupted-recording recovery is future work — PARTIAL
- **Severity:** Medium
- **Batches:** B10/B11 (upload recovery, PASS); B21/B23 (capture recovery, FUTURE)
- **File references:** `services/api/app/media.py:349-432` (idempotent part replay), `services/api/app/media.py:372-373`, `522-523` and `602-603` (one epoch only); `services/api/tests/test_sources.py:239` (F-086 retry), `services/api/tests/test_analysis.py:243-334` (worker restart).
- **Existing implementation:** out-of-order parts, a repeated part and a gap fill seal one epoch; a restarted analysis worker replays a checkpoint without duplication.
- **Gap:** a browser or recorder restart cannot continue the same recording (`generation_unsupported` for any epoch other than 1); there is no capture-time checkpoint, pause map or multi-epoch time map.
- **Correction:** keep the recovering-upload behaviour; add capture continuity in B21/B23 rather than changing the completed epoch contract.
- **Regression testing:** existing upload retry suite; add capture restart, device removal and multi-epoch join tests when implemented.

### A3-08 · Originals are preserved until an explicit discard — PASS
- **Severity:** Low (positive finding)
- **Batches:** B10, B11, B13
- **File references:** `services/api/app/media.py:639-654` (one `source.bin` written by completion, atomic rename), `services/api/app/analysis.py:292-295` and `services/api/app/observation.py:83` (read-only source path), `services/api/app/sources.py:363-424` (discard fences and journals), `sources.py:460-472` (whole asset directory removal).
- **Evidence:** `services/api/tests/test_media.py:298` asserts the reconstructed bytes equal the payload; `services/api/tests/test_sources.py:115-220` proves discard refuses the next read.
- **Gap:** derived rows are not removed on discard (see A4-08).
- **Correction:** none for original bytes; address derived-row retention under A4-08.
- **Regression testing:** assert `source.bin` is byte-identical after analysis; assert no analysis path writes into the source file.

---

## Audit Area 4 — Security and privacy

### A4-01 · Supabase publishes its local ports on every interface — FAIL
- **Severity:** High
- **Batch:** B02 (local service profile); B11–B14 inherit it
- **File references:** `docs/local-setup.md:60-68` claims every host is fixed at `127.0.0.1`; `supabase/config.jsonc:8-18` configures only ports, not host binding; `scripts/local/services.mjs:195-210` starts the CLI without a bind override.
- **Runtime evidence:** `docker ps` shows `0.0.0.0:54321->8000/tcp`, `0.0.0.0:54322->5432/tcp`, `0.0.0.0:54323->3000/tcp`, `0.0.0.0:54324->8025/tcp` and `0.0.0.0:54327->4000/tcp` for the FlowForge stack. Docker publishes on all interfaces even though the documented profile says loopback.
- **Existing implementation:** the FastAPI host validator refuses any host other than `127.0.0.1` (`services/api/app/config.py:89-93`), origins must be loopback (`config.py:113-124`), and database URLs must be loopback (`config.py:103-110`). The Docker layer bypasses that guarantee.
- **Why it matters:** Postgres (54322), the Auth/Kong gateway (54321), Studio (54323), mail (54324) and analytics (54327) are reachable from the LAN subject only to the host firewall. Studio and Inbucket are administrative surfaces.
- **Correction:** bind published ports to `127.0.0.1` (Supabase CLI loopback host configuration, explicit Docker bindings, or a host firewall rule), and add a runtime assertion that no published port uses `0.0.0.0`.
- **Regression testing:** a services check that parses `docker ps` and fails on any `0.0.0.0`/`::` binding; a probe from a non-loopback interface that must be refused; re-run `npm run verify -- B02` after the fix.

### A4-02 · Token verification and session fencing are strong — PASS
- **Severity:** Low (positive finding)
- **Batches:** B05, B07
- **File references:** `services/api/app/auth.py:24-28` (ES256 only, required claims), `auth.py:109-145` (issuer, audience, expiry, role, session id), `services/api/app/dependencies.py:41-62` (active session required), `services/api/app/accounts.py:105-150` (touch/revoke semantics), `services/api/app/db.py:49-58` (transaction-local role and identity).
- **Evidence:** `services/api/tests/test_auth.py:40-49`, `services/api/tests/test_session_workspace.py:293-295`, the live session probe and B05's verification.
- **Correction:** none.
- **Regression testing:** keep revoked-session, foreign-project and expired-token tests in the registry.

### A4-03 · Session expiry covers tokens but not idle or absolute session lifetime — PARTIAL
- **Severity:** Medium
- **Batch:** B05
- **File references:** `services/api/app/accounts.py:105-130` (touch extends `last_seen_at` without a cutoff), `supabase/migrations/20261217120002_tenant_tables_identity.sql:43-48` (first/last seen, step-up, revoked), `services/api/app/auth.py:125-135` (only JWT expiry).
- **Existing implementation:** an expired JWT is refused (`token_expired`), and a revoked session is fenced on every request.
- **Gap:** no server-side idle timeout or absolute maximum session age; a stolen, unrevoked token works until Supabase expiry. Step-up time exists in the schema but is not enforced.
- **Correction:** add configurable idle and absolute session lifetimes, checked in `touch_session`, with a distinct 401 code.
- **Regression testing:** idle-expiry, absolute-expiry, refresh and revoked-session tests.

### A4-04 · Tenant isolation is enforced and catalogued — PASS
- **Severity:** Low (positive finding)
- **Batches:** B04, B05, B08–B14
- **File references:** `supabase/migrations/20261217120005_tenant_rls_policies.sql:4-23` (force RLS), `20261217120011_tenant_analysis_jobs.sql:128-262`, `20261217120012_tenant_segments_and_observations.sql:63-118`, `20261217120013_tenant_capabilities_and_proposals.sql:44-90`; `services/api/app/db.py:49-58`.
- **Evidence:** `services/api/tests/test_tenant_schema.py:40-96` (every app table forced-private, no browser grants), `services/api/tests/test_tenant_roles.py`, and 17 passing tenant tests in B14.
- **Design note:** `app.capabilities` and `app.catalog_chunks` are reference material readable by any API member (`20261217120013…:71-74`, policy `using (true)`); they carry no tenant rows. `app.proposals` remains workspace-scoped.
- **Correction:** none; document the reference-table exception in `docs/tenant-database.md`.
- **Regression testing:** keep the catalog-driven isolation test so a new table cannot ship exposed.

### A4-05 · Media subprocesses are not OS-isolated and tool paths are trusted — PARTIAL
- **Severity:** Medium-High
- **Batches:** B13 (pipeline); B12 (local adapter)
- **File references:** `services/api/app/decoder.py:53-66` (configured FFmpeg path wins without a digest check), `services/api/app/observation.py:95-114` (any configured OCR path or `tesseract` from PATH is executed per frame), `services/api/app/analysis.py:1087-1096` (observation command spawned as the host user), `services/api/app/config.py:203-216` (validation only rejects `://` URLs).
- **Existing implementation:** no shell is used, timeouts are applied, output is bounded, and a model result is never invented.
- **Gap:** an arbitrary local executable can be configured and runs with the API user's privileges and network access. FFmpeg is spawned without re-checking the pinned digest. F-081's network denial is a test harness, not a runtime control.
- **Correction:** restrict executables to `analysis_tools_root`, verify pinned digests at use, run children with a restricted token/AppContainer or firewall egress block, and log the resolved tool identity.
- **Regression testing:** a path-escape test, a digest-mismatch refusal, an egress attempt from a fixture child that must be blocked, and a timeout test.

### A4-06 · Structured logs avoid bodies, headers and query values — PASS
- **Severity:** Low (positive finding)
- **Batches:** B03, B11
- **File references:** `services/api/app/logging_conf.py:12-38` (explicit whitelist; only the exception type is added), `services/api/app/middleware.py:155-166` (event, request id, method, path, status, duration, has-query), `services/api/app/auth.py:90-93` and `db.py:67-70` (typed codes only).
- **Evidence:** `services/api/tests/test_boundary.py:127-139` injects a secret header and proves it is absent while `has_query` is recorded; the B03 live probe asserts no probe secret in logs.
- **Gap:** `logger.warning(..., exc_info=True)` in `temporal_worker.py:126,134` can add a traceback; the formatter records only `exc_type`, so content is not serialized.
- **Correction:** keep the whitelist; add a log test for the worker path.
- **Regression testing:** extend the boundary log test to the worker dispatcher and approval/consent routes.

### A4-07 · The proposal provider's loopback check is prefix-based and bypassable — FAIL
- **Severity:** Medium
- **Batch:** B14
- **File references:** `services/api/app/proposals.py:494-500` — `if not parts.startswith(("http://127.0.0.1", "http://localhost"))`. A URL such as `http://localhost.attacker.example` passes this check, and `httpx` would resolve and contact the foreign host.
- **Mitigating context:** the API path is guarded earlier by `Settings.analysis_provider_url`, which uses `urlsplit(value).hostname != "127.0.0.1"` and would reject that host (`services/api/app/config.py:191-201`). The defect is in the defense-in-depth constructor used by tests or future callers that do not pass through settings.
- **Existing test evidence:** F-081 checks a public provider URL is refused at configuration (`services/api/tests/test_analysis.py:523-531`), but no test constructs the provider class directly with a look-alike host.
- **Correction:** parse with `urlsplit`, require scheme `http` and hostname exactly `127.0.0.1`/`localhost`/`::1`, and reject credentials, paths or query on the base URL.
- **Regression testing:** unit tests for `http://localhost.evil.test`, `http://127.0.0.1.evil.test`, `http://[::1]`, embedded credentials, and an allowed loopback URL; assert no HTTP request leaves the process for a rejected value.

### A4-08 · Discard removes bytes but derived rows and retention deadlines persist — PARTIAL
- **Severity:** Medium
- **Batches:** B11 (discard), B13 (derived rows)
- **File references:** `services/api/app/sources.py:363-424` (asset marked deleted, approval/consent revoked, purge row written; no segment/observation/analysis deletion), `services/api/app/routers/sources.py:245-269` (directory removed, purge journaled), `supabase/migrations/20261217120012_tenant_segments_and_observations.sql:8-61` (segments/observations cascade only from analysis/asset, not from `state='deleted'`), `services/api/app/media.py:214-216` (`deletion_deadline` written, never enforced).
- **Existing implementation:** the next read is refused with `asset_deleted` (`services/api/app/sources.py:132-135`); the directory removal includes analysis frames and raw OCR sidecars; the purge journal records real bytes.
- **Gap:** masked OCR text, observations, segments, analysis progress and proposal rows remain in Postgres after discard, and `deletion_deadline` is never acted on. A user-facing discard therefore does not remove all derived private text.
- **Correction:** on discard, tombstone or delete derived analyses/segments/observations/proposals and report the counts in the purge journal; enforce `deletion_deadline` in a scheduled retention job.
- **Regression testing:** discard after analysis and assert the timeline and segment reads return neutral 404, derived rows are gone or tombstoned, the purge journal reports counts, and a deadline-based purge test.

---

## Audit Area 5 — AI architecture

### A5-01 · Observations are grounded in stored media evidence — PASS
- **Severity:** Low (positive finding)
- **Batches:** B13
- **File references:** `services/api/app/observation.py:216-275` (frames produced from the verified source), `observation.py:318-336` (visual segment with `frame_ref`), `observation.py:340-376` (text segment with masked text and raw reference), `observation.py:410-497` (timeline reads under the guard).
- **Evidence:** F-015 checks that each visual segment has an existing frame file and ordered bounds (`services/api/tests/test_observation.py:190-206`); invented citations are rejected in proposals (A5-02).
- **Correction:** none.
- **Regression testing:** keep the frame-existence and bounds assertions; add a tamper test for a missing frame reference.

### A5-02 · Evidence citations are validated against stored segments — PASS
- **Severity:** Low (positive finding)
- **Batch:** B14
- **File references:** `services/api/app/proposals.py:253-260` (`citation_missing` when an id is not a stored segment), `proposals.py:446-452` (evidence links persisted), `proposals.py:354-372` (only the analysis's segments are offered).
- **Evidence:** `services/api/tests/test_proposals.py:342-356` injects a fabricated segment id and asserts `citation_missing` with the field unresolved.
- **Gap:** a field with no evidence and a non-literal origin is not always marked unresolved (for example an observed fact without evidence passes the current checks); that is a validation completeness issue (A5-03).
- **Correction:** require at least one valid citation for every `observed_fact` and `confirmed_literal`.
- **Regression testing:** a no-evidence observed fact must be unresolved; a valid citation must survive.

### A5-03 · Structured output validation is deterministic but does not use the card schemas — PARTIAL
- **Severity:** Medium
- **Batch:** B14
- **File references:** `services/api/app/proposals.py:197-210` (shape checks only), `proposals.py:220-325` (origin, citation, money, secret, variable and policy checks), `proposals.py:373-388` (card `input_schema` is sent to the model but not used to validate `args`), `supabase/migrations/20261217120014_seed_reference_capabilities.sql` (schemas are shallow maps, not full JSON Schema).
- **Existing implementation:** one repair is allowed (`proposals.py:396-415`), invalid money is never coerced, secrets are refused, and blocking issues produce `needs_manual`.
- **Gap:** step arguments are accepted as any mapping; required fields, types and closed objects from a card are not validated. Malformed nested args can therefore pass as `draft`.
- **Correction:** validate `steps[].args` against the selected card's schema (add `jsonschema` or a small typed validator), and close the objects.
- **Regression testing:** missing required arg, wrong type, extra key and malformed nested object must be rejected; a valid card-typed step must pass.

### A5-04 · Hallucination guards exist but a live model has not been exercised — PARTIAL
- **Severity:** Medium
- **Batch:** B14
- **File references:** `services/api/app/proposals.py:37-56` (`BLOCKING`, policy and instruction patterns), `proposals.py:258-306` (injection, threshold, secret, variable, citation), `proposals.py:417-436` (`needs_manual` rather than executable).
- **Evidence:** F-017/F-018/F-021 and E16 (`services/api/tests/test_proposals.py:144-425`) cover a fabricated operation, an invented citation, malicious OCR text, invalid money, two malformed shapes and an outage. All model responses are deterministic fixtures.
- **Gap:** the guards are proven against fixtures, not against a real model's failure modes; no prompt-injection corpus or false-positive measurement exists.
- **Correction:** after a model is provisioned, replay the negative fixtures plus a small adversarial corpus and record precision/recall of the guards.
- **Regression testing:** keep every negative fixture; add a real-model run that must produce the same blocking outcomes.

### A5-05 · Retrieval eligibility is correct; only lexical retrieval exists — PARTIAL
- **Severity:** Low
- **Batch:** B14
- **Note:** eligibility filtering passes; the classification is PARTIAL because vector retrieval is absent, not because the current filter is wrong.
- **File references:** `services/api/app/proposals.py:141-194` (active state, latest version per key, profile filter, lexical match), `proposals.py:106-139` (`_cards` latest eligible revisions).
- **Evidence:** F-018 (`services/api/tests/test_proposals.py:226-277`) proves a member sees latest card revisions, a foreign workspace is 404, and a fabricated operation is unresolved; the catalog test filters by profile and text.
- **Gap:** `catalog_chunks` carries a nullable 384-dimension embedding slot but no embedding model or vector search exists (`supabase/migrations/20261217120013…:28-39`).
- **Correction:** add the pinned embedding model and vector retrieval in its scheduled batch; keep eligibility filtering authoritative.
- **Regression testing:** retrieval relevance fixture, profile/version filtering and an embedding-mismatch refusal.

### A5-06 · There is no exact catalog lookup by key or operation — PARTIAL
- **Severity:** Low
- **Batch:** B14
- **File references:** `services/api/app/proposals.py:141-194` (search route), `proposals.py:106-139` (internal exact map by op), `services/api/app/routers/catalog.py:54-90` (one GET route with app/search/profile).
- **Existing implementation:** the proposal engine maps a step's `op` exactly to an eligible card and refuses anything else; the route supports text and profile filtering.
- **Gap:** no `GET` by capability key or operation, and no version-history read; a caller cannot resolve one exact card through the API.
- **Correction:** add an exact-key/view route when the review surface needs it; do not replace eligibility checks with a lookup alone.
- **Regression testing:** exact key hit, unknown key 404, deprecated/older version excluded.

### A5-07 · Uncertainty is expressed as origins and questions, without calibrated confidence — PARTIAL
- **Severity:** Medium
- **Batch:** B14
- **File references:** `services/api/app/proposals.py:22-55` (`ORIGINS`), `proposals.py:262-269` (policy value becomes a question), `proposals.py:304-306` (`unresolved` list).
- **Existing implementation:** observed facts, confirmed answers, variables, secret handles, questions and unresolved fields are distinct; a threshold requires a confirmed answer.
- **Gap:** there is no confidence score, calibration, abstention threshold or per-field uncertainty metadata. The blueprint requires exposed uncertainty; later batches also require measured confidence.
- **Correction:** add explicit uncertainty/abstention semantics when a model is introduced, and keep deterministic questions for policy values.
- **Regression testing:** calibration/abstention fixture; a low-confidence proposal must not become executable.

### A5-08 · Deterministic execution boundaries are enforced — PASS
- **Severity:** Low (positive finding)
- **Batches:** B12, B14
- **File references:** `services/api/app/analysis_workflow.py:1-44` (pure workflow, activities by name), `services/api/app/proposals.py:428-436` (state decided by validator, not the model), `proposals.py:308-323` (only eligible ops become executable).
- **Evidence:** the Temporal sandbox test (`services/api/tests/test_analysis.py:559-566`), E16's no-external-write assertions, and `services/api/tests/test_proposals.py:307-425`.
- **Correction:** none.
- **Regression testing:** keep the sandbox-import test and the "no executable step on failure" assertions.

---

## Confirmed defects in completed work

| ID | Severity | Batch | Defect | Required correction | Regression gate |
|---|---|---|---|---|---|
| A2-02 | High | B10 / B02 | Media reserve 256 MiB < 512 MiB floor; database reserve 1 GiB < 2 GiB; database reserve not used by admission; expired reservations never released | Raise reserves, include both in admission, add an expiry sweeper | Reserve assertions + expired-reservation reclaim + B10 verify |
| A4-01 | High | B02 | Supabase/Docker publishes Postgres, Kong, Studio, mail and analytics on `0.0.0.0` | Bind to loopback and assert no `0.0.0.0` publish | `docker ps` binding check + non-loopback refusal + B02 verify |
| A4-07 | Medium | B14 | Proposal provider accepts `http://localhost.*` by string prefix | Parse hostname with `urlsplit`; require exact loopback host | Look-alike-host unit tests + no-request assertion |

These three are the only findings classified FAIL. Everything else is PARTIAL (implemented with missing coverage), UNVERIFIED (no evidence available), or FUTURE (assigned to a later batch).

## Confirmed partial gaps (not claimed as complete)

| Area | IDs | Short description |
|---|---|---|
| Resource management | A2-03, A2-05, A2-06, A2-07 | No queue-depth/backpressure signal; no retention or reservation sweep; leases unfenced/unreaped; multi-hour path untested and payload-heavy |
| Media | A3-01, A3-03, A3-05, A3-07 | Per-window but not capture-incremental; one OCR process per frame; no keyframe index; single-epoch recording only |
| Security | A4-03, A4-05, A4-08 | No idle/absolute session lifetime; subprocesses run as the host user with unverified tools; derived text survives discard and deadlines are not enforced |
| AI architecture | A5-03, A5-04, A5-05, A5-06, A5-07 | Card schemas not used for step args; guards not exercised against a live model; lexical retrieval only; no exact card lookup route; no calibrated confidence |

## Future requirements — not defects

- **Capture pipeline (B21/B23):** `getDisplayMedia`/`MediaRecorder`, pause map, checkpoint, device removal and multi-epoch continuity. No capture code exists yet (`apps/web` has import only).
- **Narration (whisper.cpp) and embeddings (all-MiniLM-L6-v2):** missing assets; `analysis_speech_command` is unused and should be implemented or removed.
- **Model runtime management:** load/unload, VRAM cap, warm-up and per-job compute limits, with real measured inference (B19/B33/B61).
- **Confidence calibration and uncertainty metrics:** B33/B61; current origins/questions are honest but uncalibrated.
- **Long-media and privacy-edit lifecycle:** keyframe index, derivative rendering, retention enforcement and full deletion (B22–B25).
- **Operational boundary batch (B59):** stale-lease exercise, throttling, pause switch and audit coverage.

## Regression testing requirements for the proposed corrections

| Correction | Minimum tests before re-marking any checkbox |
|---|---|
| Reserves and reservation sweeper (A2-02) | Admission refuses below both reserves; an expired reservation is reclaimed once; a live reservation is untouched; media tests and `npm run verify -- B10` |
| Loopback-only Docker publishing (A4-01) | Every published port is loopback; a non-loopback probe fails; services start/restart still pass; `npm run verify -- B02` |
| Exact loopback provider host (A4-07) | Look-alike hosts rejected; allowed loopback accepted; no HTTP request for a rejected value; `npm run verify -- B14` |
| Queue backpressure (A2-03) | Cap refusal or visible queue depth; backlog drains; no lost job |
| Lease fencing/reaper (A2-06) | Concurrent claim yields one owner; stale lease reclaims; non-owner finish refused |
| Session lifetime (A4-03) | Idle and absolute expiry; refresh; revoked session; no token replay |
| Tool isolation and digests (A4-05) | Path escape refused; digest mismatch refused; child egress blocked; timeout kills the child |
| Derived deletion (A4-08) | Timeline/segment 404 after discard; derived rows tombstoned; purge counts recorded; deadline purge |
| Card-schema validation (A5-03) | Missing/wrong/extra/nested args refused; valid typed args pass |
| Long-media path (A2-07) | Multi-hour fixture with payload size, duration, resume and bounded memory |
| Audio path (A3-06) | Silent, tone and narrated fixtures with known timings; unavailable path without whisper |

## Evidence preservation and audit integrity

- No source file, migration, batch row, checkbox, Figma binding or verification artifact was modified by this audit.
- The only new repository document is this report: `docs/reviews/flowforge-v4.1-audit.md`.
- A scratch benchmark script (`data/audit-bench.py`) and its synthetic frames were created under the Git-ignored `data/` directory; they contain no customer media and can be removed without affecting evidence.
- Existing evidence remains in `evidence/B01`–`evidence/B14`; B12–B14 verification runs are `306b56caa453506d`, `b0af2d6d848ae788` and `26a3b11d01966886`.
- The live ledger remains **14/66 complete, B15 Todo**. No batch was started after B14.

## Confirmed gaps — final list

1. **Disk and database reserves are below the stated floor, and expired reservations leak capacity** (A2-02, High).
2. **Local Supabase ports are published on all interfaces despite the documented loopback-only profile** (A4-01, High).
3. **The proposal provider's loopback guard is a string prefix and can be bypassed by a look-alike host** (A4-07, Medium).
4. **No local AI model exists, so every AI inference claim is UNVERIFIED; only decoding is measured** (A1-01, A1-04).
5. **Scale and lifecycle gaps:** unbounded queue admission, unfenced/unreaped leases, unenforced retention and discard leaving derived text (A2-03, A2-06, A2-05, A4-08).
6. **Incomplete safety coverage:** no idle/absolute session lifetime, media subprocesses not OS-isolated, and card schemas not used to validate step arguments (A4-03, A4-05, A5-03).

Stop — awaiting the architecture revision; no correction has been implemented.
