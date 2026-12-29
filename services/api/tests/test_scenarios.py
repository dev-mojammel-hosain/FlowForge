"""B17 · Saved scenarios, typed sample values and deterministic expectations.

The routes are exercised against the real API on a disposable database: the
boundary cases of the reference invoice, the operator change that moves only
equality, typed refusals for pasted expressions, floats and booleans, missing and
mismatched currency, builder-only authority, neutral foreign 404 and the
immutable version envelope.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path

import httpx
import psycopg
from cryptography.hazmat.primitives.asymmetric import ec

from .conftest import mint_access_token, seed_workspace

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "ir"


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def invoice_graph() -> dict:
    return json.loads((FIXTURES / "invoice.json").read_text(encoding="utf-8"))


def invoice_inputs(**overrides: object) -> dict:
    values: dict = {
        "bill.supplier_code": "NORTHWIND",
        "bill.invoice_id": "INV-043",
        "bill.issue_date": "2026-12-08",
        "bill.currency": "USD",
        "bill.amount_minor": 99999,
    }
    values.update(overrides)
    return {key: value for key, value in values.items() if value is not None}


def seed_flow(dsn: str, workspace_id: uuid.UUID, owner_id: uuid.UUID, flow_id: uuid.UUID, graph: dict) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO app.flows (id, workspace_id, name, created_by) VALUES (%s, %s, %s, %s)",
            (flow_id, workspace_id, "Invoice intake", owner_id),
        )
        connection.execute(
            "INSERT INTO app.drafts (workspace_id, flow_id, graph, updated_by) VALUES (%s, %s, %s::jsonb, %s)",
            (workspace_id, flow_id, json.dumps(graph), owner_id),
        )


async def test_scenario_expectations_boundaries_and_operator_change(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id, viewer_id = uuid.uuid4(), uuid.uuid4()
    workspace_id, flow_id = uuid.uuid4(), uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Scenario Workspace",
        members={viewer_id: "viewer"},
    )
    seed_flow(tenant_db, workspace_id, owner_id, flow_id, invoice_graph())
    owner = bearer(mint_access_token(signing_key, user_id=owner_id))
    viewer = bearer(mint_access_token(signing_key, user_id=viewer_id))
    assert (await api.post("/api/v1/session/open", headers=owner)).status_code == 200
    assert (await api.post("/api/v1/session/open", headers=viewer)).status_code == 200
    base = f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/scenarios"
    scenarios_url = f"/api/v1/workspaces/{workspace_id}/scenarios"

    preview = await api.post(f"{base}/preview", json={"inputs": invoice_inputs()}, headers=owner)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["expected"]["status"] == "evaluated"
    assert body["expected"]["rows"] == 1 and body["expected"]["messages"] == 0
    assert body["expected"]["path"][-1] == "end"
    condition = body["condition"]
    assert condition["node"] == "large" and condition["ref"] == "bill.amount_minor"
    assert condition["threshold_minor"] == 100000
    assert [(row["position"], row["amount_minor"], row["triggers"]) for row in condition["cases"]] == [
        ("below", 99999, False),
        ("at", 100000, True),
        ("above", 100001, True),
    ]

    below = await api.post(f"{base}", json={"name": "INV-043 below", "inputs": invoice_inputs()}, headers=owner)
    assert below.status_code == 201, below.text
    assert below.headers["etag"] == '"1"'
    assert below.json()["expected"]["messages"] == 0 and below.json()["expected"]["rows"] == 1

    equality = await api.post(
        f"{base}",
        json={
            "name": "INV-044 at threshold",
            "inputs": invoice_inputs(**{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000}),
        },
        headers=owner,
    )
    assert equality.status_code == 201, equality.text
    equality_body = equality.json()
    assert equality_body["expected"]["messages"] == 1
    message = [item for item in equality_body["expected"]["effects"] if item["kind"] == "post_message"][0]
    assert message["target"] == "finance"
    assert message["text"] == "Review invoice INV-044 for USD 1000.00"

    above = await api.post(
        f"{base}",
        json={
            "name": "distinct above",
            "inputs": invoice_inputs(**{"bill.invoice_id": "INV-045", "bill.amount_minor": 100001}),
        },
        headers=owner,
    )
    assert above.status_code == 201
    assert above.json()["expected"]["messages"] == 1 and above.json()["expected"]["rows"] == 1

    duplicate = await api.post(f"{base}", json={"name": "INV-043 below", "inputs": invoice_inputs()}, headers=owner)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "scenario_name_taken"

    listed = await api.get(base, headers=viewer)
    assert listed.status_code == 200
    assert listed.json()["draft_revision"] == 1
    assert {item["name"] for item in listed.json()["items"]} == {
        "INV-043 below",
        "INV-044 at threshold",
        "distinct above",
    }
    assert all(item["status"] == "ready" for item in listed.json()["items"])

    viewer_create = await api.post(f"{base}", json={"name": "viewer", "inputs": invoice_inputs()}, headers=viewer)
    assert viewer_create.status_code == 403
    viewer_preview = await api.post(f"{base}/preview", json={"inputs": invoice_inputs()}, headers=viewer)
    assert viewer_preview.status_code == 403

    stale = await api.patch(
        f"{scenarios_url}/{equality_body['scenario_id']}",
        json={"inputs": invoice_inputs(**{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000})},
        headers={**owner, "If-Match": '"9"'},
    )
    assert stale.status_code == 412
    assert stale.headers["etag"] == '"1"'
    missing_precondition = await api.patch(
        f"{scenarios_url}/{equality_body['scenario_id']}", json={"name": "x"}, headers=owner
    )
    assert missing_precondition.status_code == 428

    # Change the comparison to strict greater-than: only the equality case moves.
    graph = invoice_graph()
    for node in graph["nodes"]:
        if node["id"] == "large":
            node["args"]["predicate"] = {"gt": [{"ref": "bill.amount_minor"}, {"literal": 100000}]}
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        connection.execute(
            "UPDATE app.drafts SET graph = %s::jsonb WHERE flow_id = %s",
            (json.dumps(graph), flow_id),
        )
    rechecked: dict[str, int] = {}
    for item in (below.json(), equality_body, above.json()):
        patched = await api.patch(
            f"{scenarios_url}/{item['scenario_id']}",
            json={"inputs": item["inputs"]},
            headers={**owner, "If-Match": f'"{item["revision"]}"'},
        )
        assert patched.status_code == 200, patched.text
        assert patched.headers["etag"] == '"2"'
        assert patched.json()["revision"] == 2
        rechecked[patched.json()["name"]] = patched.json()["expected"]["messages"]
    assert rechecked == {"INV-043 below": 0, "INV-044 at threshold": 0, "distinct above": 1}

    deleted = await api.delete(
        f"{scenarios_url}/{equality_body['scenario_id']}", headers={**owner, "If-Match": '"1"'}
    )
    assert deleted.status_code == 412
    deleted = await api.delete(
        f"{scenarios_url}/{equality_body['scenario_id']}", headers={**owner, "If-Match": '"2"'}
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True and deleted.json()["revision"] == 2
    after = await api.get(base, headers=owner)
    assert {item["name"] for item in after.json()["items"]} == {"INV-043 below", "distinct above"}
    gone = await api.delete(
        f"{scenarios_url}/{equality_body['scenario_id']}", headers={**owner, "If-Match": '"2"'}
    )
    assert gone.status_code == 404


async def test_scenario_typed_values_currency_and_immutable_version(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id, workspace_id, flow_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Typed Workspace")
    seed_flow(tenant_db, workspace_id, owner_id, flow_id, invoice_graph())
    owner = bearer(mint_access_token(signing_key, user_id=owner_id))
    assert (await api.post("/api/v1/session/open", headers=owner)).status_code == 200
    base = f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/scenarios"

    cases = (
        ("pasted expression", invoice_inputs(**{"bill.invoice_id": "${7*7}"}), "inputs.bill.invoice_id", "untrusted_expression"),
        ("template expression", invoice_inputs(**{"bill.supplier_code": "{{secret}}"}), "inputs.bill.supplier_code", "untrusted_expression"),
        ("float money", invoice_inputs(**{"bill.amount_minor": 1250.5}), "inputs.bill.amount_minor", "wrong_type"),
        ("boolean money", invoice_inputs(**{"bill.amount_minor": True}), "inputs.bill.amount_minor", "wrong_type"),
        ("unknown field", invoice_inputs(**{"bill.total": 1}), "inputs.bill.total", "unknown_field"),
        ("short currency", invoice_inputs(**{"bill.currency": "usd"}), "inputs.bill.currency", "invalid_currency"),
        ("bad date", invoice_inputs(**{"bill.issue_date": "08/12/2026"}), "inputs.bill.issue_date", "invalid_pattern"),
    )
    for label, inputs, field, code in cases:
        refused = await api.post(f"{base}", json={"name": label, "inputs": inputs}, headers=owner)
        assert refused.status_code == 422, f"{label}: {refused.text}"
        issues = refused.json()["error"]["field_issues"]
        assert any(issue["field"] == field and issue["code"] == code for issue in issues), f"{label}: {issues}"

    # A currency that differs from the policy stops before any effect is expected.
    mismatched = await api.post(
        f"{base}",
        json={"name": "euro sample", "inputs": invoice_inputs(**{"bill.currency": "EUR"})},
        headers=owner,
    )
    assert mismatched.status_code == 201, mismatched.text
    expected = mismatched.json()["expected"]
    assert expected["status"] == "blocked" and expected["reason"] == "currency_mismatch"
    assert expected["effects"] == [] and expected["rows"] == 0 and expected["messages"] == 0

    # A missing currency sample blocks too, before the append is expected.
    no_currency = await api.post(
        f"{base}", json={"name": "no currency", "inputs": invoice_inputs(**{"bill.currency": None})}, headers=owner
    )
    assert no_currency.status_code == 201, no_currency.text
    blocked = no_currency.json()["expected"]
    assert blocked["status"] == "blocked" and blocked["reason"] == "missing_input"
    assert blocked["missing_inputs"] == ["bill.currency"] and blocked["effects"] == []

    # A draft with money but no policy currency cannot compile, so no scenario saves.
    graph = invoice_graph()
    graph["policy"].pop("currency")
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        connection.execute("UPDATE app.drafts SET graph = %s::jsonb WHERE flow_id = %s", (json.dumps(graph), flow_id))
    uncompilable = await api.post(f"{base}", json={"name": "no policy currency", "inputs": invoice_inputs()}, headers=owner)
    assert uncompilable.status_code == 422
    codes = {issue["code"] for issue in uncompilable.json()["error"]["field_issues"]}
    assert "currency_missing" in codes

    # The version envelope is append-only: an update is refused by the database.
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        version_id = connection.execute(
            """
            INSERT INTO app.versions
              (workspace_id, flow_id, version_number, draft_revision, ir_schema, envelope,
               canonical_hash, workflow_identity, decision_identity, created_by)
            VALUES (%s, %s, 1, 1, 'flowforge.ir/1', '{}'::jsonb, %s, %s, %s, %s)
            RETURNING id
            """,
            (workspace_id, flow_id, "a" * 64, "b" * 64, "c" * 64, owner_id),
        ).fetchone()[0]
        with psycopg.connect(tenant_db, autocommit=True) as mutate:
            try:
                mutate.execute("UPDATE app.versions SET envelope = '{}'::jsonb WHERE id = %s", (version_id,))
            except psycopg.Error as error:
                assert "immutable_version" in str(error)
            else:  # pragma: no cover - the trigger must refuse
                raise AssertionError("a version envelope must never be updated")
        connection.execute(
            """
            INSERT INTO app.test_reports (workspace_id, flow_id, draft_revision, verifier, status, created_by)
            VALUES (%s, %s, 1, 'flowforge.expect/1', 'not_run', %s)
            """,
            (workspace_id, flow_id, owner_id),
        )


async def test_scenario_foreign_scope_and_anonymous_access(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id, outsider_id = uuid.uuid4(), uuid.uuid4()
    workspace_id, flow_id, other_workspace = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Home")
    seed_workspace(tenant_db, workspace_id=other_workspace, owner_id=outsider_id, name="Other")
    seed_flow(tenant_db, workspace_id, owner_id, flow_id, invoice_graph())
    owner = bearer(mint_access_token(signing_key, user_id=owner_id))
    outsider = bearer(mint_access_token(signing_key, user_id=outsider_id))
    assert (await api.post("/api/v1/session/open", headers=owner)).status_code == 200
    assert (await api.post("/api/v1/session/open", headers=outsider)).status_code == 200
    base = f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/scenarios"

    anonymous = await api.get(base)
    assert anonymous.status_code == 401

    created = await api.post(f"{base}", json={"name": "foreign target", "inputs": invoice_inputs()}, headers=owner)
    assert created.status_code == 201
    scenario_id = created.json()["scenario_id"]

    for response in (
        await api.get(base, headers=outsider),
        await api.post(base, json={"name": "x", "inputs": invoice_inputs()}, headers=outsider),
        await api.post(f"{base}/preview", json={"inputs": invoice_inputs()}, headers=outsider),
        await api.patch(
            f"/api/v1/workspaces/{workspace_id}/scenarios/{scenario_id}",
            json={"name": "hijacked"},
            headers={**outsider, "If-Match": '"1"'},
        ),
        await api.delete(
            f"/api/v1/workspaces/{workspace_id}/scenarios/{scenario_id}",
            headers={**outsider, "If-Match": '"1"'},
        ),
        await api.get(f"/api/v1/workspaces/{workspace_id}/scenarios", headers=outsider),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"
