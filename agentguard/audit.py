"""Record authorization decisions and read results without request payloads."""
import json
import logging
from datetime import datetime, timezone
from typing import Literal

LOGGER = logging.getLogger("agentguard.audit")


def _record(event: str, request_id: str, actor_id: str, tool: str, **fields: str) -> None:
    LOGGER.info(
        "%s",
        json.dumps({
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "event": event,
            "request_id": request_id,
            "actor_id": actor_id,
            "tool": tool,
            **fields,
        }),
    )


def record_decision(
    *,
    request_id: str,
    actor_id: str,
    tool: Literal["read_document", "unknown_tool"],
    outcome: Literal["allow", "deny"],
    reason_code: Literal["document_allowed", "document_not_allowed", "tool_not_allowed"],
) -> None:
    """Record the policy decision before calling the reader."""
    _record("authorization_decision", request_id, actor_id, tool,
            outcome=outcome, reason_code=reason_code)


def record_read_result(
    *,
    request_id: str,
    actor_id: str,
    result: Literal["completed", "unavailable", "failed"],
) -> None:
    """Record a server-side read result, not confirmation of client receipt."""
    _record("read_result", request_id, actor_id, "read_document", result=result)
