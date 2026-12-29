"""Provider origin policy (R01 · A4-07).

The configured inference origin and every directly constructed proposal client
must share one strict parser. The port is trusted policy, never taken from the
submitted URL, so a candidate can never widen the allow-list. These tests prove
three layers: the parser itself, the settings that feed it, and the network
boundary of the client that uses it.

No test contacts a public host or reads a real model. The accepted call runs
against an in-memory counting transport, and the invalid cases assert that zero
requests are made and that no client is even built.
"""
from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from app import proposals
from app.config import Settings
from app.local_origin import require_local_origin
from app.proposals import OllamaProposalProvider, provider_for

PORT = 11434
CANONICAL = f"http://127.0.0.1:{PORT}"

# Every entry must be refused. The list covers wrong types, look-alike names,
# credentials, non-canonical IPv4 spellings, malformed ports, a path, a query, a
# fragment, whitespace, control characters and unsupported schemes.
INVALID_ORIGINS: list[object] = [
    None,
    b"",
    "",
    "http://localhost:11434",
    "http://[::1]:11434",
    "http://127.0.0.1.evil.test:11434",
    "http://localhost.evil.test",
    "http://127.0.0.1:11434@evil.test",
    "http://user:pass@127.0.0.1:11434",
    "http://127.0.0.1:1234",
    "https://127.0.0.1:11434",
    "ftp://127.0.0.1:11434",
    "HTTP://127.0.0.1:11434",
    "http://127.1:11434",
    "http://2130706433:11434",
    "http://127.0.0.1:011434",
    "http://127.0.0.1",
    "http://127.0.0.1:",
    f" {CANONICAL}",
    f"{CANONICAL}\t",
    f"{CANONICAL}\n",
    f"{CANONICAL}#",
    f"{CANONICAL}?",
    f"{CANONICAL}/",
    f"{CANONICAL}/api/chat",
    f"{CANONICAL}?token=x",
    f"{CANONICAL}#secret",
    f"{CANONICAL}\\@evil.test",
    f"{CANONICAL}\x00",
    "ht\ttp://127.0.0.1:11434",
]

# Settings treat an empty value as "no provider configured" (the manual path), so
# those two entries are asserted separately instead of being called invalid.
UNSET = (b"", "")
INVALID_SETTINGS_ORIGINS = [value for value in INVALID_ORIGINS if value not in UNSET]


def counting_transport():
    """A transport that records requests and answers like the local model."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"response": json.dumps({"app": "invoice-intake"})})

    return httpx.MockTransport(handler), seen


def test_the_canonical_loopback_origin_is_accepted() -> None:
    for port in (11434, 32123):
        base = f"http://127.0.0.1:{port}"
        assert require_local_origin(base, allowed_port=port) == base


@pytest.mark.parametrize("port", [0, -1, 80, 65536, True, False, None, "11434", 11434.0])
def test_the_port_policy_must_be_a_trusted_integer(port: object) -> None:
    with pytest.raises(ValueError):
        require_local_origin(CANONICAL, allowed_port=port)


@pytest.mark.parametrize("value", INVALID_ORIGINS)
def test_the_parser_refuses_a_non_canonical_origin(value: object) -> None:
    with pytest.raises(ValueError):
        require_local_origin(value, allowed_port=PORT)


def test_settings_accept_only_the_canonical_origin() -> None:
    settings = Settings(env="test", analysis_provider_url=CANONICAL)
    assert settings.analysis_provider_url == CANONICAL
    assert settings.analysis_provider_port == PORT
    assert Settings(env="test").analysis_provider_url == "", "an unset origin keeps the manual path"


@pytest.mark.parametrize("value", INVALID_SETTINGS_ORIGINS)
def test_settings_refuse_a_non_canonical_origin(value: object) -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", analysis_provider_url=value)


def test_an_empty_setting_means_the_manual_path() -> None:
    for value in UNSET:
        assert Settings(env="test", analysis_provider_url=value).analysis_provider_url == ""
    assert provider_for(Settings(env="test")) is None


def test_settings_refuse_a_port_mismatch_or_an_unusable_policy_port() -> None:
    with pytest.raises(ValidationError):
        Settings(env="test", analysis_provider_url="http://127.0.0.1:1234", analysis_provider_port=PORT)
    for port in (80, 0, 65536):
        with pytest.raises(ValidationError):
            Settings(env="test", analysis_provider_port=port)


def test_the_direct_constructor_refuses_invalid_input_without_any_request() -> None:
    transport, seen = counting_transport()
    for value in INVALID_ORIGINS:
        with pytest.raises(ValueError):
            OllamaProposalProvider(value, "qwen3-vl:2b", allowed_port=PORT, transport=transport)
    assert seen == [], "an invalid origin must never reach a transport"


def test_the_guard_runs_before_a_client_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[dict[str, object]] = []
    real = httpx.AsyncClient

    def spy(*args: object, **kwargs: object) -> httpx.AsyncClient:
        built.append(dict(kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", spy)
    transport, seen = counting_transport()
    for value in INVALID_ORIGINS:
        with pytest.raises(ValueError):
            OllamaProposalProvider(value, "qwen3-vl:2b", allowed_port=PORT, transport=transport)
    assert built == []
    assert seen == []


async def test_an_accepted_call_uses_only_the_fixed_loopback_endpoint() -> None:
    transport, seen = counting_transport()
    provider = OllamaProposalProvider(CANONICAL, "qwen3-vl:2b", allowed_port=PORT, transport=transport)
    result = await provider.compose({"segments": []})
    assert result == {"app": "invoice-intake"}
    assert len(seen) == 1
    request = seen[0]
    assert (request.url.scheme, request.url.host, request.url.port) == ("http", "127.0.0.1", PORT)
    assert request.url.path == "/api/generate"
    assert request.url.query == b""


async def test_a_redirect_is_not_followed_away_from_loopback() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(302, headers={"Location": "http://127.0.0.1.evil.test:11434/api/generate"})

    provider = OllamaProposalProvider(
        CANONICAL, "qwen3-vl:2b", allowed_port=PORT, transport=httpx.MockTransport(handler)
    )
    with pytest.raises(proposals.ProviderUnavailable):
        await provider.compose({"segments": []})
    assert len(seen) == 1, "a redirect must not produce a second request"


async def test_an_environment_proxy_is_not_inherited(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1.evil.test:8080")
    transport, seen = counting_transport()
    provider = OllamaProposalProvider(CANONICAL, "qwen3-vl:2b", allowed_port=PORT, transport=transport)
    client = provider._client()
    try:
        assert client.trust_env is False, "the client must ignore proxy environment variables"
        assert client.follow_redirects is False
    finally:
        await client.aclose()
    assert (await provider.compose({"segments": []})) == {"app": "invoice-intake"}
    assert len(seen) == 1
    assert seen[0].url.host == "127.0.0.1", "traffic must go to loopback, never to the proxy"


def test_provider_for_carries_the_trusted_port() -> None:
    provider = provider_for(Settings(env="test", analysis_provider_url=CANONICAL))
    assert isinstance(provider, OllamaProposalProvider)
    assert provider._endpoint == f"{CANONICAL}/api/generate"
    assert provider_for(Settings(env="test")) is None
