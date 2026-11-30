"""Portable authentication adapter. No platform identity or default admin.

Configure a trusted OIDC issuer/JWKS/audience and an explicit member-role map.
JWT signatures, expiry, issuer and audience are verified before business access.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import HTTPException, Request

TENANT = "ai-intel-private"


@dataclass(frozen=True)
class Principal:
    username: str
    role: str
    tenant: str = TENANT


@lru_cache(maxsize=4)
def _jwks_client(url: str):
    return jwt.PyJWKClient(url, cache_jwk_set=True, lifespan=300, timeout=10)


def _verified_claims(token: str) -> dict:
    issuer = os.environ.get("AUTH_ISSUER", "")
    audience = os.environ.get("AUTH_AUDIENCE", "")
    jwks = os.environ.get("AUTH_JWKS_URL", "")
    if not issuer or not audience or not jwks.startswith("https://"):
        raise HTTPException(503, "authentication_not_configured")
    try:
        key = _jwks_client(jwks).get_signing_key_from_jwt(token).key
        return jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=issuer,
            audience=audience,
            options={"require": ["sub", "exp", "iss", "aud"]},
        )
    except (jwt.PyJWTError, ValueError, TypeError):
        raise HTTPException(401, "invalid_or_expired_identity") from None


def principal_from_headers(headers) -> Principal:
    authorization = headers.get("authorization", "")
    token = (
        authorization.removeprefix("Bearer ").strip()
        if authorization.startswith("Bearer ")
        else ""
    )
    if not token:
        raise HTTPException(401, "authentication_required")
    claims = _verified_claims(token)
    username = claims.get("sub")
    if not isinstance(username, str) or not username:
        raise HTTPException(401, "invalid_or_expired_identity")
    try:
        roles = json.loads(os.environ.get("INTEL_MEMBER_ROLES", "{}"))
        tenant = os.environ.get("INTEL_TENANT", TENANT)
        if not isinstance(roles, dict) or not tenant:
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(503, "membership_not_configured") from None
    role = roles.get(username)
    if role not in {"admin", "reader"}:
        raise HTTPException(403, "member_access_required")
    return Principal(username, role, tenant)


def require_reader(request: Request) -> Principal:
    return principal_from_headers(request.headers)


def require_admin(request: Request) -> Principal:
    principal = require_reader(request)
    if principal.role != "admin":
        raise HTTPException(403, "administrator_required")
    return principal
