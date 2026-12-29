"""R05 · revoked generations, derived purge, retention deadlines and stale workers.

Each test uses the disposable tenant database and a synthetic media directory.
Derived rows are produced by the real analysis pipeline plus one directly seeded
segment and proposal row; the retention worker is invoked directly, never as a
user session.
"""
from __future__ import annotations

import uuid
from typing import Any

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from psycopg.rows import dict_row

from app import analysis, retention

from .test_analysis import api_factory, prepare  # noqa: F401  (fixture re-export)
from .test_sources import bearer


def insert_segment(dsn: str, workspace_id: uuid.UUID, analysis_id: uuid.UUID, asset_id: Any) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            """
            INSERT INTO app.segments
              (id, workspace_id, analysis_id, asset_id, asset_generation, segment_index,
               track, modality, task, evidence_type, core_start_ms, core_end_ms,
               abs_start_ms, abs_end_ms, frame_ref, masked_text)
            VALUES (%s, %s, %s, %s, 1, 0, 'text', 'ocr', 'ocr', 'text',
                    0, 1000, 0, 1000, NULL, %s)
            """,
            (uuid.uuid4(), workspace_id, analysis_id, asset_id, "synthetic masked text"),
        )


def insert_proposal(dsn: str, workspace_id: uuid.UUID, analysis_id: uuid.UUID, created_by: Any) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            """
            INSERT INTO app.proposals
              (id, workspace_id, analysis_id, capability_app, revision, state, payload,
               issues, evidence_links, attempts, provider, created_by)
            VALUES (%s, %s, %s, 'invoice-intake', 1, 'needs_manual', '{}'::jsonb,
                    '[]'::jsonb, '[]'::jsonb, 0, 'stub', %s)
            """,
            (uuid.uuid4(), workspace_id, analysis_id, created_by),
        )


def count(dsn: str, table: str, where: str, params: tuple[object, ...]) -> int:
    assert table in {
        "analyses",
        "analysis_windows",
        "analysis_checkpoints",
        "segments",
        "observations",
        "proposals",
        "purge_jobs",
    }
    with psycopg.connect(dsn, autocommit=True) as connection:
        return int(
            connection.execute(f"SELECT count(*) FROM app.{table} WHERE {where}", params).fetchone()[0]
        )


def job_row(dsn: str, asset_id: Any) -> dict[str, Any]:
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as connection:
        row = connection.execute(
            "SELECT state, reason, attempts, generation, detail FROM app.purge_jobs WHERE asset_id = %s",
            (asset_id,),
        ).fetchone()
    assert row is not None
    return row


def asset_row(dsn: str, asset_id: Any) -> dict[str, Any]:
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as connection:
        row = connection.execute(
            "SELECT state, generation FROM app.assets WHERE id = %s", (asset_id,)
        ).fetchone()
    assert row is not None
    return row


async def run_pipeline(dsn: str, context: dict[str, Any]) -> None:
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        report = await analysis.run_analysis(
            connection,
            workspace_id=context["workspace_id"],
            analysis_id=context["analysis_id"],
            adapter=analysis.SimulatedObservationAdapter(),
            worker_id="r05",
        )
    assert report.state == "completed"


async def test_discard_revokes_reads_then_worker_purges_derived_rows_and_bytes(
    api_factory: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    async with api_factory() as api:
        settings = api._transport.app.state.settings
        context = await prepare(api, tenant_db, signing_key, seconds=65.0)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        asset_id, owner_id, token = context["asset_id"], context["owner_id"], str(context["owner_token"])
        await run_pipeline(tenant_db, context)
        insert_segment(tenant_db, workspace_id, analysis_id, asset_id)
        insert_proposal(tenant_db, workspace_id, analysis_id, owner_id)
        base = f"/api/v1/workspaces/{workspace_id}"
        analysis_url = f"{base}/analyses/{analysis_id}"

        assert (await api.get(analysis_url, headers=bearer(token))).status_code == 200
        timeline = await api.get(f"{base}/assets/{asset_id}/timeline", headers=bearer(token))
        assert timeline.status_code == 200 and timeline.json()["segments"]
        derived = {
            table: count(
                tenant_db,
                table,
                "workspace_id = %s AND id = %s" if table == "analyses" else "workspace_id = %s AND analysis_id = %s",
                (workspace_id, analysis_id),
            )
            for table in ("analyses", "analysis_windows", "analysis_checkpoints", "segments", "observations", "proposals")
        }
        assert derived["analyses"] == 1 and derived["segments"] == 1 and derived["proposals"] == 1
        assert derived["analysis_windows"] >= 1 and derived["analysis_checkpoints"] >= 1

        discarded = await api.delete(f"{base}/assets/{asset_id}", headers=bearer(token))
        assert discarded.status_code == 200, discarded.text
        assert discarded.json()["bytes_removed"] > 0

        # Every read is refused immediately, before any purge worker runs.
        for path in (
            analysis_url,
            f"{base}/assets/{asset_id}/timeline",
            f"{base}/assets/{asset_id}/content",
        ):
            refused = await api.get(path, headers=bearer(token))
            assert refused.status_code in {404, 409}, (path, refused.status_code, refused.text)
        # The rows still exist: the durable task owns them now.
        assert count(tenant_db, "analyses", "workspace_id = %s AND asset_id = %s", (workspace_id, asset_id)) == 1
        pending = job_row(tenant_db, asset_id)
        assert pending["state"] == "scheduled" and pending["detail"]["bytes_removed"] > 0

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            first = await retention.run_purge(connection, settings, page_size=1, max_tasks=5, max_pages=10)
        assert first.completed == 1 and first.failed == 0
        assert first.analyses == 1 and first.segments == 1 and first.proposals == 1
        assert first.windows == derived["analysis_windows"] and first.checkpoints == derived["analysis_checkpoints"]
        assert first.observations == derived["observations"]
        for table in ("analyses", "analysis_windows", "analysis_checkpoints", "segments", "observations", "proposals"):
            where = (
                "workspace_id = %s AND id = %s"
                if table == "analyses"
                else "workspace_id = %s AND analysis_id = %s"
            )
            assert count(tenant_db, table, where, (workspace_id, analysis_id)) == 0, table
        done = job_row(tenant_db, asset_id)
        assert done["state"] == "done"
        assert done["detail"]["analyses"] == 1 and done["detail"]["segments"] == 1 and done["detail"]["proposals"] == 1

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            second = await retention.run_purge(connection, settings)
        assert second.claimed == 0 and second.analyses == 0 and second.bytes_removed == 0



async def test_deadline_blocks_reads_immediately_and_worker_tombstones_and_purges(
    api_factory: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    async with api_factory() as api:
        settings = api._transport.app.state.settings
        context = await prepare(api, tenant_db, signing_key, seconds=65.0)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        asset_id, token = context["asset_id"], str(context["owner_token"])
        await run_pipeline(tenant_db, context)
        base = f"/api/v1/workspaces/{workspace_id}"
        admitted = await api.post(
            f"{base}/assets", json={"declared_bytes": 4096, "part_size": 1024}, headers=bearer(token)
        )
        assert admitted.status_code == 201, admitted.text
        stalled = admitted.json()["asset_id"]
        with psycopg.connect(tenant_db, autocommit=True) as connection:
            connection.execute(
                "UPDATE app.assets SET deletion_deadline = now() - interval '1 second', version = version + 1 WHERE id = %s",
                (asset_id,),
            )
            connection.execute(
                "UPDATE app.assets SET updated_at = now() - interval '25 hours', version = version + 1 WHERE id = %s",
                (stalled,),
            )
        assert (await api.get(f"{base}/analyses/{analysis_id}", headers=bearer(token))).status_code == 409
        assert (await api.get(f"{base}/assets/{asset_id}/timeline", headers=bearer(token))).status_code == 409
        assert (await api.get(f"{base}/assets/{asset_id}/content", headers=bearer(token))).status_code == 409

        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            report = await retention.run_maintenance(connection, settings, page_size=2, max_tasks=10, max_pages=10)
        assert report.enqueued >= 2 and report.completed >= 2 and report.failed == 0
        assert asset_row(tenant_db, asset_id)["state"] == "deleted"
        assert asset_row(tenant_db, stalled)["state"] == "deleted"
        expired = job_row(tenant_db, asset_id)
        assert expired["state"] == "done" and expired["reason"] == "expired" and expired["detail"]["analyses"] == 1
        stalled_job = job_row(tenant_db, stalled)
        assert stalled_job["state"] == "done" and stalled_job["reason"] == "expired"
        assert count(tenant_db, "analyses", "workspace_id = %s AND asset_id = %s", (workspace_id, asset_id)) == 0


async def test_withdrawal_blocks_use_without_deleting_rows(
    api_factory: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    async with api_factory() as api:
        context = await prepare(api, tenant_db, signing_key, seconds=65.0)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        asset_id, token = context["asset_id"], str(context["owner_token"])
        await run_pipeline(tenant_db, context)
        insert_segment(tenant_db, workspace_id, analysis_id, asset_id)
        insert_proposal(tenant_db, workspace_id, analysis_id, context["owner_id"])
        base = f"/api/v1/workspaces/{workspace_id}"
        timeline_url = f"{base}/assets/{asset_id}/timeline"
        assert (await api.get(timeline_url, headers=bearer(token))).status_code == 200

        withdrawn = await api.post(
            f"{base}/assets/{asset_id}/consents",
            json={"decision": "withdraw", "purpose": "analysis"},
            headers=bearer(token),
        )
        assert withdrawn.status_code == 200, withdrawn.text
        refused = await api.get(timeline_url, headers=bearer(token))
        assert refused.status_code == 403 and refused.json()["error"]["code"] == "consent_required"
        # A permission withdrawal is not a deletion: rows stay and no purge is queued.
        assert count(tenant_db, "segments", "workspace_id = %s AND analysis_id = %s", (workspace_id, analysis_id)) == 1
        assert count(tenant_db, "proposals", "workspace_id = %s AND analysis_id = %s", (workspace_id, analysis_id)) == 1
        assert count(tenant_db, "purge_jobs", "workspace_id = %s", (workspace_id,)) == 0
        with psycopg.connect(tenant_db, autocommit=True) as connection:
            window = connection.execute(
                "SELECT id FROM app.analysis_windows WHERE workspace_id = %s AND analysis_id = %s LIMIT 1",
                (workspace_id, analysis_id),
            ).fetchone()[0]
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            assert (
                await analysis.record_checkpoint(
                    connection,
                    workspace_id=workspace_id,
                    analysis_id=analysis_id,
                    window_id=window,
                    attempt=99,
                    stage="started",
                    status="started",
                )
                is False
            )



async def test_retry_after_mid_purge_failure_denies_stale_promotion_and_spares_another_workspace(
    api_factory: Any,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with api_factory() as api:
        settings = api._transport.app.state.settings
        context_a = await prepare(api, tenant_db, signing_key, seconds=65.0)
        context_b = await prepare(api, tenant_db, signing_key, seconds=65.0)
        for context in (context_a, context_b):
            await run_pipeline(tenant_db, context)
            insert_segment(tenant_db, context["workspace_id"], context["analysis_id"], context["asset_id"])
        workspace_a, analysis_a, asset_a = context_a["workspace_id"], context_a["analysis_id"], context_a["asset_id"]
        token_a = str(context_a["owner_token"])
        workspace_b, analysis_b, asset_b = context_b["workspace_id"], context_b["analysis_id"], context_b["asset_id"]
        token_b = str(context_b["owner_token"])
        base_a = f"/api/v1/workspaces/{workspace_a}"
        discarded = await api.delete(f"{base_a}/assets/{asset_a}", headers=bearer(token_a))
        assert discarded.status_code == 200, discarded.text
        with psycopg.connect(tenant_db, autocommit=True) as connection:
            window = connection.execute(
                "SELECT id FROM app.analysis_windows WHERE workspace_id = %s AND analysis_id = %s LIMIT 1",
                (workspace_a, analysis_a),
            ).fetchone()[0]

        # A stale worker cannot claim, checkpoint or promote the discarded source.
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            with pytest.raises(analysis.AnalysisError) as refused:
                await analysis.run_window(
                    connection,
                    workspace_id=workspace_a,
                    analysis_id=analysis_a,
                    window_id=window,
                    adapter=analysis.SimulatedObservationAdapter(),
                    worker_id="stale",
                )
            assert refused.value.code == "source_revoked"
            assert not await analysis.record_checkpoint(
                connection,
                workspace_id=workspace_a,
                analysis_id=analysis_a,
                window_id=window,
                attempt=77,
                stage="started",
                status="started",
            )

        calls = {"n": 0}
        original = retention.remove_bytes

        def flaky(settings_arg: Any, locator: str) -> int:
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError("disk busy")
            return original(settings_arg, locator)

        monkeypatch.setattr(retention, "remove_bytes", flaky)
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            first = await retention.run_purge(connection, settings, page_size=1, max_tasks=5)
        assert first.failed == 1 and calls["n"] == 1
        failed_job = job_row(tenant_db, asset_a)
        assert failed_job["state"] == "failed" and failed_job["attempts"] == 1
        assert failed_job["detail"]["error"] == "OSError"
        assert count(tenant_db, "analyses", "workspace_id = %s AND asset_id = %s", (workspace_a, asset_a)) == 0

        with psycopg.connect(tenant_db, autocommit=True) as connection:
            connection.execute(
                "UPDATE app.purge_jobs SET next_attempt_at = now() - interval '1 second' WHERE asset_id = %s",
                (asset_a,),
            )
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            second = await retention.run_purge(connection, settings)
        assert second.completed == 1 and calls["n"] == 2
        retried = job_row(tenant_db, asset_a)
        assert retried["state"] == "done" and retried["attempts"] == 2

        # The other workspace keeps its rows and stays readable.
        assert count(tenant_db, "analyses", "workspace_id = %s AND asset_id = %s", (workspace_b, asset_b)) == 1
        assert count(tenant_db, "segments", "workspace_id = %s AND analysis_id = %s", (workspace_b, analysis_b)) == 1
        still = await api.get(f"/api/v1/workspaces/{workspace_b}/analyses/{analysis_b}", headers=bearer(token_b))
        assert still.status_code == 200



async def test_delayed_cleanup_is_superseded_by_a_newer_generation(
    api_factory: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    async with api_factory() as api:
        settings = api._transport.app.state.settings
        context = await prepare(api, tenant_db, signing_key, seconds=65.0)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        asset_id, token = context["asset_id"], str(context["owner_token"])
        await run_pipeline(tenant_db, context)
        insert_segment(tenant_db, workspace_id, analysis_id, asset_id)
        base = f"/api/v1/workspaces/{workspace_id}"
        assert (await api.delete(f"{base}/assets/{asset_id}", headers=bearer(token))).status_code == 200
        # A delayed task queued for an earlier generation must not touch the current one.
        with psycopg.connect(tenant_db, autocommit=True) as connection:
            connection.execute(
                "UPDATE app.purge_jobs SET generation = 0 WHERE asset_id = %s", (asset_id,)
            )
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            report = await retention.run_purge(connection, settings, page_size=1, max_tasks=5)
        assert report.superseded == 1 and report.completed == 0
        job = job_row(tenant_db, asset_id)
        assert job["state"] == "superseded" and job["detail"]["superseded_by_generation"] == 1
        assert count(tenant_db, "analyses", "workspace_id = %s AND asset_id = %s", (workspace_id, asset_id)) == 1

