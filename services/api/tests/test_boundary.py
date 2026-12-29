"""Boundary behavior: envelopes, request ids, origins, cancellation, redaction."""
from __future__ import annotations

import asyncio
import logging
import re

import httpx
import pytest

from app.config import Settings
from app.main import create_app

REQUEST_ID_HEADER = "x-request-id"
HEX_ID = re.compile(r"^[0-9a-f]{32}$")


async def test_live_returns_typed_envelope_with_matching_request_id(client: httpx.AsyncClient) -> None:
    response = await client.get("/internal/health/live")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "flowforge-api"
    assert body["version"] == "0.1.0"
    assert response.headers[REQUEST_ID_HEADER] == body["request_id"]
    assert HEX_ID.match(body["request_id"])


async def test_client_request_id_is_preserved_when_well_formed(client: httpx.AsyncClient) -> None:
    response = await client.get("/internal/health/live", headers={REQUEST_ID_HEADER: "client-req-0001"})
    assert response.status_code == 200
    assert response.headers[REQUEST_ID_HEADER] == "client-req-0001"
    assert response.json()["request_id"] == "client-req-0001"


async def test_bad_request_id_is_replaced(client: httpx.AsyncClient) -> None:
    response = await client.get("/internal/health/live", headers={REQUEST_ID_HEADER: "bad id!"})
    assert response.status_code == 200
    generated = response.json()["request_id"]
    assert generated != "bad id!"
    assert HEX_ID.match(generated)


async def test_malformed_json_returns_400_envelope(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/internal/diagnostics/echo",
        content=b"{not json",
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "json_invalid"
    assert response.headers[REQUEST_ID_HEADER] == body["request_id"]


async def test_validation_errors_are_structured_field_issues(client: httpx.AsyncClient) -> None:
    response = await client.post("/internal/diagnostics/echo", json={"message": ""})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "validation_failed"
    issues = body["error"]["field_issues"]
    assert issues and issues[0]["field"] == "message"
    assert issues[0]["code"]
    assert issues[0]["message"]


async def test_foreign_origin_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.get("/internal/health/live", headers={"origin": "http://evil.example"})
    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "origin_denied"
    assert response.headers[REQUEST_ID_HEADER] == body["request_id"]


async def test_allowed_origin_passes(client: httpx.AsyncClient) -> None:
    response = await client.get("/internal/health/live", headers={"origin": "http://127.0.0.1:3000"})
    assert response.status_code == 200


async def test_unknown_path_uses_the_same_envelope(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_cancellation_is_logged_and_not_a_500(settings: Settings, caplog: pytest.LogCaptureFixture) -> None:
    app = create_app(settings)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/internal/diagnostics/slow",
        "raw_path": b"/internal/diagnostics/slow",
        "query_string": b"delay_ms=5000",
        "root_path": "",
        "headers": [(b"x-request-id", b"cancel-req-0001")],
        "server": ("127.0.0.1", 8000),
        "client": ("127.0.0.1", 50000),
        "state": {},
    }

    async def receive() -> dict[str, object]:
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    sent: list[dict[str, object]] = []

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    with caplog.at_level(logging.INFO, logger="flowforge.api"):
        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    cancelled = [record for record in caplog.records if getattr(record, "event", "") == "request_cancelled"]
    assert cancelled, "a client disconnect must be logged as request_cancelled"
    assert cancelled[0].request_id == "cancel-req-0001"
    responses = [message for message in sent if message["type"] == "http.response.start"]
    assert responses == [], "a cancelled request must not fabricate a response"


async def test_logs_redact_headers_and_query_values(client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture) -> None:
    secret = "super-secret-token-value"
    with caplog.at_level(logging.INFO, logger="flowforge.api"):
        response = await client.get(
            "/internal/diagnostics/slow?delay_ms=0&token=" + secret,
            headers={"authorization": f"Bearer {secret}"},
        )
    assert response.status_code == 200
    text = caplog.text
    assert secret not in text
    assert "authorization" not in text.lower()
    completed = [record for record in caplog.records if getattr(record, "event", "") == "request_completed"]
    assert completed and completed[-1].has_query is True
