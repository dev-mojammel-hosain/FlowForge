"""B15 · typed flow IR compiler, canonical digests and approval identity.

F-028 proves topology, type, provenance, policy and availability failures are
blocking; F-090 proves normalized bytes and hashes; E42 proves equivalent reordered
records match while a changed condition or recipient invalidates the decision.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import psycopg
import pytest

from app import ir

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ir"


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


async def compile_graph(dsn: str, graph: Any) -> ir.CompileResult:
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as connection:
        return await ir.compile_graph(connection, graph)


def codes(result: ir.CompileResult) -> set[str]:
    return {str(item["code"]) for item in result.issues}


def paths(result: ir.CompileResult) -> set[tuple[str, str]]:
    return {(str(item["code"]), str(item["path"])) for item in result.issues}


def shuffled(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: shuffled(value[key]) for key in reversed(list(value))}
    if isinstance(value, list):
        return [shuffled(item) for item in value]
    return value


async def test_f028_compiler_rejects(tenant_db: str) -> None:
    graph = load("invoice")
    clean = await compile_graph(tenant_db, graph)
    assert clean.executable, clean.issues
    assert clean.app == "invoice-intake"
    assert len(clean.workflow_identity) == 64 and len(clean.decision_identity) == 64

    cyclic = copy.deepcopy(graph)
    cyclic["edges"].append({"from": "end", "port": "next", "to": "bill"})
    assert "cycle" in codes(await compile_graph(tenant_db, cyclic))

    duplicate = copy.deepcopy(graph)
    duplicate["nodes"].append({"id": "bill", "op": "finish@2", "args": {}})
    assert "duplicate_id" in codes(await compile_graph(tenant_db, duplicate))

    split = copy.deepcopy(graph)
    split["edges"] = [edge for edge in split["edges"] if not (edge["from"] == "large" and edge["port"] == "false")]
    assert "branch_incomplete" in codes(await compile_graph(tenant_db, split))

    hidden = {
        "schema": ir.IR_SCHEMA,
        "name": "Hidden reference",
        "trigger": {"kind": "manual", "accept": ["upload_pdf"]},
        "policy": {
            "approval": "before_effects",
            "business_key": ["bill.invoice_id"],
            "on_missing": "request_correction",
            "currency": "USD",
            "allowed_targets": ["ledger"],
        },
        "nodes": [
            {"id": "source", "op": "input.document@3", "args": {}},
            {"id": "bill", "op": "invoice.extract@4", "args": {"file": {"ref": "source.file"}, "schema": "usd_invoice/1"}},
            {"id": "large", "op": "condition.if@3", "args": {"predicate": {"gte": [{"ref": "bill.amount_minor"}, {"literal": 100000}]}}},
            {"id": "late", "op": "invoice.extract@4", "args": {"file": {"ref": "source.file"}, "schema": "usd_invoice/1"}},
            {
                "id": "join",
                "op": "sheets.append@3",
                "args": {
                    "target": {"literal": "ledger"},
                    "fields": [{"ref": "late.invoice_id"}],
                    "row": {
                        "supplier_code": {"ref": "late.supplier_code"},
                        "invoice_id": {"ref": "late.invoice_id"},
                        "issue_date": {"ref": "late.issue_date"},
                        "currency": {"ref": "late.currency"},
                        "amount_minor": {"ref": "late.amount_minor"},
                    },
                },
            },
            {"id": "end", "op": "finish@2", "args": {}},
        ],
        "edges": [
            {"from": "source", "port": "next", "to": "bill"},
            {"from": "bill", "port": "next", "to": "large"},
            {"from": "large", "port": "true", "to": "late"},
            {"from": "large", "port": "false", "to": "join"},
            {"from": "late", "port": "next", "to": "join"},
            {"from": "join", "port": "next", "to": "end"},
        ],
    }
    assert "hidden_reference" in codes(await compile_graph(tenant_db, hidden))

    unknown = copy.deepcopy(graph)
    unknown["nodes"][1]["op"] = "browser.click@1"
    assert "unknown_operation" in codes(await compile_graph(tenant_db, unknown))

    legacy = copy.deepcopy(graph)
    legacy["nodes"][1]["op"] = "invoice.extract@1"
    assert "schema_upgraded" in codes(await compile_graph(tenant_db, legacy))

    missing = copy.deepcopy(graph)
    del missing["nodes"][1]["args"]["schema"]
    assert ("missing_argument", "nodes[1].args.schema") in paths(await compile_graph(tenant_db, missing))

    wrong_type = copy.deepcopy(graph)
    wrong_type["nodes"][3]["args"]["predicate"] = {"gte": [{"ref": "bill.currency"}, {"literal": 100000}]}
    assert "wrong_type" in codes(await compile_graph(tenant_db, wrong_type))

    destination = copy.deepcopy(graph)
    destination["nodes"][4]["args"]["target"] = {"literal": "unknown"}
    assert ("unconfirmed_destination", "nodes.message.args.target") in paths(
        await compile_graph(tenant_db, destination)
    )

    no_currency = copy.deepcopy(graph)
    del no_currency["policy"]["currency"]
    assert "currency_missing" in codes(await compile_graph(tenant_db, no_currency))


async def test_f090_canonical_digest_and_e42_approval_identity(tenant_db: str) -> None:
    invoice = load("invoice")
    first = await compile_graph(tenant_db, invoice)
    assert first.executable, first.issues

    reordered = shuffled(copy.deepcopy(invoice))
    reordered["nodes"] = list(reversed(reordered["nodes"]))
    reordered["edges"] = list(reversed(reordered["edges"]))
    second = await compile_graph(tenant_db, reordered)
    assert second.executable, second.issues
    assert ir.canonical_bytes(second.projection) == ir.canonical_bytes(first.projection)
    assert second.workflow_identity == first.workflow_identity
    assert second.decision_identity == first.decision_identity

    renamed = copy.deepcopy(invoice)
    renamed["name"] = "Invoice intake (renamed)"
    third = await compile_graph(tenant_db, renamed)
    assert third.workflow_identity != first.workflow_identity
    assert third.decision_identity == first.decision_identity, "a label is outside behavior identity"

    threshold = copy.deepcopy(invoice)
    threshold["nodes"][3]["args"]["predicate"]["gte"][1]["literal"] = 100001
    assert (await compile_graph(tenant_db, threshold)).decision_identity != first.decision_identity

    operator = copy.deepcopy(invoice)
    operator["nodes"][3]["args"]["predicate"] = {"gt": operator["nodes"][3]["args"]["predicate"]["gte"]}
    assert (await compile_graph(tenant_db, operator)).decision_identity != first.decision_identity

    recipient = copy.deepcopy(invoice)
    recipient["policy"]["allowed_targets"].append("sales")
    recipient["nodes"][4]["args"]["target"] = {"literal": "sales"}
    assert (await compile_graph(tenant_db, recipient)).decision_identity != first.decision_identity

    lead = load("lead")
    lead_result = await compile_graph(tenant_db, lead)
    assert lead_result.executable, lead_result.issues
    assert lead_result.app == "lead-qualification"
    assert lead_result.decision_identity != first.decision_identity
    assert len(lead_result.projection["nodes"]) == 4


def test_strict_json_refuses_duplicate_keys_floats_and_unsafe_integers() -> None:
    assert ir.loads_strict('{"a": 1}') == {"a": 1}
    for text in (
        '{"a": 1, "a": 2}',
        '{"a": 1.5}',
        '{"a": 9007199254740992}',
        '{"a": NaN}',
        '{"a": 1e3}',
    ):
        with pytest.raises(ValueError):
            ir.loads_strict(text)

