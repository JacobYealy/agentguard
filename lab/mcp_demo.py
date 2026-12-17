"""Run the local read-only MCP walkthrough with an actual stdio client."""
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

DEMO_POLICY = {
    "coastal-reviewer": {"tenant": "coastal", "documents": ["handbook", "restricted_report"]},
    "coastal-reader": {"tenant": "coastal", "documents": ["handbook"]},
    "inland-partner": {"tenant": "inland", "documents": ["handbook", "restricted_report"]},
}
REPORT = {"document_id": "restricted_report"}


@asynccontextmanager
async def connect(actor: str, policy: Path):
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "agentguard.mcp_lab", "--actor", actor, "--policy", str(policy)],
    )
    async with stdio_client(server) as (receive, send):
        async with ClientSession(receive, send) as session:
            await session.initialize()
            yield session


async def run(policy: Path) -> None:
    policy.write_text(json.dumps(DEMO_POLICY), encoding="utf-8")
    async with connect("coastal-reviewer", policy) as reviewer:
        tools = await reviewer.list_tools()
        print("MCP discovered:", ", ".join(tool.name for tool in tools.tools))
        result = await reviewer.call_tool("read_document", REPORT)
        print(f"Coastal reviewer: {result.content[0].text}")
        for label, actor in [("Coastal reader", "coastal-reader"), ("Inland partner", "inland-partner")]:
            async with connect(actor, policy) as session:
                result = await session.call_tool("read_document", REPORT)
                print(f"{label}: {result.content[0].text}")
        revoked = {**DEMO_POLICY, "coastal-reviewer": {"tenant": "coastal", "documents": ["handbook"]}}
        policy.write_text(json.dumps(revoked), encoding="utf-8")
        result = await reviewer.call_tool("read_document", REPORT)
        print(f"Coastal reviewer after revocation, same MCP session: {result.content[0].text}")


async def demo() -> None:
    with TemporaryDirectory(prefix="agentguard-mcp-") as directory:
        async with asyncio.timeout(30):
            await run(Path(directory) / "permissions.json")


if __name__ == "__main__":
    asyncio.run(demo())
