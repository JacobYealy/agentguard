"""Authorize a proposed tool call before touching the tool or its data."""
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeVar

from agentguard.audit import record_decision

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


def execute_tool(
    call: ToolCall,
    context: RequestContext,
    read_document: Callable[[str], Result],
) -> Result:
    if call.name != "read_document":
        record_decision(
            actor_id=context.actor_id, tool="unknown_tool",
            outcome="deny", reason_code="tool_not_allowed",
        )
        raise PolicyDenied("tool_not_allowed")
    if call.document_id not in context.readable_documents:
        record_decision(
            actor_id=context.actor_id, tool="read_document",
            outcome="deny", reason_code="document_not_allowed",
        )
        raise PolicyDenied("document_not_allowed")
    record_decision(
        actor_id=context.actor_id, tool="read_document",
        outcome="allow", reason_code="document_allowed",
    )
    return read_document(call.document_id)
