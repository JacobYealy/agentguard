"""Container entry point with fixed service addresses, not user-provided URLs."""
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from fastapi import FastAPI

from agentguard.api import DocumentUnavailable
from agentguard.grants import PRIVATE_KEY_FILE, GrantUnavailable, issue
from agentguard.memory import ScopedMemory, SourceDocument, document_etag
from agentguard.oidc import create_oidc_app
from agentguard.policy import RequestContext, ToolCall

POLICY_FILE = Path("/var/lib/agentguard/policy/permissions.json")
INTERNAL_JWKS = "http://keycloak:8080/realms/agentguard/protocol/openid-connect/certs"
DOCUMENT_URL = "http://documents:8000/document"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never pass a service credential to an address picked by a response.
        return None


opener = build_opener(ProxyHandler({}), NoRedirect())


def read_remote_document(
    context: RequestContext, call: ToolCall, etag: str | None,
) -> SourceDocument | None:
    """Send the scoped service grant, never the browser token or prompt."""
    try:
        tenant = context.tenant_id
        if tenant is None:
            raise ValueError("Missing tenant scope")
        grant = issue(PRIVATE_KEY_FILE, actor=context.actor_id, tenant=tenant,
                      tool=call.name, document=call.document_id)
        query = urlencode({"tenant_id": tenant, "document_id": call.document_id})
        headers = {"Authorization": f"Bearer {grant}"}
        if etag is not None:
            headers["If-None-Match"] = etag
        request = Request(f"{DOCUMENT_URL}?{query}", headers=headers)
        try:
            with opener.open(request, timeout=2) as response:
                if response.status != 200:
                    raise ValueError("Unexpected document status")
                validator = response.headers.get("ETag")
                body = response.read(8193)
        except HTTPError as exc:
            with exc:
                if exc.code == 304 and etag is not None and exc.headers.get("ETag") == etag:
                    return None
                raise
        if len(body) > 8192:
            raise ValueError("Unexpected document size")
        value = json.loads(body)
        if not isinstance(value, dict) or not isinstance(value.get("text"), str):
            raise ValueError("Unexpected document response")
        text = value["text"]
        # A response without trusted provenance can be returned fresh, not stored.
        return SourceDocument(text, validator if validator == document_etag(text) else None)
    except (URLError, OSError, ValueError, GrantUnavailable) as exc:
        raise DocumentUnavailable from exc


def create_compose_app() -> FastAPI:
    # The browser-facing issuer claim stays on 127.0.0.1. Only the internal key
    # lookup uses the Compose network name. No token claim picks the key URL.
    return create_oidc_app(POLICY_FILE, jwks_url=INTERNAL_JWKS, scoped_reader=ScopedMemory(read_remote_document))
