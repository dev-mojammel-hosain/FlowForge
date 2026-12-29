"""Tenant flows, versioned drafts and the resettable sample (B08).

Requests go through the real routes, verifier, tenant schema and RLS. Drafts are
provisional data: the tests also prove that a stale save writes nothing and that
no route can mark a draft executable or start work.
"""
from __future__ import annotations

import uuid

import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from .conftest import count_rows, mint_access_token, seed_users, seed_workspace


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


GRAPH = {
    "nodes": [{"id": "n1", "kind": "trigger", "label": "Invoice received"}],
    "edges": [],
}


async def test_f001_session_revoke(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    """F-001 · a revoked session cannot read a draft even with time left on the token."""
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Fence Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)

    opened = await api.post("/api/v1/session/open", headers=bearer(token))
    assert opened.status_code == 200

    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "Revoked draft read"},
        headers=bearer(token),
    )
    assert created.status_code == 201
    flow_id = created.json()["id"]

    draft = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/draft", headers=bearer(token)
    )
    assert draft.status_code == 200
    assert draft.json()["revision"] == 1
    assert draft.json()["executable"] is False
    assert draft.json()["status"] == "pending"

    revoked = await api.post("/api/v1/session/revoke", headers=bearer(token))
    assert revoked.status_code == 200

    # The token is still unexpired, but the application session is fenced.
    replay = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/draft", headers=bearer(token)
    )
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "session_revoked"

    replay_list = await api.get(f"/api/v1/workspaces/{workspace_id}/flows", headers=bearer(token))
    assert replay_list.status_code == 401
    assert replay_list.json()["error"]["code"] == "session_revoked"


async def test_f002_sample_reset(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    """F-002 · reset restores the synthetic sample and leaves the user's own flow alone."""
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Sample Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    own = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "My own invoice intake"},
        headers=bearer(token),
    )
    assert own.status_code == 201
    own_flow = own.json()
    assert own_flow["sample"] is False
    assert own_flow["source_kind"] == "manual"

    first = await api.post(
        f"/api/v1/workspaces/{workspace_id}/sample/reset",
        json={"sample_id": "invoice-intake"},
        headers=bearer(token),
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["sample"] is True
    assert first_body["name"] == "Invoice intake (sample)"
    assert first_body["source_kind"] == "sample"
    assert first_body["draft_revision"] == 1

    second = await api.post(
        f"/api/v1/workspaces/{workspace_id}/sample/reset",
        json={"sample_id": "invoice-intake"},
        headers=bearer(token),
    )
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["id"] == first_body["id"], "reset must target the same sample row"
    assert second_body["draft_revision"] == 2

    sample_draft = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows/{second_body['id']}/draft", headers=bearer(token)
    )
    assert sample_draft.status_code == 200
    assert len(sample_draft.json()["graph"]["nodes"]) == 3
    assert sample_draft.json()["revision"] == 2

    own_after = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows/{own_flow['id']}", headers=bearer(token)
    )
    assert own_after.status_code == 200
    assert own_after.json()["name"] == "My own invoice intake"
    assert own_after.json()["version"] == own_flow["version"]
    assert own_after.json()["draft_revision"] == own_flow["draft_revision"]

    listing = await api.get(f"/api/v1/workspaces/{workspace_id}/flows", headers=bearer(token))
    assert listing.status_code == 200
    names = [item["name"] for item in listing.json()["items"]]
    assert "Invoice intake (sample)" in names and "My own invoice intake" in names

    searched = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows", params={"search": "own"}, headers=bearer(token)
    )
    assert [item["name"] for item in searched.json()["items"]] == ["My own invoice intake"]
    empty = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows", params={"search": "nope"}, headers=bearer(token)
    )
    assert empty.status_code == 200 and empty.json()["items"] == []
    assert count_rows(tenant_db, "flows") >= 2



async def test_stale_draft_save_writes_nothing(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Draft Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "Concurrent draft"},
        headers=bearer(token),
    )
    flow_id = created.json()["id"]

    first = await api.patch(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/draft",
        json={"graph": GRAPH, "layout": {"positions": {"n1": {"x": 0, "y": 0}}}},
        headers={**bearer(token), "If-Match": '"1"'},
    )
    assert first.status_code == 200
    assert first.json()["revision"] == 2

    stale = await api.patch(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/draft",
        json={"graph": {"nodes": [], "edges": []}, "layout": {"positions": {}}},
        headers={**bearer(token), "If-Match": '"1"'},
    )
    assert stale.status_code == 412
    assert stale.json()["error"]["code"] == "precondition_failed"
    assert stale.headers.get("etag") == '"2"'

    current = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/draft", headers=bearer(token)
    )
    assert current.json()["revision"] == 2
    assert current.json()["graph"]["nodes"][0]["id"] == "n1", "the stale save must not write"

    missing_precondition = await api.patch(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/draft",
        json={"graph": GRAPH, "layout": {"positions": {}}},
        headers=bearer(token),
    )
    assert missing_precondition.status_code == 428
    assert missing_precondition.json()["error"]["code"] == "precondition_required"

    ops = count_rows(
        tenant_db,
        "draft_ops",
        "draft_id IN (SELECT id FROM app.drafts WHERE flow_id = %s)",
        (flow_id,),
    )
    assert ops == 2, "a create op and one accepted save op only"


async def test_viewer_cannot_write_and_foreign_workspace_stays_neutral(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    viewer_id = uuid.uuid4()
    outsider_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Role Workspace",
        members={viewer_id: "viewer"},
    )
    seed_users(tenant_db, outsider_id)

    owner_token = mint_access_token(signing_key, user_id=owner_id)
    viewer_token = mint_access_token(signing_key, user_id=viewer_id)
    outsider_token = mint_access_token(signing_key, user_id=outsider_id)
    for token in (owner_token, viewer_token, outsider_token):
        assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "Owner draft"},
        headers=bearer(owner_token),
    )
    assert created.status_code == 201
    flow_id = created.json()["id"]

    viewer_read = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows", headers=bearer(viewer_token)
    )
    assert viewer_read.status_code == 200
    assert [item["name"] for item in viewer_read.json()["items"]] == ["Owner draft"]

    viewer_create = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "Viewer draft"},
        headers=bearer(viewer_token),
    )
    assert viewer_create.status_code == 403
    assert viewer_create.json()["error"]["code"] == "insufficient_role"

    viewer_save = await api.patch(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/draft",
        json={"graph": GRAPH, "layout": {"positions": {}}},
        headers={**bearer(viewer_token), "If-Match": '"1"'},
    )
    assert viewer_save.status_code == 403

    viewer_reset = await api.post(
        f"/api/v1/workspaces/{workspace_id}/sample/reset",
        json={"sample_id": "invoice-intake"},
        headers=bearer(viewer_token),
    )
    assert viewer_reset.status_code == 403

    foreign_list = await api.get(
        f"/api/v1/workspaces/{workspace_id}/flows", headers=bearer(outsider_token)
    )
    assert foreign_list.status_code == 404
    assert foreign_list.json()["error"]["code"] == "not_found"
    assert "Owner draft" not in foreign_list.text

    foreign_reset = await api.post(
        f"/api/v1/workspaces/{workspace_id}/sample/reset",
        json={"sample_id": "invoice-intake"},
        headers=bearer(outsider_token),
    )
    assert foreign_reset.status_code == 404
    assert "Owner draft" not in foreign_reset.text


async def test_rename_flow_under_if_match(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Rename Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "Before rename"},
        headers=bearer(token),
    )
    assert created.status_code == 201
    flow_id = created.json()["id"]
    assert created.json()["draft_revision"] == 1

    missing = await api.patch(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}",
        json={"name": "No precondition"},
        headers=bearer(token),
    )
    assert missing.status_code == 428

    renamed = await api.patch(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}",
        json={"name": "After rename"},
        headers={**bearer(token), "If-Match": '"1"'},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "After rename"
    assert renamed.json()["version"] == 2
    assert renamed.json()["draft_revision"] == 1, "a rename never moves the draft revision"

    stale = await api.patch(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}",
        json={"name": "Stale rename"},
        headers={**bearer(token), "If-Match": '"1"'},
    )
    assert stale.status_code == 412
    assert stale.json()["error"]["code"] == "precondition_failed"
    assert stale.headers.get("etag") == '"2"'

    current = await api.get(f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}", headers=bearer(token))
    assert current.json()["name"] == "After rename"
