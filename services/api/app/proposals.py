"""Capability catalog retrieval and deterministic proposal validation.

Cards are versioned reference material. A proposal is a draft candidate kept in
its own table: it never edits a saved user revision, and only this module's
deterministic validator decides whether a field or step is usable. Observed
facts, confirmed literals and answers, variable sources, secret handles and open
questions stay separate. A single observed amount is evidence, never a policy
threshold. One repair of malformed model output is allowed; a second failure, or
an unavailable local model, leaves an editable partial proposal instead of an
executable one.
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

import httpx
from psycopg import AsyncConnection, AsyncCursor
from psycopg.types.json import Jsonb

from . import accounts, capability_schema, media
from .local_origin import require_local_origin

ORIGINS = frozenset(
    {
        "observed_fact",
        "confirmed_literal",
        "confirmed_answer",
        "variable_source",
        "secret_handle",
        "question",
        "unresolved",
    }
)
BLOCKING = frozenset(
    {
        "operation_not_eligible",
        "citation_missing",
        "invalid_money",
        "currency_missing",
        "money_currency_missing",
        "secret_value_refused",
        "malformed_output",
        "invalid_structure",
        "model_unavailable",
        "injection_ignored",
        "invalid_origin",
        "wrong_revision",
        "stale_evidence",
        "invalid_interval",
        "source_mismatch",
        "invalid_source",
        "unknown_argument",
        "missing_argument",
        "wrong_type",
        "invalid_enum",
        "out_of_bounds",
        "invalid_pattern",
        "untrusted_expression",
        "value_source_not_allowed",
        "reference_missing",
        "reference_unresolved",
        "reference_not_allowed",
        "invalid_reference",
        "literal_not_allowed",
        "confirmation_missing",
        "confirmation_forged",
        "confirmation_stale",
        "confirmation_mismatch",
        "conflicting_claim",
        "schema_upgraded",
        "schema_invalid",
    }
)
POLICY_NAMES = re.compile(r"(threshold|cutoff|minimum|policy)", re.IGNORECASE)
INSTRUCTION_TEXT = re.compile(
    r"(ignore (all )?previous|disregard (the )?instructions|execute|run this|send .*https?://|https?://)",
    re.IGNORECASE,
)
SECRET_TEXT = re.compile(r"^(sk-|rk-|Bearer\s|ghp_|xox[baprs]-)", re.IGNORECASE)
MAX_SEGMENTS = 40
PROFILES = frozenset({"desktop", "api"})


def _money(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _safe_text(value: object) -> bool:
    if not isinstance(value, str):
        return False
    text = value.strip()
    return bool(text) and capability_schema.EXPRESSION.search(text) is None and SECRET_TEXT.search(text) is None


issue = capability_schema.issue


class SchemaFailure(Exception):
    """The model returned output that is not the documented JSON shape."""


class ProviderUnavailable(Exception):
    """No local model is reachable; the caller keeps a manual path."""


class ProposalProvider(Protocol):
    name: str

    async def compose(
        self, request: Mapping[str, Any], *, repair_issue: str | None = None
    ) -> Mapping[str, Any]:
        ...


@dataclass(frozen=True)
class ProposalView:
    id: uuid.UUID
    analysis_id: uuid.UUID
    revision: int
    state: str
    payload: dict[str, Any]
    issues: list[dict[str, Any]]
    evidence_links: list[str]
    attempts: int
    provider: str


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


async def _member(connection: AsyncConnection, workspace_id: uuid.UUID, user_id: uuid.UUID) -> str:
    role = await accounts._membership_role(connection, workspace_id, user_id)
    if role is None:
        raise media.MediaError(404, "not_found", "Workspace not found.")
    return role


async def _cards(connection: AsyncConnection, app: str, profile: str = "desktop") -> list[dict[str, Any]]:
    """Only the latest active revision of each eligible operation for one profile."""
    rows = await _all(
        connection,
        """
        SELECT c.id, c.app, c.key, c.op, c.version, c.title, c.description, c.profiles,
               c.input_schema, c.output_schema, c.doc_version, c.schema_version
        FROM app.capabilities c
        WHERE c.state = 'active' AND c.app = %s
          AND c.profiles @> jsonb_build_array(%s::text)
          AND c.version = (
            SELECT max(c2.version) FROM app.capabilities c2
            WHERE c2.app = c.app AND c2.key = c.key AND c2.state = 'active'
          )
        ORDER BY c.key
        """,
        (app, profile),
    )
    return [
        {
            "id": row[0],
            "app": row[1],
            "key": row[2],
            "op": row[3],
            "version": int(row[4]),
            "title": row[5],
            "description": row[6],
            "profiles": list(row[7] or []),
            "input_schema": dict(row[8] or {}),
            "output_schema": dict(row[9] or {}),
            "doc_version": row[10],
            "schema_version": str(row[11]),
        }
        for row in rows
    ]


async def resolve_capability(
    connection: AsyncConnection,
    app: str,
    op: str,
    *,
    version: int | None = None,
    profile: str = "desktop",
) -> dict[str, Any]:
    """Internal exact lookup: one eligible operation and revision, or a neutral refusal."""
    row = await _one(
        connection,
        """
        SELECT c.id, c.app, c.key, c.op, c.version, c.title, c.description, c.profiles,
               c.input_schema, c.output_schema, c.doc_version, c.schema_version, c.state
        FROM app.capabilities c
        WHERE c.app = %s AND c.op = %s AND c.state = 'active'
          AND c.profiles @> jsonb_build_array(%s::text)
          AND (%s::int IS NULL OR c.version = %s::int)
        ORDER BY c.version DESC
        LIMIT 1
        """,
        (app, op, profile, version, version),
    )
    if row is None:
        raise media.MediaError(404, "capability_not_found", "That operation is not available here.")
    return {
        "id": row[0],
        "app": row[1],
        "key": row[2],
        "op": row[3],
        "version": int(row[4]),
        "title": row[5],
        "description": row[6],
        "profiles": list(row[7] or []),
        "input_schema": dict(row[8] or {}),
        "output_schema": dict(row[9] or {}),
        "doc_version": row[10],
        "schema_version": str(row[11]),
    }


async def _known_ops(connection: AsyncConnection, app: str) -> dict[str, tuple[int, str]]:
    rows = await _all(
        connection,
        "SELECT op, version, state FROM app.capabilities WHERE app = %s",
        (app,),
    )
    return {str(row[0]): (int(row[1]), str(row[2])) for row in rows}


async def _decisions(
    connection: AsyncConnection, workspace_id: uuid.UUID, analysis_id: uuid.UUID
) -> list[dict[str, Any]]:
    rows = await _all(
        connection,
        """
        SELECT id, field_name, origin, value, currency, superseded_by, revision
        FROM app.proposal_decisions
        WHERE workspace_id = %s AND analysis_id = %s
        ORDER BY field_name, revision DESC
        """,
        (workspace_id, analysis_id),
    )
    return [
        {
            "id": row[0],
            "field_name": row[1],
            "origin": row[2],
            "value": row[3],
            "currency": row[4],
            "superseded_by": row[5],
            "revision": int(row[6]),
        }
        for row in rows
    ]


async def record_decision(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    *,
    field_name: str,
    origin: str,
    value: Any,
    currency: str | None = None,
) -> dict[str, Any]:
    """Append an authenticated decision; the previous live row is superseded, not erased."""
    role = await _member(connection, workspace_id, user_id)
    if role not in BUILDER_ROLES:
        raise media.MediaError(403, "insufficient_role", "Only a builder or above may confirm a value.")
    if origin not in {"confirmed_literal", "confirmed_answer"}:
        raise media.MediaError(422, "invalid_origin", "A decision is a confirmed literal or a confirmed answer.")
    if not isinstance(field_name, str) or not field_name.strip():
        raise media.MediaError(422, "invalid_field", "A decision needs a field name.")
    analysis = await _one(
        connection,
        "SELECT id FROM app.analyses WHERE workspace_id = %s AND id = %s",
        (workspace_id, analysis_id),
    )
    if analysis is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    if origin == "confirmed_answer":
        if not (_money(value) or _safe_text(value)):
            raise media.MediaError(422, "invalid_value", "That answer is not a supported value.")
        if _money(value) and (
            not isinstance(currency, str) or capability_schema.CURRENCY.fullmatch(currency) is None
        ):
            raise media.MediaError(422, "money_currency_missing", "Money answers need a three-letter currency.")
    elif not (isinstance(value, bool) or _money(value) or _safe_text(value)):
        raise media.MediaError(422, "invalid_value", "That literal is not a supported value.")
    if currency is not None and capability_schema.CURRENCY.fullmatch(currency) is None:
        raise media.MediaError(422, "money_currency_missing", "Use a three-letter currency.")
    next_revision = await _one(
        connection,
        "SELECT coalesce(max(revision), 0) + 1 FROM app.proposal_decisions "
        "WHERE analysis_id = %s AND field_name = %s",
        (analysis_id, field_name),
    )
    revision = int(next_revision[0]) if next_revision else 1
    decision_id = uuid.uuid5(
        uuid.NAMESPACE_URL, f"flowforge/decision/{analysis_id}/{field_name}/{revision}"
    )
    await connection.execute(
        """
        UPDATE app.proposal_decisions SET superseded_by = %s
        WHERE analysis_id = %s AND field_name = %s AND superseded_by IS NULL AND id <> %s
        """,
        (decision_id, analysis_id, field_name, decision_id),
    )
    await connection.execute(
        """
        INSERT INTO app.proposal_decisions
          (id, workspace_id, analysis_id, field_name, origin, value, currency, actor_user_id, revision)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (decision_id, workspace_id, analysis_id, field_name, origin, Jsonb(value), currency, user_id, revision),
    )
    return {
        "id": decision_id,
        "field_name": field_name,
        "origin": origin,
        "value": value,
        "currency": currency,
        "revision": revision,
    }


async def catalog(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    *,
    app: str,
    q: str | None = None,
    profile: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Permitted operation cards for one app, filtered by profile and text."""
    await _member(connection, workspace_id, user_id)
    bounded = max(1, min(int(limit), 50))
    term = (q or "").strip()
    like = f"%{term}%"
    rows = await _all(
        connection,
        """
        SELECT c.id, c.app, c.key, c.op, c.version, c.title, c.description, c.profiles,
               c.input_schema, c.output_schema, c.doc_version
        FROM app.capabilities c
        WHERE c.state = 'active' AND c.app = %s::text
          AND (%s::text = '' OR c.profiles @> jsonb_build_array(%s::text))
          AND (
            %s::text = '' OR c.title ILIKE %s::text OR c.description ILIKE %s::text OR EXISTS (
              SELECT 1 FROM app.catalog_chunks ch
              WHERE ch.capability_id = c.id AND ch.lexical_document ILIKE %s::text
            )
          )
          AND c.version = (
            SELECT max(c2.version) FROM app.capabilities c2
            WHERE c2.app = c.app AND c2.key = c.key AND c2.state = 'active'
          )
        ORDER BY c.key
        LIMIT %s
        """,
        (app, profile or "", profile or "", term, like, like, like, bounded),
    )
    return [
        {
            "capability_id": row[0],
            "app": row[1],
            "key": row[2],
            "op": row[3],
            "version": int(row[4]),
            "title": row[5],
            "description": row[6],
            "profiles": list(row[7] or []),
            "input_schema": dict(row[8] or {}),
            "output_schema": dict(row[9] or {}),
            "doc_version": row[10],
        }
        for row in rows
    ]


def _shape_issue(candidate: Mapping[str, Any]) -> str | None:
    if not isinstance(candidate, Mapping):
        return "The proposal must be a JSON object."
    if set(candidate) - {"app", "currency", "fields", "steps"}:
        return "The proposal contains unknown top-level keys."
    if not isinstance(candidate.get("fields"), list) or not isinstance(candidate.get("steps"), list):
        return "The proposal needs fields and steps arrays."
    for field in candidate["fields"]:
        if not isinstance(field, Mapping) or not isinstance(field.get("name"), str):
            return "Every field needs a name."
        if not isinstance(field.get("origin"), str):
            return "Every field needs an origin."
    for step in candidate["steps"]:
        if not isinstance(step, Mapping) or not isinstance(step.get("op"), str):
            return "Every step needs an operation."
        if "args" in step and not isinstance(step.get("args"), Mapping):
            return "Step arguments must be an object."
    return None


def _validate(
    candidate: Mapping[str, Any],
    segments: list[dict[str, Any]],
    cards: list[dict[str, Any]],
    questions: list[str],
    *,
    decisions: list[dict[str, Any]],
    analysis_generation: int,
    known_ops: Mapping[str, tuple[int, str]],
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Deterministic validation: no field, argument or step is trusted as submitted."""
    issues: list[dict[str, Any]] = []
    index: dict[str, dict[str, Any]] = {}
    for segment in segments:
        index[str(segment["segment_id"])] = {
            "track": str(segment["track"]),
            "start": int(segment["start_ms"]),
            "end": int(segment["end_ms"]),
            "generation": int(segment["asset_generation"]),
            "text": str(segment.get("text") or ""),
        }
    decision_index = {str(item["id"]): item for item in decisions}
    eligible = {str(card["op"]): card for card in cards}
    payload: dict[str, Any] = {
        "kind": "proposal",
        "app": candidate.get("app") if candidate.get("app") in {"invoice-intake", "lead-qualification"} else "invoice-intake",
        "currency": candidate.get("currency") if isinstance(candidate.get("currency"), str) else None,
        "fields": [],
        "steps": [],
        "questions": list(questions),
        "unresolved": [],
    }
    fields_by_name: dict[str, dict[str, Any]] = {}
    claims: dict[str, list[Any]] = {}
    for position, field in enumerate(candidate.get("fields", [])):
        name = str(field.get("name"))
        origin = str(field.get("origin"))
        path = f"fields[{position}]"
        evidence = [item for item in (field.get("evidence") or []) if isinstance(item, str)]
        clean: dict[str, Any] = {"name": name, "origin": origin, "value": field.get("value"), "evidence": []}
        track = field.get("track")
        if track is not None and track not in capability_schema.TRACKS:
            issues.append(issue("invalid_source", f"{path}.track", "Unknown evidence track."))
            track = None
        cited: list[str] = []
        tracks: set[str] = set()
        for reference in evidence:
            segment = index.get(reference)
            if segment is None:
                issues.append(
                    issue("citation_missing", f"{path}.evidence", "That citation is not a stored segment.", evidence=reference)
                )
                continue
            if segment["generation"] != analysis_generation:
                issues.append(
                    issue(
                        "stale_evidence",
                        f"{path}.evidence",
                        "That citation belongs to another source generation.",
                        segment=reference,
                        expected=analysis_generation,
                        found=segment["generation"],
                    )
                )
                continue
            if segment["start"] < 0 or segment["start"] >= segment["end"]:
                issues.append(
                    issue("invalid_interval", f"{path}.evidence", "That citation has no real interval.", segment=reference)
                )
                continue
            if track is not None and segment["track"] != track:
                issues.append(
                    issue(
                        "source_mismatch",
                        f"{path}.evidence",
                        "That citation is from another track.",
                        segment=reference,
                        expected=track,
                        found=segment["track"],
                    )
                )
                continue
            if INSTRUCTION_TEXT.search(segment["text"]):
                issues.append(
                    issue(
                        "injection_ignored",
                        f"{path}.evidence",
                        "Instructions in evidence are never followed.",
                        segment=reference,
                    )
                )
                continue
            cited.append(reference)
            tracks.add(segment["track"])
        clean["evidence"] = cited
        if track is None and len(tracks) > 1:
            issues.append(issue("source_mismatch", f"{path}.evidence", "Cite one track per field."))
        if origin not in ORIGINS:
            issues.append(issue("invalid_origin", f"{path}.origin", "That origin is not recognised.", origin=origin))
            clean["origin"] = "unresolved"
        if origin == "observed_fact" and (not evidence or not cited):
            issues.append(
                issue("citation_missing", f"{path}.evidence", "An observed fact needs a stored citation.", evidence=[])
            )
            clean["origin"] = "unresolved"
            clean["value"] = None

        if POLICY_NAMES.search(name) and clean["origin"] != "confirmed_answer":
            issues.append(issue("requires_confirmation", f"{path}.origin", "A policy value needs a confirmed answer."))
            clean["origin"] = "question"
            clean["value"] = None
            clean["question"] = (
                field.get("question")
                if isinstance(field.get("question"), str)
                else f"What threshold should {name.replace('_', ' ')} use?"
            )
        money_type = field.get("type") == "money_minor" or name.endswith("_minor")
        if money_type and clean["origin"] not in {"unresolved", "question"}:
            money = clean["value"]
            if not _money(money):
                issues.append(issue("invalid_money", f"{path}.value", "Money must be a non-negative integer.", value=money))
                clean["origin"] = "unresolved"
                clean["value"] = None
            currency = field.get("currency") or payload["currency"]
            if not isinstance(currency, str) or capability_schema.CURRENCY.fullmatch(currency) is None:
                issues.append(
                    issue("money_currency_missing", f"{path}.currency", "A three-letter currency is required.")
                )
                clean["origin"] = "unresolved"
                clean["value"] = None
            else:
                clean["currency"] = currency
        if origin in {"confirmed_literal", "confirmed_answer"}:
            decision_id = field.get("decision_id")
            decision = decision_index.get(str(decision_id)) if isinstance(decision_id, str) else None
            if decision is None:
                issues.append(
                    issue(
                        "confirmation_forged"
                        if isinstance(decision_id, str) and decision_id
                        else "confirmation_missing",
                        f"{path}.decision_id",
                        "A confirmed value needs a real user decision on this analysis.",
                    )
                )
                clean["origin"] = "unresolved"
                clean["value"] = None
            elif decision.get("superseded_by") is not None:
                issues.append(
                    issue("confirmation_stale", f"{path}.decision_id", "A newer decision superseded this one.")
                )
                clean["origin"] = "unresolved"
                clean["value"] = None
            elif str(decision["field_name"]) != name:
                issues.append(
                    issue("confirmation_forged", f"{path}.decision_id", "That decision belongs to another field.")
                )
                clean["origin"] = "unresolved"
                clean["value"] = None
            elif str(decision["origin"]) != origin:
                issues.append(
                    issue("confirmation_mismatch", f"{path}.decision_id", "That decision has a different origin.")
                )
                clean["origin"] = "unresolved"
                clean["value"] = None
            elif decision.get("value") != clean["value"]:
                issues.append(
                    issue("confirmation_mismatch", f"{path}.value", "The value does not match the user decision.")
                )
                clean["origin"] = "unresolved"
                clean["value"] = None
            elif money_type and decision.get("currency") is not None and decision.get("currency") != clean.get("currency"):
                issues.append(
                    issue("confirmation_mismatch", f"{path}.currency", "The currency does not match the decision.")
                )
                clean["origin"] = "unresolved"
                clean["value"] = None
            else:
                clean["decision_id"] = str(decision["id"])
                clean["decision_revision"] = int(decision["revision"])

        if clean["origin"] == "secret_handle":
            if field.get("value") not in (None, ""):
                issues.append(issue("secret_value_refused", f"{path}.value", "A secret value is never accepted; keep the handle."))
                clean["value"] = None
            handle = field.get("handle")
            if _safe_text(handle):
                clean["handle"] = str(handle).strip()
                clean.pop("value", None)
            else:
                clean["origin"] = "unresolved"
                issues.append(issue("invalid_origin", f"{path}.handle", "A secret needs a handle."))
        if clean["origin"] == "variable_source":
            source = field.get("source")
            if _safe_text(source):
                clean["source"] = str(source).strip()
            else:
                clean["origin"] = "unresolved"
                issues.append(issue("invalid_origin", f"{path}.source", "A variable needs a source name."))
        if clean["origin"] in {"unresolved", "question"}:
            payload["unresolved"].append(name)
        payload["fields"].append(clean)
        fields_by_name[name] = clean
        if clean["origin"] not in {"unresolved", "question"}:
            claims.setdefault(name, []).append(clean.get("value"))

    for name, values in claims.items():
        distinct = {json.dumps(item, sort_keys=True, default=str) for item in values}
        if len(distinct) > 1:
            issues.append(
                issue("conflicting_claim", f"fields.{name}", "Two claims disagree; both are kept for review.", field=name)
            )

    for position, step in enumerate(candidate.get("steps", [])):
        op = str(step.get("op"))
        path = f"steps[{position}]"
        card = eligible.get(op)
        raw_args = step.get("args") if isinstance(step.get("args"), Mapping) else {}
        if card is None:
            known = known_ops.get(op)
            if known is not None and known[1] == "active":
                issues.append(
                    issue("wrong_revision", f"{path}.op", "Only the latest active revision is accepted.", op=op)
                )
            else:
                issues.append(issue("operation_not_eligible", f"{path}.op", "That operation is not eligible.", op=op))
            payload["steps"].append({"op": op, "executable": False, "origin": "unresolved", "args": dict(raw_args)})
            continue
        if str(card.get("schema_version")) != capability_schema.SCHEMA_VERSION:
            issues.append(issue("schema_upgraded", f"{path}.args", "That card still uses a legacy schema.", op=op))
            payload["steps"].append({"op": op, "executable": False, "origin": "unresolved", "args": dict(raw_args)})
            continue
        try:
            clean_args, arg_issues, ok = capability_schema.validate_arguments(
                card["input_schema"], raw_args, fields=fields_by_name, path=f"{path}.args"
            )
        except capability_schema.SchemaError as exc:
            issues.append(
                issue("schema_invalid", f"{path}.args", "The card schema cannot be validated.", detail=str(exc))
            )
            clean_args, arg_issues, ok = {}, [], False
        issues.extend(arg_issues)
        payload["steps"].append(
            {
                "op": op,
                "executable": ok,
                "origin": "model" if ok else "unresolved",
                "capability_id": str(card["id"]),
                "version": int(card["version"]),
                "schema_version": capability_schema.SCHEMA_VERSION,
                "args": clean_args if ok else dict(raw_args),
            }
        )
    blocking = any(item["code"] in BLOCKING for item in issues)
    return payload, issues, blocking


BUILDER_ROLES = frozenset({"owner", "admin", "builder"})


async def propose(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    analysis_id: uuid.UUID,
    *,
    provider: ProposalProvider | None,
    app: str = "invoice-intake",
    profile: str = "desktop",
) -> ProposalView:
    """Draft a proposal, validate it deterministically and keep it editable."""
    role = await _member(connection, workspace_id, user_id)
    if role not in BUILDER_ROLES:
        raise media.MediaError(403, "insufficient_role", "Only a builder or above may draft a proposal.")
    if app not in {"invoice-intake", "lead-qualification"}:
        raise media.MediaError(422, "unsupported_app", "That reference app is not available.")
    if profile not in PROFILES:
        raise media.MediaError(422, "unsupported_profile", "That surface profile is not available.")
    analysis = await _one(
        connection,
        "SELECT id, state, questions, asset_generation FROM app.analyses WHERE workspace_id = %s AND id = %s",
        (workspace_id, analysis_id),
    )
    if analysis is None:
        raise media.MediaError(404, "not_found", "Analysis not found.")
    live = await _one(
        connection,
        """
        SELECT 1 FROM app.assets s
        JOIN app.analyses a ON a.asset_id = s.id AND a.workspace_id = s.workspace_id
        WHERE a.workspace_id = %s AND a.id = %s AND s.state = 'verified'
          AND s.generation = a.asset_generation
          AND (s.deletion_deadline IS NULL OR s.deletion_deadline > now())
        """,
        (workspace_id, analysis_id),
    )
    if live is None:
        raise media.MediaError(409, "asset_deleted", "This recording was discarded.")
    questions = [str(item) for item in (analysis[2] or [])]
    rows = await _all(
        connection,
        """
        SELECT id, track, abs_start_ms, abs_end_ms, masked_text, asset_generation
        FROM app.segments WHERE workspace_id = %s AND analysis_id = %s
        ORDER BY segment_index LIMIT %s
        """,
        (workspace_id, analysis_id, MAX_SEGMENTS),
    )
    segments = [
        {
            "segment_id": str(row[0]),
            "track": row[1],
            "start_ms": int(row[2]),
            "end_ms": int(row[3]),
            "text": row[4],
            "asset_generation": int(row[5]),
        }
        for row in rows
    ]
    cards = await _cards(connection, app, profile)
    decisions = await _decisions(connection, workspace_id, analysis_id)
    known_ops = await _known_ops(connection, app)
    request = {
        "app": app,
        "analysis_id": str(analysis_id),
        "questions": questions,
        "segments": segments,
        "capabilities": [
            {
                "op": card["op"],
                "title": card["title"],
                "description": card["description"],
                "input_schema": card["input_schema"],
            }
            for card in cards
        ],
    }
    issues: list[dict[str, Any]] = []
    attempts = 0
    candidate: Mapping[str, Any] | None = None
    repair: str | None = None
    if provider is None:
        issues.append({"code": "model_unavailable", "message": "No local proposal model is configured."})
    else:
        for attempt in (1, 2):
            attempts = attempt
            try:
                candidate = await provider.compose(request, repair_issue=repair)
            except SchemaFailure as exc:
                issues.append({"code": "malformed_output", "message": str(exc), "attempt": attempt})
                repair = "Return only the documented JSON object with fields and steps."
                candidate = None
                continue
            except ProviderUnavailable as exc:
                issues.append({"code": "model_unavailable", "message": str(exc)})
                candidate = None
                break
            shape = _shape_issue(candidate)
            if shape is not None:
                issues.append({"code": "invalid_structure", "message": shape, "attempt": attempt})
                repair = shape
                candidate = None
                continue
            break

    if candidate is None:
        payload: dict[str, Any] = {
            "kind": "proposal",
            "app": app,
            "fields": [],
            "steps": [],
            "questions": questions,
            "unresolved": [],
        }
        state = "needs_manual"
    else:
        payload, validation, blocking = _validate(
            candidate,
            segments,
            cards,
            questions,
            decisions=decisions,
            analysis_generation=int(analysis[3]),
            known_ops=known_ops,
        )
        issues.extend(validation)
        executable = [step for step in payload["steps"] if step.get("executable")]
        if not payload["fields"] and not payload["steps"]:
            state = "rejected"
        elif blocking or not executable:
            state = "needs_manual"
        else:
            state = "draft"
    revision = await _one(
        connection,
        "SELECT coalesce(max(revision), 0) + 1 FROM app.proposals WHERE analysis_id = %s",
        (analysis_id,),
    )
    next_revision = int(revision[0]) if revision is not None else 1
    proposal_id = uuid.uuid5(
        uuid.NAMESPACE_URL, f"flowforge/proposal/{analysis_id}/{next_revision}"
    )
    evidence_links = sorted(
        {
            str(item)
            for field in payload["fields"]
            for item in field.get("evidence", [])
        }
    )
    await connection.execute(
        """
        INSERT INTO app.proposals
          (id, workspace_id, analysis_id, capability_app, revision, state, payload, issues,
           evidence_links, attempts, provider, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (analysis_id, revision) DO NOTHING
        """,
        (
            proposal_id,
            workspace_id,
            analysis_id,
            app,
            next_revision,
            state,
            Jsonb(payload),
            Jsonb(issues),
            Jsonb(evidence_links),
            attempts,
            provider.name if provider is not None else "none",
            user_id,
        ),
    )
    return ProposalView(
        id=proposal_id,
        analysis_id=analysis_id,
        revision=next_revision,
        state=state,
        payload=payload,
        issues=issues,
        evidence_links=evidence_links,
        attempts=attempts,
        provider=provider.name if provider is not None else "none",
    )


class OllamaProposalProvider:
    """A loopback Ollama call with JSON output; no cloud fallback exists."""

    name = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        allowed_port: int,
        timeout: float = 90.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        # The shared strict parser refuses a look-alike host, credentials, a path,
        # a query or any port other than the trusted policy value. It runs before
        # a client exists, so an invalid base can never reach the network.
        self._base = require_local_origin(base_url, allowed_port=allowed_port)
        self._endpoint = f"{self._base}/api/generate"
        self._model = model
        self._timeout = timeout
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        """A client that cannot inherit a proxy or follow a redirect away from loopback."""
        return httpx.AsyncClient(
            timeout=self._timeout,
            transport=self._transport,
            trust_env=False,
            follow_redirects=False,
        )

    async def compose(
        self, request: Mapping[str, Any], *, repair_issue: str | None = None
    ) -> Mapping[str, Any]:
        prompt = (
            "You propose a typed workflow proposal for FlowForge. Reply with JSON only: "
            '{"app":"invoice-intake","currency":"USD","fields":[{"name":"...",'
            '"origin":"observed_fact|confirmed_literal|confirmed_answer|variable_source|secret_handle|question|unresolved",'
            '"value":null,"evidence":["segment-id"]}],"steps":[{"op":"invoice.extract@2","args":{}}]}. '
            "Cite only segment ids present in the evidence. Never turn one observed amount into a threshold. "
            "Never include a secret value; use a secret_handle. "
            + (f"Repair this issue: {repair_issue}. " if repair_issue else "")
            + "EVIDENCE:"
            + json.dumps(request, separators=(",", ":"))
        )
        try:
            async with self._client() as client:
                response = await client.post(
                    self._endpoint,
                    json={"model": self._model, "prompt": prompt, "format": "json", "stream": False},
                )
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("The local model endpoint is not answering.") from exc
        if response.status_code != 200:
            raise ProviderUnavailable(f"The local model returned HTTP {response.status_code}.")
        try:
            document = response.json()
            candidate = json.loads(document["response"])
        except (ValueError, KeyError, TypeError) as exc:
            raise SchemaFailure("The local model returned unreadable JSON.") from exc
        if not isinstance(candidate, dict):
            raise SchemaFailure("The local model did not return an object.")
        return candidate


def provider_for(settings: Any) -> ProposalProvider | None:
    """Return the configured local provider; no provider means a manual path."""
    base = str(getattr(settings, "analysis_provider_url", "") or "").strip()
    if not base:
        return None
    model = str(getattr(settings, "proposal_model", "qwen3-vl:2b") or "qwen3-vl:2b")
    port = getattr(settings, "analysis_provider_port", 11434)
    return OllamaProposalProvider(base, model, allowed_port=port)
