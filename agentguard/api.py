"""Local FastAPI entry point."""
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from agentguard.demo import DEMO_CONTEXT, propose_tool_call, read_document
from agentguard.policy import PolicyDenied, execute_tool

app = FastAPI(title="AgentGuard")


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=500)


@app.post("/ask")
def ask(request: AskRequest) -> dict[str, str]:
    call = propose_tool_call(request.question)
    if call is None:
        return {"status": "no_tool"}
    try:
        result = execute_tool(call, DEMO_CONTEXT, read_document)
    except PolicyDenied as exc:
        raise HTTPException(status_code=403, detail="Tool call denied") from exc
    return {"status": "allowed", "result": result}
