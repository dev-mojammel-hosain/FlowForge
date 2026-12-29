"""Verified session and personal workspace behavior (B05).

Every request goes through real FastAPI routes, the real verifier configured
with an inline JWKS, the real Postgres tenant schema and RLS.
"""
from __future__ import annotations

import asyncio
import uuid

import httpx
from cryptography.hazmat.primitives.asymmetric import ec

from .conftest import count_rows, mint_access_token, seed_users, seed_workspace


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


async def test_open_then_revoke_fences_replay(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    seed_users(tenant_db, user_id)
    token = mint_access_token(signing_key, user_id=user_id, session_id=session_id)

    opened = await api.post("/api/v1/session/open", headers=bearer(token))
    assert opened.status_code == 200
    body = opened.json()
    assert body["status"] == "active"
    assert body["session_id"] == str(session_id)
    assert body["user_id"] == str(user_id)
    assert body["revoked_at"] is None

    me = await api.get("/api/v1/me", headers=bearer(token))
    assert me.status_code == 200
    assert me.json()["memberships"] == []

    refreshed = await api.post("/api/v1/session/open", headers=bearer(token))
    assert refreshed.status_code == 200
    assert refreshed.json()["last_seen_at"] >= body["last_seen_at"]

    revoked = await api.post("/api/v1/session/revoke", headers=bearer(token))
    assert revoked.status_code == 200
    revoked_body = revoked.json()
    assert revoked_body["status"] == "revoked"
    assert revoked_body["revoked_at"] is not None

    replay = await api.get("/api/v1/me", headers=bearer(token))
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "session_revoked"

    reopen = await api.post("/api/v1/session/open", headers=bearer(token))
    assert reopen.status_code == 401
    assert reopen.json()["error"]["code"] == "session_revoked"

    again = await api.post("/api/v1/session/revoke", headers=bearer(token))
    assert again.status_code == 200
    assert again.json()["revoked_at"] == revoked_body["revoked_at"]
    assert count_rows(tenant_db, "session_controls", "session_id = %s", (session_id,)) == 1


async def test_revoke_before_open_still_fences_the_session(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    user_id = uuid.uuid4()
    seed_users(tenant_db, user_id)
    token = mint_access_token(signing_key, user_id=user_id)

    revoked = await api.post("/api/v1/session/revoke", headers=bearer(token))
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"

    opened = await api.post("/api/v1/session/open", headers=bearer(token))
    assert opened.status_code == 401
    assert opened.json()["error"]["code"] == "session_revoked"


async def test_me_is_scoped_to_the_signed_in_user(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    other_id = uuid.uuid4()
    own_workspace = uuid.uuid4()
    foreign_workspace = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=own_workspace, owner_id=owner_id, name="Own Workspace")
    seed_workspace(tenant_db, workspace_id=foreign_workspace, owner_id=other_id, name="Foreign Workspace")

    token = mint_access_token(signing_key, user_id=owner_id)
    response = await api.get("/api/v1/me", headers=bearer(token))
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(owner_id)
    assert [item["workspace_id"] for item in body["memberships"]] == [str(own_workspace)]
    assert body["memberships"][0]["role"] == "owner"
    assert body["memberships"][0]["name"] == "Own Workspace"
    assert "Foreign Workspace" not in response.text


async def test_f065_jwt_scope(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    """F-065 · token and current session are verified before any membership read.

    A token from another project, a revoked session and a valid identity without
    membership each fail without exposing workspace data.
    """
    owner_id = uuid.uuid4()
    outsider_id = uuid.uuid4()
    revoked_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Owner Private Workspace")
    seed_users(tenant_db, outsider_id, revoked_id)

    foreign_key = ec.generate_private_key(ec.SECP256R1())
    foreign_token = mint_access_token(foreign_key, user_id=owner_id, kid="another-project-key")
    foreign_read = await api.get(f"/api/v1/workspaces/{workspace_id}", headers=bearer(foreign_token))
    assert foreign_read.status_code == 401
    assert foreign_read.json()["error"]["code"] == "invalid_token"
    assert "Owner Private Workspace" not in foreign_read.text

    revoked_token = mint_access_token(signing_key, user_id=revoked_id)
    opened = await api.post("/api/v1/session/open", headers=bearer(revoked_token))
    assert opened.status_code == 200
    revoked = await api.post("/api/v1/session/revoke", headers=bearer(revoked_token))
    assert revoked.status_code == 200
    revoked_read = await api.get(f"/api/v1/workspaces/{workspace_id}", headers=bearer(revoked_token))
    assert revoked_read.status_code == 401
    assert revoked_read.json()["error"]["code"] == "session_revoked"
    assert "Owner Private Workspace" not in revoked_read.text

    outsider_token = mint_access_token(signing_key, user_id=outsider_id)
    outsider_read = await api.get(f"/api/v1/workspaces/{workspace_id}", headers=bearer(outsider_token))
    assert outsider_read.status_code == 404
    assert outsider_read.json()["error"]["code"] == "not_found"
    assert "Owner Private Workspace" not in outsider_read.text
    outsider_me = await api.get("/api/v1/me", headers=bearer(outsider_token))
    assert outsider_me.status_code == 200
    assert outsider_me.json()["memberships"] == []

    owner_token = mint_access_token(signing_key, user_id=owner_id)
    owner_read = await api.get(f"/api/v1/workspaces/{workspace_id}", headers=bearer(owner_token))
    assert owner_read.status_code == 200
    assert owner_read.json()["name"] == "Owner Private Workspace"
    assert owner_read.json()["role"] == "owner"


async def test_racing_first_workspace_requests_create_exactly_one(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    user_id = uuid.uuid4()
    seed_users(tenant_db, user_id)
    token = mint_access_token(signing_key, user_id=user_id)
    payload = {"name": "Personal", "timezone": "Europe/Berlin"}

    first, second = await asyncio.gather(
        api.post("/api/v1/workspaces", json=payload, headers=bearer(token)),
        api.post("/api/v1/workspaces", json=payload, headers=bearer(token)),
    )
    for response in (first, second):
        assert response.status_code in {200, 201}, response.text
        assert response.json()["kind"] == "personal"
        assert response.json()["role"] == "owner"
    assert first.json()["id"] == second.json()["id"]
    workspace_id = uuid.UUID(first.json()["id"])

    assert count_rows(tenant_db, "workspaces", "owner_user_id = %s", (user_id,)) == 1
    assert count_rows(tenant_db, "memberships", "user_id = %s", (user_id,)) == 1
    assert count_rows(tenant_db, "events", "workspace_id = %s", (workspace_id,)) == 1
    assert count_rows(tenant_db, "outbox", "workspace_id = %s", (workspace_id,)) == 1

    me = await api.get("/api/v1/me", headers=bearer(token))
    memberships = me.json()["memberships"]
    assert len(memberships) == 1
    assert memberships[0]["workspace_id"] == str(workspace_id)
    assert memberships[0]["timezone"] == "Europe/Berlin"

    replay = await api.post("/api/v1/workspaces", json=payload, headers=bearer(token))
    assert replay.status_code == 200
    assert replay.json()["id"] == str(workspace_id)
    assert count_rows(tenant_db, "events", "workspace_id = %s", (workspace_id,)) == 1


async def test_patch_requires_if_match_and_an_admin_role(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    builder_id = uuid.uuid4()
    outsider_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Before",
        members={builder_id: "builder"},
    )
    seed_users(tenant_db, outsider_id)
    owner_token = mint_access_token(signing_key, user_id=owner_id)
    builder_token = mint_access_token(signing_key, user_id=builder_id)
    outsider_token = mint_access_token(signing_key, user_id=outsider_id)
    url = f"/api/v1/workspaces/{workspace_id}"

    member_read = await api.get(url, headers=bearer(builder_token))
    assert member_read.status_code == 200
    assert member_read.json()["role"] == "builder"

    forbidden = await api.patch(
        url, json={"name": "Hijacked"}, headers={**bearer(builder_token), "If-Match": '"1"'}
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "insufficient_role"

    foreign = await api.patch(
        url, json={"name": "Hijacked"}, headers={**bearer(outsider_token), "If-Match": '"1"'}
    )
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "not_found"

    missing = await api.patch(url, json={"name": "Renamed"}, headers=bearer(owner_token))
    assert missing.status_code == 428
    assert missing.json()["error"]["code"] == "precondition_required"

    malformed = await api.patch(
        url, json={"name": "Renamed"}, headers={**bearer(owner_token), "If-Match": "not-a-version"}
    )
    assert malformed.status_code == 400
    assert malformed.json()["error"]["code"] == "invalid_precondition"

    updated = await api.patch(
        url,
        json={"name": "Renamed", "timezone": "Europe/Berlin"},
        headers={**bearer(owner_token), "If-Match": '"1"'},
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["version"] == 2
    assert body["name"] == "Renamed"
    assert body["timezone"] == "Europe/Berlin"
    assert body["role"] == "owner"
    assert updated.headers["etag"] == '"2"'

    stale = await api.patch(
        url, json={"name": "Too late"}, headers={**bearer(owner_token), "If-Match": '"1"'}
    )
    assert stale.status_code == 412
    assert stale.json()["error"]["code"] == "precondition_failed"
    assert stale.headers["etag"] == '"2"'

    current = await api.get(url, headers=bearer(owner_token))
    assert current.json()["name"] == "Renamed"
    assert count_rows(tenant_db, "events", "workspace_id = %s", (workspace_id,)) == 1


async def test_patch_validates_the_iana_timezone_and_rejects_empty_body(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Validated")
    token = mint_access_token(signing_key, user_id=owner_id)
    url = f"/api/v1/workspaces/{workspace_id}"

    bad_zone = await api.patch(
        url, json={"timezone": "Mars/Olympus"}, headers={**bearer(token), "If-Match": '"1"'}
    )
    assert bad_zone.status_code == 422
    issues = bad_zone.json()["error"]["field_issues"]
    assert any(issue["field"] == "timezone" for issue in issues)

    empty = await api.patch(url, json={}, headers={**bearer(token), "If-Match": '"1"'})
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "validation_failed"

    bad_create = await api.post(
        "/api/v1/workspaces", json={"name": "Nope", "timezone": "Not/AZone"}, headers=bearer(token)
    )
    assert bad_create.status_code == 422
    assert any(issue["field"] == "timezone" for issue in bad_create.json()["error"]["field_issues"])


async def test_missing_bearer_and_expired_tokens_are_401_with_a_challenge(
    api: httpx.AsyncClient, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    missing = await api.get("/api/v1/me")
    assert missing.status_code == 401
    assert missing.json()["error"]["code"] == "authentication_required"
    assert missing.headers["www-authenticate"] == "Bearer"

    expired = mint_access_token(signing_key, user_id=uuid.uuid4(), expires_in=-60)
    rejected = await api.get("/api/v1/me", headers=bearer(expired))
    assert rejected.status_code == 401
    assert rejected.json()["error"]["code"] == "token_expired"
