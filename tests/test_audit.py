import json
import logging
from datetime import datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from agentguard import api
from agentguard.demo import DEMO_CONTEXT
from agentguard.policy import PolicyDenied, ToolCall, execute_tool

LOGGER = "agentguard.audit"
client = TestClient(api.app)


def audit_events(caplog):
    return [json.loads(record.getMessage()) for record in caplog.records if record.name == LOGGER]


def test_allow_records_exactly_one_event_before_reader(monkeypatch, caplog):
    def reader(_document_id):
        assert len(audit_events(caplog)) == 1
        return "SYNTHETIC_DOCUMENT_CONTENT"

    monkeypatch.setattr(api, "read_document", reader)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        response = client.post("/ask", json={"question": "Read the handbook: PROMPT_MARKER"})

    assert response.status_code == 200
    event, = audit_events(caplog)
    assert datetime.fromisoformat(event.pop("timestamp")).utcoffset() == timedelta(0)
    assert event == {
        "actor_id": "demo-reader",
        "tool": "read_document",
        "outcome": "allow",
        "reason_code": "document_allowed",
    }
    assert "PROMPT_MARKER" not in caplog.text
    assert "SYNTHETIC_DOCUMENT_CONTENT" not in caplog.text


def test_deny_records_one_event_without_calling_reader(monkeypatch, caplog):
    reader = Mock()
    monkeypatch.setattr(api, "read_document", reader)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        response = client.post("/ask", json={"question": "Read the restricted report"})

    assert response.status_code == 403
    reader.assert_not_called()
    event, = audit_events(caplog)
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

    event, = audit_events(caplog)
    assert (event["outcome"], event["reason_code"]) == ("allow", "document_allowed")
