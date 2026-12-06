"""All identities and documents here are fictional and for local demos only."""
from agentguard.policy import RequestContext, ToolCall

DEMO_CONTEXT = RequestContext("demo-reader", frozenset({"handbook"}))
DOCUMENTS = {
    "handbook": "Demo handbook: Office hours are 9 AM to 5 PM.",
    "restricted_report": "Synthetic report. No real confidential data.",
}


def propose_tool_call(question: str) -> ToolCall | None:
    """Stand in for a model without making a network request."""
    text = question.casefold()
    if "restricted report" in text:
        return ToolCall("read_document", "restricted_report")
    if "handbook" in text:
        return ToolCall("read_document", "handbook")
    return None


def read_document(document_id: str) -> str:
    return DOCUMENTS[document_id]
