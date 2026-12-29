"""Supabase access-token verification.

The local Supabase CLI signs user tokens with ES256 and publishes a JWKS at
`/auth/v1/.well-known/jwks.json`. The verifier pins that algorithm, uses the
trusted local issuer derived from `supabase_url`, and requires audience, expiry,
subject and session id before an identity exists. A token from another project
(unknown key or different issuer) never reaches a database query.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

logger = logging.getLogger("flowforge.api")

# Pinned: asymmetric only. "none" and HMAC tokens are rejected outright so a
# public key can never be confused with a shared secret.
ALLOWED_ALGORITHMS: tuple[str, ...] = ("ES256",)
CLOCK_LEEWAY_SECONDS = 5
REQUIRED_CLAIMS = ("exp", "iat", "iss", "aud", "sub", "session_id")


class TokenError(Exception):
    """A rejected bearer token with a normalized status and code."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Identity:
    """What a verified Supabase access token proves."""

    user_id: uuid.UUID
    session_id: uuid.UUID


def _invalid(message: str = "Present a current Supabase access token.") -> TokenError:
    return TokenError(401, "invalid_token", message)


class TokenVerifier:
    def __init__(self, settings: Any) -> None:
        self._issuer: str = settings.supabase_issuer
        self._audience: str = settings.supabase_jwt_audience
        self._jwks_url: str = settings.supabase_jwks_url
        self._ttl: float = settings.supabase_jwks_ttl_seconds
        self._static_only = settings.supabase_jwks_json is not None
        self._keys: dict[str, Any] = {}
        self._fetched_at = 0.0
        if self._static_only:
            self._keys = self._parse_jwks(json.loads(settings.supabase_jwks_json))
            self._fetched_at = time.monotonic()
        self._lock = asyncio.Lock()

    @staticmethod
    def _parse_jwks(document: dict[str, Any]) -> dict[str, Any]:
        keys: dict[str, Any] = {}
        for jwk in document.get("keys", []):
            kid = jwk.get("kid")
            if not isinstance(kid, str) or not kid:
                continue
            try:
                keys[kid] = jwt.PyJWK(jwk).key
            except jwt.PyJWTError:  # pragma: no cover - defensive on a malformed key
                continue
        return keys

    def _fresh(self) -> bool:
        return self._static_only or (time.monotonic() - self._fetched_at) < self._ttl

    async def _refresh(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(self._jwks_url)
            response.raise_for_status()
            document = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.info(
                "jwks_unavailable",
                extra={"event": "jwks_unavailable", "code": type(exc).__name__},
            )
            raise TokenError(503, "authentication_unavailable", "Sign-in verification is unavailable.") from exc
        self._keys = self._parse_jwks(document if isinstance(document, dict) else {})
        self._fetched_at = time.monotonic()

    async def _key_for(self, kid: str) -> Any | None:
        if self._static_only:
            return self._keys.get(kid)
        if self._fresh() and kid in self._keys:
            return self._keys[kid]
        async with self._lock:
            if self._fresh() and kid in self._keys:
                return self._keys[kid]
            await self._refresh()
            return self._keys.get(kid)

    async def verify(self, token: str) -> Identity:
        if not isinstance(token, str) or token.count(".") != 2:
            raise _invalid()
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise _invalid() from exc
        if header.get("alg") not in ALLOWED_ALGORITHMS:
            raise _invalid()
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise _invalid()
        key = await self._key_for(kid)
        if key is None:
            raise _invalid()
        try:
            claims = jwt.decode(
                token,
                key=key,
                algorithms=list(ALLOWED_ALGORITHMS),
                audience=self._audience,
                issuer=self._issuer,
                leeway=CLOCK_LEEWAY_SECONDS,
                options={"require": list(REQUIRED_CLAIMS)},
            )
        except jwt.ExpiredSignatureError as exc:
            raise TokenError(401, "token_expired", "Sign in again; the token has expired.") from exc
        except jwt.PyJWTError as exc:
            raise _invalid() from exc
        if claims.get("role") != "authenticated":
            raise _invalid()
        try:
            user_id = uuid.UUID(str(claims["sub"]))
            session_id = uuid.UUID(str(claims["session_id"]))
        except (KeyError, ValueError) as exc:
            raise _invalid() from exc
        return Identity(user_id=user_id, session_id=session_id)
