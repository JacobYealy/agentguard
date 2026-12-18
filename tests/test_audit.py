import json
import logging
from datetime import datetime, timedelta
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from agentguard import api
from agentguard.demo import DEMO_CONTEXT
from agentguard.policy import PolicyDenied, ToolCall, execute_tool

LOGGER = "agentguard.audit"
client = TestClient(api.app)


def audit_events(caplog):
    return [json.loads(record.getMessage()) for record in caplog.records if record.name == LOGGER]


def test_allow_records_decision_before_reader_and_result_after(monkeypatch, caplog):
    def reader(_document_id):
        assert len(audit_events(caplog)) == 1
        return "SYNTHETIC_DOCUMENT_CONTENT"

    monkeypatch.setattr(api, "read_document", reader)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        response = client.post(
            "/ask", json={"question": "Read the handbook: PROMPT_MARKER"},
            headers={"X-Request-ID": "CALLER_ID_MARKER", "Authorization": "Bearer TOKEN_MARKER"},
        )

    assert response.status_code == 200
    event, result = audit_events(caplog)
    request_id = event.pop("request_id")
    assert UUID(request_id).version == 4
    assert datetime.fromisoformat(event.pop("timestamp")).utcoffset() == timedelta(0)
    assert event == {
        "event": "authorization_decision",
        "actor_id": "demo-reader",
        "tool": "read_document",
        "outcome": "allow",
        "reason_code": "document_allowed",
    }
    assert datetime.fromisoformat(result.pop("timestamp")).utcoffset() == timedelta(0)
    assert result == {
        "event": "read_result", "request_id": request_id, "actor_id": "demo-reader",
        "tool": "read_document", "result": "completed",
    }
    for marker in ("PROMPT_MARKER", "SYNTHETIC_DOCUMENT_CONTENT", "handbook",
                   "CALLER_ID_MARKER", "TOKEN_MARKER"):
        assert marker not in caplog.text


def test_deny_records_one_event_without_calling_reader(monkeypatch, caplog):
    reader = Mock()
    monkeypatch.setattr(api, "read_document", reader)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        response = client.post("/ask", json={"question": "Read the restricted report"})

    assert response.status_code == 403
    reader.assert_not_called()
    event, = audit_events(caplog)
    assert event["event"] == "authorization_decision"
    assert event["outcome"] == "deny"
    assert event["reason_code"] == "document_not_allowed"
    assert "restricted_report" not in caplog.text


def test_unknown_tool_is_logged_with_a_fixed_label(caplog):
    reader = Mock()
    with caplog.at_level(logging.INFO, logger=LOGGER):
        with pytest.raises(PolicyDenied, match="tool_not_allowed"):
            execute_tool(ToolCall("UNTRUSTED_TOOL", "UNTRUSTED_ARGUMENT"), DEMO_CONTEXT, reader)

    reader.assert_not_called()
    event, = audit_events(caplog)
    assert (event["tool"], event["outcome"], event["reason_code"]) == (
        "unknown_tool", "deny", "tool_not_allowed",
    )
    assert "UNTRUSTED_TOOL" not in caplog.text
    assert "UNTRUSTED_ARGUMENT" not in caplog.text


def test_no_tool_means_no_decision_event(caplog):
    with caplog.at_level(logging.INFO, logger=LOGGER):
        assert client.post("/ask", json={"question": "Hello"}).status_code == 200
    assert audit_events(caplog) == []


def test_reader_failure_does_not_change_an_allow_decision(caplog):
    reader = Mock(side_effect=RuntimeError("reader failed"))
    with caplog.at_level(logging.INFO, logger=LOGGER):
        with pytest.raises(RuntimeError, match="reader failed"):
            execute_tool(ToolCall("read_document", "handbook"), DEMO_CONTEXT, reader)

    event, result = audit_events(caplog)
    assert (event["outcome"], event["reason_code"]) == ("allow", "document_allowed")
    assert event["request_id"] == result["request_id"]
    assert result["result"] == "failed"
    assert "reader failed" not in caplog.text


def test_unavailable_read_logs_separate_result_without_exposing_details(caplog):
    reader = Mock(side_effect=api.DocumentUnavailable("PRIVATE_UPSTREAM_DETAIL"))
    scoped_client = TestClient(api.create_app(scoped_reader=reader))
    with caplog.at_level(logging.INFO, logger=LOGGER):
        for _ in range(2):
            response = scoped_client.post("/ask", json={"question": "Read the handbook"})
            assert response.status_code == 503
            assert response.json() == {"detail": "Document service unavailable"}

    allow, unavailable, allow_again, unavailable_again = audit_events(caplog)
    for decision, result in ((allow, unavailable), (allow_again, unavailable_again)):
        assert decision["outcome"] == "allow"
        assert result["event"] == "read_result"
        assert result["result"] == "unavailable"
        assert decision["request_id"] == result["request_id"]
    assert allow["request_id"] != allow_again["request_id"]
    assert "PRIVATE_UPSTREAM_DETAIL" not in caplog.text
