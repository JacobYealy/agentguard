"""Authorize a proposed tool call before touching the tool or its data."""
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RequestContext:
    actor_id: str
    readable_documents: frozenset[str]


@dataclass(frozen=True, slots=True)
class ToolCall:
    name: str
    document_id: str


class PolicyDenied(Exception):
    """A proposed tool call is not permitted."""


def execute_tool(
    call: ToolCall,
    context: RequestContext,
    read_document: Callable[[str], str],
) -> str:
    if call.name != "read_document":
        raise PolicyDenied("tool_not_allowed")
    if call.document_id not in context.readable_documents:
        raise PolicyDenied("document_not_allowed")
    return read_document(call.document_id)
