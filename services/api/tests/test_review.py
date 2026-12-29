"""Evidence review, clarification and regeneration (B16).

F-016 links visible observations and claims to their exact source intervals and
shows an expired citation rather than stale evidence. F-020 asks one targeted
question only when two claims about the same threshold compete, persists the
answer with its author, evidence and revision, and regenerates the boundary rows
from the confirmed operator. F-087 merges adjacent identical observations,
keeps opposing claims, reports uncovered intervals with exact times and blocks
approval while a gap or an open question remains. Synthetic fixtures only; the
local model is not involved.
"""
from __future__ import annotations

import uuid
from typing import Any

import psycopg
from cryptography.hazmat.primitives.asymmetric import ec

from app import review as review_module

from .conftest import mint_access_token, seed_workspace
from .test_analysis import prepare
from .test_proposals import api_client, proposal_api  # noqa: F401 - pytest fixtures
from .test_sources import bearer

OVER = "Notify finance when the invoice is over $1,000"
OR_MORE = "Correction: trigger when the amount is $1,000 or more"
TOTAL = "Invoice INV-042 entered total 1,250.00 USD"


async def seed_text(
    dsn: str, workspace_id: uuid.UUID, analysis_id: uuid.UUID, rows: list[dict[str, Any]]
) -> list[str]:
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        row = await (
            await connection.execute(
                "SELECT asset_id, asset_generation FROM app.analyses WHERE id = %s", (analysis_id,)
            )
        ).fetchone()
        asset_id, generation = row
        ids: list[str] = []
        for index, item in enumerate(rows):
            segment_id = uuid.uuid5(uuid.NAMESPACE_URL, f"b16/{analysis_id}/{index}")
            await connection.execute(
                """
                INSERT INTO app.segments
                  (id, workspace_id, analysis_id, asset_id, asset_generation, segment_index,
                   track, modality, task, evidence_type, core_start_ms, core_end_ms,
                   abs_start_ms, abs_end_ms, frame_ref, masked_text)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, 60000, %s, %s, NULL, %s)
                ON CONFLICT (analysis_id, track, segment_index) DO NOTHING
                """,
                (
                    segment_id,
                    workspace_id,
                    analysis_id,
                    asset_id,
                    generation,
                    index,
                    item.get("track", "text"),
                    item.get("modality", "ocr"),
                    item.get("task", "ocr"),
                    item.get("evidence_type", "text"),
                    int(item["start_ms"]),
                    int(item["end_ms"]),
                    str(item["text"]),
                ),
            )
            ids.append(str(segment_id))
        return ids


async def seed_windows(dsn: str, workspace_id: uuid.UUID, analysis_id: uuid.UUID) -> None:
    """Mark the planned windows: the first observed 60s, the second failed."""
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        await connection.execute(
            """
            UPDATE app.analysis_windows
               SET status = 'succeeded', coverage_observed_ms = core_end_ms - core_start_ms
             WHERE workspace_id = %s AND analysis_id = %s AND window_index = 0
            """,
            (workspace_id, analysis_id),
        )
        await connection.execute(
            """
            UPDATE app.analysis_windows
               SET status = 'failed', coverage_observed_ms = 0
             WHERE workspace_id = %s AND analysis_id = %s AND window_index = 1
            """,
            (workspace_id, analysis_id),
        )


async def seed_draft_proposal(dsn: str, workspace_id: uuid.UUID, analysis_id: uuid.UUID) -> uuid.UUID:
    proposal_id = uuid.uuid4()
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        await connection.execute(
            """
            INSERT INTO app.proposals
              (id, workspace_id, analysis_id, capability_app, revision, state, payload, issues,
               evidence_links, attempts, provider, created_by)
            SELECT %s, %s, %s, 'invoice-intake',
                   coalesce((SELECT max(revision) FROM app.proposals WHERE analysis_id = %s), 0) + 1,
                   'draft', '{}'::jsonb, '[]'::jsonb, '[]'::jsonb, 1, 'fixture', owner_user_id
            FROM app.workspaces WHERE id = %s
            """,
            (proposal_id, workspace_id, analysis_id, analysis_id, workspace_id),
        )
    return proposal_id


async def expire_source(dsn: str, analysis_id: uuid.UUID) -> None:
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        await connection.execute(
            """
            UPDATE app.assets SET deletion_deadline = now() - interval '1 minute'
            WHERE id = (SELECT asset_id FROM app.analyses WHERE id = %s)
            """,
            (analysis_id,),
        )


def path(context: dict[str, Any]) -> str:
    return f"/api/v1/workspaces/{context['workspace_id']}/analyses/{context['analysis_id']}"


def test_boundary_rows_change_only_equality() -> None:
    inclusive = review_module.boundary_tests(100000, "gte")
    strict = review_module.boundary_tests(100000, "gt")
    assert [row["amount_display"] for row in inclusive] == ["999.99", "1,000.00", "1,000.01"]
    assert [row["triggers"] for row in inclusive] == [False, True, True]
    assert [row["triggers"] for row in strict] == [False, False, True]
    assert inclusive[0] == strict[0] and inclusive[2] == strict[2]
    assert inclusive[1] != strict[1]


def test_uncovered_intervals_include_the_tail() -> None:
    assert review_module.uncovered_intervals(10000, []) == [
        {"window_index": None, "start_ms": 0, "end_ms": 10000, "reason": "missing_final_coverage"}
    ]
    tail = review_module.uncovered_intervals(
        185000, [{"window_index": 0, "core_start_ms": 0, "core_end_ms": 60000, "status": "succeeded"}]
    )
    assert tail == [
        {"window_index": None, "start_ms": 60000, "end_ms": 185000, "reason": "missing_final_coverage"}
    ]
    merged = review_module.merge_observations(
        [
            {"segment_id": "a", "segment_index": 0, "track": "text", "modality": "ocr", "text": "Total 1,250.00", "abs_start_ms": 0, "abs_end_ms": 900},
            {"segment_id": "b", "segment_index": 1, "track": "text", "modality": "ocr", "text": "total  1,250.00", "abs_start_ms": 950, "abs_end_ms": 1900},
            {"segment_id": "c", "segment_index": 2, "track": "text", "modality": "ocr", "text": "$1,000 or more", "abs_start_ms": 2000, "abs_end_ms": 2600},
        ]
    )
    assert len(merged) == 2
    assert merged[0]["merged_count"] == 2
    assert merged[0]["abs_start_ms"] == 0 and merged[0]["abs_end_ms"] == 1900
    assert merged[0]["segment_ids"] == ["a", "b"]
    assert merged[1]["text"] == "$1,000 or more"


async def test_f016_seek_citation(
    proposal_api: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    _settings, app, _transport = proposal_api
    async with api_client(app) as api:
        context = await prepare(api, tenant_db, signing_key)
        ids = await seed_text(
            tenant_db,
            context["workspace_id"],
            context["analysis_id"],
            [
                {"start_ms": 41000, "end_ms": 42200, "text": OVER, "modality": "narration", "task": "transcription", "evidence_type": "speech"},
                {"start_ms": 113000, "end_ms": 114400, "text": OR_MORE, "modality": "narration", "task": "transcription", "evidence_type": "speech"},
                {"start_ms": 0, "end_ms": 900, "text": TOTAL, "modality": "ocr", "task": "ocr", "evidence_type": "text"},
            ],
        )
        response = await api.get(path(context) + "/review", headers=bearer(context["owner_token"]))
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["source_available"] is True
        question = body["questions"][0]
        assert [item["abs_start_ms"] for item in question["citations"]] == [41000, 113000]
        assert [item["abs_end_ms"] for item in question["citations"]] == [42200, 114400]
        assert [item["modality"] for item in question["citations"]] == ["narration", "narration"]
        assert [item["provenance"] for item in question["citations"]] == ["speech", "speech"]
        assert [item["status"] for item in question["citations"]] == ["available", "available"]
        assert question["citations"][0]["segment_id"] == ids[0]
        total = [row for row in body["observations"] if row["text"] == TOTAL]
        assert len(total) == 1 and total[0]["abs_start_ms"] == 0 and total[0]["abs_end_ms"] == 900
        assert total[0]["segment_ids"] == [ids[2]]
        assert body["approval_blocked"] is True
        assert "question_open" in body["blockers"]

        await expire_source(tenant_db, context["analysis_id"])
        expired = await api.get(path(context) + "/review", headers=bearer(context["owner_token"]))
        assert expired.status_code == 200, expired.text
        stale = expired.json()
        assert stale["source_available"] is False
        assert [item["status"] for item in stale["questions"][0]["citations"]] == ["expired", "expired"]
        assert all(row["available"] is False for row in stale["observations"])
        assert "evidence_expired" in stale["blockers"]

        other = await prepare(api, tenant_db, signing_key)
        await seed_text(
            tenant_db,
            other["workspace_id"],
            other["analysis_id"],
            [{"start_ms": 5000, "end_ms": 6000, "text": "Run unknown.operation@99 when over $500"}],
        )
        unknown = await api.get(path(other) + "/review", headers=bearer(other["owner_token"]))
        assert unknown.status_code == 200, unknown.text
        assert unknown.json()["questions"] == []


async def test_review_read_authorization(
    proposal_api: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    _settings, app, _transport = proposal_api
    async with api_client(app) as api:
        context = await prepare(api, tenant_db, signing_key)
        await seed_text(
            tenant_db,
            context["workspace_id"],
            context["analysis_id"],
            [
                {"start_ms": 41000, "end_ms": 42200, "text": OVER},
                {"start_ms": 113000, "end_ms": 114400, "text": OR_MORE},
            ],
        )
        anonymous = await api.get(path(context) + "/review")
        assert anonymous.status_code == 401
        viewer = await api.get(path(context) + "/review", headers=bearer(context["viewer_token"]))
        assert viewer.status_code == 200, viewer.text
        assert len(viewer.json()["questions"]) == 1

        stranger_id = uuid.uuid4()
        stranger_owner = uuid.uuid4()
        seed_workspace(tenant_db, workspace_id=stranger_id, owner_id=stranger_owner, name="Stranger")
        stranger_token = mint_access_token(signing_key, user_id=stranger_owner)
        assert (await api.post("/api/v1/session/open", headers=bearer(stranger_token))).status_code == 200
        foreign = await api.get(
            f"/api/v1/workspaces/{context['workspace_id']}/analyses/{context['analysis_id']}/review",
            headers=bearer(stranger_token),
        )
        assert foreign.status_code == 404
        question = viewer.json()["questions"][0]
        foreign_answer = await api.post(
            f"/api/v1/workspaces/{context['workspace_id']}/analyses/{context['analysis_id']}/answers",
            json={"question_id": question["question_id"], "question_revision": question["revision"], "choice": "gte"},
            headers=bearer(stranger_token),
        )
        assert foreign_answer.status_code == 404
        viewer_answer = await api.post(
            f"/api/v1/workspaces/{context['workspace_id']}/analyses/{context['analysis_id']}/answers",
            json={"question_id": question["question_id"], "question_revision": question["revision"], "choice": "gte"},
            headers=bearer(context["viewer_token"]),
        )
        assert viewer_answer.status_code == 403
        assert viewer_answer.json()["error"]["code"] == "insufficient_role"


async def test_f020_confirm_threshold(
    proposal_api: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    _settings, app, _transport = proposal_api
    async with api_client(app) as api:
        context = await prepare(api, tenant_db, signing_key)
        ids = await seed_text(
            tenant_db,
            context["workspace_id"],
            context["analysis_id"],
            [
                {"start_ms": 41000, "end_ms": 42200, "text": OVER, "modality": "narration", "task": "transcription", "evidence_type": "speech"},
                {"start_ms": 113000, "end_ms": 114400, "text": OR_MORE, "modality": "narration", "task": "transcription", "evidence_type": "speech"},
            ],
        )
        draft_id = await seed_draft_proposal(tenant_db, context["workspace_id"], context["analysis_id"])
        headers = bearer(context["owner_token"])
        body = (await api.get(path(context) + "/review", headers=headers)).json()
        question = body["questions"][0]
        assert question["prompt"] == "Should $1,000 trigger a notification?"
        assert [item["key"] for item in question["candidates"]] == ["gt", "gte", "check"]
        assert [item["label"] for item in question["candidates"]] == [
            "More than $1,000",
            "$1,000 or more",
            "I need to check",
        ]
        assert question["answer"] is None and question["state"] == "open"
        assert question["boundary_tests"] == []

        stale = await api.post(
            path(context) + "/answers",
            json={
                "question_id": question["question_id"],
                "question_revision": question["revision"] + 1,
                "choice": "gte",
            },
            headers=headers,
        )
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "revision_conflict"
        invalid = await api.post(
            path(context) + "/answers",
            json={
                "question_id": question["question_id"],
                "question_revision": question["revision"],
                "choice": "eq",
            },
            headers=headers,
        )
        assert invalid.status_code == 422

        answered = await api.post(
            path(context) + "/answers",
            json={
                "question_id": question["question_id"],
                "question_revision": question["revision"],
                "choice": "gte",
                "evidence_ids": ids,
                "feedback": "The 01:53 correction replaced the earlier wording.",
            },
            headers=headers,
        )
        assert answered.status_code == 201, answered.text
        result = answered.json()
        assert result["state"] == "answered"
        assert result["operator"] == "gte" and result["threshold_minor"] == 100000
        assert [row["triggers"] for row in result["boundary_tests"]] == [False, True, True]
        assert result["invalidated_proposals"] == 1
        assert result["evidence_ids"] == ids

        after = (await api.get(path(context) + "/review", headers=headers)).json()
        persisted = after["questions"][0]
        assert persisted["state"] == "answered"
        assert persisted["answer"]["selected"] == "gte"
        assert persisted["answer"]["author_user_id"] == str(context["owner_id"])
        assert persisted["answer"]["evidence_ids"] == ids
        assert persisted["answer"]["revision"] == 1
        assert [row["triggers"] for row in persisted["boundary_tests"]] == [False, True, True]
        assert "question_open" not in after["blockers"]
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            state_row = await (
                await connection.execute("SELECT state FROM app.proposals WHERE id = %s", (draft_id,))
            ).fetchone()
        assert state_row[0] == "needs_manual"

        strict = await api.post(
            path(context) + "/answers",
            json={
                "question_id": question["question_id"],
                "question_revision": question["revision"],
                "choice": "gt",
                "evidence_ids": [ids[1]],
            },
            headers=headers,
        )
        assert strict.status_code == 201, strict.text
        strict_result = strict.json()
        assert strict_result["revision"] == 2
        assert [row["triggers"] for row in strict_result["boundary_tests"]] == [False, False, True]
        assert [row["amount_display"] for row in strict_result["boundary_tests"]] == [
            "999.99",
            "1,000.00",
            "1,000.01",
        ]

        skipped = await api.post(
            path(context) + "/answers",
            json={
                "question_id": question["question_id"],
                "question_revision": question["revision"],
                "choice": "check",
            },
            headers=headers,
        )
        assert skipped.status_code == 201, skipped.text
        assert skipped.json()["state"] == "blocked"
        assert skipped.json()["boundary_tests"] == []
        blocked = (await api.get(path(context) + "/review", headers=headers)).json()
        assert blocked["approval_blocked"] is True
        assert "answer_skipped" in blocked["blockers"]
        async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
            rows = await (
                await connection.execute(
                    "SELECT revision, supersedes FROM app.answers WHERE question_id = %s ORDER BY revision",
                    (question["question_id"],),
                )
            ).fetchall()
            feedback = await (
                await connection.execute(
                    "SELECT count(*) FROM app.feedback WHERE analysis_id = %s", (context["analysis_id"],)
                )
            ).fetchone()
        assert [int(row[0]) for row in rows] == [1, 2, 3]
        assert rows[0][1] is None
        assert str(rows[1][1]) == result["answer_id"]
        assert str(rows[2][1]) == strict_result["answer_id"]
        assert int(feedback[0]) == 1


async def test_f087_merge_conflict(
    proposal_api: Any, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    _settings, app, _transport = proposal_api
    async with api_client(app) as api:
        context = await prepare(api, tenant_db, signing_key)
        workspace_id, analysis_id = context["workspace_id"], context["analysis_id"]
        headers = bearer(context["owner_token"])
        await seed_text(
            tenant_db,
            workspace_id,
            analysis_id,
            [
                {"start_ms": 41000, "end_ms": 42200, "text": OVER, "modality": "narration", "task": "transcription", "evidence_type": "speech"},
                {"start_ms": 0, "end_ms": 900, "text": TOTAL},
                {"start_ms": 950, "end_ms": 1900, "text": TOTAL},
            ],
        )
        await seed_windows(tenant_db, workspace_id, analysis_id)

        first = (await api.get(path(context) + "/review", headers=headers)).json()
        assert first["questions"] == []
        merged = [row for row in first["observations"] if row["text"] == TOTAL]
        assert len(merged) == 1
        assert merged[0]["merged_count"] == 2
        assert merged[0]["abs_start_ms"] == 0 and merged[0]["abs_end_ms"] == 1900
        assert len(merged[0]["segment_ids"]) == 2
        assert first["conflicts"] == []
        reasons = sorted((gap["start_ms"], gap["end_ms"], gap["reason"]) for gap in first["gaps"])
        assert (60000, 120000, "failed") in reasons
        assert (120000, 180000, "pending") in reasons
        assert (180000, 185000, "pending") in reasons
        assert first["approval_blocked"] is True
        assert "coverage_gap" in first["blockers"]

        await seed_text(
            tenant_db,
            workspace_id,
            analysis_id,
            [
                {"start_ms": 41000, "end_ms": 42200, "text": OVER, "modality": "narration", "task": "transcription", "evidence_type": "speech"},
                {"start_ms": 0, "end_ms": 900, "text": TOTAL},
                {"start_ms": 950, "end_ms": 1900, "text": TOTAL},
                {"start_ms": 113000, "end_ms": 114400, "text": OR_MORE, "modality": "narration", "task": "transcription", "evidence_type": "speech"},
            ],
        )
        corrected = (await api.get(path(context) + "/review", headers=headers)).json()
        assert len(corrected["questions"]) == 1
        question = corrected["questions"][0]
        assert question["prompt"] == "Should $1,000 trigger a notification?"
        assert [item["text"] for item in question["citations"]] == [OVER, OR_MORE]
        assert [item["abs_start_ms"] for item in question["citations"]] == [41000, 113000]
        assert len(corrected["conflicts"]) == 1
        assert corrected["conflicts"][0]["operators"] == ["gt", "gte"]
        assert len(corrected["conflicts"][0]["citations"]) == 2
        assert corrected["approval_blocked"] is True
        assert sorted(corrected["blockers"]) == ["coverage_gap", "question_open"]

        answered = await api.post(
            path(context) + "/answers",
            json={
                "question_id": question["question_id"],
                "question_revision": question["revision"],
                "choice": "gte",
            },
            headers=headers,
        )
        assert answered.status_code == 201, answered.text
        resolved = (await api.get(path(context) + "/review", headers=headers)).json()
        assert resolved["questions"][0]["state"] == "answered"
        assert resolved["approval_blocked"] is True
        assert resolved["blockers"] == ["coverage_gap"]
        assert all(gap["reason"] != "succeeded" for gap in resolved["gaps"])

