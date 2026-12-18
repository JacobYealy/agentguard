"""Authorize a proposed tool call before touching the tool or its data."""
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar
from uuid import uuid4

from agentguard.audit import record_decision, record_read_result

Result = TypeVar("Result")


@dataclass(frozen=True, slots=True)
class RequestContext:
    actor_id: str
    readable_documents: frozenset[str]
    tenant_id: str | None = None


@dataclass(frozen=True, slots=True)
class ToolCall:
    name: str
    document_id: str


class PolicyDenied(Exception):
    """A proposed tool call is not permitted."""


class DocumentUnavailable(Exception):
    """The configured reader could not return a document."""


def execute_tool(
    call: ToolCall,
    context: RequestContext,
    read_document: Callable[[str], Result],
) -> Result:
    request_id = uuid4().hex
    if call.name != "read_document":
        record_decision(
            request_id=request_id, actor_id=context.actor_id, tool="unknown_tool",
            outcome="deny", reason_code="tool_not_allowed",
        )
        raise PolicyDenied("tool_not_allowed")
    if call.document_id not in context.readable_documents:
        record_decision(
            request_id=request_id, actor_id=context.actor_id, tool="read_document",
            outcome="deny", reason_code="document_not_allowed",
        )
        raise PolicyDenied("document_not_allowed")
    record_decision(
        request_id=request_id, actor_id=context.actor_id, tool="read_document",
        outcome="allow", reason_code="document_allowed",
    )
    try:
        result = read_document(call.document_id)
    except DocumentUnavailable:
        record_read_result(request_id=request_id, actor_id=context.actor_id, result="unavailable")
        raise
    except Exception:
        record_read_result(request_id=request_id, actor_id=context.actor_id, result="failed")
        raise
    record_read_result(request_id=request_id, actor_id=context.actor_id, result="completed")
    return result
