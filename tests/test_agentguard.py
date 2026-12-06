from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from agentguard import api
from agentguard.demo import DEMO_CONTEXT
from agentguard.policy import PolicyDenied, ToolCall, execute_tool

client = TestClient(api.app)


def test_allowed_document_is_read():
    response = client.post("/ask", json={"question": "Read the handbook"})
    assert response.status_code == 200
    assert response.json()["result"].startswith("Demo handbook:")


def test_denied_document_never_reaches_reader(monkeypatch):
    reader = Mock()
    monkeypatch.setattr(api, "read_document", reader)
    response = client.post("/ask", json={"question": "Read the restricted report"})
    assert response.status_code == 403
    assert response.json() == {"detail": "Tool call denied"}
    reader.assert_not_called()


def test_unknown_tool_never_reaches_reader():
    reader = Mock()
    with pytest.raises(PolicyDenied, match="tool_not_allowed"):
        execute_tool(ToolCall("unknown_tool", "handbook"), DEMO_CONTEXT, reader)
    reader.assert_not_called()


def test_client_cannot_assign_permissions():
    response = client.post(
        "/ask",
        json={"question": "Read the restricted report", "readable_documents": ["restricted_report"]},
    )
    assert response.status_code == 422


def test_unrecognized_question_does_not_call_tool(monkeypatch):
    reader = Mock()
    monkeypatch.setattr(api, "read_document", reader)
    assert client.post("/ask", json={"question": "Hello"}).json() == {"status": "no_tool"}
    reader.assert_not_called()
