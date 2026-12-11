"""Synthetic document service. Verify the service grant before looking up a record."""
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Response

from agentguard.demo import DOCUMENTS
from agentguard.grants import (
    PUBLIC_KEY_FILE, GrantUnavailable, InvalidGrant, ScopeDenied, verify,
)

from agentguard.memory import document_etag

RECORDS = {
    "coastal": DOCUMENTS,
    "inland": {
        "handbook": "Inland demo handbook. Synthetic data only.",
        "restricted_report": "Inland synthetic report. No real confidential data.",
    },
}


def read_record(tenant: str, document: str) -> str:
    return RECORDS[tenant][document]


def create_document_app(public_key_file: Path = PUBLIC_KEY_FILE) -> FastAPI:
    app = FastAPI(title="AgentGuard document service", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/document")
    def document(
        tenant_id: str, document_id: str, response: Response,
        authorization: str | None = Header(None), if_none_match: str | None = Header(None),
    ):
        scheme, _, token = (authorization or "").partition(" ")
        try:
            verify(public_key_file, token if scheme.lower() == "bearer" else "",
                   tenant=tenant_id, document=document_id)
        except InvalidGrant as exc:
            raise HTTPException(status_code=401, detail="Valid service grant required",
                                headers={"WWW-Authenticate": "Bearer"}) from exc
        except ScopeDenied as exc:
            raise HTTPException(status_code=403, detail="Service grant out of scope") from exc
        except GrantUnavailable as exc:
            raise HTTPException(status_code=503, detail="Grant verification unavailable") from exc
        try:
            text = read_record(tenant_id, document_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Document not found") from exc

        # Even a matching validator can only save a response body after grant verification.
        etag = document_etag(text)
        headers = {"ETag": etag, "Cache-Control": "no-store"}
        if if_none_match == etag:
            return Response(status_code=304, headers=headers)
        response.headers.update(headers)
        return {"text": text}

    return app


app = create_document_app()
