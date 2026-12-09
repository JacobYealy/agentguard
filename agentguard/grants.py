"""Short-lived, signed grants for a single document-service action."""
import time
from pathlib import Path
from uuid import UUID

import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey, Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import load_pem_private_key, load_pem_public_key

ISSUER = "agentguard-api"
AUDIENCE = "agentguard-documents"
TOKEN_TYPE = "agentguard-grant+jwt"
TOOL = "read_document"
TTL_SECONDS = 20
TENANTS = frozenset({"coastal", "inland"})
PRIVATE_KEY_FILE = Path("/var/lib/agentguard/signing/grant-private.pem")
PUBLIC_KEY_FILE = Path("/var/lib/agentguard/verification/grant-public.pem")


class InvalidGrant(Exception):
    """The credential is missing, untrusted, malformed, or no longer valid."""


class ScopeDenied(Exception):
    """The valid grant does not cover the requested action."""


class GrantUnavailable(Exception):
    """Trusted signing or verification material could not be loaded."""


def issue(path: Path, *, actor: str, tenant: str, tool: str, document: str) -> str:
    try:
        key = load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(key, Ed25519PrivateKey):
            raise ValueError("Expected an Ed25519 signing key")
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise GrantUnavailable from exc
    now = int(time.time())
    return jwt.encode(
        {"iss": ISSUER, "aud": AUDIENCE, "sub": actor, "tenant": tenant,
         "tool": tool, "resource": document, "iat": now, "exp": now + TTL_SECONDS},
        key, algorithm="EdDSA", headers={"typ": TOKEN_TYPE},
    )


def verify(path: Path, token: str, *, tenant: str, document: str) -> None:
    try:
        if not token or len(token) > 4096 or jwt.get_unverified_header(token).get("typ") != TOKEN_TYPE:
            raise ValueError("Unexpected grant type")
    except (jwt.PyJWTError, ValueError) as exc:
        raise InvalidGrant from exc

    try:
        key = load_pem_public_key(path.read_bytes())
        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("Expected an Ed25519 verification key")
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise GrantUnavailable from exc

    try:
        claims = jwt.decode(
            token, key, algorithms=["EdDSA"], issuer=ISSUER, audience=AUDIENCE,
            options={
                "require": ["iss", "aud", "sub", "tenant", "tool", "resource", "iat", "exp"],
                "strict_aud": True,
            },
        )
        actor = claims["sub"]
        if str(UUID(actor)) != actor:
            raise ValueError("Expected a canonical actor UUID")
        issued, expires = claims["iat"], claims["exp"]
        if type(issued) is not int or type(expires) is not int or not 0 < expires - issued <= TTL_SECONDS:
            raise ValueError("Unexpected grant lifetime")
        if not all(isinstance(claims[c], str) and claims[c] for c in ("tenant", "tool", "resource")):
            raise ValueError("Invalid scope values")
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError) as exc:
        raise InvalidGrant from exc

    if (tenant not in TENANTS or claims["tenant"] != tenant
            or claims["tool"] != TOOL or claims["resource"] != document):
        raise ScopeDenied
