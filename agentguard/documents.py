"""Private document service for the Compose lab. Synthetic data only."""
from fastapi import FastAPI, HTTPException

from agentguard.demo import read_document

app = FastAPI(title="AgentGuard document service", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/document")
def document(document_id: str) -> dict[str, str]:
    try:
        return {"text": read_document(document_id)}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc
