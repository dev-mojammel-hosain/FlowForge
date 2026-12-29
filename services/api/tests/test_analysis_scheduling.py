"""Bounded admission, fenced leases and paged coverage plans (R06).

These are scheduling tests. They prove the admission limits, the lease fence
and the paged plan against the real local Postgres, and they drive the
workflow's own rollover decision across a 10,001-window plan. Real elapsed
media with a model stays B28.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import tracemalloc
import uuid
from pathlib import Path
from typing import AsyncIterator, Callable

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import analysis
from app import analysis_workflow as wf
from app import temporal_worker
from app.config import Settings
from app.main import create_app

from .conftest import mint_access_token, seed_workspace
from .test_analysis import analysis_url, prepare, seed_probe
from .test_sources import bearer, make_verified


@pytest.fixture()
def scheduling_api(
    tmp_path: Path, api_settings: Settings
) -> Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]]:
    @contextlib.asynccontextmanager
    async def factory(**updates: object) -> AsyncIterator[httpx.AsyncClient]:
        settings = api_settings.model_copy(
            update={
                "media_root": str(tmp_path / "media"),
                "analysis_provider": "simulated",
                **updates,
            }
        )
        app = create_app(settings)
        transport = httpx.ASGITransport(app=app)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
                yield http

    return factory


async def consent_ready(
    api: httpx.AsyncClient,
    dsn: str,
    signing_key: ec.EllipticCurvePrivateKey,
    *,
    seconds: float = 185.0,
) -> dict[str, object]:
    """One tenant with a verified, approved, consented source and no job yet."""
    owner_id, workspace_id = uuid.uuid4(), uuid.uuid4()
    seed_workspace(dsn, workspace_id=workspace_id, owner_id=owner_id, name="Scheduling Tenant")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200
    asset = await make_verified(api, token, workspace_id, bytes(range(256)) * 16)
    await seed_probe(dsn, workspace_id, str(asset["asset_id"]), seconds)
    approved = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset['asset_id']}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": asset["sha256"]},
        headers=bearer(token),
    )
    assert approved.status_code == 200, approved.text
    granted = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset['asset_id']}/consents",
        json={"decision": "grant", "purpose": "analysis"},
        headers=bearer(token),
    )
    assert granted.status_code == 200, granted.text
    return {
        "workspace_id": workspace_id,
        "owner_id": owner_id,
        "asset_id": asset["asset_id"],
        "token": token,
    }


async def create_job(
    api: httpx.AsyncClient,
    token: str,
    workspace_id: object,
    asset_id: object,
    *,
    revision: int = 1,
    key: str | None = None,
) -> httpx.Response:
    return await api.post(
        f"/api/v1/workspaces/{workspace_id}/analyses",
        json={
            "asset_id": str(asset_id),
            "revision": revision,
            "stage": "observation",
            "questions": ["What changed on screen?"],
        },
        headers={**bearer(token), "Idempotency-Key": key or f"create-{uuid.uuid4()}"},
    )


async def test_admission_bounds_the_queue_and_frees_capacity_once(
    scheduling_api: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """A2-03 · a bounded queue refuses visibly, charges nothing and drains."""
    async with scheduling_api(
        analysis_max_waiting_per_workspace=1, analysis_max_waiting_host=2
    ) as api:
        tenant_a = await prepare(api, tenant_db, signing_key)
        workspace_a, asset_a = tenant_a["workspace_id"], tenant_a["asset_id"]
        token_a, analysis_a = str(tenant_a["owner_token"]), tenant_a["analysis_id"]

        # The same request is recognised before any slot is charged.
        replay = await create_job(api, token_a, workspace_a, asset_a, revision=1)
        assert replay.status_code == 201, replay.text
        assert replay.json()["created"] is False
        assert uuid.UUID(replay.json()["analysis_id"]) == analysis_a

        # The workspace waiting limit refuses the second job with retry guidance.
        refused = await create_job(api, token_a, workspace_a, asset_a, revision=2)
        assert refused.status_code == 429, refused.text
        assert refused.headers["retry-after"] == "30"
        body = refused.json()
        assert body["error"]["code"] == "analysis_capacity"
        assert "Retry after 30 seconds" in body["error"]["message"]
        assert "Waiting jobs in this workspace: 1" in body["error"]["message"]

        # A second tenant takes the last host slot; a third is refused host-wide.
        tenant_b = await consent_ready(api, tenant_db, signing_key)
        admitted_b = await create_job(
            api, str(tenant_b["token"]), tenant_b["workspace_id"], tenant_b["asset_id"]
        )
        assert admitted_b.status_code == 201, admitted_b.text
        tenant_c = await consent_ready(api, tenant_db, signing_key)
        refused_c = await create_job(
            api, str(tenant_c["token"]), tenant_c["workspace_id"], tenant_c["asset_id"]
        )
        assert refused_c.status_code == 429, refused_c.text
        assert refused_c.json()["error"]["code"] == "analysis_capacity"
        assert "host_full" in refused_c.json()["error"]["message"]
        assert "Waiting jobs in this workspace: 0" in refused_c.json()["error"]["message"]

        # Neither refusal names another tenant's workspace, job or count.
        assert str(tenant_b["workspace_id"]) not in refused.text
        assert str(tenant_b["asset_id"]) not in refused.text
        assert str(tenant_a["workspace_id"]) not in refused_c.text
        assert str(analysis_a) not in refused_c.text

        # Nothing was queued or charged by a refused request.
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            rows = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analyses WHERE workspace_id = %s", (workspace_a,)
                )
            ).fetchone()
            waiting = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analysis_admissions WHERE workspace_id = %s AND state = 'waiting'",
                    (workspace_a,),
                )
            ).fetchone()
            refused_rows = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analyses WHERE workspace_id = %s",
                    (tenant_c["workspace_id"],),
                )
            ).fetchone()
        assert rows == (1,), "a refused admission must not leave a job row"
        assert waiting == (1,), "a refused admission must not charge a slot"
        assert refused_rows == (0,), "the host refusal created nothing for the third tenant"

        # Drain the first job: a terminal transition frees the slot exactly once.
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            report = await analysis.run_analysis(
                connection,
                workspace_id=workspace_a,
                analysis_id=analysis_a,
                adapter=analysis.SimulatedObservationAdapter(),
                worker_id="drain-a",
            )
            assert report.state == "completed", report
            released = await (
                await connection.execute(
                    "SELECT state, released_at FROM app.analysis_admissions WHERE analysis_id = %s",
                    (analysis_a,),
                )
            ).fetchone()
            assert released[0] == "released" and released[1] is not None
            assert (
                await analysis.release_admission(
                    connection, workspace_id=workspace_a, analysis_id=analysis_a
                )
                is False
            )
            await analysis.refresh_progress(
                connection, workspace_id=workspace_a, analysis_id=analysis_a
            )
            again = await (
                await connection.execute(
                    "SELECT state, released_at FROM app.analysis_admissions WHERE analysis_id = %s",
                    (analysis_a,),
                )
            ).fetchone()
            assert again == released, "a second terminal refresh must not free capacity again"

        # Capacity is available again: the previously refused revision is queued.
        retried = await create_job(api, token_a, workspace_a, asset_a, revision=2)
        assert retried.status_code == 201, retried.text
        assert retried.json()["created"] is True


async def _first_windows(
    connection: psycopg.AsyncConnection, workspace_id, analysis_id
) -> list[dict]:
    page = await analysis.ensure_window_page(
        connection, workspace_id=workspace_id, analysis_id=analysis_id, after=-1, limit=4
    )
    return page.windows


async def test_two_claims_one_owner_expired_reclaim_and_late_completion(
    scheduling_api: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """A2-06 · one owner per window, reclaimable expiry, fenced every write."""
    async with scheduling_api() as api:
        context = await prepare(api, tenant_db, signing_key)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            window_id = uuid.UUID(
                (await _first_windows(connection, workspace_id, analysis_id))[0]["window_id"]
            )

        async def claim(worker: str) -> analysis.WindowClaim | None:
            async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
                return await analysis.claim_window(
                    connection,
                    workspace_id=workspace_id,
                    analysis_id=analysis_id,
                    window_id=window_id,
                    worker_id=worker,
                )

        racing = await asyncio.gather(claim("worker-a"), claim("worker-b"), claim("worker-a"))
        winners = [item for item in racing if item is not None]
        assert len(winners) == 1, "two racing claims must produce exactly one owner"
        winner = winners[0]
        assert (winner.attempt, winner.fence) == (1, 1)
        assert winner.attempt_identity is not None

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            assert await analysis.record_checkpoint(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                window_id=window_id,
                attempt=winner.attempt,
                stage="started",
                status="ok",
                fence=winner.fence,
            )
            assert await analysis.renew_lease(
                connection,
                workspace_id=workspace_id,
                window_id=window_id,
                fence=winner.fence,
                worker_id=winner.lease_owner,
            ), "a live lease is renewable well inside its interval"
            await connection.execute(
                "UPDATE app.analysis_windows SET lease_until = now() - interval '1 second' WHERE id = %s",
                (window_id,),
            )
            assert (
                await analysis.renew_lease(
                    connection,
                    workspace_id=workspace_id,
                    window_id=window_id,
                    fence=winner.fence,
                    worker_id=winner.lease_owner,
                )
                is False
            ), "an expired lease can no longer be renewed"
            assert await analysis.reap_expired_leases(connection, workspace_id=workspace_id, limit=1) == 1
            reaped = await (
                await connection.execute(
                    "SELECT status, attempt, fence, lease_owner, error_code FROM app.analysis_windows WHERE id = %s",
                    (window_id,),
                )
            ).fetchone()
            assert reaped == ("pending", 2, 2, None, "lease_expired")
            kept = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analysis_checkpoints WHERE window_id = %s AND attempt = 1 AND stage = 'started'",
                    (window_id,),
                )
            ).fetchone()
            assert kept == (1,), "reaping must keep the previous verified checkpoint"

        second = await claim("worker-b")
        assert second is not None and (second.fence, second.attempt) == (3, 2)
        assert await claim("worker-a") is None, "a live lease is refused, and a name is not an identity"

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            # The superseded attempt is rejected on every fenced write.
            assert (
                await analysis.record_checkpoint(
                    connection,
                    workspace_id=workspace_id,
                    analysis_id=analysis_id,
                    window_id=window_id,
                    attempt=winner.attempt,
                    stage="completed",
                    status="ok",
                    fence=winner.fence,
                )
                is False
            )
            assert (
                await analysis._finish_window(
                    connection,
                    workspace_id=workspace_id,
                    window_id=window_id,
                    fence=winner.fence,
                    status="succeeded",
                    error_code=None,
                    coverage_ms=60_000,
                    result_ref="late-reference",
                )
                is False
            )
            assert (
                await analysis._promote_result(
                    connection,
                    workspace_id=workspace_id,
                    analysis_id=analysis_id,
                    window_id=window_id,
                    fence=winner.fence,
                    reference="late-reference",
                )
                is False
            )
            assert (
                await analysis.refresh_progress(
                    connection,
                    workspace_id=workspace_id,
                    analysis_id=analysis_id,
                    window_id=window_id,
                    fence=winner.fence,
                )
                == "queued"
            )
            links = await (
                await connection.execute(
                    "SELECT result_links FROM app.analyses WHERE id = %s", (analysis_id,)
                )
            ).fetchone()
            assert links == ({},), "a late completion must not appear on the job"

            outcome = await analysis.run_claimed(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                claim=second,
                adapter=analysis.SimulatedObservationAdapter(),
                worker_id="worker-b",
            )
            assert outcome.status == "succeeded"
            assert outcome.result_ref == analysis._result_reference(window_id, second.attempt)
            stored = await (
                await connection.execute(
                    "SELECT status, fence FROM app.analysis_windows WHERE id = %s", (window_id,)
                )
            ).fetchone()
            assert stored == ("succeeded", second.fence)


async def test_retry_races_heartbeat_and_is_fenced(
    scheduling_api: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """A2-06 · a live lease refuses a retry; an expired one loses to a fenced retry."""
    async with scheduling_api() as api:
        context = await prepare(api, tenant_db, signing_key)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        token = str(context["owner_token"])
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            window_id = uuid.UUID(
                (await _first_windows(connection, workspace_id, analysis_id))[0]["window_id"]
            )
            claim = await analysis.claim_window(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                window_id=window_id,
                worker_id="worker-live",
            )
            assert claim is not None and claim.fence == 1
            assert await analysis.renew_lease(
                connection,
                workspace_id=workspace_id,
                window_id=window_id,
                fence=claim.fence,
                worker_id="worker-live",
            )

        retry_url = analysis_url(workspace_id, analysis_id) + f"/windows/{window_id}/retry"
        live = await api.post(retry_url, headers={**bearer(token), "Idempotency-Key": "retry-live"})
        assert live.status_code == 409, live.text
        assert live.json()["error"]["code"] == "window_leased"

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            await connection.execute(
                "UPDATE app.analysis_windows SET lease_until = now() - interval '1 second' WHERE id = %s",
                (window_id,),
            )
            assert (
                await analysis.renew_lease(
                    connection,
                    workspace_id=workspace_id,
                    window_id=window_id,
                    fence=claim.fence,
                    worker_id="worker-live",
                )
                is False
            ), "the heartbeat loses once the lease has expired"

        retried = await api.post(retry_url, headers={**bearer(token), "Idempotency-Key": "retry-expired"})
        assert retried.status_code == 202, retried.text
        assert retried.json()["attempt"] == 2
        assert retried.json()["state"] == "queued"

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            row = await (
                await connection.execute(
                    "SELECT status, attempt, fence, lease_until FROM app.analysis_windows WHERE id = %s",
                    (window_id,),
                )
            ).fetchone()
            assert row == ("pending", 2, claim.fence + 1, None)
            assert (
                await analysis._finish_window(
                    connection,
                    workspace_id=workspace_id,
                    window_id=window_id,
                    fence=claim.fence,
                    status="succeeded",
                    error_code=None,
                    coverage_ms=60_000,
                    result_ref="late-reference",
                )
                is False
            ), "the retried attempt supersedes the worker that still held the old fence"
            report = await analysis.run_analysis(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                adapter=analysis.SimulatedObservationAdapter(),
                worker_id="worker-next",
            )
        assert report.state == "completed"
        assert (report.attempted, report.succeeded, report.failed, report.unavailable) == (4, 4, 0, 0)


async def drive_pages(page_source, observe, request: dict, *, seen=None, stop_after_pages=None) -> dict:
    """Drive the workflow's own rollover decision over a paged plan.

    Mirrors AnalysisWorkflow._paged without a Temporal server: the page planner
    and the observer are plain callables, and every rollover payload is exactly
    what Continue-As-New would carry.
    """
    state = wf.initial_state(request)
    metrics = {
        "rollovers": 0,
        "pages": 0,
        "max_plan_input": 0,
        "max_plan_result": 0,
        "max_observe_input": 0,
        "max_observe_result": 0,
        "max_state": 0,
    }
    windows_seen = 0
    duplicates = 0
    finished = None
    while True:
        plan_input = {
            "workspace_id": state["workspace_id"],
            "analysis_id": state["analysis_id"],
            "after": state["cursor"],
            "limit": state["page_size"],
        }
        metrics["max_plan_input"] = max(metrics["max_plan_input"], len(json.dumps(plan_input)))
        page = await page_source(plan_input)
        metrics["max_plan_result"] = max(metrics["max_plan_result"], len(json.dumps(page)))
        for window in page["windows"]:
            observe_input = {
                "workspace_id": state["workspace_id"],
                "analysis_id": state["analysis_id"],
                "window_id": window["window_id"],
                "input_digest": window["input_digest"],
                "window_index": window["window_index"],
            }
            metrics["max_observe_input"] = max(
                metrics["max_observe_input"], len(json.dumps(observe_input))
            )
            outcome = await observe(observe_input)
            metrics["max_observe_result"] = max(
                metrics["max_observe_result"], len(json.dumps(outcome))
            )
            state["counts"]["windows"] += 1
            windows_seen += 1
            index = int(window["window_index"])
            if seen is not None:
                if seen[index]:
                    duplicates += 1
                seen[index] = 1
            if outcome.get("status") == "succeeded":
                state["counts"]["succeeded"] += 1
            if outcome.get("result_ref"):
                state["last_result_ref"] = outcome["result_ref"]
        state["counts"]["pages"] += 1
        state["pages_this_run"] = int(state.get("pages_this_run", 0)) + 1
        metrics["pages"] += 1
        decision, payload = wf.next_step(state, page)
        metrics["max_state"] = max(metrics["max_state"], len(json.dumps(payload)))
        if decision == "finish":
            finished = payload
            break
        state = payload
        if decision == "continue":
            metrics["rollovers"] += 1
        if stop_after_pages is not None and metrics["pages"] >= stop_after_pages:
            break
    return {
        "metrics": metrics,
        "windows": windows_seen,
        "duplicates": duplicates,
        "state": state,
        "finished": finished,
    }


def test_the_workflow_keeps_one_heavy_slot_and_an_independent_control_queue() -> None:
    """A2-01 preserved · one heavy slot, one control queue, no silent second worker."""
    settings = Settings(env="test")
    control, heavy = temporal_worker.worker_spec(settings)
    assert heavy.max_concurrent_activities == 1, "the heavy queue keeps exactly one execution slot"
    assert heavy.activities == ("observe_window",), "only the per-window activity runs on the heavy queue"
    assert heavy.workflows == ()
    assert control.max_concurrent_activities == 1
    assert control.activities == ("plan_window_page",)
    assert control.workflows == ("AnalysisWorkflow",)
    assert control.name != heavy.name
    assert temporal_worker.HEAVY_CONCURRENCY == 1 and temporal_worker.CONTROL_CONCURRENCY == 1


def test_a_pre_r06_history_still_replays_the_original_branch() -> None:
    """Rolling workers safely: an in-flight history carries a windows array."""
    assert wf.is_legacy_request({"windows": [{"window_id": "a"}]})
    assert not wf.is_legacy_request({"cursor": -1, "page_size": 100})
    assert wf.initial_state({"workspace_id": "w", "analysis_id": "a"})["cursor"] == -1
    clamped = wf.initial_state({"workspace_id": "w", "analysis_id": "a", "page_size": 5000})
    assert clamped["page_size"] == 100, "the page-size safety limit is enforced in the workflow"


async def test_long_plan_is_paged_rolls_over_and_restarts_at_a_page_edge(
    scheduling_api: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """A2-07 · 10,001 windows: paged inserts, bounded history, cursor-only rollover."""
    long_seconds = 600_030.0  # 10,000 full cores plus a 30 s tail -> 10,001 windows
    total = 10_001
    async with scheduling_api() as api:
        tenant = await consent_ready(api, tenant_db, signing_key, seconds=long_seconds)
        workspace_id = tenant["workspace_id"]
        created = await create_job(api, str(tenant["token"]), workspace_id, tenant["asset_id"])
        assert created.status_code == 201, created.text
        body = created.json()
        analysis_id = uuid.UUID(body["analysis_id"])
        assert body["progress"]["windows_total"] == total
        assert len(body["segments"]) == 100, "the response carries one page of references"
        assert body["segments"][0]["window_index"] == 0
        assert body["segments"][-1]["window_index"] == 99

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            rows = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analysis_windows WHERE analysis_id = %s",
                    (analysis_id,),
                )
            ).fetchone()
            cursor = await (
                await connection.execute(
                    "SELECT plan_cursor FROM app.analyses WHERE id = %s", (analysis_id,)
                )
            ).fetchone()
        assert rows == (100,), "creation materialises one page, not the whole plan"
        assert cursor == (100,)

        async def page_source(request: dict) -> dict:
            async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
                page = await analysis.ensure_window_page(
                    connection,
                    workspace_id=workspace_id,
                    analysis_id=analysis_id,
                    after=int(request["after"]),
                    limit=int(request["limit"]),
                )
            return page.as_references()

        async def observe(request: dict) -> dict:
            return {
                "window_id": request["window_id"],
                "window_index": request["window_index"],
                "status": "succeeded",
                "coverage_ms": 60_000,
                "error_code": None,
                "result_ref": analysis._result_reference(uuid.UUID(request["window_id"]), 1),
            }

        request = {
            "workspace_id": str(workspace_id),
            "analysis_id": str(analysis_id),
            "cursor": -1,
            "page_size": 100,
            "pages_per_run": 1,
        }
        seen = bytearray(total)

        tracemalloc.start()
        first = await drive_pages(page_source, observe, request, seen=seen, stop_after_pages=40)
        resumed = await drive_pages(page_source, observe, first["state"], seen=seen)
        long_peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()

        assert first["windows"] + resumed["windows"] == total
        assert first["duplicates"] == 0 and resumed["duplicates"] == 0
        assert all(seen), "every planned window was visited"
        finished = resumed["finished"]
        assert finished is not None and finished["state"] == "complete"
        assert finished["counts"]["windows"] == total
        assert finished["counts"]["pages"] == 101
        assert first["metrics"]["rollovers"] + resumed["metrics"]["rollovers"] == 100
        assert finished["last_result_ref"] is not None

        # Bounded message size and memory, independent of the job length.
        assert len(json.dumps(request)) < 512, "the workflow input carries a cursor, not a job array"
        assert first["metrics"]["max_state"] < 1024 and resumed["metrics"]["max_state"] < 1024
        assert resumed["metrics"]["max_plan_result"] < 16_384, "one page of references per activity"
        assert first["metrics"]["max_plan_input"] < 256
        assert long_peak < 2 * 1024 * 1024, f"peak traced memory {long_peak} bytes"

        # The long plan is whole in the database and ends on the real partial core.
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            count = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analysis_windows WHERE analysis_id = %s",
                    (analysis_id,),
                )
            ).fetchone()
            tail = await (
                await connection.execute(
                    "SELECT window_index, core_start_ms, core_end_ms, context_end_ms "
                    "FROM app.analysis_windows WHERE analysis_id = %s ORDER BY window_index DESC LIMIT 1",
                    (analysis_id,),
                )
            ).fetchone()
            cursor = await (
                await connection.execute(
                    "SELECT plan_cursor FROM app.analyses WHERE id = %s", (analysis_id,)
                )
            ).fetchone()
        assert count == (total,)
        assert tail == (10_000, 600_000_000, 600_030_000, 600_030_000)
        assert cursor == (total,)

        # The same measurement on a short plan: same order of magnitude.
        short = await consent_ready(api, tenant_db, signing_key)
        short_created = await create_job(
            api, str(short["token"]), short["workspace_id"], short["asset_id"]
        )
        assert short_created.status_code == 201, short_created.text
        short_id = uuid.UUID(short_created.json()["analysis_id"])

        async def short_pages(request: dict) -> dict:
            async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
                page = await analysis.ensure_window_page(
                    connection,
                    workspace_id=short["workspace_id"],
                    analysis_id=short_id,
                    after=int(request["after"]),
                    limit=int(request["limit"]),
                )
            return page.as_references()

        tracemalloc.start()
        short_run = await drive_pages(
            short_pages,
            observe,
            {
                "workspace_id": str(short["workspace_id"]),
                "analysis_id": str(short_id),
                "cursor": -1,
                "page_size": 100,
                "pages_per_run": 1,
            },
        )
        short_peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        assert short_run["windows"] == 4 and short_run["metrics"]["pages"] == 1
        assert short_run["metrics"]["max_state"] < 1024
        print(
            json.dumps(
                {
                    "long_peak_bytes": long_peak,
                    "short_peak_bytes": short_peak,
                    "long_max_state_bytes": max(
                        first["metrics"]["max_state"], resumed["metrics"]["max_state"]
                    ),
                    "short_max_state_bytes": short_run["metrics"]["max_state"],
                    "long_max_plan_result_bytes": resumed["metrics"]["max_plan_result"],
                    "pages": 101,
                    "windows": total,
                }
            )
        )
