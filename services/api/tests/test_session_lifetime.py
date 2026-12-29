"""R04 · idle and absolute session lifetimes, terminal expiry, step-up and streams.

Boundaries are evaluated with server time inside Postgres. Tests age the stored
anchors with SQL intervals (never freezegun) and evaluate the exact-boundary
predicate inside one transaction where `now()` is fixed, so "one tick before,
exactly at, after" are deterministic.
"""
from __future__ import annotations

import uuid

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import accounts, sources
from app.auth import Identity

from .conftest import mint_access_token, seed_users, seed_workspace
from .test_sources import make_verified, media_api  # noqa: F401  (fixture re-export)


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def age(
    dsn: str,
    session_id: uuid.UUID,
    *,
    last_activity: str | None = None,
    first_seen: str | None = None,
) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        if last_activity is not None:
            connection.execute(
                "UPDATE app.session_controls SET last_activity_at = now() + %s::interval, "
                "version = version + 1, updated_at = now() WHERE session_id = %s",
                (last_activity, session_id),
            )
        if first_seen is not None:
            connection.execute(
                "UPDATE app.session_controls SET first_seen_at = now() + %s::interval, "
                "version = version + 1, updated_at = now() WHERE session_id = %s",
                (first_seen, session_id),
            )


def session_row(dsn: str, session_id: uuid.UUID) -> tuple:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return connection.execute(
            "SELECT first_seen_at, last_seen_at, last_activity_at, step_up_at, "
            "revoked_at, expired_at, expire_reason "
            "FROM app.session_controls WHERE session_id = %s",
            (session_id,),
        ).fetchone()


def seed_session(
    dsn: str,
    *,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    first_seen: str = "-0 seconds",
    last_activity: str = "-0 seconds",
) -> None:
    """Insert a session row with backdated anchors; inserts do not fire the terminal trigger."""
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO app.session_controls "
            "(session_id, user_id, first_seen_at, last_seen_at, last_activity_at) "
            "VALUES (%s, %s, now() + %s::interval, now() + %s::interval, now() + %s::interval)",
            (session_id, user_id, first_seen, last_activity, last_activity),
        )


def exact_idle_boundary(dsn: str, user_id: uuid.UUID) -> bool:
    """Evaluate the idle predicate at exactly now() == last_activity_at + 30 min, now() frozen."""
    with psycopg.connect(dsn, autocommit=False) as connection:
        inserted = connection.execute(
            "INSERT INTO app.session_controls "
            "(session_id, user_id, first_seen_at, last_seen_at, last_activity_at) "
            "VALUES (gen_random_uuid(), %s, now(), now(), now() - make_interval(secs => 1800)) "
            "RETURNING session_id",
            (user_id,),
        ).fetchone()[0]
        alive = connection.execute(
            "SELECT now() < last_activity_at + make_interval(secs => 1800) "
            "FROM app.session_controls WHERE session_id = %s",
            (inserted,),
        ).fetchone()[0]
        connection.rollback()
    return bool(alive)


def exact_absolute_boundary(dsn: str, user_id: uuid.UUID) -> bool:
    """Evaluate the absolute predicate at exactly now() == first_seen_at + 12 h, now() frozen."""
    with psycopg.connect(dsn, autocommit=False) as connection:
        inserted = connection.execute(
            "INSERT INTO app.session_controls "
            "(session_id, user_id, first_seen_at, last_seen_at, last_activity_at) "
            "VALUES (gen_random_uuid(), %s, now() - make_interval(secs => 43200), now(), now()) "
            "RETURNING session_id",
            (user_id,),
        ).fetchone()[0]
        alive = connection.execute(
            "SELECT now() < first_seen_at + make_interval(secs => 43200) "
            "FROM app.session_controls WHERE session_id = %s",
            (inserted,),
        ).fetchone()[0]
        connection.rollback()
    return bool(alive)


async def test_idle_boundary_before_exactly_at_and_after(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    seed_users(tenant_db, user_id)
    token = mint_access_token(signing_key, user_id=user_id, session_id=session_id)
    opened = await api.post("/api/v1/session/open", headers=bearer(token))
    assert opened.status_code == 200
    body = opened.json()
    assert body["status"] == "active" and body["expire_reason"] is None
    assert body["idle_expires_at"] > body["last_activity_at"]
    assert body["absolute_expires_at"] > body["first_seen_at"]

    # One tick before the 30-minute idle boundary: allowed, and the read does not
    # move the activity anchor (only a state-changing command may).
    age(tenant_db, session_id, last_activity="-29 minutes -59 seconds")
    aged = session_row(tenant_db, session_id)[2]
    before = await api.get("/api/v1/me", headers=bearer(token))
    assert before.status_code == 200
    assert session_row(tenant_db, session_id)[2] == aged

    # Exactly at the boundary the touch predicate is already expired.
    assert exact_idle_boundary(tenant_db, user_id) is False

    # After the boundary: a distinct, machine-readable reason and a terminal row.
    age(tenant_db, session_id, last_activity="-30 minutes -2 seconds")
    after = await api.get("/api/v1/me", headers=bearer(token))
    assert after.status_code == 401
    assert after.json()["error"]["code"] == "session_idle_expired"
    row = session_row(tenant_db, session_id)
    assert row[4] is None and row[5] is not None and row[6] == "idle"

    # A refreshed token for the same session id and a reopen are both refused.
    refreshed = mint_access_token(signing_key, user_id=user_id, session_id=session_id)
    replay = await api.get("/api/v1/me", headers=bearer(refreshed))
    assert replay.status_code == 401 and replay.json()["error"]["code"] == "session_idle_expired"
    reopen = await api.post("/api/v1/session/open", headers=bearer(refreshed))
    assert reopen.status_code == 401 and reopen.json()["error"]["code"] == "session_idle_expired"


async def test_absolute_boundary_ignores_recent_activity(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    user_id = uuid.uuid4()
    inside = uuid.uuid4()
    outside = uuid.uuid4()
    seed_users(tenant_db, user_id)
    seed_session(
        tenant_db,
        session_id=inside,
        user_id=user_id,
        first_seen="-11 hours -59 minutes -58 seconds",
        last_activity="-10 seconds",
    )
    seed_session(
        tenant_db,
        session_id=outside,
        user_id=user_id,
        first_seen="-12 hours -2 seconds",
        last_activity="-5 seconds",
    )
    inside_token = mint_access_token(signing_key, user_id=user_id, session_id=inside)
    outside_token = mint_access_token(signing_key, user_id=user_id, session_id=outside)

    before = await api.get("/api/v1/me", headers=bearer(inside_token))
    assert before.status_code == 200

    assert exact_absolute_boundary(tenant_db, user_id) is False

    after = await api.get("/api/v1/me", headers=bearer(outside_token))
    assert after.status_code == 401
    assert after.json()["error"]["code"] == "session_absolute_expired"
    row = session_row(tenant_db, outside)
    assert row[5] is not None and row[6] == "absolute"


async def test_reads_opening_polls_and_refresh_never_extend_but_a_command_does(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    session_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Lifetime")
    token = mint_access_token(signing_key, user_id=owner_id, session_id=session_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200
    initial = session_row(tenant_db, session_id)[2]

    refreshed = mint_access_token(signing_key, user_id=owner_id, session_id=session_id)
    for _ in range(3):
        assert (await api.get("/api/v1/me", headers=bearer(refreshed))).status_code == 200
        assert (await api.post("/api/v1/session/open", headers=bearer(refreshed))).status_code == 200
    unchanged = session_row(tenant_db, session_id)
    assert unchanged[2] == initial, "reads, polls, refreshes and opens must not extend idle"

    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows",
        json={"name": "Real user action"},
        headers=bearer(refreshed),
    )
    assert created.status_code == 201
    assert session_row(tenant_db, session_id)[2] > initial

    age(tenant_db, session_id, last_activity="-30 minutes -2 seconds")
    denied = await api.get("/api/v1/me", headers=bearer(refreshed))
    assert denied.status_code == 401 and denied.json()["error"]["code"] == "session_idle_expired"



async def test_expired_session_is_terminal_and_an_independent_session_stays_usable(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    first_user = uuid.uuid4()
    second_user = uuid.uuid4()
    first_session = uuid.uuid4()
    second_session = uuid.uuid4()
    seed_users(tenant_db, first_user, second_user)
    first_token = mint_access_token(signing_key, user_id=first_user, session_id=first_session)
    second_token = mint_access_token(signing_key, user_id=second_user, session_id=second_session)
    assert (await api.post("/api/v1/session/open", headers=bearer(first_token))).status_code == 200
    assert (await api.post("/api/v1/session/open", headers=bearer(second_token))).status_code == 200

    age(tenant_db, first_session, last_activity="-31 minutes")
    assert (await api.get("/api/v1/me", headers=bearer(first_token))).status_code == 401
    assert (await api.get("/api/v1/me", headers=bearer(second_token))).status_code == 200

    with psycopg.connect(tenant_db, autocommit=True) as connection:
        for statement in (
            "UPDATE app.session_controls SET expired_at = NULL, expire_reason = NULL, version = version + 1 WHERE session_id = %s",
            "UPDATE app.session_controls SET expire_reason = 'absolute', version = version + 1 WHERE session_id = %s",
            "UPDATE app.session_controls SET last_activity_at = now(), version = version + 1 WHERE session_id = %s",
            "UPDATE app.session_controls SET first_seen_at = now(), version = version + 1 WHERE session_id = %s",
        ):
            with pytest.raises(psycopg.errors.CheckViolation):
                connection.execute(statement, (first_session,))


async def test_role_removal_keeps_the_session_and_private_reads_are_not_cacheable(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    owner_id = uuid.uuid4()
    member_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    session_id = uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Role Workspace",
        members={member_id: "builder"},
    )
    token = mint_access_token(signing_key, user_id=member_id, session_id=session_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200
    visible = await api.get(f"/api/v1/workspaces/{workspace_id}", headers=bearer(token))
    assert visible.status_code == 200
    assert visible.headers.get("cache-control") == "no-store"

    with psycopg.connect(tenant_db, autocommit=True) as connection:
        connection.execute(
            "DELETE FROM app.memberships WHERE workspace_id = %s AND user_id = %s",
            (workspace_id, member_id),
        )
    hidden = await api.get(f"/api/v1/workspaces/{workspace_id}", headers=bearer(token))
    assert hidden.status_code == 404
    me = await api.get("/api/v1/me", headers=bearer(token))
    assert me.status_code == 200
    assert me.json()["memberships"] == []
    assert me.headers.get("cache-control") == "no-store"


async def test_session_valid_reflects_revocation_and_expiry(tenant_db: str) -> None:
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    seed_users(tenant_db, user_id)
    identity = Identity(user_id=user_id, session_id=session_id)
    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        await accounts.touch_session(connection, identity)
        assert await accounts.session_valid(
            connection, identity, idle_seconds=1800, absolute_seconds=43200
        )
        await accounts.revoke_session(connection, identity)
        assert not await accounts.session_valid(
            connection, identity, idle_seconds=1800, absolute_seconds=43200
        )

    second = uuid.uuid4()
    other = Identity(user_id=user_id, session_id=second)
    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        await accounts.touch_session(connection, other)
    age(tenant_db, second, last_activity="-31 minutes")
    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        assert not await accounts.session_valid(
            connection, other, idle_seconds=1800, absolute_seconds=43200
        )



async def test_stream_stops_when_the_session_check_fails_mid_read(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_id = uuid.uuid4()
    workspace_id = uuid.uuid4()
    session_id = uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=workspace_id, owner_id=owner_id, name="Stream Fence")
    token = mint_access_token(signing_key, user_id=owner_id, session_id=session_id)
    assert (await media_api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200
    payload = bytes(range(256)) * 800  # 204_800 bytes: four 65_536-byte chunks
    asset = await make_verified(media_api, token, workspace_id, payload)
    asset_id = asset["asset_id"]
    base = f"/api/v1/workspaces/{workspace_id}/assets/{asset_id}"
    approved = await media_api.post(
        f"{base}/approve-preview",
        json={"source_generation": 1, "plan_revision": 1, "render_sha256": asset["sha256"]},
        headers=bearer(token),
    )
    assert approved.status_code in {200, 201}, approved.text
    consent = await media_api.post(
        f"{base}/consents",
        json={"decision": "grant", "purpose": "analysis"},
        headers=bearer(token),
    )
    assert consent.status_code == 200, consent.text

    calls = {"count": 0}

    async def valid_once(connection, identity, *, idle_seconds, absolute_seconds):
        calls["count"] += 1
        return calls["count"] == 1

    monkeypatch.setattr(accounts, "session_valid", valid_once)
    response = await media_api.get(f"{base}/content", headers=bearer(token))
    assert response.status_code == 200
    assert len(response.content) == sources.CHUNK, "only the first chunk may leave before the fence"
    assert int(response.headers["content-length"]) == len(payload)
    assert calls["count"] == 2


class StubReauth:
    async def verify(self, identity, proof: str) -> bool:
        return proof == "reauth-ok"


async def test_step_up_requires_verified_reauth_and_is_never_a_refreshed_token(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    application = api._transport.app
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    seed_users(tenant_db, user_id)
    token = mint_access_token(signing_key, user_id=user_id, session_id=session_id)
    assert (await api.post("/api/v1/session/open", headers=bearer(token))).status_code == 200

    unavailable = await api.post("/api/v1/session/step-up", json={"proof": "x"}, headers=bearer(token))
    assert unavailable.status_code == 503
    assert unavailable.json()["error"]["code"] == "reauth_unavailable"

    application.state.reauth = StubReauth()
    missing = await api.get("/api/v1/session/step-up", headers=bearer(token))
    assert missing.status_code == 401 and missing.json()["error"]["code"] == "step_up_required"
    wrong = await api.post("/api/v1/session/step-up", json={"proof": "guess"}, headers=bearer(token))
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "reauth_failed"

    refreshed = mint_access_token(signing_key, user_id=user_id, session_id=session_id)
    assert (await api.get("/api/v1/session/step-up", headers=bearer(refreshed))).status_code == 401

    agreed = await api.post("/api/v1/session/step-up", json={"proof": "reauth-ok"}, headers=bearer(refreshed))
    assert agreed.status_code == 200 and agreed.json()["step_up_at"] is not None
    assert (await api.get("/api/v1/session/step-up", headers=bearer(refreshed))).status_code == 200

    with psycopg.connect(tenant_db, autocommit=True) as connection:
        connection.execute(
            "UPDATE app.session_controls SET step_up_at = now() - interval '10 minutes 2 seconds', "
            "version = version + 1 WHERE session_id = %s",
            (session_id,),
        )
    stale = await api.get("/api/v1/session/step-up", headers=bearer(refreshed))
    assert stale.status_code == 401 and stale.json()["error"]["code"] == "step_up_required"

