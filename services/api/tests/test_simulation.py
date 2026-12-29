"""B18 · Persistent simulation, effect ledger and deterministic receipts.

F-029 proves isolated scenario comparisons against the local substitute with
zero provider calls: below, at and above the inclusive threshold produce one
row each and a message only at or above it, and the strict comparator moves only
equality. F-089 proves the crash window: the fake append commits in its own
transaction, the worker dies before the receipt, and the restart reads the
marker and payload back, verifies the original row and only then notifies.
"""
from __future__ import annotations

import json
import socket
import uuid
from pathlib import Path

import httpx
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app import simulation

from .conftest import mint_access_token, seed_workspace
from .test_scenarios import bearer, invoice_graph, invoice_inputs, seed_flow


def simulate_url(workspace_id: object, flow_id: object) -> str:
    return f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/simulate"


async def make_scenario(
    api: httpx.AsyncClient,
    owner: dict[str, str],
    workspace_id: object,
    flow_id: object,
    name: str,
    **inputs: object,
) -> dict:
    created = await api.post(
        f"/api/v1/workspaces/{workspace_id}/flows/{flow_id}/scenarios",
        json={"name": name, "inputs": invoice_inputs(**inputs)},
        headers=owner,
    )
    assert created.status_code == 201, created.text
    return created.json()


async def simulate(
    api: httpx.AsyncClient,
    owner: dict[str, str],
    workspace_id: object,
    flow_id: object,
    scenario_ids: list[str],
    revision: int = 1,
    confirm: str = "simulate",
) -> httpx.Response:
    return await api.post(
        simulate_url(workspace_id, flow_id),
        json={"draft_revision": revision, "scenario_ids": scenario_ids, "confirm": confirm},
        headers=owner,
    )


def scenario_named(report: dict, name: str) -> dict:
    matches = [item for item in report["scenarios"] if item["name"] == name]
    assert len(matches) == 1, f"expected one scenario named {name!r}"
    return matches[0]


async def seeded_flow(api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey):
    """One workspace with an owner and a viewer, and one invoice flow."""
    owner_id, viewer_id = uuid.uuid4(), uuid.uuid4()
    workspace_id, flow_id = uuid.uuid4(), uuid.uuid4()
    seed_workspace(
        tenant_db,
        workspace_id=workspace_id,
        owner_id=owner_id,
        name="Simulation Workspace",
        members={viewer_id: "viewer"},
    )
    seed_flow(tenant_db, workspace_id, owner_id, flow_id, invoice_graph())
    owner = bearer(mint_access_token(signing_key, user_id=owner_id))
    viewer = bearer(mint_access_token(signing_key, user_id=viewer_id))
    for headers in (owner, viewer):
        assert (await api.post("/api/v1/session/open", headers=headers)).status_code == 200
    return owner_id, viewer_id, workspace_id, flow_id, owner, viewer


async def test_f029_branch_outputs_and_isolated_comparisons(
    api: httpx.AsyncClient,
    tenant_db: str,
    signing_key: ec.EllipticCurvePrivateKey,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F-029 / E03 · isolated comparisons, zero provider calls, exact boundaries."""
    attempts: list[str] = []
    real_connect = socket.socket.connect
    real_getaddrinfo = socket.getaddrinfo

    def guarded_connect(self: socket.socket, address: object, *args: object, **kwargs: object) -> object:
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            attempts.append(str(host))
            raise OSError("outbound network is blocked for this acceptance run")
        return real_connect(self, address, *args, **kwargs)

    def guarded_getaddrinfo(host: object, *args: object, **kwargs: object) -> object:
        if host not in {None, "127.0.0.1", "::1", "localhost"}:
            attempts.append(str(host))
            raise socket.gaierror("name resolution is blocked for this acceptance run")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)

    _, _, workspace_id, flow_id, owner, viewer = await seeded_flow(api, tenant_db, signing_key)
    below = await make_scenario(api, owner, workspace_id, flow_id, "INV-043 below")
    at = await make_scenario(
        api,
        owner,
        workspace_id,
        flow_id,
        "INV-044 at threshold",
        **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000},
    )
    above = await make_scenario(
        api,
        owner,
        workspace_id,
        flow_id,
        "distinct above",
        **{"bill.invoice_id": "INV-045", "bill.amount_minor": 100001},
    )
    ids = [below["scenario_id"], at["scenario_id"], above["scenario_id"]]

    first = await simulate(api, owner, workspace_id, flow_id, ids)
    assert first.status_code == 201, first.text
    report = first.json()
    assert report["status"] == "passed", json.dumps(report)[:1800]
    assert report["costs"]["provider_calls"] == 0 and report["costs"]["billable_calls"] == 0
    assert report["costs"]["rows"] == 3 and report["costs"]["messages"] == 2
    assert report["costs"]["simulated_effects"] == 5 and report["costs"]["verified_effects"] == 5

    low = scenario_named(report, "INV-043 below")
    equal = scenario_named(report, "INV-044 at threshold")
    high = scenario_named(report, "distinct above")
    assert (low["actual"]["rows"], low["actual"]["messages"]) == (1, 0)
    assert (equal["actual"]["rows"], equal["actual"]["messages"]) == (1, 1)
    assert (high["actual"]["rows"], high["actual"]["messages"]) == (1, 1)
    assert equal["branch"]["operator"] == "gte"
    assert equal["branch"]["operand_value"] == 100000
    assert equal["branch"]["threshold_minor"] == 100000
    assert equal["branch"]["taken"] == "true" and equal["branch"]["next"] == "message"
    assert low["branch"]["taken"] == "false" and low["branch"]["next"] == "end"
    assert {"node": "message", "reason": "branch_not_taken"} in low["skipped"]
    message = [item for item in equal["actual"]["effects"] if item["kind"] == "post_message"][0]
    assert message["text"] == "Review invoice INV-044 for USD 1000.00"
    assert message["state"] == "verified" and message["receipt_digest"] is not None
    assert all(item["differences"] == [] for item in report["scenarios"])
    assert all(item["inputs_digest"] for item in report["scenarios"])

    fetched = await api.get(
        f"/api/v1/workspaces/{workspace_id}/test-reports/{report['report_id']}", headers=viewer
    )
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["result_digest"] == report["result_digest"]

    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        rows = await (
            await connection.execute(
                "SELECT count(*) FROM app.sim_rows WHERE simulation_id = %s",
                (report["simulation_id"],),
            )
        ).fetchone()
        messages = await (
            await connection.execute(
                "SELECT count(*) FROM app.sim_messages WHERE simulation_id = %s",
                (report["simulation_id"],),
            )
        ).fetchone()
        states = await (
            await connection.execute(
                "SELECT DISTINCT state FROM app.effects WHERE simulation_id = %s",
                (report["simulation_id"],),
            )
        ).fetchall()
    assert rows == (3,) and messages == (2,)
    assert states == [("verified",)]
    assert attempts == [], "a simulation must not contact any provider"


def strict_graph() -> dict:
    graph = invoice_graph()
    for node in graph["nodes"]:
        if node["id"] == "large":
            node["args"]["predicate"] = {"gt": [{"ref": "bill.amount_minor"}, {"literal": 100000}]}
    return graph


def rewrite_draft(dsn: str, workspace_id: uuid.UUID, flow_id: uuid.UUID, graph: dict) -> None:
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            """
            UPDATE app.drafts SET graph = %s::jsonb, revision = revision + 1, updated_at = now()
            WHERE workspace_id = %s AND flow_id = %s
            """,
            (json.dumps(graph), workspace_id, flow_id),
        )


async def test_each_confirmed_rule_moves_only_equality(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    """The same three cent amounts under gte and gt, in isolated simulations."""
    _, _, workspace_id, flow_id, owner, _ = await seeded_flow(api, tenant_db, signing_key)
    inclusive = [
        (await make_scenario(api, owner, workspace_id, flow_id, "gte below"))["scenario_id"],
        (
            await make_scenario(
                api, owner, workspace_id, flow_id, "gte at",
                **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000},
            )
        )["scenario_id"],
        (
            await make_scenario(
                api, owner, workspace_id, flow_id, "gte above",
                **{"bill.invoice_id": "INV-045", "bill.amount_minor": 100001},
            )
        )["scenario_id"],
    ]
    first = await simulate(api, owner, workspace_id, flow_id, inclusive)
    assert first.status_code == 201, first.text
    inclusive_report = first.json()
    assert inclusive_report["status"] == "passed"
    for name, expected in (("gte below", (1, 0)), ("gte at", (1, 1)), ("gte above", (1, 1))):
        item = scenario_named(inclusive_report, name)
        assert (item["actual"]["rows"], item["actual"]["messages"]) == expected
    assert scenario_named(inclusive_report, "gte at")["branch"]["operator"] == "gte"

    # The confirmed rule changes to strict greater-than: a new draft revision.
    rewrite_draft(tenant_db, workspace_id, flow_id, strict_graph())
    strict = [
        (
            await make_scenario(
                api, owner, workspace_id, flow_id, "gt below",
                **{"bill.invoice_id": "INV-043", "bill.amount_minor": 99999},
            )
        )["scenario_id"],
        (
            await make_scenario(
                api, owner, workspace_id, flow_id, "gt at",
                **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000},
            )
        )["scenario_id"],
        (
            await make_scenario(
                api, owner, workspace_id, flow_id, "gt above",
                **{"bill.invoice_id": "INV-045", "bill.amount_minor": 100001},
            )
        )["scenario_id"],
    ]
    second = await simulate(api, owner, workspace_id, flow_id, strict, revision=2)
    assert second.status_code == 201, second.text
    strict_report = second.json()
    assert strict_report["status"] == "passed", json.dumps(strict_report)[:1500]
    strict_counts = [
        (item["actual"]["rows"], item["actual"]["messages"]) for item in strict_report["scenarios"]
    ]
    assert sorted(strict_counts) == [(1, 0), (1, 0), (1, 1)], "strict greater-than moves only equality"
    for name, expected in (("gt below", (1, 0)), ("gt at", (1, 0)), ("gt above", (1, 1))):
        item = scenario_named(strict_report, name)
        assert (item["actual"]["rows"], item["actual"]["messages"]) == expected
    assert scenario_named(strict_report, "gt at")["branch"]["operator"] == "gt"
    assert scenario_named(strict_report, "gt at")["branch"]["taken"] == "false"

    # Each comparison ran in its own isolated simulation, so duplicate
    # protection could not hide the branch change.
    assert inclusive_report["simulation_id"] != strict_report["simulation_id"]
    assert inclusive_report["report_id"] != strict_report["report_id"]
    assert inclusive_report["result_digest"] != strict_report["result_digest"]
    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        for report, expected in ((inclusive_report, 3), (strict_report, 3)):
            rows = await (
                await connection.execute(
                    "SELECT count(*) FROM app.sim_rows WHERE simulation_id = %s",
                    (report["simulation_id"],),
                )
            ).fetchone()
            assert rows == (expected,), "each simulation keeps its own provider rows"

    # A stale expectation is reported as a difference instead of passing quietly.
    stale = await simulate(api, owner, workspace_id, flow_id, inclusive, revision=2)
    assert stale.status_code == 201, stale.text
    stale_body = stale.json()
    assert stale_body["status"] == "failed"
    difference = scenario_named(stale_body, "gte at")["differences"]
    assert {"field": "messages", "expected": 1, "actual": 0} in difference

    def table(report: dict) -> list[dict]:
        return [
            {
                "scenario": item["name"],
                "rows": item["actual"]["rows"],
                "messages": item["actual"]["messages"],
                "operator": (item["branch"] or {}).get("operator"),
                "taken": (item["branch"] or {}).get("taken"),
                "provider_calls": report["costs"]["provider_calls"],
            }
            for item in report["scenarios"]
        ]

    print(
        json.dumps(
            {
                "amendment": "B18 same three cent amounts under each confirmed rule",
                "inclusive_gte": table(inclusive_report),
                "strict_gt": table(strict_report),
                "stale_expectation": [
                    {"scenario": item["name"], "status": item["status"], "differences": item["differences"]}
                    for item in stale_body["scenarios"]
                ],
            }
        )
    )


async def test_f089_simulated_restart_waits_for_the_receipt(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    """F-089 / E43 · crash between the append commit and its receipt, then restart."""
    owner_id, _, workspace_id, flow_id, owner, _ = await seeded_flow(api, tenant_db, signing_key)
    scenario = await make_scenario(
        api,
        owner,
        workspace_id,
        flow_id,
        "INV-044 at threshold",
        **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000},
    )
    scenario_id = uuid.UUID(scenario["scenario_id"])

    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        job = await simulation.start_simulation(
            connection,
            owner_id,
            workspace_id,
            flow_id,
            draft_revision=1,
            scenario_ids=[scenario_id],
            confirm="simulate",
        )
        assert job.created and job.state == "pending"
        with pytest.raises(simulation.SimulatedCrash):
            await simulation.run_simulation(
                connection,
                workspace_id=workspace_id,
                simulation_id=job.simulation_id,
                crash_after=simulation.CRASH_AFTER_APPEND,
            )
        # The append committed; its receipt and the notification did not.
        rows = await (
            await connection.execute(
                "SELECT count(*) FROM app.sim_rows WHERE simulation_id = %s", (job.simulation_id,)
            )
        ).fetchone()
        effects = await (
            await connection.execute(
                "SELECT kind, state, receipt_id, attempts FROM app.effects WHERE simulation_id = %s ORDER BY slot",
                (job.simulation_id,),
            )
        ).fetchall()
        messages = await (
            await connection.execute(
                "SELECT count(*) FROM app.sim_messages WHERE simulation_id = %s", (job.simulation_id,)
            )
        ).fetchone()
        reports = await (
            await connection.execute(
                "SELECT count(*) FROM app.test_reports WHERE simulation_id = %s", (job.simulation_id,)
            )
        ).fetchone()
        state = await (
            await connection.execute(
                "SELECT state, report_id FROM app.simulations WHERE id = %s", (job.simulation_id,)
            )
        ).fetchone()
    assert rows == (1,), "the fake append committed before the crash"
    assert effects == [("append_row", "committed", None, 1)]
    assert messages == (0,), "the notification waits for the verified receipt"
    assert reports == (0,)
    assert state == ("running", None)
    crash_snapshot = {
        "rows": rows[0],
        "effects": [[row[0], row[1], row[3]] for row in effects],
        "messages": messages[0],
        "reports": reports[0],
        "state": state[0],
    }

    # Restart on a fresh connection: read back, verify the original row, notify.
    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        outcome = await simulation.run_simulation(
            connection, workspace_id=workspace_id, simulation_id=job.simulation_id
        )
        assert outcome["state"] == "completed", outcome
        rows = await (
            await connection.execute(
                "SELECT count(*) FROM app.sim_rows WHERE simulation_id = %s", (job.simulation_id,)
            )
        ).fetchone()
        effects = await (
            await connection.execute(
                "SELECT kind, state, receipt_id, receipt_digest, attempts FROM app.effects WHERE simulation_id = %s ORDER BY slot",
                (job.simulation_id,),
            )
        ).fetchall()
        waited = await (
            await connection.execute(
                "SELECT verified_receipt FROM app.sim_messages WHERE simulation_id = %s",
                (job.simulation_id,),
            )
        ).fetchone()
        attempts = await (
            await connection.execute(
                """
                SELECT a.attempt_number, a.state FROM app.effect_attempts a
                JOIN app.effects e ON e.id = a.effect_id
                WHERE e.simulation_id = %s ORDER BY a.attempt_number, a.state
                """,
                (job.simulation_id,),
            )
        ).fetchall()
    assert rows == (1,), "the replay must not append a second row"
    assert [row[0] for row in effects] == ["append_row", "post_message"]
    assert all(row[1] == "verified" for row in effects)
    assert effects[0][2] is not None and effects[0][3] is not None
    assert effects[0][4] == 2, "the restarted attempt takes a new attempt number"
    assert waited is not None and waited[0] == effects[0][2], "the message followed the append receipt"
    assert sorted((int(row[0]), str(row[1])) for row in attempts) == [
        (1, "committed"),
        (1, "verified"),
        (2, "verified"),
    ]

    # A duplicate command returns the prior result instead of running again.
    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        duplicate = await simulation.start_simulation(
            connection,
            owner_id,
            workspace_id,
            flow_id,
            draft_revision=1,
            scenario_ids=[scenario_id],
            confirm="simulate",
        )
        counts = await (
            await connection.execute(
                """
                SELECT (SELECT count(*) FROM app.sim_rows WHERE simulation_id = %s),
                       (SELECT count(*) FROM app.sim_messages WHERE simulation_id = %s),
                       (SELECT count(*) FROM app.test_reports WHERE simulation_id = %s)
                """,
                (job.simulation_id, job.simulation_id, job.simulation_id),
            )
        ).fetchone()
    assert duplicate.created is False and duplicate.simulation_id == job.simulation_id
    assert duplicate.report_id is not None and duplicate.state == "completed"
    assert counts == (1, 1, 1)

    report = await api.get(
        f"/api/v1/workspaces/{workspace_id}/test-reports/{duplicate.report_id}", headers=owner
    )
    assert report.status_code == 200, report.text
    body = report.json()
    assert body["status"] == "passed"
    assert body["costs"]["provider_calls"] == 0
    assert body["scenarios"][0]["actual"]["rows"] == 1
    assert body["scenarios"][0]["actual"]["messages"] == 1
    assert body["scenarios"][0]["differences"] == []
    print(
        json.dumps(
            {
                "amendment": "B18 crash window between the append commit and its receipt",
                "after_crash": crash_snapshot,
                "after_restart": {
                    "rows": rows[0],
                    "effects": [[row[0], row[1], row[4]] for row in effects],
                    "append_receipt": str(effects[0][2]),
                    "message_waited_for": str(waited[0]) if waited else None,
                    "attempts": sorted((int(row[0]), str(row[1])) for row in attempts),
                    "report_status": body["status"],
                    "provider_calls": body["costs"]["provider_calls"],
                },
                "duplicate_command": {"created": duplicate.created, "same_report": True, "counts": list(counts)},
            }
        )
    )


async def test_repeated_command_and_repeated_business_key_are_separate(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    """A repeated command replays; a repeated business key dedupes or stops."""
    _, _, workspace_id, flow_id, owner, _ = await seeded_flow(api, tenant_db, signing_key)
    at = await make_scenario(
        api, owner, workspace_id, flow_id, "at threshold",
        **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000},
    )
    ids = [at["scenario_id"]]

    # (a) The same command twice is one simulation and one report.
    first = await simulate(api, owner, workspace_id, flow_id, ids)
    second = await simulate(api, owner, workspace_id, flow_id, ids)
    assert first.status_code == 201 and second.status_code == 201
    assert first.json()["report_id"] == second.json()["report_id"]
    assert first.json()["simulation_id"] == second.json()["simulation_id"]
    assert first.json()["result_digest"] == second.json()["result_digest"]
    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        counts = await (
            await connection.execute(
                """
                SELECT (SELECT count(*) FROM app.sim_rows WHERE simulation_id = %s),
                       (SELECT count(*) FROM app.sim_messages WHERE simulation_id = %s),
                       (SELECT count(*) FROM app.simulations WHERE workspace_id = %s AND flow_id = %s)
                """,
                (first.json()["simulation_id"], first.json()["simulation_id"], workspace_id, flow_id),
            )
        ).fetchone()
    assert counts == (1, 1, 1), "a repeated command charges no second effect"

    # (b) An exact business duplicate returns the earlier identity.
    twin = await make_scenario(
        api, owner, workspace_id, flow_id, "exact duplicate",
        **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000},
    )
    duplicates = await simulate(api, owner, workspace_id, flow_id, [at["scenario_id"], twin["scenario_id"]])
    assert duplicates.status_code == 201, duplicates.text
    body = duplicates.json()
    exact = scenario_named(body, "exact duplicate")
    assert exact["status"] == "duplicate" and exact["reason"] == "business_duplicate"
    assert exact["actual"]["rows"] == 0 and exact["actual"]["messages"] == 0
    assert body["costs"]["rows"] == 1 and body["costs"]["messages"] == 1
    assert body["status"] == "passed"

    # (c) Same key, different details stops for review and blocks the message.
    clash = await make_scenario(
        api, owner, workspace_id, flow_id, "same key new amount",
        **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100001},
    )
    conflicted = await simulate(api, owner, workspace_id, flow_id, [at["scenario_id"], clash["scenario_id"]])
    assert conflicted.status_code == 201, conflicted.text
    clash_body = conflicted.json()
    blocked = scenario_named(clash_body, "same key new amount")
    assert blocked["status"] == "blocked" and blocked["reason"] == "business_key_conflict"
    assert blocked["actual"]["rows"] == 0 and blocked["actual"]["messages"] == 0
    assert clash_body["status"] == "blocked"
    assert clash_body["costs"]["rows"] == 1 and clash_body["costs"]["messages"] == 1


def live_graph() -> dict:
    graph = invoice_graph()
    graph["policy"]["allowed_targets"] = ["ledger", "finance_live"]
    for node in graph["nodes"]:
        if node["id"] == "message":
            node["args"]["target"] = {"literal": "finance_live"}
    return graph


async def test_simulation_refusals_and_blocked_currency(
    api: httpx.AsyncClient, tenant_db: str, signing_key: ec.EllipticCurvePrivateKey
) -> None:
    """Missing confirmation, stale revision, live target, bad currency, roles."""
    owner_id, _, workspace_id, flow_id, owner, viewer = await seeded_flow(
        api, tenant_db, signing_key
    )
    scenario = await make_scenario(
        api, owner, workspace_id, flow_id, "at threshold",
        **{"bill.invoice_id": "INV-044", "bill.amount_minor": 100000},
    )
    ids = [scenario["scenario_id"]]

    missing = await simulate(api, owner, workspace_id, flow_id, ids, confirm="")
    assert missing.status_code == 422, missing.text
    issues = missing.json()["error"]["field_issues"]
    assert [item["code"] for item in issues] == ["confirmation_required"]
    assert issues[0]["field"] == "confirm"

    stale = await simulate(api, owner, workspace_id, flow_id, ids, revision=9)
    assert stale.status_code == 412
    assert stale.headers["etag"] == '"1"'

    assert (await simulate(api, viewer, workspace_id, flow_id, ids)).status_code == 403
    anonymous = await api.post(
        simulate_url(workspace_id, flow_id),
        json={"draft_revision": 1, "scenario_ids": ids, "confirm": "simulate"},
    )
    assert anonymous.status_code == 401
    elsewhere = await simulate(api, owner, uuid.uuid4(), flow_id, ids)
    assert elsewhere.status_code == 404

    euro = await make_scenario(
        api, owner, workspace_id, flow_id, "euro invoice",
        **{"bill.invoice_id": "INV-046", "bill.currency": "EUR", "bill.amount_minor": 100001},
    )
    no_currency = await make_scenario(
        api, owner, workspace_id, flow_id, "no currency",
        **{"bill.invoice_id": "INV-047", "bill.currency": None, "bill.amount_minor": 100001},
    )
    blocked = await simulate(
        api, owner, workspace_id, flow_id, [euro["scenario_id"], no_currency["scenario_id"]]
    )
    assert blocked.status_code == 201, blocked.text
    blocked_body = blocked.json()
    assert blocked_body["status"] == "blocked"
    assert blocked_body["costs"]["simulated_effects"] == 0
    euro_out = scenario_named(blocked_body, "euro invoice")
    assert euro_out["status"] == "blocked" and euro_out["reason"] == "currency_mismatch"
    assert (euro_out["actual"]["rows"], euro_out["actual"]["messages"]) == (0, 0)
    no_out = scenario_named(blocked_body, "no currency")
    assert no_out["status"] == "blocked" and no_out["reason"] == "missing_input"
    assert "bill.currency" in no_out["expected"]["missing_inputs"]

    async with await psycopg.AsyncConnection.connect(tenant_db, autocommit=True) as connection:
        written = await (
            await connection.execute(
                """
                SELECT (SELECT count(*) FROM app.sim_rows WHERE simulation_id = %s),
                       (SELECT count(*) FROM app.sim_messages WHERE simulation_id = %s),
                       (SELECT count(*) FROM app.effects WHERE simulation_id = %s)
                """,
                (
                    blocked_body["simulation_id"],
                    blocked_body["simulation_id"],
                    blocked_body["simulation_id"],
                ),
            )
        ).fetchone()
    assert written == (0, 0, 0), "a blocked currency must stop before any effect"

    # Report reads stay member-scoped and neutral for a foreign identity.
    report = await simulate(api, owner, workspace_id, flow_id, ids)
    assert report.status_code == 201, report.text
    report_id = report.json()["report_id"]
    assert (
        await api.get(f"/api/v1/workspaces/{workspace_id}/test-reports/{uuid.uuid4()}", headers=owner)
    ).status_code == 404
    outsider_id, outsider_ws = uuid.uuid4(), uuid.uuid4()
    seed_workspace(tenant_db, workspace_id=outsider_ws, owner_id=outsider_id, name="Other Workspace")
    outsider = bearer(mint_access_token(signing_key, user_id=outsider_id))
    assert (await api.post("/api/v1/session/open", headers=outsider)).status_code == 200
    foreign = await api.get(
        f"/api/v1/workspaces/{workspace_id}/test-reports/{report_id}", headers=outsider
    )
    assert foreign.status_code == 404

    # A target the substitute does not know is refused instead of pretended.
    rewrite_draft(tenant_db, workspace_id, flow_id, live_graph())
    live = await make_scenario(
        api, owner, workspace_id, flow_id, "live target",
        **{"bill.invoice_id": "INV-048", "bill.amount_minor": 100001},
    )
    refused = await simulate(api, owner, workspace_id, flow_id, [live["scenario_id"]], revision=2)
    assert refused.status_code == 422, refused.text
    refused_issues = refused.json()["error"]["field_issues"]
    assert [item["code"] for item in refused_issues] == ["live_target_refused"]
    assert refused_issues[0]["field"] == "effects.1"


async def test_simulation_workflow_passes_the_sandbox_and_owns_its_queue() -> None:
    """The workflow definition is sandbox-safe and never shares the heavy slot."""
    from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner
    from temporalio.workflow import _Definition

    from app import temporal_worker
    from app.config import Settings
    from app.simulation_workflow import SimulationWorkflow

    runner = SandboxedWorkflowRunner()
    runner.prepare_workflow(_Definition.from_class(SimulationWorkflow))
    settings = Settings(env="test")
    spec = temporal_worker.simulation_worker_spec(settings)
    assert spec.activities == ("simulation_step",)
    assert spec.workflows == ("SimulationWorkflow",)
    assert spec.max_concurrent_activities == 1
    control, heavy = temporal_worker.worker_spec(settings)
    assert spec.name not in {control.name, heavy.name}
