"""Container entry point with fixed service addresses, not user-provided URLs."""
import json
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from fastapi import FastAPI

from agentguard.api import DocumentUnavailable
from agentguard.oidc import create_oidc_app

POLICY_FILE = Path("/var/lib/agentguard/policy/permissions.json")
INTERNAL_JWKS = "http://keycloak:8080/realms/agentguard/protocol/openid-connect/certs"
DOCUMENT_URL = "http://documents:8000/document"
opener = build_opener(ProxyHandler({}))


def read_remote_document(document_id: str) -> str:
    """Send only the allowed document ID, not the user's token or question."""
    try:
        url = f"{DOCUMENT_URL}?{urlencode({'document_id': document_id})}"
        with opener.open(url, timeout=2) as response:
            body = response.read(8193)
        if len(body) > 8192:
            raise ValueError("Unexpected document size")
        value = json.loads(body)
        if not isinstance(value, dict) or not isinstance(value.get("text"), str):
            raise ValueError("Unexpected document response")
        return value["text"]
    except (URLError, OSError, ValueError) as exc:
        raise DocumentUnavailable from exc


def create_compose_app() -> FastAPI:
    # The browser-facing issuer claim stays on 127.0.0.1. Only the internal key
    # lookup uses the Compose network name. No token claim picks the key URL.
    return create_oidc_app(POLICY_FILE, jwks_url=INTERNAL_JWKS, reader=read_remote_document)
