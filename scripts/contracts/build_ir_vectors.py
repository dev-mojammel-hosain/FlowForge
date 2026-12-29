#!/usr/bin/env python3
"""Build the shared IR conformance vectors from the Python authority (B15).

    services/api/.venv/Scripts/python.exe scripts/contracts/build_ir_vectors.py

The vectors file is the drift-checked bridge between the Python compiler and the
generated TypeScript validator: Python writes canonical bytes and SHA-256
identities here, and the Node parity test proves the generated module produces the
same values. Re-run only when the fixtures or the canonicalization change.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "services" / "api"))

from app import ir  # noqa: E402

FIXTURES = ROOT / "services" / "api" / "tests" / "fixtures" / "ir"
TARGET = ROOT / "packages" / "contracts" / "ir" / "flowforge-ir-1.json"


def load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def shuffled(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: shuffled(value[key]) for key in reversed(list(value))}
    if isinstance(value, list):
        return [shuffled(item) for item in value]
    return value


def vector(name: str, graph: dict[str, Any]) -> dict[str, Any]:
    projection = ir.projection_of(graph)
    return {
        "name": name,
        "graph": graph,
        "canonical": ir.canonical_bytes(projection).decode("utf-8"),
        "decisionIdentity": ir.digest(projection),
        "workflowIdentity": ir.digest({**projection, "name": graph["name"]}),
    }


def structural_codes(graph: Any) -> list[str]:
    issues: list[dict[str, Any]] = []
    data = ir._structure(graph, issues)
    if data is not None:
        ir._graph_checks(data, issues)
    return [str(item["code"]) for item in issues]


def negative(name: str, graph: Any) -> dict[str, Any]:
    codes = structural_codes(graph)
    if not codes:
        raise SystemExit(f"negative vector {name} was accepted by the Python structure checks")
    return {"name": name, "graph": graph, "codes": [codes[0]]}


def main() -> None:
    invoice = load("invoice")
    lead = load("lead")
    reordered = shuffled(copy.deepcopy(invoice))
    reordered["nodes"] = list(reversed(reordered["nodes"]))
    reordered["edges"] = list(reversed(reordered["edges"]))
    threshold = copy.deepcopy(invoice)
    threshold["nodes"][3]["args"]["predicate"]["gte"][1]["literal"] = 100001

    cyclic = copy.deepcopy(invoice)
    cyclic["edges"].append({"from": "end", "port": "next", "to": "bill"})
    duplicate = copy.deepcopy(invoice)
    duplicate["nodes"].append({"id": "bill", "op": "finish@2", "args": {}})
    split = copy.deepcopy(invoice)
    split["edges"] = [edge for edge in split["edges"] if not (edge["from"] == "large" and edge["port"] == "false")]
    unknown = copy.deepcopy(invoice)
    unknown["layout"] = {"positions": {}}
    unsupported = copy.deepcopy(invoice)
    unsupported["schema"] = "flowforge.ir/0"

    document = {
        "schema": ir.IR_SCHEMA,
        "limits": {
            "nodes": ir.MAX_NODES,
            "edges": ir.MAX_EDGES,
            "paths": ir.MAX_PATHS,
            "effects": ir.MAX_EFFECTS,
            "safeInteger": ir.MAX_SAFE_INT,
        },
        "vectors": [
            vector("invoice", invoice),
            vector("invoice-reordered", reordered),
            vector("invoice-threshold", threshold),
            vector("lead", lead),
        ],
        "negatives": [
            negative("cycle", cyclic),
            negative("duplicate-id", duplicate),
            negative("branch-incomplete", split),
            negative("unknown-key", unknown),
            negative("unsupported-schema", unsupported),
        ],
    }
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(document, indent=2, ensure_ascii=True) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {TARGET.relative_to(ROOT)}: {len(document['vectors'])} vectors, {len(document['negatives'])} negatives")


if __name__ == "__main__":
    main()
