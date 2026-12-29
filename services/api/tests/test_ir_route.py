"""B15 · the builder-only validate route compiles a draft revision into the typed IR.

The route returns blocking issues or immutable identities, refuses viewers and
stale revisions, stores one immutable projection per draft revision and refuses to
re-approve that revision when a stored identity differs from the compiled graph.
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


async def test_route_validate_is_builder_only_and_projection_is_immutable(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    viewer_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    flow_id = uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="IR Workspace",
        members={viewer_id: "viewer"},
    )
    with psycopg.connect(tenant_db, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO app.flows (id, workspace_id, name, created_by) VALUES (%s, %s, %s, %s)",
            (flow_id, workspace_id, "Invoice intake", owner_id),
        )
        connection.execute(
            "INSERT INTO app.drafts (workspace_id, flow_id, graph, updated_by) VALUES (%s, %s, %s::jsonb, %s)",
            (workspace_id, flow_id, json.dumps(invoice_graph()), owner_id),
        )
    owner = bearer(mint_access_token(signing_key, user_id=owner_id))
    viewer = bearer(mint_access_token(signing_key, user_id=viewer_id))
    assert (await api.post("/api/v1/session/open", headers=owner)).status_code == 200
    assert (await api.post("/api/v1/session/open", headers=viewer)).status_code == 200
    url = f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/validate"

    refused = await api.post(url, json={"draft_revision": 1}, headers=viewer)
    assert refused.status_code == 403

    stale = await api.post(url, json={"draft_revision": 7}, headers=owner)
    assert stale.status_code == 412

    scenario = await api.post(url, json={"draft_revision": 1, "scenario_ids": ["s1"]}, headers=owner)
    assert scenario.status_code == 422
    assert scenario.json()["error"]["code"] == "scenario_run_unavailable"

    valid = await api.post(url, json={"draft_revision": 1}, headers=owner)
    assert valid.status_code == 200, valid.text
    body = valid.json()
    assert body["status"] == "valid" and body["executable"] is True
    assert body["app"] == "invoice-intake"
    assert len(body["workflow_identity"]) == 64 and len(body["decision_identity"]) == 64
    assert body["projection_id"] is None

    approved = await api.post(url, json={"draft_revision": 1, "approve": True}, headers=owner)
    assert approved.status_code == 200, approved.text
    projection_id = approved.json()["projection_id"]
    assert projection_id is not None
    repeated = await api.post(url, json={"draft_revision": 1, "approve": True}, headers=owner)
    assert repeated.status_code == 200
    assert repeated.json()["projection_id"] == projection_id
    assert repeated.json()["decision_identity"] == body["decision_identity"]

    with psycopg.connect(tenant_db, autocommit=True) as connection:
        connection.execute(
            "UPDATE app.flow_projections SET decision_identity = repeat('a', 64) WHERE id = %s",
            (projection_id,),
        )
    conflict = await api.post(url, json={"draft_revision": 1, "approve": True}, headers=owner)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "projection_immutable"
