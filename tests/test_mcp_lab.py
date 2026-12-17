"""Exercise the installed MCP SDK and a real subprocess transport."""
import asyncio
import json

import pytest

pytest.importorskip("mcp")

from lab.mcp_demo import DEMO_POLICY, REPORT, connect


def assert_result(result, expected, *, error=False):
    assert result.isError is error
    assert [block.text for block in result.content] == [expected]
    assert result.structuredContent is None


def test_mcp_read_respects_actor_tenant_and_live_revocation(tmp_path):
    async def check():
        policy = tmp_path / "permissions.json"
        policy.write_text(json.dumps(DEMO_POLICY), encoding="utf-8")
        async with connect("coastal-reviewer", policy) as reviewer:
            tools = (await reviewer.list_tools()).tools
            assert [tool.name for tool in tools] == ["read_document"]
            assert tools[0].annotations.readOnlyHint is True
            assert tools[0].inputSchema["additionalProperties"] is False
            assert_result(await reviewer.call_tool("read_document", REPORT),
                          "Synthetic report. No real confidential data.")

            async with connect("inland-partner", policy) as inland:
                assert_result(await inland.call_tool("read_document", REPORT),
                              "Inland synthetic report. No real confidential data.")
            async with connect("coastal-reader", policy) as reader:
                assert_result(await reader.call_tool("read_document", REPORT), "Tool call denied", error=True)
                assert_result(await reader.call_tool(
                    "read_document", {**REPORT, "actor": "coastal-reviewer", "tenant": "inland"},
                ), "Expected only document_id", error=True)
                assert_result(await reader.call_tool(
                    "delete_document", REPORT,
                ), "Unknown tool", error=True)

            revoked = {**DEMO_POLICY, "coastal-reviewer": {"tenant": "coastal", "documents": ["handbook"]}}
            policy.write_text(json.dumps(revoked), encoding="utf-8")
            assert_result(await reviewer.call_tool("read_document", REPORT), "Tool call denied", error=True)
            assert_result(await reviewer.call_tool("read_document", {"document_id": "handbook"}),
                          "Demo handbook: Office hours are 9 AM to 5 PM.")
            policy.write_text("not JSON", encoding="utf-8")
            assert_result(await reviewer.call_tool("read_document", REPORT), "Policy unavailable", error=True)
            policy.unlink()
            assert_result(await reviewer.call_tool("read_document", REPORT), "Policy unavailable", error=True)

    async def bounded():
        async with asyncio.timeout(30):
            await check()

    asyncio.run(bounded())
