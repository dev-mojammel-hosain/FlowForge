"""Synthetic review fixture for the B16 browser proof.

Seeds one verified asset, one analysis, planned windows and four ordered
segments (a narration claim at 00:41, a correction at 01:53, and a duplicated
OCR line) into the proof account's personal workspace. Deterministic ids make a
re-run idempotent; the proof driver purges the synthetic account afterwards,
which cascades through the workspace. No secret, credential or real media is
written. Prints one JSON line with the workspace and analysis identifiers.
"""
from __future__ import annotations

import json
import sys
import uuid

import psycopg

DSN = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"
EMAIL = sys.argv[1]
SHA = "a" * 64
OVER = "Notify finance when the invoice is over $1,000"
OR_MORE = "Correction: trigger when the amount is $1,000 or more"
TOTAL = "Invoice INV-042 entered total 1,250.00 USD"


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
        asset_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b16-proof/{workspace_id}/asset")
        analysis_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b16-proof/{workspace_id}/analysis")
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
            VALUES (%s, %s, %s, %s, 1, 1, 'observation', %s, 185000, 1,
                    '["What does the invoice total need to trigger?"]'::jsonb, 'partial', '{}'::jsonb)
            ON CONFLICT (id) DO NOTHING
            """,
            (analysis_id, workspace_id, asset_id, user_id, SHA),
        )
        windows = (
            (0, 0, 60000, "succeeded", 60000),
            (1, 60000, 120000, "succeeded", 60000),
            (2, 120000, 180000, "pending", 0),
            (3, 180000, 185000, "pending", 0),
        )
        for index, start, end, status, covered in windows:
            connection.execute(
                """
                INSERT INTO app.analysis_windows
                  (workspace_id, analysis_id, window_index, core_start_ms, core_end_ms,
                   context_start_ms, context_end_ms, input_digest, status, coverage_observed_ms)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (analysis_id, window_index) DO NOTHING
                """,
                (workspace_id, analysis_id, index, start, end, start, end, SHA, status, covered),
            )
        segments = (
            ("text", "ocr", "ocr", "text", 0, 900, TOTAL),
            ("text", "ocr", "ocr", "text", 950, 1900, TOTAL),
            ("speech", "narration", "transcription", "speech", 41000, 42200, OVER),
            ("speech", "narration", "transcription", "speech", 113000, 114400, OR_MORE),
        )
        counters: dict[str, int] = {}
        for track, modality, task, evidence_type, start, end, text in segments:
            position = counters.get(track, 0)
            counters[track] = position + 1
            segment_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/b16-proof/{analysis_id}/{track}/{position}")
            connection.execute(
                """
                INSERT INTO app.segments
                  (id, workspace_id, analysis_id, asset_id, asset_generation, segment_index,
                   track, modality, task, evidence_type, core_start_ms, core_end_ms,
                   abs_start_ms, abs_end_ms, frame_ref, masked_text)
                VALUES (%s, %s, %s, %s, 1, %s, %s, %s, %s, %s, 0, 60000, %s, %s, NULL, %s)
                ON CONFLICT (analysis_id, track, segment_index) DO NOTHING
                """,
                (
                    segment_id,
                    workspace_id,
                    analysis_id,
                    asset_id,
                    position,
                    track,
                    modality,
                    task,
                    evidence_type,
                    start,
                    end,
                    text,
                ),
            )
    print(json.dumps({"analysis_id": str(analysis_id), "workspace_id": str(workspace_id)}))


if __name__ == "__main__":
    main()
