"""Private import submission boundary (B09).

F-011 proves the rule: nothing leaves the device without an explicit affirmative
decision, a discard never reaches the sink, metadata is the only payload, and a
submission never starts inference.
"""
from __future__ import annotations

import uuid

import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from .conftest import mint_access_token, seed_workspace


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def sink_of(api: httpx.AsyncClient):
    app = api._transport.app  # type: ignore[attr-defined]
    sink = getattr(app.state, "import_sink", None)
    if sink is None:
        from app.imports import DevSink

        sink = DevSink()
        app.state.import_sink = sink
    return sink


def body(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "filename": "synthetic-invoice.mp4",
        "size_bytes": 1_048_576,
        "duration_ms": 93_000,
        "content_type": "video/mp4",
        "decision": "send",
        "authorized": True,
        "purpose": "preview",
    }
    payload.update(overrides)
    return payload


async def test_f011_private_discard(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    viewer_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Import Workspace",
        members={viewer_id: "viewer"},
    )
    owner_token = mint_access_token(signing_key, user_id=owner_id)
    viewer_token = mint_access_token(signing_key, user_id=viewer_id)
    for token in (owner_token, viewer_token):
        assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    sink = sink_of(api)
    sink.clear()

    route = f"/api/v1/workspaces/{workspace_id}/imports/submissions"

    # A discard is answered and sends nothing: the default path never leaves the device.
    discarded = await api.post(
        route, json=body(decision="discard", authorized=False), headers=bearer(owner_token)
    )
    assert discarded.status_code == 200
    assert discarded.json()["submitted"] is False
    assert discarded.json()["reason"] == "discarded"
    assert discarded.json()["inference_state"] == "not_requested"
    assert len(sink.items()) == 0

    # A send without the affirmative authorization is refused.
    unauthorized = await api.post(route, json=body(authorized=False), headers=bearer(owner_token))
    assert unauthorized.status_code == 403
    assert unauthorized.json()["error"]["code"] == "authorization_required"
    assert len(sink.items()) == 0

    # Media or a derived thumbnail cannot enter: extra keys are refused.
    with_media = await api.post(
        route, json={**body(), "content": "AAAA"}, headers=bearer(owner_token)
    )
    assert with_media.status_code == 422
    assert len(sink.items()) == 0

    unsupported = await api.post(route, json=body(content_type="application/pdf"), headers=bearer(owner_token))
    assert unsupported.status_code == 422
    assert len(sink.items()) == 0

    # A viewer may read the workspace but never submit an import.
    viewer_send = await api.post(route, json=body(), headers=bearer(viewer_token))
    assert viewer_send.status_code == 403
    assert viewer_send.json()["error"]["code"] == "insufficient_role"
    assert len(sink.items()) == 0

    # The affirmative, authorized send records metadata only.
    accepted = await api.post(route, json=body(), headers=bearer(owner_token))
    assert accepted.status_code == 202
    payload = accepted.json()
    assert payload["submitted"] is True
    assert payload["submission_id"] is not None
    assert payload["inference_state"] == "not_requested"
    assert len(sink.items()) == 1
    receipt = sink.items()[0]
    assert receipt.filename == "synthetic-invoice.mp4"
    assert receipt.size_bytes == 1_048_576
    assert receipt.duration_ms == 93_000
    assert receipt.workspace_id == workspace_id
    assert not hasattr(receipt, "content"), "the sink stores no media"
    assert not hasattr(receipt, "path")

    # Submission alone never grants inference: the route does not exist.
    inference = await api.post(
        f"/api/v1/workspaces/{workspace_id}/inference",
        json={"submission_id": payload["submission_id"]},
        headers=bearer(owner_token),
    )
    assert inference.status_code == 404
    assert "not_found" in inference.text

    # A foreign identity cannot submit metadata into this workspace.
    outsider_id = uuid.uuid4()
    from .conftest import seed_users

    seed_users(tenant_db, outsider_id)
    outsider_token = mint_access_token(signing_key, user_id=outsider_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(outsider_token))).status_code == 200
    foreign = await api.post(route, json=body(), headers=bearer(outsider_token))
    assert foreign.status_code == 404
    assert len(sink.items()) == 1
