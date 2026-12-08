"""Emit one privacy-preserving record per authorization decision."""
import json
import logging
from datetime import datetime, timezone
from typing import Literal

LOGGER = logging.getLogger("agentguard.audit")


def record_decision(
    *,
    actor_id: str,
    tool: Literal["read_document", "unknown_tool"],
    outcome: Literal["allow", "deny"],
    reason_code: Literal["document_allowed", "document_not_allowed", "tool_not_allowed"],
) -> None:
    """Record a decision, not the result of running a tool."""
    LOGGER.info(
        "%s",
        json.dumps({
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "actor_id": actor_id,
            "tool": tool,
            "outcome": outcome,
            "reason_code": reason_code,
        }),
    )
