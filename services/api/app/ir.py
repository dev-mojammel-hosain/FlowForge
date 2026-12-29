"""Typed flow IR validation, compilation and canonical identities (B15).

The IR is a closed graph, not free-form JSON: one start input, directed acyclic
edges, a named branch port on every condition, one terminal `finish`, and typed
references that only point at a producer that dominates the consumer. Argument
values reuse the single `flowforge.arg/1` validator: `ref`, `literal`, `concat`,
`money_2dp` and allowlisted predicates are the only executable forms, and no
arbitrary expression is ever evaluated.

Canonicalization is versioned with the IR. Design coordinates and labels are not
part of the behavior identity: `decision_identity` covers the executable graph and
policy, while `workflow_identity` also covers the human name. Python and the
generated TypeScript module compile the same vectors to the same bytes and hashes.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping

from psycopg import AsyncConnection

from . import capability_schema, media, proposals

IR_SCHEMA = "flowforge.ir/1"
MAX_NODES = 30
MAX_EDGES = 50
MAX_PATHS = 10
MAX_EFFECTS = 5
MAX_SAFE_INT = 2**53 - 1
NODE_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
OP_NAME = re.compile(r"^([a-z][a-z0-9_.]*)@([0-9]+)$")
CURRENCY = re.compile(r"^[A-Z]{3}$")
POLICY_KEYS = frozenset({"approval", "business_key", "on_missing", "currency", "allowed_targets"})
TOP_KEYS = frozenset({"schema", "name", "trigger", "policy", "nodes", "edges"})
TRIGGER_ACCEPT = frozenset({"upload_pdf", "drive_pdf", "record"})
ON_MISSING = frozenset({"request_correction", "stop"})
INPUT_OPS = frozenset({"input.document", "input.record"})
EFFECT_OPS = frozenset({"sheets.append", "slack.post"})
NUMERIC_FIELDS = frozenset({"amount_minor", "budget_minor", "score"})
MONEY_FIELDS = frozenset({"amount_minor", "budget_minor"})


class IrRefused(Exception):
    """A typed refusal with a stable code and status."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CompileResult:
    app: str
    issues: list[dict[str, Any]]
    executable: bool
    projection: dict[str, Any]
    workflow_identity: str
    decision_identity: str
    canonical_bytes: bytes


def lag(code: str, path: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "path": path, "message": message, **extra}


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    seen: set[str] = set()
    for key, _value in pairs:
        if key in seen:
            raise ValueError(f"duplicate JSON key: {key}")
        seen.add(key)
    return dict(pairs)


def _strict_int(text: str) -> int:
    value = int(text)
    if abs(value) > MAX_SAFE_INT:
        raise ValueError("unsafe integer")
    return value


def _reject_float(_text: str) -> Any:
    raise ValueError("floats are not allowed")


def _reject_constant(text: str) -> Any:
    raise ValueError(f"invalid JSON constant: {text}")


def loads_strict(text: str) -> Any:
    """Parse JSON while refusing duplicate keys, floats and integers beyond 2^53-1."""
    return json.loads(
        text,
        object_pairs_hook=_pairs,
        parse_int=_strict_int,
        parse_float=_reject_float,
        parse_constant=_reject_constant,
    )


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        if abs(value) > MAX_SAFE_INT:
            raise ValueError("unsafe integer")
        return value
    if isinstance(value, float):
        raise ValueError("floats are not allowed")
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    raise ValueError(f"unsupported JSON value: {type(value).__name__}")


def canonical_bytes(value: Any) -> bytes:
    """Sorted keys, no insignificant whitespace, UTF-8, integers only."""
    return json.dumps(_plain(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _issue(issues: list[dict[str, Any]], code: str, path: str, message: str, **extra: Any) -> None:
    issues.append(lag(code, path, message, **extra))


def _closed(
    value: Mapping[str, Any], allowed: set[str] | frozenset[str], path: str, issues: list[dict[str, Any]]
) -> None:
    for key in sorted(set(value) - set(allowed)):
        _issue(issues, "unknown_key", f"{path}.{key}", "That key is not part of the closed IR.")


def _refs(value: Any, path: str = "") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(value, Mapping) and len(value) == 1:
        key, inner = next(iter(value.items()))
        if key in {"ref", "$ref"} and isinstance(inner, str):
            return [(path, inner)]
        if key == "concat" and isinstance(inner, list):
            for index, part in enumerate(inner):
                found.extend(_refs(part, f"{path}.concat[{index}]"))
            return found
        if key == "money_2dp":
            return _refs(inner, f"{path}.money_2dp")
        if key in {"gt", "gte", "lt", "lte", "eq"} and isinstance(inner, list):
            for index, part in enumerate(inner):
                found.extend(_refs(part, f"{path}.{key}[{index}]"))
            return found
    if isinstance(value, Mapping):
        for key, item in value.items():
            found.extend(_refs(item, f"{path}.{key}" if path else str(key)))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found.extend(_refs(item, f"{path}[{index}]"))
    return found


def _structure(graph: Any, issues: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not isinstance(graph, Mapping):
        _issue(issues, "invalid_root", "$", "The graph must be a JSON object.")
        return None
    _closed(graph, TOP_KEYS, "$", issues)
    if graph.get("schema") != IR_SCHEMA:
        _issue(issues, "unsupported_schema", "$.schema", f"The schema must be {IR_SCHEMA}.")
    name = graph.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        _issue(issues, "invalid_name", "$.name", "A flow needs a name of 1 to 120 characters.")
    trigger = graph.get("trigger")
    if not isinstance(trigger, Mapping):
        _issue(issues, "invalid_trigger", "$.trigger", "A trigger object is required.")
    else:
        _closed(trigger, {"kind", "accept"}, "$.trigger", issues)
        if trigger.get("kind") != "manual":
            _issue(issues, "invalid_trigger", "$.trigger.kind", "Only the manual trigger is supported.")
        accept = trigger.get("accept")
        if (
            not isinstance(accept, list)
            or not accept
            or len(accept) > 10
            or any(item not in TRIGGER_ACCEPT for item in accept)
        ):
            _issue(issues, "invalid_trigger", "$.trigger.accept", "Choose supported accepted inputs.")
    policy = graph.get("policy")
    if not isinstance(policy, Mapping):
        _issue(issues, "invalid_policy", "$.policy", "A policy object is required.")
    else:
        _closed(policy, POLICY_KEYS, "$.policy", issues)
    raw_nodes = graph.get("nodes")
    raw_edges = graph.get("edges")
    if not isinstance(raw_nodes, list) or not 1 <= len(raw_nodes) <= MAX_NODES:
        _issue(issues, "invalid_nodes", "$.nodes", "A graph needs between 1 and 30 nodes.")
        return None
    if not isinstance(raw_edges, list) or len(raw_edges) > MAX_EDGES:
        _issue(issues, "invalid_edges", "$.edges", "A graph needs at most 50 edges.")
        return None

    nodes: dict[str, dict[str, Any]] = {}
    ops: dict[str, str] = {}
    for index, node in enumerate(raw_nodes):
        path = f"nodes[{index}]"
        if not isinstance(node, Mapping):
            _issue(issues, "invalid_node", path, "A node must be an object.")
            continue
        _closed(node, {"id", "op", "args"}, path, issues)
        node_id = node.get("id")
        if not isinstance(node_id, str) or NODE_ID.fullmatch(node_id) is None:
            _issue(issues, "invalid_id", f"{path}.id", "Node ids are lower snake case, at most 32 characters.")
            continue
        if node_id in nodes:
            _issue(issues, "duplicate_id", f"{path}.id", "Node ids must be unique.", node=node_id)
            continue
        op = node.get("op")
        if not isinstance(op, str) or OP_NAME.fullmatch(op) is None:
            _issue(issues, "invalid_operation", f"{path}.op", "An operation is name@version.", node=node_id)
            continue
        args = node.get("args") if "args" in node else {}
        if not isinstance(args, Mapping):
            _issue(issues, "invalid_arguments", f"{path}.args", "Node arguments must be an object.", node=node_id)
            continue
        nodes[node_id] = {"id": node_id, "op": op, "args": dict(args)}
        ops[node_id] = op.split("@", 1)[0]

    adjacency: dict[str, list[tuple[str, str]]] = {node: [] for node in nodes}
    indegree: dict[str, int] = {node: 0 for node in nodes}
    seen_ports: set[tuple[str, str]] = set()
    for index, edge in enumerate(raw_edges):
        path = f"edges[{index}]"
        if not isinstance(edge, Mapping):
            _issue(issues, "invalid_edge", path, "An edge must be an object.")
            continue
        _closed(edge, {"from", "port", "to"}, path, issues)
        source = edge.get("from")
        target = edge.get("to")
        port = edge.get("port")
        if source not in nodes or target not in nodes:
            _issue(issues, "unknown_edge_node", path, "Both edge ends must be declared nodes.")
            continue
        if source == target:
            _issue(issues, "self_edge", path, "A node cannot point at itself.")
            continue
        if (source, port) in seen_ports:
            _issue(issues, "duplicate_port", path, "A port can leave a node only once.", node=source, port=port)
            continue
        if port not in {"next", "true", "false"}:
            _issue(issues, "invalid_port", f"{path}.port", "Ports are next, true or false.")
            continue
        seen_ports.add((source, str(port)))
        adjacency[source].append((str(port), target))
        indegree[target] += 1

    return {
        "start_nodes": [node for node, count in indegree.items() if count == 0],
        "nodes": nodes,
        "ops": ops,
        "adjacency": adjacency,
        "indegree": indegree,
        "policy": dict(policy) if isinstance(policy, Mapping) else {},
        "name": name if isinstance(name, str) else "",
    }


def _graph_checks(data: dict[str, Any], issues: list[dict[str, Any]]) -> bool:
    nodes = data["nodes"]
    ops = data["ops"]
    adjacency = data["adjacency"]
    indegree = data["indegree"]
    starts = data["start_nodes"]
    if len(starts) != 1:
        _issue(issues, "invalid_start", "$.nodes", "Exactly one node has no incoming edge.", starts=sorted(starts))
        return False
    start = starts[0]
    if ops.get(start) not in INPUT_OPS:
        _issue(issues, "invalid_start", f"nodes.{start}.op", "The first node must be an input operation.")

    order: list[str] = []
    remaining = dict(indegree)
    queue = sorted(starts)
    while queue:
        node = queue.pop(0)
        order.append(node)
        for _port, target in sorted(adjacency[node]):
            remaining[target] -= 1
            if remaining[target] == 0:
                queue.append(target)
    if len(order) != len(nodes):
        _issue(issues, "cycle", "$.edges", "Edges must form a directed acyclic graph.")
        return False
    data["order"] = order
    data["start"] = start

    reachable = {start}
    for node in order:
        reachable.update(target for _port, target in adjacency[node])
    for node in sorted(set(nodes) - reachable):
        _issue(issues, "unreachable_node", f"nodes.{node}", "Every node must be reachable from the start.")

    for node, info in nodes.items():
        ports = sorted(port for port, _target in adjacency[node])
        key = ops[node]
        if key == "finish":
            if ports:
                _issue(issues, "invalid_terminal", f"nodes.{node}", "The terminal node has no outgoing edge.")
        elif key == "condition.if":
            if ports != ["false", "true"]:
                _issue(issues, "branch_incomplete", f"nodes.{node}", "A condition needs exactly true and false ports.")
        elif ports != ["next"]:
            _issue(issues, "path_incomplete", f"nodes.{node}", "A non-terminal node needs exactly one next edge.")

    paths: list[list[str]] = []

    def walk(node: str, trail: list[str]) -> None:
        if len(paths) > MAX_PATHS:
            return
        if ops[node] == "finish":
            paths.append([*trail, node])
            return
        for _port, target in sorted(adjacency[node]):
            walk(target, [*trail, node])

    walk(start, [])
    if len(paths) > MAX_PATHS:
        _issue(issues, "path_limit", "$.edges", "At most 10 terminal paths are supported.")
    for path in paths:
        effects = sum(1 for node in path if ops[node] in EFFECT_OPS)
        if effects > MAX_EFFECTS:
            _issue(issues, "effect_limit", "$.edges", "At most five effects are allowed per path.")
    data["paths"] = paths

    predecessors: dict[str, set[str]] = {node: set() for node in nodes}
    for source, outgoing in adjacency.items():
        for _port, target in outgoing:
            predecessors[target].add(source)
    dominators: dict[str, set[str]] = {node: set(nodes) for node in nodes}
    dominators[start] = {start}
    changed = True
    while changed:
        changed = False
        for node in order:
            if node == start:
                continue
            common = set(nodes)
            for predecessor in predecessors[node]:
                common &= dominators[predecessor]
            updated = {node} | common
            if updated != dominators[node]:
                dominators[node] = updated
                changed = True
    data["dominators"] = dominators
    return True


def _infer_app(data: dict[str, Any], issues: list[dict[str, Any]]) -> str | None:
    keys = set(data["ops"].values())
    invoice = bool(keys & {"input.document", "invoice.extract"})
    lead = "input.record" in keys
    if invoice and lead:
        _issue(issues, "app_mismatch", "$.nodes", "Invoice and lead operations cannot share one graph.")
        return None
    return "lead-qualification" if lead else "invoice-intake"


def _fields(data: dict[str, Any], cards: Mapping[str, dict[str, Any]], policy: Mapping[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    currency = policy.get("currency")
    for node_id, node in data["nodes"].items():
        card = cards.get(node["op"])
        if card is None:
            continue
        for field, kind in (card.get("output_schema") or {}).items():
            entry: dict[str, Any] = {"origin": "observed_fact", "value": None}
            if field in MONEY_FIELDS and isinstance(currency, str):
                entry["currency"] = currency
            if kind == "object":
                entry["value"] = None
            fields[f"{node_id}.{field}"] = entry
    return fields


def _kind(cards: Mapping[str, dict[str, Any]], data: Mapping[str, Any], name: str) -> str | None:
    if "." not in name:
        return None
    producer, field = name.split(".", 1)
    node = data["nodes"].get(producer)
    if node is None:
        return None
    card = cards.get(node["op"])
    if card is None:
        return None
    return (card.get("output_schema") or {}).get(field)


def _expected_kind(path: str, op: str) -> str | None:
    leaf = path.rsplit(".", 1)[-1]
    if ".money_2dp" in path:
        return "integer"
    if ".concat[" in path:
        return "string"
    if leaf in {"amount_minor", "budget_minor", "score"}:
        return "integer"
    if leaf in {"supplier_code", "invoice_id", "issue_date", "currency", "email", "company", "target"}:
        return "string"
    if leaf == "file":
        return "object"
    return None


def _kind_matches(expected: str, kind: str) -> bool:
    return expected == kind or (expected == "string" and kind == "date")


def _check_refs(
    data: dict[str, Any], cards: Mapping[str, dict[str, Any]], issues: list[dict[str, Any]]
) -> None:
    dominators = data["dominators"]
    for node_id, node in data["nodes"].items():
        for path, name in _refs(node["args"], f"nodes.{node_id}.args"):
            if "." not in name:
                _issue(issues, "invalid_reference", path, "A reference is producer.field.", reference=name)
                continue
            producer = name.split(".", 1)[0]
            if producer not in data["nodes"]:
                _issue(issues, "unknown_reference", path, "That producer does not exist.", reference=name)
                continue
            if producer not in dominators.get(node_id, set()):
                _issue(
                    issues,
                    "hidden_reference",
                    path,
                    "A reference must be produced on every path to the consumer.",
                    reference=name,
                )
                continue
            kind = _kind(cards, data, name)
            if kind is None:
                _issue(issues, "unknown_field", path, "That producer has no such field.", reference=name)
                continue
            expected = _expected_kind(path, node["op"].split("@", 1)[0])
            if expected is not None and not _kind_matches(expected, kind):
                _issue(
                    issues,
                    "wrong_type",
                    path,
                    "That reference has the wrong type.",
                    reference=name,
                    expected=expected,
                    received=kind,
                )
        if node["op"].split("@", 1)[0] == "condition.if":
            predicate = node["args"].get("predicate")
            if isinstance(predicate, Mapping) and len(predicate) == 1:
                operator, operands = next(iter(predicate.items()))
                if operator in {"gt", "gte", "lt", "lte"}:
                    for name in [ref for _path, ref in _refs(operands)]:
                        kind = _kind(cards, data, name)
                        if kind is not None and kind != "integer":
                            _issue(
                                issues,
                                "wrong_type",
                                f"nodes.{node_id}.args.predicate.{operator}",
                                "A numeric comparison needs integer operands.",
                                reference=name,
                                received=kind,
                            )


def _check_policy(
    data: dict[str, Any], cards: Mapping[str, dict[str, Any]], issues: list[dict[str, Any]]
) -> None:
    policy = data["policy"]
    if policy.get("approval") != "before_effects":
        _issue(issues, "invalid_policy", "$.policy.approval", "Approval must be before_effects.")
    if policy.get("on_missing") not in ON_MISSING:
        _issue(issues, "invalid_policy", "$.policy.on_missing", "Choose a supported missing-input action.")
    currency = policy.get("currency")
    if currency is not None and (not isinstance(currency, str) or CURRENCY.fullmatch(currency) is None):
        _issue(issues, "invalid_currency", "$.policy.currency", "Use a three-letter currency.")
    targets = policy.get("allowed_targets", [])
    if not isinstance(targets, list) or any(not isinstance(item, str) for item in targets):
        _issue(issues, "invalid_policy", "$.policy.allowed_targets", "Allowed destinations must be strings.")
        targets = []
    for node_id, node in data["nodes"].items():
        if node["op"].split("@", 1)[0] != "slack.post":
            continue
        target = node["args"].get("target")
        literal = target.get("literal") if isinstance(target, Mapping) else target
        if isinstance(literal, str) and literal not in targets:
            _issue(
                issues,
                "unconfirmed_destination",
                f"nodes.{node_id}.args.target",
                "A literal destination must be listed in policy.allowed_targets.",
                target=literal,
            )

    key = policy.get("business_key")
    if not isinstance(key, list) or not key or len(key) > 5 or any(not isinstance(item, str) for item in key):
        _issue(issues, "invalid_policy", "$.policy.business_key", "A business key needs one to five references.")
    else:
        effects = [node for node, info in data["nodes"].items() if info["op"].split("@", 1)[0] in EFFECT_OPS]
        for reference in key:
            kind = _kind(cards, data, reference)
            if kind is None:
                _issue(
                    issues, "unknown_field", "$.policy.business_key", "A key reference is unknown.", reference=reference
                )
                continue
            if kind == "object":
                _issue(issues, "wrong_type", "$.policy.business_key", "A key must be a scalar.", reference=reference)
            for effect in effects:
                if reference.split(".", 1)[0] not in data["dominators"].get(effect, set()):
                    _issue(
                        issues,
                        "hidden_reference",
                        "$.policy.business_key",
                        "A key producer must dominate every effect.",
                        reference=reference,
                    )

    uses_money = False
    for node in data["nodes"].values():
        for _path, name in _refs(node["args"]):
            if name.rsplit(".", 1)[-1] in MONEY_FIELDS:
                uses_money = True
        if "money_2dp" in json.dumps(node["args"], sort_keys=True):
            uses_money = True
    if uses_money and currency is None:
        _issue(issues, "currency_missing", "$.policy.currency", "Money needs an explicit policy currency.")


async def compile_graph(connection: AsyncConnection, graph: Any) -> CompileResult:
    """Validate one IR graph, resolve its pinned operations and compute identities."""
    issues: list[dict[str, Any]] = []
    data = _structure(graph, issues)
    if data is None or not _graph_checks(data, issues):
        return CompileResult("", issues, False, {}, "", "", b"")
    app = _infer_app(data, issues)
    cards: dict[str, dict[str, Any]] = {}
    if app is not None:
        for op in sorted({node["op"] for node in data["nodes"].values()}):
            match = OP_NAME.fullmatch(op)
            version = int(match.group(2)) if match else 0
            try:
                card = await proposals.resolve_capability(connection, app, op, version=version)
            except media.MediaError:
                _issue(
                    issues,
                    "unknown_operation",
                    "$.nodes",
                    "That operation is not available for this app.",
                    op=op,
                )
                continue
            if card.get("schema_version") != capability_schema.SCHEMA_VERSION:
                _issue(
                    issues,
                    "schema_upgraded",
                    "$.nodes",
                    "That operation still uses a legacy schema and cannot compile.",
                    op=op,
                )
                continue
            cards[op] = card
        _check_policy(data, cards, issues)
        if len(cards) == len({node["op"] for node in data["nodes"].values()}):
            fields = _fields(data, cards, data["policy"])
            for index, node in enumerate(data["nodes"].values()):
                card = cards[node["op"]]
                try:
                    _clean, arg_issues, _ok = capability_schema.validate_arguments(
                        card["input_schema"], node["args"], fields=fields, path=f"nodes[{index}].args"
                    )
                except capability_schema.SchemaError as exc:
                    _issue(issues, "schema_invalid", f"nodes[{index}].args", "The card schema is invalid.", detail=str(exc))
                    continue
                issues.extend(arg_issues)
            _check_refs(data, cards, issues)
    projection = projection_of(graph)
    executable = not issues
    return CompileResult(
        app or "",
        issues,
        executable,
        projection if executable else {},
        digest({**projection, "name": data["name"]}) if executable else "",
        digest(projection) if executable else "",
        canonical_bytes(projection),
    )







def projection_of(graph: Mapping[str, Any]) -> dict[str, Any]:
    """The executable projection: no name, no coordinates, no labels."""
    policy = graph.get("policy") or {}
    trigger = graph.get("trigger") or {}
    return {
        "schema": IR_SCHEMA,
        "trigger": {"kind": trigger.get("kind"), "accept": sorted(set(trigger.get("accept") or []))},
        "policy": {key: policy[key] for key in sorted(policy) if key in POLICY_KEYS},
        "nodes": sorted(
            (
                {"id": node["id"], "op": node["op"], "args": node.get("args") or {}}
                for node in (graph.get("nodes") or [])
            ),
            key=lambda node: node["id"],
        ),
        "edges": sorted(
            (
                {"from": edge["from"], "port": edge["port"], "to": edge["to"]}
                for edge in (graph.get("edges") or [])
            ),
            key=lambda edge: (edge["from"], edge["port"], edge["to"]),
        ),
    }
