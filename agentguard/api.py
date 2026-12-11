"""FastAPI entry point shared by the beginner demo and the sign-in lab."""
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from agentguard.demo import DEMO_CONTEXT, propose_tool_call, read_document
from agentguard.memory import DocumentAnswer
from agentguard.policy import PolicyDenied, RequestContext, ToolCall, execute_tool


ScopedReader = Callable[[RequestContext, ToolCall], str | DocumentAnswer]


class DocumentUnavailable(Exception):
    """The configured reader could not return a document."""


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=500)


def demo_context() -> RequestContext:
    """The beginner demo is not authenticated and should only run on loopback."""
    return DEMO_CONTEXT


def create_app(
    request_context: Callable[..., RequestContext] = demo_context,
    *,
    reader: Callable[[str], str] | None = None,
    scoped_reader: ScopedReader | None = None,
    swagger_ui_init_oauth: dict[str, str | bool] | None = None,
) -> FastAPI:
    app = FastAPI(title="AgentGuard", swagger_ui_init_oauth=swagger_ui_init_oauth)

    @app.post("/ask")
    def ask(
        request: AskRequest,
        response: Response,
        context: Annotated[RequestContext, Depends(request_context)],
    ) -> dict[str, str]:
        call = propose_tool_call(request.question)
        if call is None:
            return {"status": "no_tool"}

        def read_allowed(document_id: str) -> str | DocumentAnswer:
            if scoped_reader is not None:
                return scoped_reader(context, call)
            return (reader or read_document)(document_id)

        try:
            result = execute_tool(call, context, read_allowed)
        except PolicyDenied as exc:
            raise HTTPException(status_code=403, detail="Tool call denied") from exc
        except DocumentUnavailable as exc:
            raise HTTPException(status_code=503, detail="Document service unavailable") from exc
        if isinstance(result, DocumentAnswer):
            response.headers["X-AgentGuard-Answer"] = "revalidated" if result.revalidated else "fresh"
            result = result.text
        return {"status": "allowed", "result": result}

    return app


app = create_app()
