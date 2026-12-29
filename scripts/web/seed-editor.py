"""Synthetic editor fixture for the B17 browser proof.

Seeds one invoice-intake flow with the repository's compiled-grammar fixture,
three allowed simulation targets and an evidence link on the comparison step
that points at real stored segments and a recorded answer from the same
workspace. A repeated run replaces the flow (which cascades its draft and
scenarios) and keeps the evidence rows idempotent. No secret, credential or real
media is written. Prints one JSON line with the flow and workspace identifiers.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import psycopg

ROOT = Path(__file__).resolve().parent.parent.parent
DSN = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
EMAIL = sys.argv[1]
SHA = "b" * 64
FLOW_NAME = "Invoice intake (editor)"
OVER = "Notify finance when the invoice is over $1,000"
OR_MORE = "Correction: trigger when the amount is $1,000 or more"

GRAPH = json.loads((ROOT / "services" / "api" / "tests" / "fixtures" / "ir" / "invoice.json").read_text(encoding="utf-8"))
GRAPH["policy"]["allowed_targets"] = ["ledger", "finance", "ops"]


def main() -> None:
    with psycopg.connect(DSN, autocommit=True) as connection:
        row = connection.execute("SELECT id FROM auth.users WHERE email = %s", (EMAIL,)).fetchone()
        if row is None:
            raise SystemExit("proof account not found")
        user_id = row[0]
        workspace = connection.execute(
            "SELECT id FROM app.workspaces WHERE owner_user_id = %s ORDER BY created_at LIMIT 1",
            (user_id,),
        ).fetchone()
        if workspace is None:
            raise SystemExit("proof account has no personal workspace yet")
        workspace_id = workspace[0]
        connection.execute(
            "INSERT INTO app.volumes (id, physical_device) VALUES ('local', 'proof') ON CONFLICT (id) DO NOTHING"
        )
        connection.execute(
            "INSERT INTO app.storage_usage (volume, usable_bytes) VALUES ('local', 1073741824) ON CONFLICT (volume) DO NOTHING"
        )
        asset_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b17-proof/{workspace_id}/asset")
        analysis_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b17-proof/{workspace_id}/analysis")
        question_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b17-proof/{workspace_id}/question")
        answer_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b17-proof/{workspace_id}/answer")
        flow_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b17-proof/{workspace_id}/flow")
        connection.execute(
            """
            INSERT INTO app.assets
              (id, workspace_id, created_by, declared_bytes, verified_bytes, sha256, state, volume, locator)
            VALUES (%s, %s, %s, 4096, 4096, %s, 'verified', 'local', %s)
            ON CONFLICT (id) DO NOTHING
            """,
            (asset_id, workspace_id, user_id, SHA, f"proof/{asset_id}"),
        )
        connection.execute(
            """
            INSERT INTO app.analyses
              (id, workspace_id, asset_id, created_by, asset_generation, revision, stage,
               source_sha256, duration_ms, consent_revision, questions, state, progress)
            VALUES (%s, %s, %s, %s, 1, 1, 'observation', %s, 185000, 1, '[]'::jsonb, 'partial', '{}'::jsonb)
            ON CONFLICT (id) DO NOTHING
            """,
            (analysis_id, workspace_id, asset_id, user_id, SHA),
        )
        for index, (start, end) in enumerate(((0, 60000), (60000, 120000), (120000, 185000))):
            connection.execute(
                """
                INSERT INTO app.analysis_windows
                  (workspace_id, analysis_id, window_index, core_start_ms, core_end_ms,
                   context_start_ms, context_end_ms, input_digest, status, coverage_observed_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'succeeded', %s)
                ON CONFLICT (analysis_id, window_index) DO NOTHING
                """,
                (workspace_id, analysis_id, index, start, end, start, end, SHA, end - start),
            )
        segment_ids: list[str] = []
        for position, start, end, text in ((0, 41000, 42200, OVER), (1, 113000, 114400, OR_MORE)):
            segment_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b17-proof/{analysis_id}/speech/{position}")
            segment_ids.append(str(segment_id))
            connection.execute(
                """
                INSERT INTO app.segments
                  (id, workspace_id, analysis_id, asset_id, asset_generation, segment_index,
                   track, modality, task, evidence_type, core_start_ms, core_end_ms,
                   abs_start_ms, abs_end_ms, frame_ref, masked_text)
                VALUES (%s, %s, %s, %s, 1, %s, 'speech', 'narration', 'transcription', 'speech',
                        0, 60000, %s, %s, NULL, %s)
                ON CONFLICT (analysis_id, track, segment_index) DO NOTHING
                """,
                (segment_id, workspace_id, analysis_id, asset_id, position, start, end, text),
            )
        citations = [
            {
                "segment_id": segment_ids[0],
                "abs_start_ms": 41000,
                "abs_end_ms": 42200,
                "track": "speech",
                "modality": "narration",
                "provenance": "transcription",
                "text": OVER,
                "operator": "gt",
                "status": "available",
            },
            {
                "segment_id": segment_ids[1],
                "abs_start_ms": 113000,
                "abs_end_ms": 114400,
                "track": "speech",
                "modality": "narration",
                "provenance": "transcription",
                "text": OR_MORE,
                "operator": "gte",
                "status": "available",
            },
        ]
        connection.execute(
            """
            INSERT INTO app.questions
              (id, workspace_id, analysis_id, field_path, reason, prompt, candidates, citations,
               evidence_digest, state, revision, resolved_operator, resolved_value, resolved_currency,
               resolved_by, resolved_at)
            VALUES (%s, %s, %s, 'bill.amount_minor', 'operator_conflict',
                    'Should $1,000 trigger a notification?', %s::jsonb, %s::jsonb, %s, 'answered', 1,
                    'gte', '{"threshold_minor": 100000}'::jsonb, 'USD', %s, now())
            ON CONFLICT (id) DO NOTHING
            """,
            (
                question_id,
                workspace_id,
                analysis_id,
                json.dumps(
                    [{"key": "gt", "label": "Over $1,000"}, {"key": "gte", "label": "$1,000 or more"}]
                ),
                json.dumps(citations),
                "c" * 64,
                user_id,
            ),
        )
        connection.execute(
            """
            INSERT INTO app.answers
              (id, workspace_id, analysis_id, question_id, revision, selected, value, currency,
               evidence_ids, author_user_id)
            VALUES (%s, %s, %s, %s, 1, 'gte', '{"threshold_minor": 100000}'::jsonb, 'USD', %s::jsonb, %s)
            ON CONFLICT (question_id, revision) DO NOTHING
            """,
            (answer_id, workspace_id, analysis_id, question_id, json.dumps(segment_ids), user_id),
        )
        layout = {
            "positions": {
                "source": {"x": 0, "y": 0},
                "bill": {"x": 240, "y": 0},
                "row": {"x": 480, "y": 0},
                "large": {"x": 720, "y": 0},
                "message": {"x": 960, "y": 0},
                "end": {"x": 1200, "y": 0},
            },
            "evidence": {
                "large": [
                    {
                        "kind": "answer",
                        "label": "Confirmed rule from the evidence review",
                        "text": "$1,000 or more \u00b7 confirmed",
                        "operator": "gte",
                        "threshold_minor": 100000,
                        "timecodes": ["00:41", "01:53"],
                        "segments": segment_ids,
                        "answer_id": str(answer_id),
                    },
                    {
                        "kind": "citation",
                        "label": "Stored narration at 01:53",
                        "text": OR_MORE,
                        "timecodes": ["01:53"],
                        "segments": [segment_ids[1]],
                    },
                ]
            },
        }
        connection.execute(
            "DELETE FROM app.flows WHERE workspace_id = %s AND name = %s", (workspace_id, FLOW_NAME)
        )
        connection.execute(
            """
            INSERT INTO app.flows (id, workspace_id, name, tags, source_kind, created_by)
            VALUES (%s, %s, %s, %s, 'manual', %s)
            """,
            (flow_id, workspace_id, FLOW_NAME, ["synthetic", "editor"], user_id),
        )
        connection.execute(
            """
            INSERT INTO app.drafts (workspace_id, flow_id, graph, layout, updated_by)
            VALUES (%s, %s, %s::jsonb, %s::jsonb, %s)
            """,
            (workspace_id, flow_id, json.dumps(GRAPH), json.dumps(layout), user_id),
        )
    print(json.dumps({"flow_id": str(flow_id), "workspace_id": str(workspace_id), "draft_revision": 1}))


if __name__ == "__main__":
    main()
