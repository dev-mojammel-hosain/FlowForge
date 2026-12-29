"""Evidence review, clarification and regeneration (B16).

This module turns stored observations into an ordered, permission-checked
evidence view and one explicit comparison question when two statements about the
same threshold compete. Deterministic parsing decides what a statement says; a
single observed amount is evidence, never a policy, so a question exists only
when competing operators disagree on the same amount. Answers are append-only
revisions written by an authorised builder, superseded by reference, and the
boundary tests are regenerated from the confirmed operator: strict greater-than
changes only the equality row. No confidence percentage is ever invented.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Mapping

from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from . import accounts, media

BUILDER_ROLES = frozenset({"owner", "admin", "builder"})
MAX_SEGMENTS = 500
MAX_WINDOWS = 500
ADJACENT_MS = 500

MONEY = re.compile(r"\$\s?([0-9][0-9,]*(?:\.[0-9]{1,2})?)")
GT_WORD = re.compile(r"\b(over|above|more than|greater than|exceeds?)\b", re.IGNORECASE)
GTE_WORD = re.compile(r"\b(or more|at least|minimum|and above)\b", re.IGNORECASE)
THRESHOLD_FIELD = "policy.threshold"


def minor_from_text(text: str) -> int | None:
    """Read one dollar amount as integer cents; anything else is not a value."""
    match = MONEY.search(text)
    if match is None:
        return None
    raw = match.group(1).replace(",", "")
    whole, _, fraction = raw.partition(".")
    cents = (fraction + "00")[:2] if fraction else "00"
    try:
        return int(whole) * 100 + int(cents)
    except ValueError:
        return None


def format_amount(minor: int, *, cents: bool = True) -> str:
    sign = "-" if minor < 0 else ""
    value = abs(minor)
    whole, rest = divmod(value, 100)
    if cents:
        return f"{sign}{whole:,}.{rest:02d}"
    return f"{sign}{whole:,}" if rest == 0 else f"{sign}{whole:,}.{rest:02d}"


def claim_of(segment: Mapping[str, Any]) -> dict[str, Any] | None:
    """A threshold claim needs both an amount and a comparison word."""
    text = str(segment.get("text") or "")
    amount = minor_from_text(text)
    if amount is None:
        return None
    if GTE_WORD.search(text) is not None:
        operator = "gte"
    elif GT_WORD.search(text) is not None:
        operator = "gt"
    else:
        return None
    return {
        "segment_id": str(segment["segment_id"]),
        "abs_start_ms": int(segment["abs_start_ms"]),
        "abs_end_ms": int(segment["abs_end_ms"]),
        "track": str(segment["track"]),
        "modality": str(segment["modality"]),
        "provenance": str(segment.get("evidence_type") or segment["modality"]),
        "text": text,
        "operator": operator,
        "amount_minor": amount,
        "available": bool(segment.get("available", True)),
        "citations": 1,
    }


def candidates_for(amount_minor: int) -> list[dict[str, str]]:
    shown_bare = format_amount(amount_minor, cents=False)
    return [
        {"key": "gt", "label": f"More than ${shown_bare}"},
        {"key": "gte", "label": f"${shown_bare} or more"},
        {"key": "check", "label": "I need to check"},
    ]


def boundary_tests(threshold_minor: int, operator: str, currency: str = "USD") -> list[dict[str, Any]]:
    """Below, at and above the threshold. Only equality depends on the operator."""
    rows: list[dict[str, Any]] = []
    for delta, position in ((-1, "below"), (0, "at"), (1, "above")):
        amount = threshold_minor + delta
        if operator == "gte":
            triggers = amount >= threshold_minor
        elif operator == "gt":
            triggers = amount > threshold_minor
        else:
            triggers = False
        rows.append(
            {
                "position": position,
                "amount_minor": amount,
                "amount_display": format_amount(amount),
                "currency": currency,
                "triggers": triggers,
            }
        )
    return rows


def derive_questions(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One question per amount only when the stored operators disagree."""
    claims = [claim for segment in segments if (claim := claim_of(segment)) is not None]
    grouped: dict[int, list[dict[str, Any]]] = {}
    for claim in claims:
        grouped.setdefault(int(claim["amount_minor"]), []).append(claim)
    questions: list[dict[str, Any]] = []
    for amount, group in sorted(grouped.items()):
        operators = {str(item["operator"]) for item in group}
        if len(operators) < 2:
            continue
        ordered = sorted(group, key=lambda item: (item["abs_start_ms"], item["segment_id"]))
        citations = [
            {
                "segment_id": item["segment_id"],
                "abs_start_ms": item["abs_start_ms"],
                "abs_end_ms": item["abs_end_ms"],
                "track": item["track"],
                "modality": item["modality"],
                "provenance": item["provenance"],
                "text": item["text"],
                "operator": item["operator"],
                "status": "available" if item["available"] else "expired",
            }
            for item in ordered
        ]
        digest = hashlib.sha256(
            json.dumps(
                [[item["segment_id"], item["abs_start_ms"], item["abs_end_ms"], item["operator"], item["status"]]
                 for item in citations],
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        shown = format_amount(amount, cents=False)
        questions.append(
            {
                "field_path": THRESHOLD_FIELD,
                "reason": "conflicting_evidence",
                "prompt": f"Should ${shown} trigger a notification?",
                "candidates": candidates_for(amount),
                "citations": citations,
                "evidence_digest": digest,
                "amount_minor": amount,
                "currency": "USD",
            }
        )
    return questions


def merge_observations(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge adjacent identical observations; keep contradictory text separate."""
    def normalize(text: str) -> str:
        return " ".join(str(text or "").split()).casefold()

    ordered = sorted(
        segments,
        key=lambda s: (str(s["track"]), int(s["abs_start_ms"]), int(s["abs_end_ms"]), int(s["segment_index"])),
    )
    merged: list[dict[str, Any]] = []
    for segment in ordered:
        key = normalize(str(segment.get("text") or ""))
        last = merged[-1] if merged else None
        if (
            last is not None
            and key != ""
            and last["_key"] == key
            and last["track"] == segment["track"]
            and int(segment["abs_start_ms"]) <= int(last["abs_end_ms"]) + ADJACENT_MS
        ):
            last["abs_end_ms"] = max(int(last["abs_end_ms"]), int(segment["abs_end_ms"]))
            last["segment_ids"].append(str(segment["segment_id"]))
            last["merged_count"] += 1
            continue
        merged.append(
            {
                "_key": key,
                "track": str(segment["track"]),
                "modality": str(segment["modality"]),
                "provenance": str(segment.get("evidence_type") or segment["modality"]),
                "abs_start_ms": int(segment["abs_start_ms"]),
                "abs_end_ms": int(segment["abs_end_ms"]),
                "text": str(segment.get("text") or ""),
                "segment_ids": [str(segment["segment_id"])],
                "merged_count": 1,
                "available": bool(segment.get("available", True)),
            }
        )
    for item in merged:
        item.pop("_key", None)
    return merged


def contradictions(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep every opposing claim; never collapse two operators into one value."""
    grouped: dict[int, list[dict[str, Any]]] = {}
    for claim in claims:
        grouped.setdefault(int(claim["amount_minor"]), []).append(claim)
    conflicts: list[dict[str, Any]] = []
    for amount, group in sorted(grouped.items()):
        operators = sorted({str(item["operator"]) for item in group})
        if len(operators) > 1:
            conflicts.append(
                {
                    "amount_minor": amount,
                    "operators": operators,
                    "citations": sorted(item["segment_id"] for item in group),
                }
            )
    return conflicts


def uncovered_intervals(duration_ms: int, windows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Intervals where no succeeded window observed the source, including the tail."""
    gaps: list[dict[str, Any]] = []
    for window in windows:
        if str(window["status"]) != "succeeded":
            gaps.append(
                {
                    "window_index": int(window["window_index"]),
                    "start_ms": int(window["core_start_ms"]),
                    "end_ms": int(window["core_end_ms"]),
                    "reason": str(window["status"]),
                }
            )
    covered_end = max((int(window["core_end_ms"]) for window in windows), default=0)
    if windows and covered_end < duration_ms:
        gaps.append(
            {
                "window_index": None,
                "start_ms": covered_end,
                "end_ms": duration_ms,
                "reason": "missing_final_coverage" if covered_end > 0 else "not_observed",
            }
        )
    elif not windows and duration_ms > 0:
        gaps.append(
            {"window_index": None, "start_ms": 0, "end_ms": duration_ms, "reason": "missing_final_coverage"}
        )
    return gaps


@dataclass(frozen=True)
class ReviewState:
    analysis_id: uuid.UUID
    workspace_id: uuid.UUID
    asset_id: uuid.UUID
    asset_generation: int
    state: str
    revision: int
    duration_ms: int
    consent_revision: int
    source_available: bool
    questions: list[dict[str, Any]]
    observations: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    conflicts: list[dict[str, Any]]
    gaps: list[dict[str, Any]]
    expected_ranges: list[dict[str, int]]
    observed_ranges: list[dict[str, int]]
    approval_blocked: bool
    blockers: list[str]


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def _member_role(connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    return await accounts._membership_role(connection, workspace_id, user_id)


async def _sync_questions(
    connection: AsyncConnection,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    consent_revision: int,
    questions: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Materialise derived questions idempotently; new evidence adds a revision."""
    stored: list[dict[str, Any]] = []
    for question in questions:
        existing = await _one(
            connection,
            """SELECT id, revision, state, resolved_operator, resolved_value, resolved_currency
               FROM app.questions
               WHERE analysis_id = %s AND field_path = %s AND evidence_digest = %s""",
            (analysis_id, question["field_path"], question["evidence_digest"]),
        )
        if existing is not None:
            stored.append(
                {
                    **question,
                    "id": existing[0],
                    "revision": int(existing[1]),
                    "state": str(existing[2]),
                    "resolved_operator": existing[3],
                    "resolved_value": existing[4],
                    "resolved_currency": existing[5],
                }
            )
            continue
        revision_row = await _one(
            connection,
            "SELECT coalesce(max(revision), 0) + 1 FROM app.questions WHERE analysis_id = %s AND field_path = %s",
            (analysis_id, question["field_path"]),
        )
        revision = int(revision_row[0]) if revision_row is not None else 1
        question_id = uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"flowforge/question/{analysis_id}/{question['field_path']}/{question['evidence_digest']}",
        )
        await connection.execute(
            """
            UPDATE app.questions SET state = 'superseded', superseded_by = %s
            WHERE analysis_id = %s AND field_path = %s AND superseded_by IS NULL
              AND state IN ('open', 'blocked') AND id <> %s
            """,
            (question_id, analysis_id, question["field_path"], question_id),
        )
        await connection.execute(
            """
            INSERT INTO app.questions
              (id, workspace_id, analysis_id, field_path, reason, prompt, candidates, citations,
               evidence_digest, state, revision, consent_revision)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'open', %s, %s)
            ON CONFLICT (analysis_id, field_path, evidence_digest) DO NOTHING
            """,
            (
                question_id,
                workspace_id,
                analysis_id,
                question["field_path"],
                question["reason"],
                question["prompt"],
                Jsonb(question["candidates"]),
                Jsonb(question["citations"]),
                question["evidence_digest"],
                revision,
                consent_revision,
            ),
        )
        stored.append(
            {
                **question,
                "id": question_id,
                "revision": revision,
                "state": "open",
                "resolved_operator": None,
                "resolved_value": None,
                "resolved_currency": None,
            }
        )
    return stored


async def _latest_answers(
    connection: AsyncConnection,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    question_ids: list[uuid.UUID],
) -> dict[uuid.UUID, dict[str, Any]]:
    if not question_ids:
        return {}
    rows = await _all(
        connection,
        """
        SELECT DISTINCT ON (question_id)
               question_id, id, revision, selected, value, currency, evidence_ids, author_user_id, created_at
        FROM app.answers
        WHERE workspace_id = %s AND analysis_id = %s AND question_id = ANY(%s)
        ORDER BY question_id, revision DESC
        """,
        (workspace_id, analysis_id, question_ids),
    )
    return {
        row[0]: {
            "answer_id": row[1],
            "revision": int(row[2]),
            "selected": str(row[3]),
            "value": row[4],
            "currency": row[5],
            "evidence_ids": list(row[6] or []),
            "author_user_id": row[7],
            "created_at": row[8],
        }
        for row in rows
    }


def _threshold_of(question: dict[str, Any]) -> int:
    resolved = question.get("resolved_value")
    if isinstance(resolved, Mapping) and isinstance(resolved.get("threshold_minor"), int):
        return int(resolved["threshold_minor"])
    return int(question["amount_minor"])


async def review_state(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
) -> ReviewState:
    """Ordered, permission-checked evidence with questions, gaps and blockers."""
    if await _member_role(connection, workspace_id, user_id) is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    row = await _one(
        connection,
        """
        SELECT a.id, a.asset_id, a.asset_generation, a.state, a.revision, a.duration_ms, a.consent_revision,
               (s.id IS NOT NULL) AS live
        FROM app.analyses a
        LEFT JOIN app.assets s ON s.id = a.asset_id AND s.workspace_id = a.workspace_id
          AND s.state = 'verified' AND s.generation = a.asset_generation
          AND (s.deletion_deadline IS NULL OR s.deletion_deadline > now())
        WHERE a.workspace_id = %s AND a.id = %s
        """,
        (workspace_id, analysis_id),
    )
    if row is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    source_available = bool(row[7])
    segment_rows = await _all(
        connection,
        """
        SELECT id, segment_index, track, modality, task, evidence_type, abs_start_ms, abs_end_ms, masked_text
        FROM app.segments
        WHERE workspace_id = %s AND analysis_id = %s
        ORDER BY segment_index
        LIMIT %s
        """,
        (workspace_id, analysis_id, MAX_SEGMENTS),
    )
    segments = [
        {
            "segment_id": item[0],
            "segment_index": int(item[1]),
            "track": str(item[2]),
            "modality": str(item[3]),
            "task": str(item[4]),
            "evidence_type": str(item[5]),
            "abs_start_ms": int(item[6]),
            "abs_end_ms": int(item[7]),
            "text": str(item[8] or ""),
            "available": source_available,
        }
        for item in segment_rows
    ]
    window_rows = await _all(
        connection,
        """
        SELECT window_index, core_start_ms, core_end_ms, status, coverage_observed_ms
        FROM app.analysis_windows
        WHERE analysis_id = %s
        ORDER BY window_index
        LIMIT %s
        """,
        (analysis_id, MAX_WINDOWS),
    )
    windows = [
        {
            "window_index": int(item[0]),
            "core_start_ms": int(item[1]),
            "core_end_ms": int(item[2]),
            "status": str(item[3]),
            "coverage_observed_ms": int(item[4]),
        }
        for item in window_rows
    ]
    duration_ms = int(row[5])
    claims = [claim for segment in segments if (claim := claim_of(segment)) is not None]
    questions = await _sync_questions(
        connection,
        workspace_id,
        analysis_id,
        int(row[6]),
        derive_questions(segments),
    )
    answers = await _latest_answers(connection, workspace_id, analysis_id, [q["id"] for q in questions])
    for question in questions:
        answer = answers.get(question["id"])
        question["answer"] = None if answer is None else {
            "answer_id": answer["answer_id"],
            "revision": answer["revision"],
            "selected": answer["selected"],
            "currency": answer["currency"],
            "evidence_ids": answer["evidence_ids"],
            "author_user_id": answer["author_user_id"],
            "created_at": answer["created_at"],
        }
        operator = question.get("resolved_operator")
        question["boundary_tests"] = (
            boundary_tests(_threshold_of(question), str(operator), str(question.get("resolved_currency") or "USD"))
            if operator in {"gt", "gte"}
            else []
        )
    gaps = uncovered_intervals(duration_ms, windows)
    blockers: list[str] = []
    for question in questions:
        if question["state"] == "open":
            blockers.append("question_open")
        elif question["state"] == "blocked":
            blockers.append("answer_skipped")
        if any(item.get("status") == "expired" for item in question["citations"]):
            blockers.append("evidence_expired")
    if gaps:
        blockers.append("coverage_gap")
    blockers = sorted(set(blockers))
    return ReviewState(
        analysis_id=row[0],
        asset_id=row[1],
        asset_generation=int(row[2]),
        state=str(row[3]),
        revision=int(row[4]),
        duration_ms=duration_ms,
        consent_revision=int(row[6]),
        source_available=source_available,
        workspace_id=workspace_id,
        questions=questions,
        observations=merge_observations(segments),
        claims=claims,
        conflicts=contradictions(claims),
        gaps=gaps,
        expected_ranges=[
            {"start_ms": window["core_start_ms"], "end_ms": window["core_end_ms"]} for window in windows
        ],
        observed_ranges=[
            {"start_ms": window["core_start_ms"], "end_ms": window["core_start_ms"] + window["coverage_observed_ms"]}
            for window in windows
            if window["coverage_observed_ms"] > 0
        ],
        approval_blocked=bool(blockers),
        blockers=blockers,
    )


async def record_answer(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    *,
    question_id: uuid.UUID,
    question_revision: int,
    choice: str,
    evidence_ids: list[str] | None = None,
    feedback: str | None = None,
) -> dict[str, Any]:
    """Persist one authenticated answer with provenance and regenerate boundaries."""
    role = await _member_role(connection, workspace_id, user_id)
    if role is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    if role not in BUILDER_ROLES:
        raise media.MediaError(403, "insufficient_role", "Only a builder or above may answer a question.")
    analysis = await _one(
        connection,
        "SELECT id FROM app.analyses WHERE workspace_id = %s AND id = %s",
        (workspace_id, analysis_id),
    )
    if analysis is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    question = await _one(
        connection,
        """
        SELECT id, revision, state, candidates, citations, resolved_operator, superseded_by, prompt
        FROM app.questions
        WHERE workspace_id = %s AND analysis_id = %s AND id = %s
        """,
        (workspace_id, analysis_id, question_id),
    )
    if question is None:
        raise media.MediaError(404, "not_found", "Question not found.")
    if question[6] is not None or str(question[2]) == "superseded":
        raise media.MediaError(
            409, "question_superseded", "A newer evidence revision replaced this question. Reload it."
        )
    if int(question[1]) != int(question_revision):
        raise media.MediaError(
            409, "revision_conflict", "This question changed. Reload the current revision before answering."
        )
    candidates = question[3] or []
    keys = {str(item.get("key")) for item in candidates if isinstance(item, Mapping)}
    if choice not in keys:
        raise media.MediaError(422, "invalid_choice", "Choose one of the listed answers.")
    amount = minor_from_text(str(question[7] or ""))
    previous = await _one(
        connection,
        "SELECT id, revision FROM app.answers WHERE question_id = %s ORDER BY revision DESC LIMIT 1",
        (question_id,),
    )
    revision = (int(previous[1]) + 1) if previous is not None else 1
    answer_id = uuid.uuid5(uuid.NAMESPACE_URL, f"flowforge/answer/{question_id}/{revision}")
    evidence = [str(item) for item in (evidence_ids or []) if isinstance(item, str)][:20]
    operator = choice if choice in {"gt", "gte"} else None
    resolved = {"threshold_minor": amount} if operator is not None and amount is not None else None
    currency = "USD" if operator is not None else None
    await connection.execute(
        """
        INSERT INTO app.answers
          (id, workspace_id, analysis_id, question_id, revision, selected, value, currency,
           evidence_ids, author_user_id, supersedes)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            answer_id,
            workspace_id,
            analysis_id,
            question_id,
            revision,
            choice,
            Jsonb(resolved) if resolved is not None else None,
            currency,
            Jsonb(evidence),
            user_id,
            previous[0] if previous is not None else None,
        ),
    )
    state = "blocked" if operator is None else "answered"
    await connection.execute(
        """
        UPDATE app.questions
           SET state = %s, resolved_operator = %s, resolved_value = %s, resolved_currency = %s,
               resolved_by = %s, resolved_at = now()
         WHERE id = %s
        """,
        (
            state,
            operator,
            Jsonb(resolved) if resolved is not None else None,
            currency,
            user_id,
            question_id,
        ),
    )
    invalidated: list[tuple] = []
    if operator is not None:
        invalidated = await _all(
            connection,
            """
            UPDATE app.proposals
               SET state = 'needs_manual',
                   issues = coalesce(issues, '[]'::jsonb) || jsonb_build_array(jsonb_build_object(
                     'code', 'answer_superseded',
                     'message', 'A confirmed answer changed the policy; regenerate from this revision.'))
             WHERE workspace_id = %s AND analysis_id = %s AND state = 'draft'
               AND NOT coalesce(issues, '[]'::jsonb) @> '[{"code":"answer_superseded"}]'::jsonb
             RETURNING id
            """,
            (workspace_id, analysis_id),
        )
    note = str(feedback or "").strip()[:1000]
    if note:
        await connection.execute(
            "INSERT INTO app.feedback (workspace_id, analysis_id, question_id, actor_user_id, note) VALUES (%s, %s, %s, %s, %s)",
            (workspace_id, analysis_id, question_id, user_id, note),
        )
    tests = (
        boundary_tests(amount, operator, "USD")
        if operator is not None and amount is not None
        else []
    )
    return {
        "answer_id": answer_id,
        "revision": revision,
        "question_id": question_id,
        "question_revision": int(question[1]),
        "state": state,
        "operator": operator,
        "threshold_minor": amount,
        "currency": currency,
        "boundary_tests": tests,
        "invalidated_proposals": len(invalidated),
        "evidence_ids": evidence,
    }