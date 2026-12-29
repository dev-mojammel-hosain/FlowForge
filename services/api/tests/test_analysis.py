"""Durable local analysis jobs (B12).

F-081 proves the whole simulated workflow completes with outbound network
blocked and no billable service. The remaining tests prove that a restarted
worker replays a checkpoint instead of duplicating it, that retries are scoped
and idempotent, and that a missing model or a public provider stops the job as
unavailable instead of falling back.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import socket
import uuid
from pathlib import Path
from typing import AsyncIterator, Callable

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import ValidationError

from app import analysis
from app.config import Settings
from app.main import create_app

from .conftest import mint_access_token, seed_workspace
from .test_sources import bearer, make_verified

CREATE_HEADERS = {"Idempotency-Key": "create-analysis-1"}


@pytest.fixture()
def api_factory(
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


async def seed_probe(dsn: str, workspace_id: uuid.UUID, asset_id: str, seconds: float) -> None:
    """Simulate a decodable source: the probe row holds the measured duration."""
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        await connection.execute(
            """
            UPDATE app.recording_epochs SET probe = %s::jsonb
            WHERE workspace_id = %s AND asset_id = %s
            """,
            (json.dumps({"available": True, "duration_seconds": seconds, "codec": "vp9"}), workspace_id, asset_id),
        )


async def prepare(
    api: httpx.AsyncClient,
    dsn: str,
    signing_key: ec.EllipticCurvePrivateKey,
    *,
    seconds: float = 185.0,
    questions: list[str] | None = None,
) -> dict[str, object]:
    owner_id, viewer_id = uuid.uuid4(), uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(
        dsn,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Analysis Workspace",
        members={viewer_id: "viewer"},
    )
    owner_token = mint_access_token(signing_key, user_id=owner_id)
    viewer_token = mint_access_token(signing_key, user_id=viewer_id)
    for token in (owner_token, viewer_token):
        assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200
    asset = await make_verified(api, owner_token, workspace_id, bytes(range(256)) * 16)
    await seed_probe(dsn, workspace_id, str(asset["asset_id"]), seconds)
    approved = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset['asset_id']}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": asset["sha256"]},
        headers=bearer(owner_token),
    )
    assert approved.status_code == 200, approved.text
    granted = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset['asset_id']}/consents",
        json={"decision": "grant", "purpose": "analysis"},
        headers=bearer(owner_token),
    )
    assert granted.status_code == 200, granted.text
    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/analyses",
        json={
            "asset_id": asset["asset_id"],
            "stage": "observation",
            "questions": questions if questions is not None else ["What changed on screen?"],
        },
        headers={**bearer(owner_token), **CREATE_HEADERS},
    )
    assert created.status_code == 201, created.text
    return {
        "workspace_id": workspace_id,
        "owner_id": owner_id,
        "viewer_id": viewer_id,
        "asset_id": asset["asset_id"],
        "analysis_id": uuid.UUID(created.json()["analysis_id"]),
        "owner_token": owner_token,
        "viewer_token": viewer_token,
        "body": {
            "asset_id": asset["asset_id"],
            "stage": "observation",
            "questions": questions if questions is not None else ["What changed on screen?"],
        },
    }


def analysis_url(workspace_id: object, analysis_id: object) -> str:
    return f"/api/v1/workspaces/{workspace_id}/analyses/{analysis_id}"


async def test_f081_no_egress(
    api_factory: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F-081 · the whole simulated workflow completes with outbound network blocked."""
    attempts: list[str] = []
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def guarded_connect(self: socket.socket, address: object, *args: object, **kwargs: object) -> object:
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            attempts.append(str(host))
            raise OSError("outbound network is blocked for this acceptance run")
        return real_connect(self, address, *args, **kwargs)

    def guarded_getaddrinfo(host: object, *args: object, **kwargs: object) -> object:
        if host not in {None, "127.0.0.1", "::1", "localhost"}:
            attempts.append(str(host))
            raise socket.gaierror("name resolution is blocked for this acceptance run")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)

    async with api_factory() as api:
        context = await prepare(api, tenant_db, signing_key)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        token = str(context["owner_token"])

        # Disjoint 60 s cores with two seconds of clipped context; the tail is real.
        body = await api.get(analysis_url(workspace_id, analysis_id), headers=bearer(token))
        assert body.status_code == 200, body.text
        segments = body.json()["segments"]
        assert [segment["core_start_ms"] for segment in segments] == [0, 60_000, 120_000, 180_000]
        assert [segment["core_end_ms"] for segment in segments] == [60_000, 120_000, 180_000, 185_000]
        assert segments[0]["context_start_ms"] == 0
        assert segments[1]["context_start_ms"] == 58_000
        assert segments[3]["context_end_ms"] == 185_000
        assert len({segment["input_digest"] for segment in segments}) == 4

        started: list[dict[str, object]] = []

        async def starter(job: analysis.OutboxJob) -> str:
            assert job.destination == "analysis"
            assert set(job.payload) == {"analysis_id", "revision", "stage"}  # references only
            started.append(job.payload)
            return f"workflow-{job.outbox_id}"

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            jobs = await analysis.dispatch_once(
                connection, workspace_id=workspace_id, starter=starter, limit=5
            )
            assert len(jobs) == 1 and started
            outbox = await (
                await connection.execute(
                    "SELECT status, attempts FROM app.outbox WHERE workspace_id = %s", (workspace_id,)
                )
            ).fetchall()
            assert outbox == [("sent", 1)]
            report = await analysis.run_analysis(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                adapter=analysis.SimulatedObservationAdapter(),
                worker_id="offline-fixture",
            )
        assert report.state == "completed"
        assert (report.attempted, report.succeeded, report.failed, report.unavailable) == (4, 4, 0, 0)

        finished = await api.get(analysis_url(workspace_id, analysis_id), headers=bearer(token))
        assert finished.json()["state"] == "completed"
        progress = finished.json()["progress"]
        assert progress["observed_ms"] == 185_000
        assert progress["expected_ms"] == 185_000
        assert progress["pending"] == 0
        assert len(finished.json()["result_links"]) == 4
        assert finished.json()["questions"] == ["What changed on screen?"]

        coverage = await api.get(
            analysis_url(workspace_id, analysis_id) + "/coverage", headers=bearer(token)
        )
        assert coverage.status_code == 200, coverage.text
        page = coverage.json()
        assert page["gaps"] == [] and page["failures"] == []
        assert sum(item["end_ms"] - item["start_ms"] for item in page["observed_ranges"]) == 185_000
        assert all(window["checkpoint"]["stage"] == "completed" for window in page["windows"])

    # No billable service, model endpoint or cloud fallback was contacted.
    assert attempts == []


class FailsOnSecondWindow:
    """A worker killed midway: the first window finishes, the second raises."""

    name = "fixture"

    def __init__(self) -> None:
        self.calls = 0

    async def observe(self, window: analysis.WindowPlan, *, analysis_id: uuid.UUID) -> dict[str, object]:
        self.calls += 1
        if self.calls == 2:
            raise RuntimeError("worker killed midway through the activity")
        return {"simulated": True, "window_index": window.window_index, "observations": []}


async def test_restart_replays_the_same_checkpoint(
    api_factory: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    async with api_factory() as api:
        context = await prepare(api, tenant_db, signing_key)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        token = str(context["owner_token"])
        page = (await api.get(analysis_url(workspace_id, analysis_id) + "/coverage", headers=bearer(token))).json()
        first_window = uuid.UUID(page["windows"][0]["window_id"])
        second_window = uuid.UUID(page["windows"][1]["window_id"])

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            killed = await analysis.run_analysis(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                adapter=FailsOnSecondWindow(),
                worker_id="worker-a",
                max_windows=2,
            )
            assert (killed.succeeded, killed.failed, killed.unavailable) == (1, 1, 0)
            state = await (
                await connection.execute(
                    "SELECT state FROM app.analyses WHERE id = %s", (analysis_id,)
                )
            ).fetchone()
            assert state == ("running",)
            checkpoints = await (
                await connection.execute(
                    """
                    SELECT stage, status FROM app.analysis_checkpoints
                    WHERE window_id = %s AND attempt = 1 ORDER BY sequence
                    """,
                    (second_window,),
                )
            ).fetchall()
            assert checkpoints == [("started", "ok"), ("failed", "retryable")]

            # Restart the worker: the same attempt replays its checkpoint once.
            restarted = await analysis.run_analysis(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                adapter=analysis.SimulatedObservationAdapter(),
                worker_id="worker-b",
            )
            assert restarted.state == "completed"
            assert (restarted.succeeded, restarted.failed, restarted.unavailable) == (3, 0, 0)
            starts = await (
                await connection.execute(
                    """
                    SELECT count(*) FROM app.analysis_checkpoints
                    WHERE window_id = %s AND attempt = 1 AND stage = 'started'
                    """,
                    (second_window,),
                )
            ).fetchone()
            assert starts == (1,), "a restarted activity must not duplicate its checkpoint"
            total = await (
                await connection.execute(
                    "SELECT count(*) FROM app.analysis_checkpoints WHERE window_id = %s", (second_window,)
                )
            ).fetchone()
            assert total == (3,)
            statuses = await (
                await connection.execute(
                    "SELECT DISTINCT status FROM app.analysis_windows WHERE analysis_id = %s",
                    (analysis_id,),
                )
            ).fetchall()
            assert statuses == [("succeeded",)]

        coverage = (
            await api.get(analysis_url(workspace_id, analysis_id) + "/coverage", headers=bearer(token))
        ).json()
        assert coverage["state"] == "completed"
        assert coverage["gaps"] == []
        assert all(window["attempt"] == 1 for window in coverage["windows"])

        # A completed window never accepts a retry; a retry needs its key.
        completed_retry = await api.post(
            analysis_url(workspace_id, analysis_id) + f"/windows/{first_window}/retry",
            headers={**bearer(token), "Idempotency-Key": "retry-complete"},
        )
        assert completed_retry.status_code == 409
        assert completed_retry.json()["error"]["code"] == "window_complete"
        missing_key = await api.post(
            analysis_url(workspace_id, analysis_id) + f"/windows/{second_window}/retry",
            headers=bearer(token),
        )
        assert missing_key.status_code == 428
        assert missing_key.json()["error"]["code"] == "idempotency_required"


class AlwaysFails:
    name = "fixture"

    async def observe(self, window: analysis.WindowPlan, *, analysis_id: uuid.UUID) -> dict[str, object]:
        raise RuntimeError("the fixture activity refuses this window")


async def test_retry_is_scoped_idempotent_and_paged(
    api_factory: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    async with api_factory() as api:
        context = await prepare(api, tenant_db, signing_key)
        workspace_id = context["workspace_id"]
        token, viewer_token = str(context["owner_token"]), str(context["viewer_token"])
        create_url = f"/api/v1/workspaces/{workspace_id}/analyses"
        second_body = {**context["body"], "revision": 2}

        created = await api.post(
            create_url, json=second_body, headers={**bearer(token), "Idempotency-Key": "create-rev-2"}
        )
        assert created.status_code == 201, created.text
        analysis_id = uuid.UUID(created.json()["analysis_id"])

        # An identical replay returns the same job; changed content under the key conflicts.
        replay = await api.post(
            create_url, json=second_body, headers={**bearer(token), "Idempotency-Key": "create-rev-2"}
        )
        assert replay.status_code == 200, replay.text
        assert replay.json()["analysis_id"] == str(analysis_id)
        assert replay.json()["created"] is False
        conflicted = await api.post(
            create_url,
            json={**second_body, "questions": ["A different question?"]},
            headers={**bearer(token), "Idempotency-Key": "create-rev-2"},
        )
        assert conflicted.status_code == 409
        assert conflicted.json()["error"]["code"] == "key_reused"

        page = (
            await api.get(analysis_url(workspace_id, analysis_id) + "/coverage", headers=bearer(token))
        ).json()
        first_window, second_window = page["windows"][0]["window_id"], page["windows"][1]["window_id"]

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            first = await analysis.run_analysis(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                adapter=AlwaysFails(),
                worker_id="worker-a",
                max_windows=1,
            )
        assert first.failed == 1

        retry_url = analysis_url(workspace_id, analysis_id) + f"/windows/{first_window}/retry"
        retried = await api.post(
            retry_url, headers={**bearer(token), "Idempotency-Key": "retry-window-1"}
        )
        assert retried.status_code == 202, retried.text
        assert retried.json()["attempt"] == 2
        assert retried.json()["state"] == "queued"
        assert retried.json()["status_url"].endswith("/coverage")
        replay_retry = await api.post(
            retry_url, headers={**bearer(token), "Idempotency-Key": "retry-window-1"}
        )
        assert replay_retry.status_code == 200
        assert replay_retry.json()["job_id"] == retried.json()["job_id"]
        other_window = await api.post(
            analysis_url(workspace_id, analysis_id) + f"/windows/{second_window}/retry",
            headers={**bearer(token), "Idempotency-Key": "retry-window-1"},
        )
        assert other_window.status_code == 409
        assert other_window.json()["error"]["code"] == "key_reused"
        viewer = await api.post(
            retry_url, headers={**bearer(viewer_token), "Idempotency-Key": "viewer-retry"}
        )
        assert viewer.status_code == 403
        assert viewer.json()["error"]["code"] == "insufficient_role"

        page_one = (
            await api.get(
                analysis_url(workspace_id, analysis_id) + "/coverage",
                params={"limit": 2},
                headers=bearer(token),
            )
        ).json()
        assert len(page_one["windows"]) == 2
        assert page_one["next_cursor"] == 1
        page_two = (
            await api.get(
                analysis_url(workspace_id, analysis_id) + "/coverage",
                params={"limit": 2, "cursor": page_one["next_cursor"]},
                headers=bearer(token),
            )
        ).json()
        assert [window["window_index"] for window in page_two["windows"]] == [2, 3]
        assert page_two["next_cursor"] is None

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            finished = await analysis.run_analysis(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                adapter=analysis.SimulatedObservationAdapter(),
                worker_id="worker-b",
            )
        assert finished.state == "completed"
        final = (
            await api.get(analysis_url(workspace_id, analysis_id) + "/coverage", headers=bearer(token))
        ).json()
        assert final["gaps"] == []
        assert final["windows"][0]["attempt"] == 2
        assert final["windows"][0]["status"] == "succeeded"


async def test_missing_weights_stop_as_unavailable(
    api_factory: Callable[..., contextlib.AbstractAsyncContextManager[httpx.AsyncClient]],
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    tmp_path: Path,
) -> None:
    models = tmp_path / "models"
    async with api_factory(
        analysis_provider="local",
        analysis_models_root=str(models),
        analysis_observation_command=None,
    ) as api:
        context = await prepare(api, tenant_db, signing_key)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        token = str(context["owner_token"])
        adapter = analysis.LocalObservationAdapter(models_root=models, manifest=None, command=None)
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            report = await analysis.run_analysis(
                connection,
                workspace_id=workspace_id,
                analysis_id=analysis_id,
                adapter=adapter,
                worker_id="worker-local",
            )
            stored = await (
                await connection.execute(
                    "SELECT state, error_code, progress FROM app.analyses WHERE id = %s", (analysis_id,)
                )
            ).fetchone()
        assert report.state == "unavailable"
        assert report.unavailable == 1
        assert stored[0] == "unavailable" and stored[1] == "observation_unavailable"
        assert stored[2]["pending"] == 3, "the job stops visibly instead of skipping ahead"

        coverage = (
            await api.get(analysis_url(workspace_id, analysis_id) + "/coverage", headers=bearer(token))
        ).json()
        assert coverage["failures"][0]["error_code"] == "weights_missing"
        assert coverage["windows"][0]["status"] == "unavailable"
        assert coverage["windows"][0]["retry_path"] is not None

    # A provisioned file that does not match its manifest is refused before a
    # command can run, so there is no path from a bad weight file to a provider.
    models.mkdir(parents=True, exist_ok=True)
    (models / "observation-1.bin").write_bytes(b"not the pinned weights")
    plan = analysis.plan_windows(
        60_000,
        analysis_id=uuid.uuid4(),
        source_sha256="a" * 64,
        revision=1,
        stage="observation",
    )[0]
    mismatched = analysis.LocalObservationAdapter(
        models_root=models,
        manifest={
            "name": "observation",
            "version": "1",
            "runtime": "whisper.cpp",
            "digest": "0" * 64,
        },
        command="never-runs",
    )
    with pytest.raises(analysis.ObservationUnavailable) as failure:
        await mismatched.observe(plan, analysis_id=uuid.uuid4())
    assert failure.value.code == "weights_digest_mismatch"


def test_public_provider_cloud_and_hosted_temporal_are_refused() -> None:
    with pytest.raises(ValidationError):
        Settings(analysis_provider_url="https://api.example.com/v1")
    with pytest.raises(ValidationError):
        Settings(analysis_offline=False)
    with pytest.raises(ValidationError):
        Settings(temporal_address="temporal.example.com:7233")
    with pytest.raises(ValidationError):
        Settings(analysis_observation_command="https://example.com/run")
    loopback = Settings(analysis_provider_url="http://127.0.0.1:11434")
    assert loopback.analysis_provider_url == "http://127.0.0.1:11434"


def test_windows_are_disjoint_deterministic_and_cover_the_source() -> None:
    workspace_id, asset_id = uuid.uuid4(), uuid.uuid4()
    analysis_id = analysis.analysis_id_for(workspace_id, asset_id, 1, 1, "observation")
    assert analysis_id == analysis.analysis_id_for(workspace_id, asset_id, 1, 1, "observation")
    assert analysis_id != analysis.analysis_id_for(workspace_id, asset_id, 2, 1, "observation")
    plans = analysis.plan_windows(
        125_000,
        analysis_id=analysis_id,
        source_sha256="b" * 64,
        revision=1,
        stage="observation",
    )
    assert [(plan.core_start_ms, plan.core_end_ms) for plan in plans] == [
        (0, 60_000),
        (60_000, 120_000),
        (120_000, 125_000),
    ]
    assert plans[1].context_start_ms == 58_000
    assert plans[1].context_end_ms == 122_000
    assert sum(plan.core_ms for plan in plans) == 125_000
    assert len({plan.input_digest for plan in plans}) == 3


async def test_workflow_definition_passes_the_temporal_sandbox() -> None:
    """The workflow module must import only deterministic code in the sandbox."""
    from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner
    from temporalio.workflow import _Definition

    from app.analysis_workflow import AnalysisWorkflow

    runner = SandboxedWorkflowRunner()
    runner.prepare_workflow(_Definition.from_class(AnalysisWorkflow))
