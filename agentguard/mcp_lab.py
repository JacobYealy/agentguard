"""Optional stdio MCP lab with launcher-selected synthetic identities."""
import argparse
import asyncio
import logging
from pathlib import Path

from fastapi import HTTPException
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from agentguard.documents import read_record
from agentguard.oidc import load_permissions
from agentguard.policy import DocumentUnavailable, PolicyDenied, ToolCall, execute_tool

TOOL = "read_document"
ACTORS = ("coastal-reviewer", "coastal-reader", "inland-partner")


def _error(message: str) -> types.CallToolResult:
    return types.CallToolResult(
        isError=True, content=[types.TextContent(type="text", text=message)],
    )


def create_server(actor: str, policy_file: Path) -> Server:
    if actor not in ACTORS:
        raise ValueError("Unknown synthetic lab actor")
    server = Server("agentguard-read-only")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name=TOOL,
                description="Read a synthetic document in the current lab actor's tenant.",
                inputSchema={
                    "type": "object",
                    "properties": {"document_id": {"type": "string", "minLength": 1, "maxLength": 64}},
                    "required": ["document_id"],
                    "additionalProperties": False,
                },
                annotations=types.ToolAnnotations(readOnlyHint=True, openWorldHint=False),
            ),
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> types.CallToolResult:
        # Use fixed errors so schema validation does not echo model-supplied arguments.
        if name != TOOL:
            return _error("Unknown tool")
        if set(arguments) != {"document_id"}:
            return _error("Expected only document_id")
        document = arguments["document_id"]
        if not isinstance(document, str) or not 1 <= len(document) <= 64:
            return _error("Invalid document_id")

        try:
            # The transport payload cannot supply identity, tenant, or policy path.
            context = load_permissions(policy_file, actor, require_tenant=True)
            if context.tenant_id is None:
                return _error("Policy unavailable")
            tenant = context.tenant_id

            def read_allowed(doc: str) -> str:
                try:
                    return read_record(tenant, doc)
                except KeyError as exc:
                    raise DocumentUnavailable from exc

            text = execute_tool(ToolCall(TOOL, document), context, read_allowed)
        except PolicyDenied:
            return _error("Tool call denied")
        except HTTPException as exc:
            return _error("Tool call denied" if exc.status_code == 403 else "Policy unavailable")
        except DocumentUnavailable:
            return _error("Document unavailable")
        return types.CallToolResult(content=[types.TextContent(type="text", text=text)])

    return server


async def serve(actor: str, policy_file: Path) -> None:
    server = create_server(actor, policy_file)
    async with stdio_server() as (receive, send):
        await server.run(receive, send, server.create_initialization_options())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--actor", choices=ACTORS, required=True, help="Trusted synthetic launcher role")
    parser.add_argument("--policy", type=Path, required=True, help="Trusted local synthetic policy file")
    args = parser.parse_args()
    audit = logging.getLogger("agentguard.audit")
    audit.addHandler(logging.StreamHandler())  # MCP owns stdout; audit goes to stderr.
    audit.setLevel(logging.INFO)
    asyncio.run(serve(args.actor, args.policy))


if __name__ == "__main__":
    main()
