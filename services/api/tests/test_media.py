"""Bounded import storage (B10).

F-067 proves admission reserves capacity and refuses a full volume recoverably.
F-074 proves out-of-order, repeated and missing parts produce exactly one
verified file with a manifest and an exact source hash.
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

from .conftest import mint_access_token, seed_workspace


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
    epoch: int,
    ordinal: int,
    offset: int,
    data: bytes,
    *,
    length: int | None = None,
    digest: str | None = None,
) -> httpx.Response:
    return await api.put(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/epochs/{epoch}/parts/{ordinal}",
        params={
            "offset": offset,
            "length": len(data) if length is None else length,
            "sha256": digest or hashlib.sha256(data).hexdigest(),
        },
        content=data,
        headers={**bearer(token), "content-type": "application/octet-stream"},
    )


async def test_f067_disk_reserve(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """F-067 · reserve a unique path and protect the declared capacity."""
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Capacity Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await media_api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    limits = await media_api.get(
        f"/api/v1/workspaces/{workspace_id}/upload-limits", headers=bearer(token)
    )
    assert limits.status_code == 200
    body = limits.json()
    assert body["volume"] == "local"
    assert body["available_bytes"] > 0
    assert body["eligible_destinations"] == ["local"]
    assert body["generation"] == 1
    assert body["part_size"] >= 1024

    with psycopg.connect(tenant_db, autocommit=True) as connection:
        original = connection.execute(
            "SELECT usable_bytes FROM app.storage_usage WHERE volume = 'local'"
        ).fetchone()[0]
        counters = connection.execute(
            "SELECT reserved_bytes, used_bytes FROM app.storage_usage WHERE volume = 'local'"
        ).fetchone()
        # R02: the configured quota is the limit; the reserve floors apply to the
        # measured disk, not to the logical quota. Fill the quota itself.
        connection.execute(
            "UPDATE app.storage_usage SET usable_bytes = %s WHERE volume = 'local'",
            (counters[0] + counters[1] + 1024,),
        )
    try:
        refused = await media_api.post(
            f"/api/v1/workspaces/{workspace_id}/assets",
            json={"declared_bytes": 4096},
            headers=bearer(token),
        )
        assert refused.status_code == 507
        assert refused.json()["error"]["code"] in {"insufficient_space", "insufficient_disk"}
        assert "nothing was created" in refused.json()["error"]["message"].lower()

        with psycopg.connect(tenant_db, autocommit=True) as connection:
            assets = connection.execute(
                "SELECT count(*) FROM app.assets WHERE workspace_id = %s", (workspace_id,)
            ).fetchone()[0]
            reservations = connection.execute(
                "SELECT count(*) FROM app.capacity_reservations WHERE workspace_id = %s",
                (workspace_id,),
            ).fetchone()[0]
            reserved = connection.execute(
                "SELECT reserved_bytes FROM app.storage_usage WHERE volume = 'local'"
            ).fetchone()[0]
        assert (assets, reservations) == (0, 0)
        assert reserved == counters[0], "a refusal must not leave a reservation"
    finally:
        with psycopg.connect(tenant_db, autocommit=True) as connection:
            connection.execute(
                "UPDATE app.storage_usage SET usable_bytes = %s WHERE volume = 'local'", (original,)
            )

    first = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets",
        json={"declared_bytes": 4096, "part_size": 2048},
        headers=bearer(token),
    )
    assert first.status_code == 201
    second = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets",
        json={"declared_bytes": 4096, "part_size": 2048},
        headers=bearer(token),
    )
    assert second.status_code == 201
    assert first.json()["locator"] != second.json()["locator"]
    reserved_after = await media_api.get(
        f"/api/v1/workspaces/{workspace_id}/upload-limits", headers=bearer(token)
    )
    assert reserved_after.json()["reserved_bytes"] == counters[0] + 8192



async def test_f074_part_identity(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    tmp_path: Path,
) -> None:
    """F-074 · out-of-order, repeated, conflicting and missing parts."""
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Parts Workspace")
    token = mint_access_token(signing_key, user_id=owner_id)
    assert (await media_api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    payload = bytes(range(256)) * 15  # 3840 deterministic bytes
    pieces = [payload[index : index + 1280] for index in range(0, len(payload), 1280)]
    assert len(pieces) == 3
    expected = hashlib.sha256(payload).hexdigest()

    admitted = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets",
        json={"declared_bytes": len(payload), "part_size": 4096},
        headers=bearer(token),
    )
    assert admitted.status_code == 201
    asset_id = admitted.json()["asset_id"]
    locator = admitted.json()["locator"]

    opened = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/epochs",
        json={"codec": "vp9"},
        headers=bearer(token),
    )
    assert opened.status_code == 201
    assert opened.json()["state"] == "open"

    # Out of order: 2, 0, 1.
    for ordinal in (2, 0, 1):
        receipt = await put_part(
            media_api, token, workspace_id, asset_id, 1, ordinal, ordinal * 1280, pieces[ordinal]
        )
        assert receipt.status_code == 201, receipt.text
        assert receipt.json()["duplicate"] is False

    repeated = await put_part(media_api, token, workspace_id, asset_id, 1, 1, 1280, pieces[1])
    assert repeated.status_code == 200
    assert repeated.json()["duplicate"] is True
    again = await put_part(media_api, token, workspace_id, asset_id, 1, 1, 1280, pieces[1])
    assert again.json()["receipt"] == repeated.json()["receipt"]

    conflicting = await put_part(
        media_api, token, workspace_id, asset_id, 1, 1, 1280, b"different-bytes" * 90
    )
    assert conflicting.status_code == 409
    assert conflicting.json()["error"]["code"] == "part_conflict"

    beyond = await put_part(media_api, token, workspace_id, asset_id, 1, 3, 99_999, b"x" * 16)
    assert beyond.status_code == 409
    assert beyond.json()["error"]["code"] == "range_outside_asset"

    oversized = await put_part(media_api, token, workspace_id, asset_id, 1, 4, 0, b"y" * 5000)
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "part_too_large"

    digest_mismatch = await put_part(
        media_api, token, workspace_id, asset_id, 1, 4, 0, b"z" * 32, digest="0" * 64
    )
    assert digest_mismatch.status_code == 400
    assert digest_mismatch.json()["error"]["code"] == "digest_mismatch"

    listing = await media_api.get(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/parts",
        params={"epoch": 1},
        headers=bearer(token),
    )
    assert listing.status_code == 200
    assert [part["ordinal"] for part in listing.json()["parts"]] == [0, 1, 2]
    assert listing.json()["missing"] == []


    # Missing middle: a second asset with parts 0 and 2 only.
    gap_admission = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets",
        json={"declared_bytes": len(payload), "part_size": 4096},
        headers=bearer(token),
    )
    gap_asset = gap_admission.json()["asset_id"]
    await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{gap_asset}/epochs",
        json={"codec": "vp9"},
        headers=bearer(token),
    )
    for ordinal in (0, 2):
        assert (
            await put_part(
                media_api, token, workspace_id, gap_asset, 1, ordinal, ordinal * 1280, pieces[ordinal]
            )
        ).status_code == 201
    gap_listing = await media_api.get(
        f"/api/v1/workspaces/{workspace_id}/assets/{gap_asset}/parts",
        params={"epoch": 1},
        headers=bearer(token),
    )
    assert gap_listing.json()["missing"] == [{"start": 1280, "length": 1280}]

    gap_close = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{gap_asset}/epochs/1/close",
        json={"total_bytes": len(payload), "part_count": 2},
        headers=bearer(token),
    )
    assert gap_close.status_code == 409
    assert gap_close.json()["error"]["code"] == "range_gap"

    early_complete = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{gap_asset}/complete",
        json={"epoch": 1},
        headers=bearer(token),
    )
    assert early_complete.status_code == 409
    assert early_complete.json()["error"]["code"] == "epoch_not_sealed"

    sealed = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/epochs/1/close",
        json={
            "total_bytes": len(payload),
            "part_count": 3,
            "index_revision": 1,
            "expected_sha256": expected,
        },
        headers=bearer(token),
    )
    assert sealed.status_code == 200
    assert sealed.json()["state"] == "sealed"
    assert len(sealed.json()["manifest_sha256"]) == 64

    # A crash between flush and commit leaves a staged file the completion ignores.
    epoch_dir = tmp_path / "media" / locator / "epoch-1"
    stray = epoch_dir / "000009.deadbeef.tmp"
    stray.write_bytes(b"staged-but-never-recorded")

    completed = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/complete",
        json={"epoch": 1},
        headers=bearer(token),
    )
    assert completed.status_code == 200, completed.text
    body = completed.json()
    assert body["sha256"] == expected
    assert body["verified_bytes"] == len(payload)
    assert "available" in body["probe"]
    assert (epoch_dir / "source.bin").read_bytes() == payload
    assert stray.exists(), "the stray staging file is untouched by completion"

    stored = await media_api.get(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}", headers=bearer(token)
    )
    assert stored.json()["state"] == "verified"
    assert stored.json()["sha256"] == expected
    assert stored.json()["session_state"] == "closed"
    assert stored.json()["epoch"]["state"] == "verified"

    repeated_complete = await media_api.post(
        f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}/complete",
        json={"epoch": 1},
        headers=bearer(token),
    )
    assert repeated_complete.status_code == 200
    assert repeated_complete.json()["sha256"] == expected

    with psycopg.connect(tenant_db, autocommit=True) as connection:
        used, reserved = connection.execute(
            "SELECT used_bytes, reserved_bytes FROM app.storage_usage WHERE volume = 'local'"
        ).fetchone()
        parts = connection.execute(
            "SELECT count(*) FROM app.media_parts WHERE workspace_id = %s AND asset_id = %s",
            (workspace_id, asset_id),
        ).fetchone()[0]
    assert parts == 3, "each position is stored once"
    assert used >= len(payload)
    assert reserved >= len(payload), "the unfinished gap asset keeps its reservation"
