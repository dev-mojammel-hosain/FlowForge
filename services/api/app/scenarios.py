"""Saved scenarios and typed sample values for the workflow editor (B17).

A scenario is bound to the compiled B15 draft: the graph must compile first, the
sample inputs are typed against the pinned capability output schema of the
producers they name, and integer money stays an integer number of minor units.
Pasted executable expressions are refused, a boolean is never an integer and a
missing or mismatched currency stops before any effect is expected.

The expected path and effects are computed deterministically from the closed
`flowforge.arg/1` grammar. Nothing is executed: no provider is called and no
simulation state exists yet, which is why the report table stores `not_run`
records only and the editor keeps execution disabled.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping

from psycopg import AsyncConnection, AsyncCursor, errors
from psycopg.types.json import Jsonb

from . import accounts, capability_schema, ir, media, proposals

BUILDER_ROLES = frozenset({"owner", "admin", "builder"})
VERIFIER = "flowforge.expect/1"
MONEY_FIELDS = frozenset({"amount_minor", "budget_minor"})
OPERATORS = ("gt", "gte", "lt", "lte", "eq")
MAX_NAME = 120
MAX_TEXT = 120
MAX_SCENARIOS = 50
CURRENCY = capability_schema.CURRENCY


class ScenarioMissing(Exception):
    """Neutral 404 for a missing or foreign scenario, flow or draft."""


class ScenarioConflict(Exception):
    """The scenario moved on; the caller's revision is stale."""

    def __init__(self, current_revision: int) -> None:
        super().__init__(f"current revision is {current_revision}")
        self.current_revision = current_revision


class ScenarioNameTaken(Exception):
    """Another scenario in this flow already uses that name."""


class ScenarioInvalid(Exception):
    """Typed issues: either the draft does not compile or a sample value is wrong."""

    def __init__(self, issues: list[dict[str, Any]]) -> None:
        super().__init__("scenario is not valid")
        self.issues = issues


@dataclass(frozen=True)
class ScenarioView:
    id: uuid.UUID
    flow_id: uuid.UUID
    name: str
    inputs: dict[str, Any]
    expected: dict[str, Any]
    revision: int
    computed_revision: int
    status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Preview:
    expected: dict[str, Any]
    issues: list[dict[str, Any]]
    condition: dict[str, Any] | None
    draft_revision: int


def issue(code: str, path: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "path": path, "message": message, **extra}


async def _one(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> tuple | None:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return await cursor.fetchone()


async def _all(connection: AsyncConnection, sql: str, params: tuple[object, ...] = ()) -> list[tuple]:
    cursor: AsyncCursor = await connection.execute(sql, params)
    return list(await cursor.fetchall())


def _require_builder(role: str | None) -> None:
    if role is None:
        raise accounts.WorkspaceMissing()
    if role not in BUILDER_ROLES:
        raise accounts.RoleForbidden()


def _nodes(graph: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    nodes: dict[str, dict[str, Any]] = {}
    for node in graph.get("nodes") or []:
        if isinstance(node, Mapping) and isinstance(node.get("id"), str) and isinstance(node.get("op"), str):
            args = node.get("args")
            nodes[node["id"]] = {
                "id": node["id"],
                "op": node["op"],
                "args": dict(args) if isinstance(args, Mapping) else {},
            }
    return nodes


def _edges(graph: Mapping[str, Any]) -> dict[tuple[str, str], str]:
    edges: dict[tuple[str, str], str] = {}
    for edge in graph.get("edges") or []:
        if (
            isinstance(edge, Mapping)
            and isinstance(edge.get("from"), str)
            and isinstance(edge.get("to"), str)
            and isinstance(edge.get("port"), str)
        ):
            edges[(edge["from"], edge["port"])] = edge["to"]
    return edges


def _infer_app(nodes: Mapping[str, Mapping[str, Any]]) -> str:
    keys = {str(node["op"]).split("@", 1)[0] for node in nodes.values()}
    return "lead-qualification" if "input.record" in keys else "invoice-intake"


async def _cards(
    connection: AsyncConnection, app: str, nodes: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    cards: dict[str, dict[str, Any]] = {}
    for op in sorted({str(node["op"]) for node in nodes.values()}):
        match = ir.OP_NAME.fullmatch(op)
        version = int(match.group(2)) if match else 0
        try:
            cards[op] = await proposals.resolve_capability(connection, app, op, version=version)
        except media.MediaError:
            continue
    return cards


def field_kinds(
    nodes: Mapping[str, Mapping[str, Any]], cards: Mapping[str, Mapping[str, Any]]
) -> dict[str, str]:
    """Every `producer.field` a scenario sample may name, with its declared kind."""
    kinds: dict[str, str] = {}
    for node_id, node in nodes.items():
        card = cards.get(str(node["op"]))
        if card is None:
            continue
        for field, kind in (card.get("output_schema") or {}).items():
            if isinstance(kind, str):
                kinds[f"{node_id}.{field}"] = kind
    return kinds


def _int_issues(name: str, value: Any, leaf: str) -> list[dict[str, Any]]:
    if type(value) is not int:
        return [
            issue(
                "wrong_type",
                f"inputs.{name}",
                "That field needs a whole number; decimals and booleans are refused.",
            )
        ]
    if abs(value) > ir.MAX_SAFE_INT:
        return [issue("out_of_bounds", f"inputs.{name}", "That number is larger than a safe integer.")]
    if leaf in MONEY_FIELDS and value < 0:
        return [issue("invalid_money", f"inputs.{name}", "Money must not be negative.")]
    if leaf == "score" and not 0 <= value <= 100:
        return [issue("out_of_bounds", f"inputs.{name}", "A lead score is between 0 and 100.")]
    return []


def _text_issues(name: str, value: Any, leaf: str) -> list[dict[str, Any]]:
    if not isinstance(value, str):
        return [issue("wrong_type", f"inputs.{name}", "That field needs text.")]
    if capability_schema.EXPRESSION.search(value):
        return [
            issue(
                "untrusted_expression",
                f"inputs.{name}",
                "That looks like code or a link, not a sample value.",
            )
        ]
    if leaf == "currency":
        if CURRENCY.fullmatch(value) is None:
            return [issue("invalid_currency", f"inputs.{name}", "Use a three-letter currency such as USD.")]
        return []
    if leaf == "issue_date":
        digits = value[:4] + value[5:7] + value[8:]
        if len(value) != 10 or value[4] != "-" or value[7] != "-" or not digits.isdigit():
            return [issue("invalid_pattern", f"inputs.{name}", "Use a date shaped YYYY-MM-DD.")]
        return []
    if not 1 <= len(value) <= MAX_TEXT:
        return [issue("out_of_bounds", f"inputs.{name}", f"Use 1 to {MAX_TEXT} characters.")]
    return []


def validate_inputs(kinds: Mapping[str, str], inputs: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Type one scenario's sample values against the declared producer fields."""
    if not isinstance(inputs, Mapping):
        return {}, [issue("wrong_type", "inputs", "Sample values must be an object of typed fields.")]
    issues: list[dict[str, Any]] = []
    clean: dict[str, Any] = {}
    for name in sorted(inputs):
        value = inputs[name]
        if not isinstance(name, str) or name not in kinds:
            issues.append(issue("unknown_field", f"inputs.{name}", "That field is not produced by any step."))
            continue
        leaf = name.rsplit(".", 1)[-1]
        kind = kinds[name]
        if kind == "integer":
            found = _int_issues(name, value, leaf)
        elif kind == "object":
            found = [issue("wrong_type", f"inputs.{name}", "A document is a variable, not a sample value.")]
        elif kind == "date":
            found = _text_issues(name, value, "issue_date")
        else:
            found = _text_issues(name, value, leaf)
        issues.extend(found)
        if not found:
            clean[name] = value
    if len(clean) > 200:
        issues.append(issue("too_many_inputs", "inputs", "A scenario names at most 200 sample fields."))
    return clean, issues


def _apply(operator: str, left: Any, right: Any) -> bool | None:
    if operator not in OPERATORS:
        return None
    if operator in {"gt", "gte", "lt", "lte"}:
        if type(left) is not int or type(right) is not int:
            return None
        if operator == "gt":
            return left > right
        if operator == "gte":
            return left >= right
        if operator == "lt":
            return left < right
        return left <= right
    return left == right


def format_minor(minor: int) -> str:
    """Plain `1000.00`: no thousands separator, integer arithmetic only."""
    sign = "-" if minor < 0 else ""
    value = abs(int(minor))
    return f"{sign}{value // 100}.{value % 100:02d}"


def _operand(operand: Any, inputs: Mapping[str, Any]) -> tuple[Any, str | None]:
    """Resolve one comparison operand to a sample value or a literal."""
    if isinstance(operand, Mapping) and len(operand) == 1:
        key, inner = next(iter(operand.items()))
        if key in {"ref", "$ref"} and isinstance(inner, str):
            if inner not in inputs:
                return None, inner
            return inputs[inner], None
        if key == "literal":
            return inner, None
    if isinstance(operand, (int, str)) and not isinstance(operand, bool):
        return operand, None
    return None, None


def _render(value: Any, inputs: Mapping[str, Any]) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping) and len(value) == 1:
        key, inner = next(iter(value.items()))
        if key in {"ref", "$ref"} and isinstance(inner, str):
            return str(inputs.get(inner, ""))
        if key == "literal":
            return str(inner)
        if key == "concat" and isinstance(inner, list):
            return "".join(_render(part, inputs) for part in inner)
        if key == "money_2dp":
            resolved, missing = _operand(inner, inputs)
            if missing is not None or resolved is None:
                return ""
            if type(resolved) is int:
                return format_minor(resolved)
            return str(resolved)
    return ""


def _all_refs(graph: Mapping[str, Any]) -> list[str]:
    names: list[str] = []
    for node in graph.get("nodes") or []:
        if isinstance(node, Mapping):
            args = node.get("args")
            if isinstance(args, Mapping):
                names.extend(name for _path, name in ir._refs(args))
    return names


def _money_block(
    kinds: Mapping[str, str], inputs: Mapping[str, Any], policy: Mapping[str, Any], refs: list[str]
) -> tuple[set[str], str | None]:
    """Missing currency samples and a currency that differs from the policy."""
    missing: set[str] = set()
    producers = {
        name.split(".", 1)[0]
        for name in refs
        if "." in name and name.rsplit(".", 1)[-1] in MONEY_FIELDS | {"currency"}
    }
    policy_currency = policy.get("currency")
    for producer in sorted(producers):
        currency_field = f"{producer}.currency"
        if currency_field not in kinds:
            continue
        if currency_field not in inputs:
            missing.add(currency_field)
            continue
        if isinstance(policy_currency, str) and inputs[currency_field] != policy_currency:
            return missing, "currency_mismatch"
    return missing, None


def _blocked(
    reason: str,
    path: list[str],
    effects: list[dict[str, Any]],
    missing: set[str],
    operator: str | None,
    threshold: int | None,
) -> dict[str, Any]:
    return {
        "verifier": VERIFIER,
        "status": "blocked",
        "reason": reason,
        "path": path,
        "effects": effects,
        "rows": sum(1 for item in effects if item["kind"] == "append_row"),
        "messages": sum(1 for item in effects if item["kind"] == "post_message"),
        "missing_inputs": sorted(missing),
        "operator": operator,
        "threshold_minor": threshold,
    }


def evaluate(graph: Mapping[str, Any], kinds: Mapping[str, str], inputs: Mapping[str, Any]) -> dict[str, Any]:
    """Walk the closed graph with typed sample values and report the expected path.

    No effect is executed. A missing sample or a currency that differs from the
    policy stops the walk before any effect is expected.
    """
    nodes = _nodes(graph)
    edges = _edges(graph)
    policy = graph.get("policy") if isinstance(graph.get("policy"), Mapping) else {}
    uses_money = any(name.rsplit(".", 1)[-1] in MONEY_FIELDS for name in _all_refs(graph)) or (
        "money_2dp" in str(graph)
    )
    if uses_money and not isinstance(policy.get("currency"), str):
        return _blocked("currency_missing", [], [], set(), None, None)

    incoming: dict[str, int] = {node_id: 0 for node_id in nodes}
    for (_source, _port), target in edges.items():
        if target in incoming:
            incoming[target] += 1
    starts = sorted(node_id for node_id, count in incoming.items() if count == 0)
    if len(starts) != 1:
        return _blocked("draft_uncompilable", [], [], set(), None, None)

    path: list[str] = []
    effects: list[dict[str, Any]] = []
    missing: set[str] = set()
    operator_seen: str | None = None
    threshold_seen: int | None = None
    node: str | None = starts[0]
    guard = 0
    while node is not None and guard < 64:
        guard += 1
        info = nodes.get(node)
        if info is None:
            return _blocked("draft_uncompilable", path, effects, missing, operator_seen, threshold_seen)
        path.append(node)
        op = str(info["op"]).split("@", 1)[0]
        args = info["args"]
        if op == "condition.if":
            predicate = args.get("predicate")
            if not isinstance(predicate, Mapping) or len(predicate) != 1:
                return _blocked("draft_uncompilable", path, effects, missing, operator_seen, threshold_seen)
            operator, operands = next(iter(predicate.items()))
            if operator not in OPERATORS or not isinstance(operands, list) or len(operands) != 2:
                return _blocked("draft_uncompilable", path, effects, missing, operator_seen, threshold_seen)
            left, left_missing = _operand(operands[0], inputs)
            right, right_missing = _operand(operands[1], inputs)
            if left_missing is not None:
                missing.add(left_missing)
            if right_missing is not None:
                missing.add(right_missing)
            refs = [name for _path, name in ir._refs(predicate)]
            currency_missing, block = _money_block(kinds, inputs, policy, refs)
            missing |= currency_missing
            threshold = next((value for value in (right, left) if type(value) is int), None)
            if block is not None:
                return _blocked(block, path, effects, missing, str(operator), threshold)
            if missing:
                return _blocked("missing_input", path, effects, missing, str(operator), threshold)
            operator_seen = str(operator)
            threshold_seen = threshold
            result = _apply(str(operator), left, right)
            if result is None:
                return _blocked("wrong_type", path, effects, missing, operator_seen, threshold_seen)
            node = edges.get((node, "true" if result else "false"))
            continue
        refs = [name for _path, name in ir._refs(args)]
        currency_missing, block = _money_block(kinds, inputs, policy, refs)
        missing |= currency_missing
        # A document reference is supplied by the run, never by a sample value.
        missing |= {name for name in refs if name not in inputs and kinds.get(name) != "object"}
        if block is not None:
            return _blocked(block, path, effects, missing, operator_seen, threshold_seen)
        if missing:
            return _blocked("missing_input", path, effects, missing, operator_seen, threshold_seen)
        if op == "sheets.append":
            target = args.get("target")
            target_name = target.get("literal") if isinstance(target, Mapping) else target
            effects.append(
                {"node": node, "kind": "append_row", "target": target_name if isinstance(target_name, str) else ""}
            )
        elif op == "slack.post":
            target = args.get("target")
            target_name = target.get("literal") if isinstance(target, Mapping) else target
            effects.append(
                {
                    "node": node,
                    "kind": "post_message",
                    "target": target_name if isinstance(target_name, str) else "",
                    "text": _render(args.get("text"), inputs),
                }
            )
        elif op == "finish":
            break
        node = edges.get((node, "next"))

    return {
        "verifier": VERIFIER,
        "status": "evaluated",
        "reason": None,
        "path": path,
        "effects": effects,
        "rows": sum(1 for item in effects if item["kind"] == "append_row"),
        "messages": sum(1 for item in effects if item["kind"] == "post_message"),
        "missing_inputs": sorted(missing),
        "operator": operator_seen,
        "threshold_minor": threshold_seen,
    }


def boundary_cases(threshold_minor: int, operator: str) -> list[dict[str, Any]]:
    """Below, at and above a threshold; only equality depends on the operator."""
    cases: list[dict[str, Any]] = []
    for delta, position in ((-1, "below"), (0, "at"), (1, "above")):
        amount = threshold_minor + delta
        cases.append(
            {"position": position, "amount_minor": amount, "triggers": bool(_apply(operator, amount, threshold_minor))}
        )
    return cases


def _literal_int(operand: Any) -> int | None:
    if type(operand) is int and not isinstance(operand, bool):
        return operand
    if isinstance(operand, Mapping) and len(operand) == 1 and "literal" in operand:
        inner = operand["literal"]
        if type(inner) is int and not isinstance(inner, bool):
            return inner
    return None


def condition_target(graph: Mapping[str, Any]) -> dict[str, Any] | None:
    """The first threshold condition: the comparison the boundary generator varies."""
    nodes = _nodes(graph)
    for node_id in sorted(nodes):
        info = nodes[node_id]
        if str(info["op"]).split("@", 1)[0] != "condition.if":
            continue
        predicate = info["args"].get("predicate")
        if not isinstance(predicate, Mapping) or len(predicate) != 1:
            continue
        operator, operands = next(iter(predicate.items()))
        if operator not in OPERATORS or not isinstance(operands, list) or len(operands) != 2:
            continue
        for index in (0, 1):
            threshold = _literal_int(operands[index])
            if threshold is None:
                continue
            other = operands[1 - index]
            ref: str | None = None
            if isinstance(other, Mapping):
                raw = other.get("ref") if isinstance(other.get("ref"), str) else other.get("$ref")
                ref = raw if isinstance(raw, str) else None
            if ref is not None:
                return {
                    "node": node_id,
                    "ref": ref,
                    "operator": operator,
                    "threshold_minor": threshold,
                    "cases": boundary_cases(threshold, operator),
                }
    return None


async def expectation_for(
    connection: AsyncConnection, graph: Mapping[str, Any], inputs: Any
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    """Compile the draft, type the sample values and compute the expected effects.

    Returns the expectation, typed issues and the cleaned sample values; a draft
    that does not compile yet produces no expectation at all.
    """
    result = await ir.compile_graph(connection, graph)
    if not result.executable:
        issues = [
            {
                "code": str(item.get("code", "invalid")),
                "path": str(item.get("path", "$")),
                "message": str(item.get("message", "The draft does not compile yet.")),
            }
            for item in result.issues[:20]
        ]
        if not issues:
            issues = [issue("draft_uncompilable", "$", "The draft does not compile yet.")]
        return {}, issues, {}
    nodes = _nodes(graph)
    cards = await _cards(connection, _infer_app(nodes), nodes)
    kinds = field_kinds(nodes, cards)
    clean, issues = validate_inputs(kinds, inputs)
    if issues:
        return {}, issues, {}
    return evaluate(graph, kinds, clean), [], clean


async def _draft(connection: AsyncConnection, workspace_id: uuid.UUID, flow_id: uuid.UUID) -> tuple[int, dict[str, Any]] | None:
    row = await _one(
        connection,
        "SELECT revision, graph FROM app.drafts WHERE workspace_id = %s AND flow_id = %s",
        (workspace_id, flow_id),
    )
    if row is None:
        return None
    return int(row[0]), row[1] if isinstance(row[1], Mapping) else {}


async def _flow_exists(connection: AsyncConnection, workspace_id: uuid.UUID, flow_id: uuid.UUID) -> bool:
    row = await _one(
        connection,
        "SELECT 1 FROM app.flows WHERE workspace_id = %s AND id = %s",
        (workspace_id, flow_id),
    )
    return row is not None


def _view(row: tuple, draft_revision: int) -> ScenarioView:
    computed = int(row[6])
    return ScenarioView(
        id=row[0],
        flow_id=row[1],
        name=row[2],
        inputs=dict(row[3]) if isinstance(row[3], Mapping) else {},
        expected=dict(row[4]) if isinstance(row[4], Mapping) else {},
        revision=int(row[5]),
        computed_revision=computed,
        status="ready" if computed == draft_revision else "stale",
        created_at=row[7],
        updated_at=row[8],
    )


SCENARIO_SELECT = """
SELECT id, flow_id, name, inputs, expected, revision, computed_revision, created_at, updated_at
FROM app.scenarios
WHERE workspace_id = %s
"""


def _name_issues(name: Any) -> tuple[str, list[dict[str, Any]]]:
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= MAX_NAME:
        return "", [issue("invalid_name", "name", f"Use a scenario name of 1 to {MAX_NAME} characters.")]
    cleaned = " ".join(name.strip().split())
    if capability_schema.EXPRESSION.search(cleaned):
        return "", [issue("untrusted_expression", "name", "That name looks like code, not a label.")]
    return cleaned, []


async def list_scenarios(
    connection: AsyncConnection, user_id: uuid.UUID, workspace_id: uuid.UUID, flow_id: uuid.UUID
) -> tuple[int, list[ScenarioView]]:
    """Member read: every saved scenario in this flow with its readiness against the draft."""
    if await accounts._membership_role(connection, workspace_id, user_id) is None:
        raise accounts.WorkspaceMissing()
    if not await _flow_exists(connection, workspace_id, flow_id):
        raise ScenarioMissing()
    draft = await _draft(connection, workspace_id, flow_id)
    if draft is None:
        raise ScenarioMissing()
    rows = await _all(
        connection,
        f"{SCENARIO_SELECT} AND flow_id = %s ORDER BY updated_at DESC, name",
        (workspace_id, flow_id),
    )
    return draft[0], [_view(row, draft[0]) for row in rows]


async def preview_scenario(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    flow_id: uuid.UUID,
    *,
    inputs: Any,
) -> Preview:
    """Compute the expected effects of unsaved sample values; nothing is stored."""
    _require_builder(await accounts._membership_role(connection, workspace_id, user_id))
    if not await _flow_exists(connection, workspace_id, flow_id):
        raise ScenarioMissing()
    draft = await _draft(connection, workspace_id, flow_id)
    if draft is None:
        raise ScenarioMissing()
    expected, issues, _clean = await expectation_for(connection, draft[1], inputs)
    return Preview(expected, issues, condition_target(draft[1]), draft[0])


async def create_scenario(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    flow_id: uuid.UUID,
    *,
    name: Any,
    inputs: Any,
) -> ScenarioView:
    """Builder create: one scenario with typed samples and its computed expectation."""
    _require_builder(await accounts._membership_role(connection, workspace_id, user_id))
    if not await _flow_exists(connection, workspace_id, flow_id):
        raise ScenarioMissing()
    draft = await _draft(connection, workspace_id, flow_id)
    if draft is None:
        raise ScenarioMissing()
    cleaned, issues = _name_issues(name)
    expected, input_issues, clean_inputs = await expectation_for(connection, draft[1], inputs)
    if issues or input_issues:
        raise ScenarioInvalid([*issues, *input_issues])
    count = await _one(
        connection, "SELECT count(*) FROM app.scenarios WHERE workspace_id = %s AND flow_id = %s", (workspace_id, flow_id)
    )
    if count is not None and int(count[0]) >= MAX_SCENARIOS:
        raise ScenarioInvalid([issue("scenario_limit", "name", f"A flow holds at most {MAX_SCENARIOS} scenarios.")])
    try:
        inserted = await _one(
            connection,
            """
            INSERT INTO app.scenarios
              (workspace_id, flow_id, name, inputs, expected, computed_revision, created_by, updated_by)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id, flow_id, name, inputs, expected, revision, computed_revision, created_at, updated_at
            """,
            (
                workspace_id,
                flow_id,
                cleaned,
                Jsonb(clean_inputs),
                Jsonb(expected),
                draft[0],
                user_id,
                user_id,
            ),
        )
    except errors.UniqueViolation as exc:
        raise ScenarioNameTaken() from exc
    if inserted is None:  # pragma: no cover - the insert returns a row or raises
        raise ScenarioMissing()
    return _view(inserted, draft[0])


async def update_scenario(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    scenario_id: uuid.UUID,
    *,
    expected_revision: int,
    name: Any | None,
    inputs: Any | None,
) -> ScenarioView:
    """Compare-and-set edit: a stale revision changes nothing and says so."""
    _require_builder(await accounts._membership_role(connection, workspace_id, user_id))
    current = await _one(connection, f"{SCENARIO_SELECT} AND id = %s", (workspace_id, scenario_id))
    if current is None:
        raise ScenarioMissing()
    if int(current[5]) != expected_revision:
        raise ScenarioConflict(int(current[5]))
    draft = await _draft(connection, workspace_id, current[1])
    if draft is None:
        raise ScenarioMissing()
    issues: list[dict[str, Any]] = []
    next_name = current[2]
    if name is not None:
        next_name, name_issues = _name_issues(name)
        issues.extend(name_issues)
    next_inputs = current[3] if inputs is None else inputs
    expected, input_issues, clean_inputs = await expectation_for(connection, draft[1], next_inputs)
    issues.extend(input_issues)
    if issues:
        raise ScenarioInvalid(issues)
    try:
        updated = await _one(
            connection,
            """
            UPDATE app.scenarios
            SET name = %s, inputs = %s, expected = %s, computed_revision = %s,
                revision = revision + 1, updated_by = %s, updated_at = now()
            WHERE workspace_id = %s AND id = %s AND revision = %s
            RETURNING id, flow_id, name, inputs, expected, revision, computed_revision, created_at, updated_at
            """,
            (
                next_name,
                Jsonb(clean_inputs),
                Jsonb(expected),
                draft[0],
                user_id,
                workspace_id,
                scenario_id,
                expected_revision,
            ),
        )
    except errors.UniqueViolation as exc:
        raise ScenarioNameTaken() from exc
    if updated is None:
        fresh = await _one(
            connection, "SELECT revision FROM app.scenarios WHERE workspace_id = %s AND id = %s", (workspace_id, scenario_id)
        )
        if fresh is None:
            raise ScenarioMissing()
        raise ScenarioConflict(int(fresh[0]))
    return _view(updated, draft[0])


async def delete_scenario(
    connection: AsyncConnection,
    user_id: uuid.UUID,
    workspace_id: uuid.UUID,
    scenario_id: uuid.UUID,
    *,
    expected_revision: int,
) -> int:
    """Conditional delete: only the revision the caller saw is removed."""
    _require_builder(await accounts._membership_role(connection, workspace_id, user_id))
    deleted = await _one(
        connection,
        "DELETE FROM app.scenarios WHERE workspace_id = %s AND id = %s AND revision = %s RETURNING revision",
        (workspace_id, scenario_id, expected_revision),
    )
    if deleted is None:
        fresh = await _one(
            connection, "SELECT revision FROM app.scenarios WHERE workspace_id = %s AND id = %s", (workspace_id, scenario_id)
        )
        if fresh is None:
            raise ScenarioMissing()
        raise ScenarioConflict(int(fresh[0]))
    return int(deleted[0])
