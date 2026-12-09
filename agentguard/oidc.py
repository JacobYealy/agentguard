"""Opt-in loopback lab: verify Keycloak identity; authorize from a local policy."""
import json
from collections.abc import Callable
from pathlib import Path
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import OAuth2AuthorizationCodeBearer

from agentguard.api import create_app
from agentguard.demo import DOCUMENTS
from agentguard.grants import TENANTS
from agentguard.policy import RequestContext, ToolCall

ISSUER = "http://127.0.0.1:8080/realms/agentguard"
CLIENT_ID = "agentguard-docs"
AUDIENCE = "agentguard-api"
OIDC_ENDPOINT = f"{ISSUER}/protocol/openid-connect"
oauth2 = OAuth2AuthorizationCodeBearer(
    authorizationUrl=f"{OIDC_ENDPOINT}/auth",
    tokenUrl=f"{OIDC_ENDPOINT}/token",
    scopes={"openid": "Sign in"},
    auto_error=False,
)


def load_permissions(path: Path, subject: str, *, require_tenant: bool = False) -> RequestContext:
    # Re-read trusted server policy every time. Losing access takes effect on
    # the next request, even when the caller still has a valid access token.
    tenant = None
    try:
        acl = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(acl, dict):
            raise ValueError("Expected a subject-to-documents mapping")
        if subject in acl:
            entry = acl[subject]
            if require_tenant:
                if not isinstance(entry, dict):
                    raise ValueError("Expected tenant-scoped policy")
                tenant = entry.get("tenant")
                if not isinstance(tenant, str) or tenant not in TENANTS:
                    raise ValueError("Expected a known tenant")
                allowed = entry.get("documents")
            else:
                allowed = entry
            if not isinstance(allowed, list) or any(
                not isinstance(doc, str) or doc not in DOCUMENTS for doc in allowed
            ):
                raise ValueError("Expected a list of known documents")
        else:
            raise HTTPException(status_code=403, detail="User has no application access")
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Policy unavailable") from exc
    return RequestContext(subject, frozenset(allowed), tenant)


def create_oidc_app(
    policy_file: Path = Path(".agentguard-lab/permissions.json"),
    *,
    jwks_url: str = f"{OIDC_ENDPOINT}/certs",
    scoped_reader: Callable[[RequestContext, ToolCall], str] | None = None,
) -> FastAPI:
    keys = jwt.PyJWKClient(jwks_url, timeout=2, lifespan=60)

    def signed_in_context(
        token: Annotated[str | None, Depends(oauth2)],
    ) -> RequestContext:
        invalid = HTTPException(
            status_code=401, detail="Valid access token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
        if not token or len(token) > 8192:
            raise invalid
        try:
            claims = jwt.decode(
                token, keys.get_signing_key_from_jwt(token).key,
                algorithms=["RS256"], issuer=ISSUER, audience=AUDIENCE,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
            if claims.get("typ") != "Bearer" or claims.get("azp") != CLIENT_ID:
                raise ValueError("Unexpected token type or client")
            subject = str(UUID(claims["sub"]))
        except jwt.PyJWKClientConnectionError as exc:
            raise HTTPException(status_code=503, detail="Sign-in service unavailable") from exc
        except (jwt.PyJWTError, ValueError, TypeError) as exc:
            raise invalid from exc
        return load_permissions(policy_file, subject, require_tenant=scoped_reader is not None)

    app = create_app(
        signed_in_context,
        scoped_reader=scoped_reader,
        swagger_ui_init_oauth={"clientId": CLIENT_ID, "usePkceWithAuthorizationCodeGrant": True},
    )

    @app.middleware("http")
    async def disable_answer_caching(request, call_next):
        response = await call_next(request)
        if request.url.path == "/ask":
            response.headers["Cache-Control"] = "no-store"
        return response

    return app
