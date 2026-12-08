import json
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from agentguard import api, compose, documents
from agentguard.policy import RequestContext
from lab import compose_lab


def test_document_service_only_reads_known_fixtures():
    client = TestClient(documents.app)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/document", params={"document_id": "handbook"}).status_code == 200
    assert client.get("/document", params={"document_id": "unknown"}).status_code == 404


def test_api_guards_remote_reader_and_reports_outage():
    reader = Mock(side_effect=api.DocumentUnavailable)
    context = RequestContext("demo-reader", frozenset({"handbook"}))
    client = TestClient(api.create_app(lambda: context, reader=reader))
    assert client.post("/ask", json={"question": "Read the restricted report"}).status_code == 403
    reader.assert_not_called()
    assert client.post("/ask", json={"question": "Read the handbook"}).status_code == 503
    reader.assert_called_once_with("handbook")


def test_compose_uses_fixed_addresses_and_same_public_issuer(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(compose, "create_oidc_app", factory)
    assert compose.create_compose_app() is factory.return_value
    factory.assert_called_once_with(
        compose.POLICY_FILE, jwks_url=compose.INTERNAL_JWKS, reader=compose.read_remote_document,
    )


def test_volume_setup_is_idempotent_and_updates_one_grant(tmp_path, monkeypatch):
    realm = tmp_path / "realm.json"
    policy = tmp_path / "permissions.json"
    monkeypatch.setattr(compose_lab, "REALM_FILE", realm)
    monkeypatch.setattr(compose_lab, "POLICY_FILE", policy)
    compose_lab.initialize()
    realm_before = realm.read_bytes()
    reader = compose_lab.get_user("reader")
    reviewer = compose_lab.get_user("reviewer")
    compose_lab.set_report_access(False)
    compose_lab.initialize()
    assert realm.read_bytes() == realm_before
    assert json.loads(policy.read_text()) == {
        reader["id"]: ["handbook"],
        reviewer["id"]: ["handbook"],
    }
    compose_lab.set_report_access(True)
    assert "restricted_report" in json.loads(policy.read_text())[reviewer["id"]]
    assert not list(Path(tmp_path).glob("tmp*"))
