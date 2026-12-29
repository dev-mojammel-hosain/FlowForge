"""Persistent local simulation: compiled snapshot, effect ledger and receipts (B18).

A simulation compiles one draft snapshot into an ordered plan per saved scenario
and runs it against an isolated, durable provider substitute stored in this
database. Every effect is recorded as a possible-send intent before any write,
takes a lease fence and a unique attempt number, and only becomes verified
through a read-back of the marker and payload. The fake append commits in its
own transaction and its receipt commits in another, so a worker that dies in
between leaves a row that a restart reads back and verifies before anything
dependent is allowed to run.

No provider, credential or network call exists on this path. The substitute is
table state, and a target the substitute does not know is refused rather than
pretended.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from . import accounts, ir, media, scenarios

VERIFIER = "simulation/1"
# The isolated substitute knows exactly two targets. Anything else is a live
# target and is refused instead of being simulated.
SIMULATED_TARGETS: dict[str, str] = {"ledger": "sheets", "finance": "slack"}
LEASE_SECONDS = 30
WORKER_ID = "simulation-worker"
CRASH_AFTER_APPEND = "after_append_commit"
TERMINAL_STATES = frozenset({"completed", "blocked", "failed"})
PROVIDERS = {"append_row": "sheets", "post_message": "slack"}


class SimulationError(media.MediaError):
    """A typed refusal for the simulate command and the report read."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        issues: Sequence[Mapping[str, Any]] | None = None,
        current_revision: int | None = None,
    ) -> None:
        super().__init__(status_code, code, message)
        self.issues = [dict(item) for item in (issues or [])]
        self.current_revision = current_revision


class SimulatedCrash(RuntimeError):
    """The deliberate crash window between a committed append and its receipt."""


@dataclass(frozen=True)
class SimulationJob:
    simulation_id: uuid.UUID
    flow_id: uuid.UUID
    draft_revision: int
    request_digest: str
    state: str
    cursor: int
    report_id: uuid.UUID | None
    result_digest: str | None
    created: bool


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


def request_digest(
    *, workspace_id: uuid.UUID, flow_id: uuid.UUID, draft_revision: int, scenario_ids: Sequence[uuid.UUID]
) -> str:
    """One command identity: the same request is the same simulation."""
    return ir.digest(
        {
            "kind": "flowforge.simulate/1",
            "workspace_id": str(workspace_id),
            "flow_id": str(flow_id),
            "draft_revision": int(draft_revision),
            "scenario_ids": sorted(str(item) for item in scenario_ids),
        }
    )


def effect_key_for(simulation_id: uuid.UUID, scenario_id: uuid.UUID, node: str, slot: int) -> str:
    """A stable key, independent of any attempt, so a replay addresses one effect."""
    return "effect:" + ir.digest(
        {
            "kind": "flowforge.effect-key/1",
            "simulation_id": str(simulation_id),
            "scenario_id": str(scenario_id),
            "node": node,
            "slot": int(slot),
        }
    )[:40]


def effect_digest(spec: Mapping[str, Any]) -> str:
    """The canonical request digest an attempt and its receipt are bound to."""
    return ir.digest(
        {
            "kind": "flowforge.effect-request/1",
            "kind_of_effect": spec["kind"],
            "provider": spec["provider"],
            "target": spec["target"],
            "business_key": spec.get("business_key"),
            "text": spec.get("text"),
            "row": spec.get("row") or {},
        }
    )


def _value(expression: Any, inputs: Mapping[str, Any]) -> Any:
    """Resolve one closed-grammar operand to its typed sample value."""
    if isinstance(expression, Mapping) and len(expression) == 1:
        key, inner = next(iter(expression.items()))
        if key in {"ref", "$ref"} and isinstance(inner, str):
            return inputs.get(inner) if inner in inputs else None
        if key == "literal":
            return inner
        return scenarios._render(expression, inputs)
    return expression


def _append_payload(args: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict[str, Any]:
    row_arg = args.get("row")
    row: dict[str, Any] = {}
    if isinstance(row_arg, Mapping):
        for key in sorted(row_arg):
            row[str(key)] = _value(row_arg[key], inputs)
    fields_arg = args.get("fields")
    if isinstance(fields_arg, list):
        row["fields"] = [_value(item, inputs) for item in fields_arg]
    return {"row": row}


def _normalized_key(policy: Mapping[str, Any], inputs: Mapping[str, Any]) -> tuple[str | None, list[str]]:
    """The governed business key, normalized deliberately; missing parts are named."""
    names = policy.get("business_key")
    if not isinstance(names, list) or not names:
        return None, []
    parts: list[str] = []
    missing: list[str] = []
    for name in names:
        if not isinstance(name, str):
            continue
        if name not in inputs:
            missing.append(name)
            continue
        parts.append(" ".join(str(inputs[name]).split()).upper())
    if missing:
        return None, missing
    return "|".join(parts), []


BUILDER_ROLES = frozenset({"owner", "admin", "builder"})


def _branches(graph: Mapping[str, Any], path: Sequence[str], inputs: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every condition on the taken path, with the port it actually chose."""
    nodes = scenarios._nodes(graph)
    edges = scenarios._edges(graph)
    found: list[dict[str, Any]] = []
    for node in path:
        info = nodes.get(node)
        if info is None or str(info["op"]).split("@", 1)[0] != "condition.if":
            continue
        predicate = info["args"].get("predicate")
        if not isinstance(predicate, Mapping) or len(predicate) != 1:
            continue
        operator, operands = next(iter(predicate.items()))
        if not isinstance(operands, list) or len(operands) != 2:
            continue
        left, _ = scenarios._operand(operands[0], inputs)
        right, _ = scenarios._operand(operands[1], inputs)
        result = scenarios._apply(str(operator), left, right)
        if result is None:
            continue
        if type(right) is int and type(left) is int:
            threshold, value = right, left
        elif type(right) is int:
            threshold, value = right, left
        elif type(left) is int:
            threshold, value = left, right
        else:
            threshold, value = None, left
        found.append(
            {
                "node": node,
                "operator": str(operator),
                "operand_value": value,
                "threshold_minor": threshold,
                "result": bool(result),
                "taken": "true" if result else "false",
                "next": edges.get((node, "true" if result else "false")),
            }
        )
    return found


def _effect_specs(
    graph: Mapping[str, Any], evaluation: Mapping[str, Any], inputs: Mapping[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The ordered provider requests one scenario would make, and any live target."""
    nodes = scenarios._nodes(graph)
    policy = graph.get("policy") if isinstance(graph.get("policy"), Mapping) else {}
    specs: list[dict[str, Any]] = []
    live: list[dict[str, Any]] = []
    for slot, effect in enumerate(evaluation.get("effects") or []):
        kind = str(effect.get("kind"))
        provider = PROVIDERS.get(kind)
        if provider is None:
            live.append(
                {
                    "code": "live_target_refused",
                    "path": f"effects.{slot}",
                    "message": "That effect has no local substitute and cannot be simulated.",
                }
            )
            continue
        target = str(effect.get("target") or "")
        if SIMULATED_TARGETS.get(target) != provider:
            live.append(
                {
                    "code": "live_target_refused",
                    "path": f"effects.{slot}",
                    "message": f"Target {target!r} is not an isolated simulation target.",
                }
            )
            continue
        node = str(effect.get("node"))
        info = nodes.get(node, {"args": {}})
        build: dict[str, Any] = {
            "slot": slot,
            "node": node,
            "kind": kind,
            "provider": provider,
            "target": target,
        }
        if kind == "append_row":
            payload = _append_payload(info.get("args") or {}, inputs)
            key, _missing = _normalized_key(policy, inputs)
            build["business_key"] = key
            build["row"] = payload["row"]
        else:
            build["text"] = str(effect.get("text") or "")
        build["request_digest"] = effect_digest(build)
        specs.append(build)
    return specs, live


async def _plan_for(
    connection: AsyncConnection, graph: Mapping[str, Any], scenario: tuple
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    scenario_id, name, inputs, expected_row = scenario[0], scenario[1], scenario[2], scenario[3]
    evaluation, issues, _clean = await scenarios.expectation_for(connection, graph, inputs)
    if issues:
        return {}, [
            {
                "code": str(item.get("code", "invalid_scenario")),
                "path": str(item.get("path", "inputs")),
                "message": str(item.get("message", "The scenario sample values are invalid.")),
                "scenario_id": str(scenario_id),
            }
            for item in issues[:20]
        ]
    policy = graph.get("policy") if isinstance(graph.get("policy"), Mapping) else {}
    clean_inputs = inputs if isinstance(inputs, Mapping) else {}
    branches = _branches(graph, [str(node) for node in evaluation.get("path") or []], clean_inputs)
    entry: dict[str, Any] = {
        "scenario_id": str(scenario_id),
        "name": str(name),
        "inputs": dict(clean_inputs),
        "inputs_digest": ir.digest({"kind": "flowforge.scenario-inputs/1", "inputs": dict(clean_inputs)}),
        "expected": dict(expected_row) if isinstance(expected_row, Mapping) else {},
        "path": [str(node) for node in evaluation.get("path") or []],
        "branches": branches,
        "blocked": None,
        "effects": [],
    }
    if evaluation.get("status") == "blocked":
        entry["blocked"] = {
            "reason": str(evaluation.get("reason") or "blocked"),
            "missing_inputs": list(evaluation.get("missing_inputs") or []),
        }
        return entry, []
    specs, live = _effect_specs(graph, evaluation, clean_inputs)
    if live:
        return {}, live
    # A business key that cannot be built stops the scenario before any effect.
    if specs:
        _key, missing_parts = _normalized_key(policy, clean_inputs)
        if missing_parts:
            entry["blocked"] = {"reason": "missing_input", "missing_inputs": sorted(set(missing_parts))}
            return entry, []
    entry["effects"] = specs
    return entry, []


async def start_simulation(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    flow_id: uuid.UUID,
    *,
    draft_revision: int,
    scenario_ids: Sequence[uuid.UUID],
    confirm: str,
) -> SimulationJob:
    """Validate one simulate command and record its durable plan.

    The command is deduplicated by its own digest: an identical request returns
    the original simulation instead of creating a second one. Every comparison
    therefore runs in a fresh simulation with its own claims and provider rows,
    so duplicate protection can never hide a branch change.
    """
    role = await accounts._membership_role(connection, workspace_id, user_id)
    if role is None:
        raise SimulationError(404, "not_found", "Workspace not found.")
    if role not in BUILDER_ROLES:
        raise SimulationError(403, "insufficient_role", "Only a builder or above may simulate a flow.")
    flow = await _one(
        connection, "SELECT 1 FROM app.flows WHERE workspace_id = %s AND id = %s", (workspace_id, flow_id)
    )
    if flow is None:
        raise SimulationError(404, "not_found", "Flow not found.")
    draft = await _one(
        connection,
        "SELECT revision, graph FROM app.drafts WHERE workspace_id = %s AND flow_id = %s",
        (workspace_id, flow_id),
    )
    if draft is None:
        raise SimulationError(404, "not_found", "That flow has no draft to simulate.")
    if int(draft[0]) != int(draft_revision):
        raise SimulationError(
            412,
            "precondition_failed",
            f"The draft is at revision {int(draft[0])}; simulate that revision instead.",
            current_revision=int(draft[0]),
        )
    issues: list[dict[str, Any]] = []
    if confirm != "simulate":
        issues.append(
            {
                "code": "confirmation_required",
                "path": "confirm",
                "message": 'Send confirm: "simulate" to run a local simulation.',
            }
        )
    wanted = list(dict.fromkeys(scenario_ids))
    if not wanted:
        issues.append(
            {
                "code": "scenarios_required",
                "path": "scenario_ids",
                "message": "Name at least one saved scenario to simulate.",
            }
        )
    if issues:
        raise SimulationError(422, "invalid_simulation", "The simulation could not start.", issues=issues)
    rows = await _all(
        connection,
        """
        SELECT id, name, inputs, expected FROM app.scenarios
        WHERE workspace_id = %s AND flow_id = %s ORDER BY name, id
        """,
        (workspace_id, flow_id),
    )
    known = {row[0] for row in rows}
    unknown = [str(item) for item in wanted if item not in known]
    if unknown:
        raise SimulationError(
            422,
            "invalid_simulation",
            "The simulation could not start.",
            issues=[
                {
                    "code": "unknown_scenario",
                    "path": "scenario_ids",
                    "message": f"Scenario {item} is not saved on this flow.",
                }
                for item in unknown
            ],
        )
    graph = draft[1] if isinstance(draft[1], Mapping) else {}
    compiled = await ir.compile_graph(connection, graph)
    if not compiled.executable:
        raise SimulationError(
            422,
            "invalid_simulation",
            "The draft does not compile yet.",
            issues=[
                {
                    "code": str(item.get("code", "invalid")),
                    "path": str(item.get("path", "$")),
                    "message": str(item.get("message", "The draft does not compile.")),
                }
                for item in compiled.issues[:20]
            ],
        )
    plan: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    for row in rows:
        if row[0] not in wanted:
            continue
        entry, found = await _plan_for(connection, graph, row)
        problems.extend(found)
        if entry:
            plan.append(entry)
    if problems:
        raise SimulationError(
            422, "invalid_simulation", "The simulation could not start.", issues=problems[:29]
        )
    return await _record_simulation(
        connection,
        user_id,
        workspace_id,
        flow_id,
        draft_revision=int(draft[0]),
        wanted=wanted,
        graph=graph,
        compiled=compiled,
        plan=plan,
    )


def effect_marker(effect_key: str) -> str:
    """The stable marker written beside a provider payload for read-back."""
    return f"ff-sim:{effect_key}"


async def _record_simulation(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    flow_id: uuid.UUID,
    *,
    draft_revision: int,
    wanted: Sequence[uuid.UUID],
    graph: Mapping[str, Any],
    compiled: ir.CompileResult,
    plan: Sequence[Mapping[str, Any]],
) -> SimulationJob:
    digest = request_digest(
        workspace_id=workspace_id, flow_id=flow_id, draft_revision=draft_revision, scenario_ids=wanted
    )
    snapshot = {
        "ir": ir.projection_of(graph),
        "app": compiled.app,
        "decision_identity": compiled.decision_identity,
        "workflow_identity": compiled.workflow_identity,
        "draft_revision": int(draft_revision),
    }
    simulation_id = uuid.uuid4()
    inserted = await _one(
        connection,
        """
        INSERT INTO app.simulations
          (id, workspace_id, flow_id, draft_revision, request_digest, snapshot, plan, created_by)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (workspace_id, flow_id, request_digest) DO NOTHING
        RETURNING id
        """,
        (
            simulation_id,
            workspace_id,
            flow_id,
            int(draft_revision),
            digest,
            Jsonb(dict(snapshot)),
            Jsonb(list(plan)),
            user_id,
        ),
    )
    if inserted is not None:
        return SimulationJob(simulation_id, flow_id, int(draft_revision), digest, "pending", 0, None, None, True)
    existing = await _one(
        connection,
        """
        SELECT id, state, cursor, report_id, result_digest FROM app.simulations
        WHERE workspace_id = %s AND flow_id = %s AND request_digest = %s
        """,
        (workspace_id, flow_id, digest),
    )
    if existing is None:  # pragma: no cover - the conflict guarantees the row
        raise SimulationError(500, "unexpected", "The simulation could not be recorded.")
    return SimulationJob(
        simulation_id=existing[0],
        flow_id=flow_id,
        draft_revision=int(draft_revision),
        request_digest=digest,
        state=str(existing[1]),
        cursor=int(existing[2]),
        report_id=existing[3],
        result_digest=existing[4],
        created=False,
    )


def actions_of(plan: Sequence[Mapping[str, Any]]) -> list[tuple[int, int]]:
    """One ordered action per planned effect: (scenario index, slot)."""
    return [
        (index, slot)
        for index, entry in enumerate(plan)
        for slot in range(len(entry.get("effects") or []))
    ]


def _next_after_scenario(actions: Sequence[tuple[int, int]], cursor: int) -> int:
    """Skip every remaining effect of the scenario the cursor is on."""
    current = actions[cursor][0]
    index = cursor + 1
    while index < len(actions) and actions[index][0] == current:
        index += 1
    return index


@dataclass(frozen=True)
class _Claim:
    state: str
    claim_id: uuid.UUID | None
    effect_id: uuid.UUID | None
    row_id: uuid.UUID | None


async def _claim_business_key(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    scope: str,
    business_key: str,
    payload_digest: str,
    effect_key: str,
) -> _Claim:
    """One key per simulation and scope: exact duplicates return the earlier row.

    A claim records the effect that owns it, so a restarted attempt of that same
    effect resumes its own claim instead of meeting it as a duplicate.
    """
    existing = await _one(
        connection,
        """
        SELECT id, payload_digest, effect_id, row_id, effect_key FROM app.business_claims
        WHERE workspace_id = %s AND simulation_id = %s AND scope = %s AND business_key = %s
        """,
        (workspace_id, simulation_id, scope, business_key),
    )
    if existing is not None:
        if existing[4] == effect_key:
            return _Claim("claimed", existing[0], existing[2], existing[3])
        same = str(existing[1]) == payload_digest
        return _Claim("duplicate" if same else "conflict", existing[0], existing[2], existing[3])
    inserted = await _one(
        connection,
        """
        INSERT INTO app.business_claims
          (workspace_id, simulation_id, scope, business_key, payload_digest, state, effect_key)
        VALUES (%s, %s, %s, %s, %s, 'claimed', %s)
        ON CONFLICT (simulation_id, scope, business_key) DO NOTHING
        RETURNING id
        """,
        (workspace_id, simulation_id, scope, business_key, payload_digest, effect_key),
    )
    if inserted is None:  # a concurrent claim won: read the winner
        return await _claim_business_key(
            connection,
            workspace_id=workspace_id,
            simulation_id=simulation_id,
            scope=scope,
            business_key=business_key,
            payload_digest=payload_digest,
            effect_key=effect_key,
        )
    return _Claim("claimed", inserted[0], None, None)


async def _intent(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    scenario_id: uuid.UUID,
    spec: Mapping[str, Any],
    worker_id: str,
) -> tuple[uuid.UUID, str, int]:
    """Store the possible-send intent, take a lease fence and open one attempt."""
    key = effect_key_for(simulation_id, scenario_id, str(spec["node"]), int(spec["slot"]))
    marker = effect_marker(key)
    payload = {"target": spec["target"], "row": spec.get("row") or {}, "text": spec.get("text")}
    row = await _one(
        connection,
        """
        INSERT INTO app.effects
          (workspace_id, simulation_id, effect_key, scenario_id, node, slot, provider, kind, target,
           business_key, request_digest, payload)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (simulation_id, effect_key) DO NOTHING
        RETURNING id
        """,
        (
            workspace_id,
            simulation_id,
            key,
            scenario_id,
            str(spec["node"]),
            int(spec["slot"]),
            str(spec["provider"]),
            str(spec["kind"]),
            str(spec["target"]),
            spec.get("business_key"),
            str(spec["request_digest"]),
            Jsonb(payload),
        ),
    )
    if row is None:
        row = await _one(
            connection,
            """
            SELECT id FROM app.effects
            WHERE workspace_id = %s AND simulation_id = %s AND effect_key = %s
            """,
            (workspace_id, simulation_id, key),
        )
    effect_id = row[0]
    leased = await _one(
        connection,
        """
        UPDATE app.effects
        SET state = 'attempting', fence = fence + 1, lease_owner = %s,
            lease_until = now() + make_interval(secs => %s), attempts = attempts + 1,
            marker = %s, updated_at = now()
        WHERE workspace_id = %s AND id = %s AND state IN ('intent', 'attempting', 'committed')
        RETURNING fence, attempts
        """,
        (worker_id, LEASE_SECONDS, marker, workspace_id, effect_id),
    )
    if leased is None:
        # Already verified (a replay after the receipt committed) or blocked.
        return effect_id, marker, 0
    fence, attempt = int(leased[0]), int(leased[1])
    await connection.execute(
        """
        INSERT INTO app.effect_attempts
          (workspace_id, effect_id, attempt_number, state, fence, lease_owner, marker)
        VALUES (%s, %s, %s, 'started', %s, %s, %s)
        ON CONFLICT (effect_id, attempt_number) DO NOTHING
        """,
        (workspace_id, effect_id, attempt, fence, worker_id, marker),
    )
    # The simulation is running from the first committed intent, so a worker
    # that dies in the crash window leaves an honest state behind.
    await connection.execute(
        """
        UPDATE app.simulations SET state = 'running', updated_at = now()
        WHERE workspace_id = %s AND id = %s AND state = 'pending'
        """,
        (workspace_id, simulation_id),
    )
    return effect_id, marker, attempt


async def _write_provider(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    effect_id: uuid.UUID,
    spec: Mapping[str, Any],
    marker: str,
    attempt: int,
    dependency: uuid.UUID | None = None,
) -> uuid.UUID:
    """The simulated provider write, committed on its own before any receipt."""
    if spec["kind"] == "append_row":
        payload = {"target": spec["target"], "row": spec.get("row") or {}}
        row = await _one(
            connection,
            """
            INSERT INTO app.sim_rows
              (workspace_id, simulation_id, target, marker, business_key, payload, payload_digest, effect_id)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (simulation_id, marker) DO NOTHING
            RETURNING id
            """,
            (
                workspace_id,
                simulation_id,
                str(spec["target"]),
                marker,
                str(spec.get("business_key") or ""),
                Jsonb(payload),
                str(spec["request_digest"]),
                effect_id,
            ),
        )
        if row is None:
            row = await _one(
                connection,
                "SELECT id FROM app.sim_rows WHERE workspace_id = %s AND simulation_id = %s AND marker = %s",
                (workspace_id, simulation_id, marker),
            )
    else:
        row = await _one(
            connection,
            """
            INSERT INTO app.sim_messages
              (workspace_id, simulation_id, target, marker, text_value, payload_digest, effect_id,
               verified_receipt)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (simulation_id, marker) DO NOTHING
            RETURNING id
            """,
            (
                workspace_id,
                simulation_id,
                str(spec["target"]),
                marker,
                str(spec.get("text") or ""),
                str(spec["request_digest"]),
                effect_id,
                dependency,
            ),
        )
        if row is None:
            row = await _one(
                connection,
                "SELECT id FROM app.sim_messages WHERE workspace_id = %s AND simulation_id = %s AND marker = %s",
                (workspace_id, simulation_id, marker),
            )
    provider_ref = row[0]
    await connection.execute(
        """
        UPDATE app.effects SET state = 'committed', updated_at = now()
        WHERE workspace_id = %s AND id = %s AND state = 'attempting'
        """,
        (workspace_id, effect_id),
    )
    await connection.execute(
        """
        UPDATE app.effect_attempts SET state = 'committed', provider_ref = %s, finished_at = now()
        WHERE workspace_id = %s AND effect_id = %s AND attempt_number = %s
        """,
        (provider_ref, workspace_id, effect_id, attempt),
    )
    return provider_ref


async def _verify_receipt(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    effect_id: uuid.UUID,
    spec: Mapping[str, Any],
    marker: str,
    attempt: int,
) -> dict[str, Any]:
    """Read the marker and payload back and verify the original row."""
    if spec["kind"] == "append_row":
        row = await _one(
            connection,
            "SELECT id, payload, payload_digest FROM app.sim_rows WHERE workspace_id = %s AND simulation_id = %s AND marker = %s",
            (workspace_id, simulation_id, marker),
        )
        recomputed = (
            effect_digest(
                {
                    "kind": "append_row",
                    "provider": "sheets",
                    "target": spec["target"],
                    "business_key": spec.get("business_key"),
                    "row": dict((row[1] or {}).get("row") or {}) if row is not None else {},
                }
            )
            if row is not None
            else ""
        )
    else:
        row = await _one(
            connection,
            "SELECT id, text_value, payload_digest FROM app.sim_messages WHERE workspace_id = %s AND simulation_id = %s AND marker = %s",
            (workspace_id, simulation_id, marker),
        )
        recomputed = (
            effect_digest(
                {
                    "kind": "post_message",
                    "provider": "slack",
                    "target": spec["target"],
                    "text": str(row[1]),
                }
            )
            if row is not None
            else ""
        )
    if row is None:
        return {"state": "blocked", "reason": "receipt_missing"}
    if str(row[2]) != str(spec["request_digest"]) or recomputed != str(spec["request_digest"]):
        return {"state": "blocked", "reason": "receipt_mismatch"}
    await connection.execute(
        """
        UPDATE app.effects
        SET state = 'verified', receipt_id = %s, receipt_digest = %s,
            lease_owner = NULL, lease_until = NULL, updated_at = now()
        WHERE workspace_id = %s AND id = %s AND state = 'committed'
        """,
        (row[0], str(row[2]), workspace_id, effect_id),
    )
    await connection.execute(
        """
        UPDATE app.effect_attempts SET state = 'verified', receipt_digest = %s, finished_at = now()
        WHERE workspace_id = %s AND effect_id = %s AND attempt_number = %s
        """,
        (str(row[2]), workspace_id, effect_id, attempt),
    )
    return {"state": "verified", "receipt_id": str(row[0]), "receipt_digest": str(row[2])}


async def _run_one_effect(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    entry: Mapping[str, Any],
    spec: Mapping[str, Any],
    crash_after: str | None,
    worker_id: str,
    scope: str,
) -> tuple[dict[str, Any] | None, bool]:
    """Run one planned effect; returns the scenario outcome (or None) and whether to stop."""
    scenario_id = uuid.UUID(str(entry["scenario_id"]))
    slot = int(spec["slot"])
    # A dependent effect waits for an affirmatively verified predecessor. An
    # unknown disposition therefore blocks the notification instead of sending.
    if slot > 0:
        previous = await _one(
            connection,
            """
            SELECT state, receipt_id FROM app.effects
            WHERE workspace_id = %s AND simulation_id = %s AND scenario_id = %s AND slot = %s
            """,
            (workspace_id, simulation_id, scenario_id, slot - 1),
        )
        if previous is None or str(previous[0]) != "verified" or previous[1] is None:
            return {"status": "blocked", "reason": "dependency_unverified", "blocked_slot": slot}, True
        dependency = previous[1]
    else:
        dependency = None
    if spec["kind"] == "post_message" and not str(spec.get("text") or "").strip():
        return {"status": "blocked", "reason": "empty_message", "blocked_slot": slot}, True
    claim: _Claim | None = None
    effect_key = effect_key_for(simulation_id, scenario_id, str(spec["node"]), slot)
    async with connection.transaction():
        if spec["kind"] == "append_row":
            claim = await _claim_business_key(
                connection,
                workspace_id=workspace_id,
                simulation_id=simulation_id,
                scope=scope,
                business_key=str(spec.get("business_key") or ""),
                payload_digest=str(spec["request_digest"]),
                effect_key=effect_key,
            )
            if claim.state == "duplicate":
                return {
                    "status": "duplicate",
                    "reason": "business_duplicate",
                    "earlier_effect_id": None if claim.effect_id is None else str(claim.effect_id),
                    "earlier_row_id": None if claim.row_id is None else str(claim.row_id),
                }, True
            if claim.state == "conflict":
                return {
                    "status": "blocked",
                    "reason": "business_key_conflict",
                    "claim_id": str(claim.claim_id),
                }, True
        effect_id, marker, attempt = await _intent(
            connection,
            workspace_id=workspace_id,
            simulation_id=simulation_id,
            scenario_id=scenario_id,
            spec=spec,
            worker_id=worker_id,
        )
    if attempt == 0:
        current = await _one(
            connection,
            "SELECT state FROM app.effects WHERE workspace_id = %s AND id = %s",
            (workspace_id, effect_id),
        )
        if current is not None and str(current[0]) == "verified":
            return None, False
        state = "missing" if current is None else str(current[0])
        return {"status": "blocked", "reason": f"effect_{state}", "blocked_slot": slot}, True
    async with connection.transaction():
        await _write_provider(
            connection,
            workspace_id=workspace_id,
            simulation_id=simulation_id,
            effect_id=effect_id,
            spec=spec,
            marker=marker,
            attempt=attempt,
            dependency=dependency,
        )
    if crash_after == CRASH_AFTER_APPEND and spec["kind"] == "append_row":
        raise SimulatedCrash(
            f"worker stopped after the simulated append committed ({spec['node']}/slot {slot})"
        )
    async with connection.transaction():
        verified = await _verify_receipt(
            connection,
            workspace_id=workspace_id,
            simulation_id=simulation_id,
            effect_id=effect_id,
            spec=spec,
            marker=marker,
            attempt=attempt,
        )
        if verified["state"] == "verified" and claim is not None and claim.claim_id is not None:
            await connection.execute(
                """
                UPDATE app.business_claims SET effect_id = %s, row_id = %s, updated_at = now()
                WHERE workspace_id = %s AND id = %s AND effect_id IS NULL
                """,
                (effect_id, uuid.UUID(str(verified["receipt_id"])), workspace_id, claim.claim_id),
            )
    if verified["state"] != "verified":
        return {
            "status": "blocked",
            "reason": str(verified.get("reason") or "receipt_unverified"),
            "blocked_slot": slot,
        }, True
    return None, False


async def _store_progress(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    cursor: int,
    outcomes: Mapping[str, Any],
) -> None:
    async with connection.transaction():
        await connection.execute(
            """
            UPDATE app.simulations
            SET cursor = %s, outcomes = %s,
                state = CASE WHEN state = 'pending' THEN 'running' ELSE state END,
                updated_at = now()
            WHERE workspace_id = %s AND id = %s
            """,
            (int(cursor), Jsonb(dict(outcomes)), workspace_id, simulation_id),
        )


async def execute_step(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    crash_after: str | None = None,
    worker_id: str = WORKER_ID,
) -> dict[str, Any]:
    """Advance one simulation by one committed action and report its state.

    Each commit boundary is its own transaction: the claim and intent, the
    provider write, the receipt, then the cursor. The crash window sits between
    the provider write and the receipt, so a restart finds the row committed and
    the effect still unverified.
    """
    row = await _one(
        connection,
        """
        SELECT plan, outcomes, state, cursor, flow_id FROM app.simulations
        WHERE workspace_id = %s AND id = %s
        """,
        (workspace_id, simulation_id),
    )
    if row is None:
        raise SimulationError(404, "not_found", "Simulation not found.")
    plan = list(row[0] or [])
    outcomes = dict(row[1] or {})
    state = str(row[2])
    cursor = int(row[3])
    actions = actions_of(plan)
    if state in TERMINAL_STATES:
        done = await _one(
            connection,
            "SELECT report_id, result_digest FROM app.simulations WHERE workspace_id = %s AND id = %s",
            (workspace_id, simulation_id),
        )
        return {
            "state": state,
            "report_id": None if done[0] is None else str(done[0]),
            "result_digest": done[1],
            "cursor": cursor,
        }
    if cursor >= len(actions):
        return await _finalize(connection, workspace_id=workspace_id, simulation_id=simulation_id)
    scenario_index, slot = actions[cursor]
    entry = plan[scenario_index]
    scenario_id = str(entry["scenario_id"])
    recorded = outcomes.get(scenario_id)
    if isinstance(recorded, Mapping) and recorded.get("status") in {"blocked", "duplicate"}:
        next_cursor = _next_after_scenario(actions, cursor)
        await _store_progress(
            connection,
            workspace_id=workspace_id,
            simulation_id=simulation_id,
            cursor=next_cursor,
            outcomes=outcomes,
        )
        return {"state": "running", "cursor": next_cursor}
    outcome, stop = await _run_one_effect(
        connection,
        workspace_id=workspace_id,
        simulation_id=simulation_id,
        entry=entry,
        spec=entry["effects"][slot],
        crash_after=crash_after,
        worker_id=worker_id,
        scope=f"flow:{row[4]}",
    )
    if outcome is not None:
        outcomes[scenario_id] = outcome
    next_cursor = _next_after_scenario(actions, cursor) if stop else cursor + 1
    await _store_progress(
        connection,
        workspace_id=workspace_id,
        simulation_id=simulation_id,
        cursor=next_cursor,
        outcomes=outcomes,
    )
    if next_cursor >= len(actions):
        return await _finalize(connection, workspace_id=workspace_id, simulation_id=simulation_id)
    return {"state": "running", "cursor": next_cursor}


async def run_simulation(
    connection: AsyncConnection,
    *,
    workspace_id: uuid.UUID,
    simulation_id: uuid.UUID,
    crash_after: str | None = None,
    worker_id: str = WORKER_ID,
    max_steps: int = 400,
) -> dict[str, Any]:
    """Drive the plan to a terminal state; safe to call again after a crash."""
    last: dict[str, Any] = {"state": "pending"}
    for _ in range(max_steps):
        last = await execute_step(
            connection,
            workspace_id=workspace_id,
            simulation_id=simulation_id,
            crash_after=crash_after,
            worker_id=worker_id,
        )
        if last["state"] in TERMINAL_STATES:
            return last
    return last


def _scenario_result(
    *,
    entry: Mapping[str, Any],
    outcomes: Mapping[str, Any],
    effects: Sequence[tuple],
    texts: Mapping[str, str],
    node_ids: Sequence[str],
) -> dict[str, Any]:
    """One scenario's expected-versus-actual result, with skipped reasons."""
    sid = str(entry["scenario_id"])
    recorded = outcomes.get(sid) if isinstance(outcomes.get(sid), Mapping) else {}
    by_slot = {int(row[1]): row for row in effects}
    rows = sum(1 for row in effects if row[3] == "append_row" and str(row[7]) == "verified")
    messages = sum(1 for row in effects if row[3] == "post_message" and str(row[7]) == "verified")
    expected = dict(entry.get("expected") or {})
    path = [str(node) for node in (entry.get("path") or [])]
    differences: list[dict[str, Any]] = []
    status, reason = "passed", None
    blocked = entry.get("blocked")
    if blocked:
        status, reason = "blocked", str(blocked.get("reason"))
    elif recorded.get("status") == "blocked":
        status, reason = "blocked", str(recorded.get("reason"))
    elif recorded.get("status") == "duplicate":
        status, reason = "duplicate", "business_duplicate"
    elif str(expected.get("status")) == "blocked":
        status, reason = "blocked", str(expected.get("reason"))
    if status == "passed" and expected.get("status") == "evaluated":
        if int(expected.get("rows", 0)) != rows:
            differences.append({"field": "rows", "expected": int(expected.get("rows", 0)), "actual": rows})
        if int(expected.get("messages", 0)) != messages:
            differences.append(
                {"field": "messages", "expected": int(expected.get("messages", 0)), "actual": messages}
            )
        expected_path = [str(node) for node in (expected.get("path") or [])]
        if expected_path != path:
            differences.append({"field": "path", "expected": expected_path, "actual": path})
        expected_texts = [
            str(item.get("text"))
            for item in (expected.get("effects") or [])
            if str(item.get("kind")) == "post_message"
        ]
        actual_texts = [
            str(texts.get(str(row[8]), ""))
            for row in effects
            if row[3] == "post_message" and str(row[7]) == "verified"
        ]
        if expected_texts != actual_texts:
            differences.append({"field": "message_text", "expected": expected_texts, "actual": actual_texts})
        if differences:
            status = "failed"
    skipped = [
        {"node": node, "reason": "branch_not_taken"} for node in sorted(set(node_ids)) if node not in set(path)
    ]
    for spec in entry.get("effects") or []:
        row = by_slot.get(int(spec["slot"]))
        if row is None or str(row[7]) != "verified":
            skipped.append({"node": str(spec["node"]), "reason": reason or "not_executed"})
    branches = list(entry.get("branches") or [])
    return {
        "scenario_id": sid,
        "name": str(entry.get("name") or ""),
        "status": status,
        "reason": reason,
        "inputs_digest": str(entry.get("inputs_digest") or ""),
        "path": path,
        "branch": branches[0] if branches else None,
        "branches": branches,
        "expected": expected,
        "actual": {
            "status": "blocked" if blocked else "evaluated",
            "path": path,
            "rows": rows,
            "messages": messages,
            "effects": [
                {
                    "slot": int(row[1]),
                    "node": str(row[2]),
                    "kind": str(row[3]),
                    "provider": str(row[4]),
                    "target": str(row[5]),
                    "business_key": row[6],
                    "state": str(row[7]),
                    "marker": row[8],
                    "receipt_id": None if row[9] is None else str(row[9]),
                    "receipt_digest": row[10],
                    "attempts": int(row[11]),
                    "request_digest": str(row[12]),
                    "text": str(texts.get(str(row[8]), "")) if row[3] == "post_message" else None,
                }
                for row in effects
            ],
        },
        "differences": differences,
        "skipped": skipped,
    }


EFFECT_SELECT = """
SELECT scenario_id, slot, node, kind, provider, target, business_key, state, marker,
       receipt_id, receipt_digest, attempts, request_digest
FROM app.effects WHERE workspace_id = %s AND simulation_id = %s
ORDER BY scenario_id, slot
"""


async def _finalize(
    connection: AsyncConnection, *, workspace_id: uuid.UUID, simulation_id: uuid.UUID
) -> dict[str, Any]:
    """Write the immutable report once and close the simulation."""
    row = await _one(
        connection,
        """
        SELECT flow_id, draft_revision, request_digest, plan, outcomes, created_by, report_id,
               result_digest, snapshot
        FROM app.simulations WHERE workspace_id = %s AND id = %s
        """,
        (workspace_id, simulation_id),
    )
    if row is None:
        raise SimulationError(404, "not_found", "Simulation not found.")
    if row[6] is not None:
        return {"state": "completed", "report_id": str(row[6]), "result_digest": row[7]}
    flow_id, draft_revision, request_digest = row[0], int(row[1]), str(row[2])
    plan = list(row[3] or [])
    outcomes = dict(row[4] or {})
    created_by = row[5]
    snapshot = row[8] if isinstance(row[8], Mapping) else {}
    node_ids = [
        str(node.get("id"))
        for node in ((snapshot.get("ir") or {}).get("nodes") or [])
        if isinstance(node, Mapping) and node.get("id")
    ]
    effect_rows = await _all(connection, EFFECT_SELECT, (workspace_id, simulation_id))
    message_rows = await _all(
        connection,
        "SELECT marker, text_value FROM app.sim_messages WHERE workspace_id = %s AND simulation_id = %s",
        (workspace_id, simulation_id),
    )
    texts = {str(item[0]): str(item[1]) for item in message_rows}
    by_scenario: dict[str, list[tuple]] = {}
    for effect in effect_rows:
        by_scenario.setdefault(str(effect[0]), []).append(effect)
    results = [
        _scenario_result(
            entry=entry,
            outcomes=outcomes,
            effects=by_scenario.get(str(entry["scenario_id"]), []),
            texts=texts,
            node_ids=node_ids,
        )
        for entry in plan
    ]
    report_status = "passed"
    if any(item["status"] == "failed" for item in results):
        report_status = "failed"
    elif any(item["status"] == "blocked" for item in results):
        report_status = "blocked"
    costs = {
        "provider_calls": 0,
        "billable_calls": 0,
        "simulated_effects": len(effect_rows),
        "verified_effects": sum(1 for item in effect_rows if str(item[7]) == "verified"),
        "rows": sum(1 for item in effect_rows if item[3] == "append_row" and str(item[7]) == "verified"),
        "messages": sum(
            1 for item in effect_rows if item[3] == "post_message" and str(item[7]) == "verified"
        ),
    }
    result_digest = ir.digest(
        {
            "kind": "flowforge.simulation-report/1",
            "simulation_id": str(simulation_id),
            "flow_id": str(flow_id),
            "draft_revision": draft_revision,
            "request_digest": request_digest,
            "status": report_status,
            "scenarios": [
                {
                    "scenario_id": item["scenario_id"],
                    "status": item["status"],
                    "rows": item["actual"]["rows"],
                    "messages": item["actual"]["messages"],
                    "effects": [
                        [effect["node"], effect["state"]] for effect in item["actual"]["effects"]
                    ],
                }
                for item in results
            ],
        }
    )
    body = {
        "simulation_id": str(simulation_id),
        "flow_id": str(flow_id),
        "draft_revision": draft_revision,
        "request_digest": request_digest,
        "verifier": VERIFIER,
        "status": report_status,
        "result_digest": result_digest,
        "scenarios": results,
        "costs": costs,
    }
    report_id = uuid.uuid4()
    async with connection.transaction():
        await connection.execute(
            """
            INSERT INTO app.test_reports
              (id, workspace_id, flow_id, scenario_id, scenario_revision, draft_revision, verifier,
               status, outcome, created_by, simulation_id, result_digest)
            VALUES (%s, %s, %s, NULL, NULL, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (simulation_id) WHERE simulation_id IS NOT NULL DO NOTHING
            """,
            (
                report_id,
                workspace_id,
                flow_id,
                draft_revision,
                VERIFIER,
                report_status,
                Jsonb(body),
                created_by,
                simulation_id,
                result_digest,
            ),
        )
        await connection.execute(
            """
            UPDATE app.simulations
            SET state = 'completed', report_id = %s, result_digest = %s, updated_at = now()
            WHERE workspace_id = %s AND id = %s AND report_id IS NULL
            """,
            (report_id, result_digest, workspace_id, simulation_id),
        )
    return {"state": "completed", "report_id": str(report_id), "result_digest": result_digest}


async def read_report(
    connection: AsyncConnection, user_id: uuid.UUID, workspace_id: uuid.UUID, report_id: uuid.UUID
) -> dict[str, Any]:
    """Member read of one immutable simulation report."""
    if await accounts._membership_role(connection, workspace_id, user_id) is None:
        raise SimulationError(404, "not_found", "Test report not found.")
    row = await _one(
        connection,
        """
        SELECT id, flow_id, draft_revision, verifier, status, outcome, result_digest, simulation_id,
               created_at
        FROM app.test_reports
        WHERE workspace_id = %s AND id = %s AND simulation_id IS NOT NULL
        """,
        (workspace_id, report_id),
    )
    if row is None:
        raise SimulationError(404, "not_found", "Test report not found.")
    outcome = dict(row[5] or {})
    return {
        "report_id": row[0],
        "flow_id": row[1],
        "draft_revision": int(row[2]),
        "verifier": str(row[3]),
        "status": str(row[4]),
        "result_digest": row[6],
        "simulation_id": row[7],
        "created_at": row[8],
        "request_digest": outcome.get("request_digest"),
        "scenarios": outcome.get("scenarios") or [],
        "costs": outcome.get("costs") or {},
    }
