"""R02 · capacity floors, physical domains and the reservation lifecycle.

F-R02-1 proves the shared-device boundary exactly (one byte below refuses, exact
equality admits); F-R02-2 proves an unavailable measurement or a separate database
device refuses safely; F-R02-3 proves one bounded sweeper per expired reservation
with parts preserved and no double release; F-R02-4 proves renewal, reacquisition
and the fence generation; F-R02-5 proves commit versus reclaim; F-R02-6 proves two
concurrent uploads near the quota. The migration test proves a clean install and an
upgrade that preserves a larger custom reserve, both against disposable databases.
"""
from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import ValidationError

from app import capacity, media
from app.config import Settings
from app.main import create_app

from .conftest import _create_database, _drop_database, mint_access_token, seed_workspace

MIB = capacity.MIB
GIB = capacity.GIB
# 960 MiB media floor (120 s at 8 MiB/s) + 2 GiB database floor on one device.
SHARED_FLOORS = 960 * MIB + 2 * GIB
DEFAULT_QUOTA = 8 * GIB


def bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


@pytest.fixture()
def capacity_settings(tmp_path: Path, api_settings: Settings) -> Settings:
    return api_settings.model_copy(update={"media_root": str(tmp_path / "media")})


@pytest.fixture()
async def media_api(capacity_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(capacity_settings)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as http:
            yield http


async def seed_tenant(
    api: httpx.AsyncClient,
    dsn: str,
    signing_key: ec.EllipticCurvePrivateKey,
    name: str,
) -> tuple[uuid.UUID, uuid.UUID, str]:
    owner = uuid.uuid4()
    workspace = uuid.uuid4()
    seed_workspace(dsn, workspace_id=workspace, owner_id=owner, name=name)
    token = mint_access_token(signing_key, user_id=owner)
    opened = await api.post("/api/v1/session/open", headers=bearer(token))
    assert opened.status_code == 200, opened.text
    return owner, workspace, token


async def put_part(
    api: httpx.AsyncClient,
    token: str,
    workspace: uuid.UUID,
    asset: str,
    ordinal: int,
    offset: int,
    data: bytes,
) -> httpx.Response:
    return await api.put(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/epochs/1/parts/{ordinal}",
        params={"offset": offset, "length": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        content=data,
        headers={**bearer(token), "content-type": "application/octet-stream"},
    )


def counters(dsn: str) -> tuple[int, int]:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return connection.execute(
            "SELECT reserved_bytes, used_bytes FROM app.storage_usage WHERE volume = 'local'"
        ).fetchone()


def usable(dsn: str) -> int:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return connection.execute(
            "SELECT usable_bytes FROM app.storage_usage WHERE volume = 'local'"
        ).fetchone()[0]


def set_usable(dsn: str, value: int) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            "UPDATE app.storage_usage SET usable_bytes = %s WHERE volume = 'local'", (value,)
        )


def unwritten(dsn: str) -> int:
    with psycopg.connect(dsn, autocommit=True) as connection:
        row = connection.execute(
            "SELECT reserved_bytes, materialized_bytes FROM app.capacity_commitments('local')"
        ).fetchone()
    return max(int(row[0]) - int(row[1]), 0)


def expire(dsn: str, asset: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            "UPDATE app.capacity_reservations SET expires_at = now() - interval '1 second' "
            "WHERE asset_id = %s",
            (asset,),
        )


def sweep(dsn: str) -> tuple:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return connection.execute(
            "SELECT expired_count, released_bytes, materialized_bytes "
            "FROM app.sweep_expired_reservations(50)"
        ).fetchone()


def workspace_rows(dsn: str, workspace: uuid.UUID) -> tuple[int, int]:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return connection.execute(
            "SELECT (SELECT count(*) FROM app.assets WHERE workspace_id = %s),"
            "       (SELECT count(*) FROM app.capacity_reservations WHERE workspace_id = %s)",
            (workspace, workspace),
        ).fetchone()


def reservation(dsn: str, asset: str) -> tuple | None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return connection.execute(
            "SELECT state, reserved_bytes, fence_generation, (expires_at > now() + interval '5 hours') "
            "FROM app.capacity_reservations WHERE asset_id = %s",
            (asset,),
        ).fetchone()


def part_count(dsn: str, asset: str) -> int:
    with psycopg.connect(dsn, autocommit=True) as connection:
        return connection.execute(
            "SELECT count(*) FROM app.media_parts WHERE asset_id = %s", (asset,)
        ).fetchone()[0]


@asynccontextmanager
async def tenant_connection(
    dsn: str, user_id: uuid.UUID, workspace: uuid.UUID
) -> AsyncIterator[psycopg.AsyncConnection]:
    connection = await psycopg.AsyncConnection.connect(dsn)
    try:
        async with connection.transaction():
            await connection.execute("SET LOCAL ROLE flowforge_api")
            await connection.execute(
                "SELECT app.set_request_identity(%s::uuid, %s::uuid)", (workspace, user_id)
            )
            yield connection
    finally:
        await connection.close()


async def sweep_as(dsn: str, user_id: uuid.UUID, workspace: uuid.UUID) -> tuple:
    async with tenant_connection(dsn, user_id, workspace) as connection:
        cursor = await connection.execute(
            "SELECT expired_count, released_bytes, materialized_bytes "
            "FROM app.sweep_expired_reservations(50)"
        )
        return await cursor.fetchone()


def test_floors_use_the_stated_minimums() -> None:
    """8 MiB/s gives a 960 MiB media floor; the database floor is never below 2 GiB."""
    assert capacity.media_floor_bytes(0, 8 * MIB) == 960 * MIB
    assert capacity.media_floor_bytes(0, 1) == 512 * MIB
    assert capacity.media_floor_bytes(5 * GIB, 8 * MIB) == 5 * GIB
    assert capacity.database_floor_bytes(0) == 2 * GIB
    assert capacity.database_floor_bytes(3 * GIB) == 3 * GIB
    assert capacity.checked_int(0, name="zero") == 0
    for invalid in (True, 1.5, "4", -1):
        with pytest.raises(ValueError):
            capacity.checked_int(invalid, name="invalid")


async def test_f_r02_1_shared_device_boundary(
    media_api: httpx.AsyncClient,
    capacity_settings: Settings,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """One byte below the shared floors refuses; exact equality admits."""
    owner, workspace, _token = await seed_tenant(media_api, tenant_db, signing_key, "Boundary")
    original = counters(tenant_db)
    quota = usable(tenant_db)
    set_usable(tenant_db, 64 * GIB)
    try:
        boundary = unwritten(tenant_db) + 4096 + SHARED_FLOORS
        with pytest.raises(media.MediaError) as refused:
            async with tenant_connection(tenant_db, owner, workspace) as connection:
                await media.admit(
                    connection,
                    capacity_settings,
                    owner,
                    workspace,
                    declared_bytes=4096,
                    part_size=4096,
                    measure=lambda _path: boundary - 1,
                )
        assert refused.value.status_code == 507
        assert refused.value.code == "insufficient_disk"
        assert "nothing was created" in refused.value.message.lower()
        assert workspace_rows(tenant_db, workspace) == (0, 0)
        assert counters(tenant_db) == original

        async with tenant_connection(tenant_db, owner, workspace) as connection:
            admission = await media.admit(
                connection,
                capacity_settings,
                owner,
                workspace,
                declared_bytes=4096,
                part_size=4096,
                measure=lambda _path: boundary,
            )
        assert admission.volume.usable_bytes == 64 * GIB
        assert admission.volume.reserve_bytes == 960 * MIB
        assert workspace_rows(tenant_db, workspace) == (1, 1)
        assert counters(tenant_db) == (original[0] + 4096, original[1])

        expire(tenant_db, str(admission.asset_id))
        assert sweep(tenant_db) == (1, 4096, 0)
        assert counters(tenant_db) == original
    finally:
        set_usable(tenant_db, quota)


async def test_f_r02_2_unmeasured_domains_refuse(
    media_api: httpx.AsyncClient,
    capacity_settings: Settings,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """An unavailable measurement, or a separate database device with no path, refuses."""
    owner, workspace, _token = await seed_tenant(media_api, tenant_db, signing_key, "Unmeasured")
    original = counters(tenant_db)
    quota = usable(tenant_db)
    set_usable(tenant_db, 64 * GIB)
    try:
        def broken(_path: Path) -> int:
            raise OSError("measurement unavailable")

        with pytest.raises(media.MediaError) as refused:
            async with tenant_connection(tenant_db, owner, workspace) as connection:
                await media.admit(
                    connection,
                    capacity_settings,
                    owner,
                    workspace,
                    declared_bytes=4096,
                    part_size=4096,
                    measure=broken,
                )
        assert refused.value.code == "capacity_unmeasured"
        assert "nothing was created" in refused.value.message.lower()
        assert workspace_rows(tenant_db, workspace) == (0, 0)
        assert counters(tenant_db) == original

        with psycopg.connect(tenant_db, autocommit=True) as connection:
            connection.execute(
                "UPDATE app.volumes SET physical_device = 'db-only' WHERE id = 'database'"
            )
        try:
            with pytest.raises(media.MediaError) as separate:
                async with tenant_connection(tenant_db, owner, workspace) as connection:
                    await media.admit(
                        connection,
                        capacity_settings,
                        owner,
                        workspace,
                        declared_bytes=4096,
                        part_size=4096,
                        measure=lambda _path: 1 << 50,
                    )
            assert separate.value.code == "capacity_unmeasured"
            assert "nothing was created" in separate.value.message.lower()
            assert workspace_rows(tenant_db, workspace) == (0, 0)
        finally:
            with psycopg.connect(tenant_db, autocommit=True) as connection:
                connection.execute(
                    "UPDATE app.volumes SET physical_device = 'local-disk' WHERE id = 'database'"
                )
        assert counters(tenant_db) == original
    finally:
        set_usable(tenant_db, quota)


def test_settings_refuse_an_undersized_reserve() -> None:
    with pytest.raises(ValidationError):
        Settings(media_reserve_bytes=256 * MIB)
    with pytest.raises(ValidationError):
        Settings(database_reserve_bytes=1 * GIB)
    with pytest.raises(ValidationError):
        Settings(capacity_growth_bytes_per_second=0)
    with pytest.raises(ValidationError):
        Settings(capacity_sweep_batch=0)


async def test_f_r02_3_expired_reservation_settles_once(
    media_api: httpx.AsyncClient,
    capacity_settings: Settings,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """Two sweepers release one expired reservation once; parts survive and a late commit adds nothing."""
    owner, workspace, token = await seed_tenant(media_api, tenant_db, signing_key, "Sweep")
    payload = bytes(range(256)) * 15  # 3840 bytes, three 1280-byte parts
    admitted = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets",
        json={"declared_bytes": len(payload), "part_size": 4096},
        headers=bearer(token),
    )
    assert admitted.status_code == 201, admitted.text
    asset = admitted.json()["asset_id"]
    locator = admitted.json()["locator"]
    opened = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/epochs",
        json={"codec": "vp9"},
        headers=bearer(token),
    )
    assert opened.status_code == 201
    for ordinal in range(3):
        part = payload[ordinal * 1280 : (ordinal + 1) * 1280]
        stored = await put_part(media_api, token, workspace, asset, ordinal, ordinal * 1280, part)
        assert stored.status_code == 201, stored.text

    before = counters(tenant_db)
    expire(tenant_db, asset)
    first, second = await asyncio.gather(
        sweep_as(tenant_db, owner, workspace), sweep_as(tenant_db, owner, workspace)
    )
    assert int(first[0]) + int(second[0]) == 1
    assert int(first[1]) + int(second[1]) == 0
    assert int(first[2]) + int(second[2]) == 3840
    assert sweep(tenant_db) == (0, 0, 0)

    state, reserved, _fence, _live = reservation(tenant_db, asset)
    assert (state, reserved) == ("expired", 3840)
    assert part_count(tenant_db, asset) == 3
    part_file = Path(capacity_settings.media_root) / locator / "epoch-1" / "000000.part"
    assert part_file.is_file()
    assert counters(tenant_db) == (before[0] - 3840, before[1] + 3840)

    closed = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/epochs/1/close",
        json={"total_bytes": len(payload), "part_count": 3},
        headers=bearer(token),
    )
    assert closed.status_code == 200, closed.text
    completed = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/complete",
        json={"epoch": 1},
        headers=bearer(token),
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["verified_bytes"] == 3840
    assert counters(tenant_db) == (before[0] - 3840, before[1] + 3840)
    assert sweep(tenant_db) == (0, 0, 0)


def piece(ordinal: int, size: int) -> bytes:
    return bytes([(ordinal * 37 + 11) % 256]) * size


async def test_f_r02_4_renewal_reacquire_and_fence(
    media_api: httpx.AsyncClient,
    capacity_settings: Settings,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """A live part renews; after expiry the writer reacquires a new generation, and a tight quota refuses."""
    _owner, workspace, token = await seed_tenant(media_api, tenant_db, signing_key, "Renewal")
    admitted = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets",
        json={"declared_bytes": 2560, "part_size": 1024},
        headers=bearer(token),
    )
    assert admitted.status_code == 201, admitted.text
    asset = admitted.json()["asset_id"]
    locator = admitted.json()["locator"]
    opened = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/epochs",
        json={"codec": "vp9"},
        headers=bearer(token),
    )
    assert opened.status_code == 201
    first = await put_part(media_api, token, workspace, asset, 0, 0, piece(0, 1024))
    assert first.status_code == 201, first.text

    assert reservation(tenant_db, asset) == ("active", 2560, 1, True)
    baseline = counters(tenant_db)

    expire(tenant_db, asset)
    second = await put_part(media_api, token, workspace, asset, 1, 1024, piece(1, 1024))
    assert second.status_code == 201, second.text
    assert reservation(tenant_db, asset) == ("active", 1536, 2, True)
    assert counters(tenant_db) == (baseline[0] - 2560 + 1536, baseline[1] + 1024)

    quota = usable(tenant_db)
    current = counters(tenant_db)
    set_usable(tenant_db, current[0] + current[1] - 1)
    try:
        expire(tenant_db, asset)
        refused = await put_part(media_api, token, workspace, asset, 2, 2048, piece(2, 512))
        assert refused.status_code == 507, refused.text
        assert refused.json()["error"]["code"] == "insufficient_space"
        assert part_count(tenant_db, asset) == 2
        assert not (Path(capacity_settings.media_root) / locator / "epoch-1" / "000002.part").exists()
    finally:
        set_usable(tenant_db, quota)

    third = await put_part(media_api, token, workspace, asset, 2, 2048, piece(2, 512))
    assert third.status_code == 201, third.text
    assert reservation(tenant_db, asset) == ("active", 512, 3, True)

    closed = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/epochs/1/close",
        json={"total_bytes": 2560, "part_count": 3},
        headers=bearer(token),
    )
    assert closed.status_code == 200, closed.text
    completed = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/complete",
        json={"epoch": 1},
        headers=bearer(token),
    )
    assert completed.status_code == 200, completed.text
    assert counters(tenant_db) == (baseline[0] - 2560, baseline[1] + 2560)


async def test_f_r02_5_commit_versus_reclaim(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """Completion and the sweeper serialize without a double release or a double charge."""
    owner, workspace, token = await seed_tenant(media_api, tenant_db, signing_key, "Reclaim")
    admitted = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets",
        json={"declared_bytes": 2048, "part_size": 1024},
        headers=bearer(token),
    )
    asset = admitted.json()["asset_id"]
    opened = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/epochs",
        json={"codec": "vp9"},
        headers=bearer(token),
    )
    assert opened.status_code == 201
    for ordinal in range(2):
        stored = await put_part(
            media_api, token, workspace, asset, ordinal, ordinal * 1024, piece(ordinal, 1024)
        )
        assert stored.status_code == 201, stored.text
    closed = await media_api.post(
        f"/api/v1/workspaces/{workspace}/assets/{asset}/epochs/1/close",
        json={"total_bytes": 2048, "part_count": 2},
        headers=bearer(token),
    )
    assert closed.status_code == 200, closed.text
    before = counters(tenant_db)
    expire(tenant_db, asset)

    async def complete() -> httpx.Response:
        return await media_api.post(
            f"/api/v1/workspaces/{workspace}/assets/{asset}/complete",
            json={"epoch": 1},
            headers=bearer(token),
        )

    _swept, completed = await asyncio.gather(sweep_as(tenant_db, owner, workspace), complete())
    assert completed.status_code == 200, completed.text
    assert counters(tenant_db) == (before[0] - 2048, before[1] + 2048)
    state = reservation(tenant_db, asset)[0]
    assert state in {"committed", "expired"}
    assert sweep(tenant_db) == (0, 0, 0)


async def test_f_r02_6_concurrent_uploads_near_the_quota(
    media_api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
) -> None:
    """Two uploads race for the last slot: exactly one is admitted and nothing goes negative."""
    _owner, workspace, token = await seed_tenant(media_api, tenant_db, signing_key, "Concurrent")
    before = counters(tenant_db)
    quota = usable(tenant_db)
    set_usable(tenant_db, before[0] + before[1] + 4096)
    try:
        async def admit_once() -> httpx.Response:
            return await media_api.post(
                f"/api/v1/workspaces/{workspace}/assets",
                json={"declared_bytes": 4096, "part_size": 4096},
                headers=bearer(token),
            )

        first, second = await asyncio.gather(admit_once(), admit_once())
        assert sorted([first.status_code, second.status_code]) == [201, 507]
        loser = first if first.status_code == 507 else second
        assert loser.json()["error"]["code"] == "insufficient_space"
        winner = first if first.status_code == 201 else second
        after = counters(tenant_db)
        assert after == (before[0] + 4096, before[1])
        assert workspace_rows(tenant_db, workspace) == (1, 1)
        assert after[0] >= 0 and after[1] >= 0

        expire(tenant_db, winner.json()["asset_id"])
        assert sweep(tenant_db)[0] == 1
        assert counters(tenant_db) == before
    finally:
        set_usable(tenant_db, quota)


def read_floors(dsn: str) -> tuple:
    with psycopg.connect(dsn, autocommit=True) as connection:
        local, database, scratch = connection.execute(
            "SELECT (SELECT usable_reserve_bytes FROM app.volumes WHERE id = 'local'),"
            "       (SELECT usable_reserve_bytes FROM app.volumes WHERE id = 'database'),"
            "       (SELECT count(*) FROM app.volumes WHERE id = 'scratch')"
        ).fetchone()
        quota = connection.execute(
            "SELECT usable_bytes FROM app.storage_usage WHERE volume = 'local'"
        ).fetchone()[0]
        default = connection.execute(
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_schema = 'app' AND table_name = 'capacity_reservations' "
            "AND column_name = 'fence_generation'"
        ).fetchone()[0]
        anon_execute = connection.execute(
            "SELECT has_function_privilege('anon','app.sweep_expired_reservations(integer)','EXECUTE')"
        ).fetchone()[0]
        functions = connection.execute(
            "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname = 'app' AND p.proname IN "
            "('capacity_commitments','sweep_expired_reservations')"
        ).fetchone()[0]
    return local, database, scratch, quota, default, anon_execute, functions


def test_r02_clean_install_and_upgrade_preserve_larger_reserves() -> None:
    """A clean install gets the floors; an upgrade raises small values and keeps larger ones."""
    root = Path(__file__).resolve().parents[3]
    files = sorted((root / "supabase" / "migrations").glob("*.sql"))
    new = [path for path in files if "capacity_floors_and_reservation_lifecycle" in path.name]
    assert len(new) == 1
    legacy = [path for path in files if path.name < new[0].name]
    assert len(legacy) == 14, "the upgrade proof starts from the fourteen pre-R02 migrations"

    clean = _create_database(f"ff_r02_clean_{uuid.uuid4().hex[:8]}")
    try:
        with psycopg.connect(clean, autocommit=True) as connection:
            for path in files:
                connection.execute(path.read_text(encoding="utf-8"))
        local, database, scratch, quota, default, anon_execute, functions = read_floors(clean)
        assert (local, database, scratch) == (960 * MIB, 2 * GIB, 1)
        assert quota == DEFAULT_QUOTA
        assert str(default).startswith("1")
        assert anon_execute is False
        assert functions == 2
    finally:
        _drop_database(clean.rpartition("/")[2])

    upgrade = _create_database(f"ff_r02_upgrade_{uuid.uuid4().hex[:8]}")
    try:
        with psycopg.connect(upgrade, autocommit=True) as connection:
            for path in legacy:
                connection.execute(path.read_text(encoding="utf-8"))
            connection.execute(
                "UPDATE app.volumes SET usable_reserve_bytes = %s WHERE id = 'local'", (5 * GIB,)
            )
            connection.execute(
                "UPDATE app.volumes SET usable_reserve_bytes = %s WHERE id = 'database'", (3 * GIB,)
            )
            connection.execute(
                "UPDATE app.storage_usage SET usable_bytes = %s WHERE volume = 'local'", (7 * GIB,)
            )
            connection.execute(new[0].read_text(encoding="utf-8"))
        local, database, scratch, quota, default, anon_execute, functions = read_floors(upgrade)
        assert (local, database) == (5 * GIB, 3 * GIB)
        assert quota == 7 * GIB
        assert scratch == 1
        assert str(default).startswith("1")
        assert anon_execute is False
        assert functions == 2
    finally:
        _drop_database(upgrade.rpartition("/")[2])




