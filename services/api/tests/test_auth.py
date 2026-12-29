"""Bearer verification: pinned ES256, trusted issuer and required claims.

These tests use an inline JWKS, so no network is involved and every rejected
token fails for exactly the reason the assertion names.
"""
from __future__ import annotations

import json
import uuid

import jwt as pyjwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.auth import TokenError, TokenVerifier
from app.config import Settings

from .conftest import B05_ISSUER, B05_KID, jwks_for, mint_access_token


def verifier_for(key: ec.EllipticCurvePrivateKey) -> TokenVerifier:
    settings = Settings(
        env="test",
        supabase_url="http://127.0.0.1:54321",
        supabase_jwks_json=json.dumps(jwks_for(key)),
    )
    return TokenVerifier(settings)


@pytest.fixture(scope="module")
def key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


async def test_valid_token_yields_the_user_and_session(key: ec.EllipticCurvePrivateKey) -> None:
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    token = mint_access_token(key, user_id=user_id, session_id=session_id)
    identity = await verifier_for(key).verify(token)
    assert identity.user_id == user_id
    assert identity.session_id == session_id


async def test_expired_token_is_rejected(key: ec.EllipticCurvePrivateKey) -> None:
    token = mint_access_token(key, user_id=uuid.uuid4(), expires_in=-60)
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(token)
    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "token_expired"


async def test_foreign_project_token_is_rejected(key: ec.EllipticCurvePrivateKey) -> None:
    foreign = ec.generate_private_key(ec.SECP256R1())
    token = mint_access_token(foreign, user_id=uuid.uuid4(), kid="another-project-key")
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(token)
    assert excinfo.value.code == "invalid_token"


async def test_foreign_issuer_is_rejected_even_with_a_trusted_key(key: ec.EllipticCurvePrivateKey) -> None:
    token = mint_access_token(key, user_id=uuid.uuid4(), issuer="http://127.0.0.1:54999/auth/v1")
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(token)
    assert excinfo.value.code == "invalid_token"


async def test_wrong_audience_is_rejected(key: ec.EllipticCurvePrivateKey) -> None:
    token = mint_access_token(key, user_id=uuid.uuid4(), audience="service_role")
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(token)
    assert excinfo.value.code == "invalid_token"


async def test_missing_session_id_is_rejected(key: ec.EllipticCurvePrivateKey) -> None:
    token = mint_access_token(key, user_id=uuid.uuid4(), include_session=False)
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(token)
    assert excinfo.value.code == "invalid_token"


async def test_non_uuid_subject_is_rejected(key: ec.EllipticCurvePrivateKey) -> None:
    token = mint_access_token(key, user_id=uuid.uuid4())
    claims = pyjwt.decode(token, options={"verify_signature": False})
    claims["sub"] = "not-a-uuid"
    forged = pyjwt.encode(claims, key, algorithm="ES256", headers={"kid": B05_KID})
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(forged)
    assert excinfo.value.code == "invalid_token"


async def test_non_user_role_is_rejected(key: ec.EllipticCurvePrivateKey) -> None:
    token = mint_access_token(key, user_id=uuid.uuid4(), role="service_role")
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(token)
    assert excinfo.value.code == "invalid_token"


async def test_hmac_and_unsecured_tokens_are_pinned_out(key: ec.EllipticCurvePrivateKey) -> None:
    claims = pyjwt.decode(mint_access_token(key, user_id=uuid.uuid4()), options={"verify_signature": False})
    hmac_token = pyjwt.encode(claims, "x" * 44, algorithm="HS256", headers={"kid": B05_KID})
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify(hmac_token)
    assert excinfo.value.code == "invalid_token"
    unsecured = pyjwt.encode(claims, key=None, algorithm="none", headers={"kid": B05_KID})
    with pytest.raises(TokenError) as enforced:
        await verifier_for(key).verify(unsecured)
    assert enforced.value.code == "invalid_token"


async def test_inline_jwks_never_fetches_the_network(key: ec.EllipticCurvePrivateKey) -> None:
    verifier = verifier_for(key)
    assert verifier._static_only is True  # noqa: SLF001 - proves the offline path
    foreign = ec.generate_private_key(ec.SECP256R1())
    token = mint_access_token(foreign, user_id=uuid.uuid4(), kid="unknown-key")
    with pytest.raises(TokenError) as excinfo:
        await verifier.verify(token)
    assert excinfo.value.code == "invalid_token"
    assert excinfo.value.status_code == 401


async def test_malformed_token_is_rejected_without_a_stack_trace(key: ec.EllipticCurvePrivateKey) -> None:
    with pytest.raises(TokenError) as excinfo:
        await verifier_for(key).verify("not-a-token")
    assert excinfo.value.code == "invalid_token"


async def test_issuer_default_is_derived_from_the_local_supabase_origin(key: ec.EllipticCurvePrivateKey) -> None:
    settings = Settings(env="test")
    assert settings.supabase_issuer == B05_ISSUER
    assert settings.supabase_jwks_url == f"{B05_ISSUER}/.well-known/jwks.json"
