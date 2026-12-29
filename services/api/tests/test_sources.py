"""Guarded source reads, preview approval, consent and discard (B11).

F-085 proves the source fence, F-086 the retry and sealing path with a shuffled
part order, and F-091 the private range surface including 206, suffix and 416.
"""
from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.config import Settings
from app.main import create_app

from .conftest import mint_access_token, seed_users, seed_workspace


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


@pytest.fixture()
async def media_api(tmp_path: Path, api_settings: Settings):
    settings = api_settings.model_copy(update={"media_root": str(tmp_path / "media")})
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
            yield http


async def put_part(
    api: httpx.AsyncClient,
    token: str,
    workspace_id: uuid.UUID,
    asset_id: str,
    ordinal: int,
    offset: int,
    data: bytes,
    *,
    digest: str | None = None,
) -> httpx.Response:
    return await api.put(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/epochs/1/parts/{ordinal}",
        params={"offset": offset, "length": len(data), "sha256": digest or hashlib.sha256(data).hexdigest()},
        content=data,
        headers={**bearer(token), "content-type": "application/octet-stream"},
    )


async def make_verified(
    api: httpx.AsyncClient,
    token: str,
    workspace_id: uuid.UUID,
    payload: bytes,
    *,
    part_size: int = 4096,
) -> dict[str, object]:
    """Admit, open, upload out of order with a repeat, seal and complete."""
    admitted = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets",
        json={"declared_bytes": len(payload), "part_size": part_size},
        headers=bearer(token),
    )
    assert admitted.status_code == 201, admitted.text
    asset_id = admitted.json()["asset_id"]
    assert (
        await api.post(
            f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/epochs",
            json={"codec": "vp9"},
            headers=bearer(token),
        )
    ).status_code == 201

    chunks = [payload[index : index + 1280] for index in range(0, len(payload), 1280)]
    order = list(range(len(chunks)))
    order.reverse()
    for ordinal in order:
        offset = ordinal * 1280
        assert (await put_part(api, token, workspace_id, asset_id, ordinal, offset, chunks[ordinal])).status_code == 201
    assert (await put_part(api, token, workspace_id, asset_id, 1, 1280, chunks[1])).json()["duplicate"] is True

    sealed = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/epochs/1/close",
        json={
            "total_bytes": len(payload),
            "part_count": len(chunks),
            "index_revision": 1,
            "expected_sha256": hashlib.sha256(payload).hexdigest(),
        },
        headers=bearer(token),
    )
    assert sealed.status_code == 200, sealed.text
    completed = await api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/complete",
        json={"epoch": 1},
        headers=bearer(token),
    )
    assert completed.status_code == 200, completed.text
    return {
        "asset_id": asset_id,
        "sha256": completed.json()["sha256"],
        "size": completed.json()["verified_bytes"],
        "manifest": completed.json()["manifest_sha256"],
        "payload": payload,
    }



async def test_f085_source_fence(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """F-085 · ownership, approval, consent, generation and deletion at each handoff."""
    owner_id = uuid.uuid4()
    viewer_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Fence Workspace",
        members={viewer_id: "viewer"},
    )
    owner_token = mint_access_token(signing_key, user_id=owner_id)
    viewer_token = mint_access_token(signing_key, user_id=viewer_id)
    for token in (owner_token, viewer_token):
        assert (await media_api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    payload = bytes(range(256)) * 15
    asset = await make_verified(media_api, owner_token, workspace_id, payload)
    asset_id = asset["asset_id"]
    content = f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/content"

    # A verified source is not readable before it is approved.
    blocked = await media_api.get(content, headers=bearer(owner_token))
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "approval_required"

    # Only the creator approves, and only for the verified original.
    viewer_approval = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": asset["sha256"]},
        headers=bearer(viewer_token),
    )
    assert viewer_approval.status_code == 403
    assert viewer_approval.json()["error"]["code"] == "creator_only"

    wrong_digest = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": "0" * 64},
        headers=bearer(owner_token),
    )
    assert wrong_digest.status_code == 409
    assert wrong_digest.json()["error"]["code"] == "render_mismatch"

    wrong_generation = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/approve-preview",
        json={"source_generation": 2, "plan_revision": 1, "render_sha256": asset["sha256"]},
        headers=bearer(owner_token),
    )
    assert wrong_generation.status_code == 409
    assert wrong_generation.json()["error"]["code"] == "generation_mismatch"

    # Consent is a separate decision and needs a live approval.
    early_consent = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/consents",
        json={"decision": "grant", "purpose": "analysis"},
        headers=bearer(owner_token),
    )
    assert early_consent.status_code == 403
    assert early_consent.json()["error"]["code"] == "approval_required"

    approved = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": asset["sha256"]},
        headers=bearer(owner_token),
    )
    assert approved.status_code == 200
    assert approved.json()["state"] == "active"

    readable = await media_api.get(content, headers=bearer(owner_token))
    assert readable.status_code == 200
    assert readable.content == payload

    granted = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/consents",
        json={"decision": "grant", "purpose": "analysis"},
        headers=bearer(owner_token),
    )
    assert granted.status_code == 200
    assert granted.json()["state"] == "active"
    assert granted.json()["revision"] == 1

    withdrawn = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/consents",
        json={"decision": "withdraw", "purpose": "analysis"},
        headers=bearer(owner_token),
    )
    assert withdrawn.status_code == 200
    assert withdrawn.json()["state"] == "withdrawn"
    assert withdrawn.json()["revision"] == 2

    # Discard fences the next read and journals the cleanup.
    discarded = await media_api.delete(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}", headers=bearer(owner_token)
    )
    assert discarded.status_code == 200
    assert discarded.json()["state"] == "done"
    assert int(discarded.json()["bytes_removed"]) >= len(payload)

    denied = await media_api.get(content, headers=bearer(owner_token))
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "asset_deleted"

    with psycopg.connect(tenant_db, autocommit=True) as connection:
        approval_state = connection.execute(
            "SELECT state FROM app.preview_approvals WHERE asset_id = %s", (asset_id,)
        ).fetchone()[0]
        consent_state = connection.execute(
            "SELECT state FROM app.consent_grants WHERE asset_id = %s", (asset_id,)
        ).fetchone()[0]
        purge = connection.execute(
            "SELECT state, detail FROM app.purge_jobs WHERE asset_id = %s", (asset_id,)
        ).fetchone()
    assert approval_state == "revoked"
    assert consent_state == "withdrawn"
    assert purge[0] == "done"
    assert int(purge[1]["bytes_removed"]) >= len(payload)



async def test_f086_active_retry(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """F-086 · shuffled, repeated and missing parts; one verified epoch and a tail read."""
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Retry Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await media_api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    payload = bytes(range(256)) * 15
    expected = hashlib.sha256(payload).hexdigest()
    chunks = [payload[index : index + 1280] for index in range(0, len(payload), 1280)]

    admitted = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets",
        json={"declared_bytes": len(payload), "part_size": 4096},
        headers=bearer(token),
    )
    asset_id = admitted.json()["asset_id"]
    await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/epochs",
        json={"codec": "vp9"},
        headers=bearer(token),
    )
    base = f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}"

    # Shuffled ordinals, each at its true offset, with one withheld.
    for ordinal in (2, 0):
        assert (
            await put_part(media_api, token, workspace_id, asset_id, ordinal, ordinal * 1280, chunks[ordinal])
        ).status_code == 201

    missing = await media_api.get(f"{base}/parts", params={"epoch": 1}, headers=bearer(token))
    assert missing.json()["missing"] == [{"start": 1280, "length": 1280}]

    gap_close = await media_api.post(
        f"{base}/epochs/1/close",
        json={"total_bytes": len(payload), "part_count": 3, "expected_sha256": expected},
        headers=bearer(token),
    )
    assert gap_close.status_code == 409
    assert gap_close.json()["error"]["code"] == "range_gap"

    # Retry the missing and the repeated part: the receipt is stable.
    first_receipt = await put_part(media_api, token, workspace_id, asset_id, 1, 1280, chunks[1])
    assert first_receipt.status_code == 201
    retried = await put_part(media_api, token, workspace_id, asset_id, 1, 1280, chunks[1])
    assert retried.status_code == 200
    assert retried.json()["duplicate"] is True
    assert retried.json()["receipt"] == first_receipt.json()["receipt"]

    # A conflicting digest at the same ordinal is rejected; the position is intact.
    conflicting = await put_part(media_api, token, workspace_id, asset_id, 1, 1280, b"other" * 20)
    assert conflicting.status_code == 409
    assert conflicting.json()["error"]["code"] == "part_conflict"

    sealed = await media_api.post(
        f"{base}/epochs/1/close",
        json={"total_bytes": len(payload), "part_count": 3, "expected_sha256": expected},
        headers=bearer(token),
    )
    assert sealed.status_code == 200
    completed = await media_api.post(f"{base}/complete", json={"epoch": 1}, headers=bearer(token))
    assert completed.status_code == 200
    assert completed.json()["sha256"] == expected

    approved = await media_api.post(
        f"{base}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": expected},
        headers=bearer(token),
    )
    assert approved.status_code == 200

    # A final seek is a checked tail read and resolves to the original bytes.
    tail = await media_api.get(f"{base}/content", headers={**bearer(token), "Range": "bytes=-64"})
    assert tail.status_code == 206
    assert tail.content == payload[-64:]
    assert tail.headers["content-range"] == f"bytes {len(payload) - 64}-{len(payload) - 1}/{len(payload)}"

    whole = await media_api.get(f"{base}/content", headers=bearer(token))
    assert hashlib.sha256(whole.content).hexdigest() == expected
    assert whole.headers.get("accept-ranges") == "bytes"



async def test_f091_private_range(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """F-091 · private ranges, suffix, 416, and revocation on the next read."""
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Range Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await media_api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    payload = bytes(range(256)) * 15
    expected = hashlib.sha256(payload).hexdigest()
    asset = await make_verified(media_api, token, workspace_id, payload)
    asset_id = asset["asset_id"]
    base = f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}"
    approved = await media_api.post(
        f"{base}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": expected},
        headers=bearer(token),
    )
    assert approved.status_code == 200

    first = await media_api.get(f"{base}/content", headers={**bearer(token), "Range": "bytes=0-99"})
    assert first.status_code == 206
    assert first.content == payload[:100]
    assert first.headers["content-range"] == f"bytes 0-99/{len(payload)}"
    assert first.headers["accept-ranges"] == "bytes"
    assert first.headers["cache-control"] == "private, no-store, max-age=0"
    assert first.headers["x-content-type-options"] == "nosniff"
    assert "public" not in first.headers.get("cache-control", "")

    opened = await media_api.get(f"{base}/content", headers={**bearer(token), "Range": "bytes=3776-"})
    assert opened.status_code == 206
    assert opened.content == payload[3776:]

    suffix = await media_api.get(f"{base}/content", headers={**bearer(token), "Range": "bytes=-128"})
    assert suffix.status_code == 206
    assert suffix.content == payload[-128:]

    suffix_too_long = await media_api.get(
        f"{base}/content", headers={**bearer(token), "Range": "bytes=-99999"}
    )
    assert suffix_too_long.status_code == 206
    assert suffix_too_long.content == payload

    unsatisfiable = await media_api.get(
        f"{base}/content", headers={**bearer(token), "Range": "bytes=99999-"}
    )
    assert unsatisfiable.status_code == 416
    assert unsatisfiable.headers["content-range"] == f"bytes */{len(payload)}"
    assert unsatisfiable.headers["cache-control"] == "private, no-store, max-age=0"

    multi = await media_api.get(
        f"{base}/content", headers={**bearer(token), "Range": "bytes=0-1,5-6"}
    )
    assert multi.status_code == 416

    # A missing model does not block preview: no model route exists in this build.
    model = await media_api.get("/api/v1/models", headers=bearer(token))
    assert model.status_code == 404
    still_readable = await media_api.get(f"{base}/content", headers={**bearer(token), "Range": "bytes=0-9"})
    assert still_readable.status_code == 206

    # Revocation fences the next protected media read although the token is valid.
    revoked = await media_api.post("/api/v1/session/revoke", headers=bearer(token))
    assert revoked.status_code == 200
    denied = await media_api.get(f"{base}/content", headers={**bearer(token), "Range": "bytes=0-9"})
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "session_revoked"
