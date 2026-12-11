import json
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from agentguard import api, compose, documents
from agentguard.memory import ScopedMemory
from agentguard.policy import RequestContext, ToolCall
from lab import compose_lab


def test_document_service_only_reads_known_fixtures():
    client = TestClient(documents.app)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/document", params={"tenant_id": "coastal", "document_id": "handbook"}).status_code == 401


def test_api_guards_remote_reader_and_reports_outage():
    reader = Mock(side_effect=api.DocumentUnavailable)
    context = RequestContext("demo-reader", frozenset({"handbook"}), "coastal")
    client = TestClient(api.create_app(lambda: context, scoped_reader=reader))
    assert client.post("/ask", json={"question": "Read the restricted report"}).status_code == 403
    reader.assert_not_called()
    assert client.post("/ask", json={"question": "Read the handbook"}).status_code == 503
    reader.assert_called_once_with(context, ToolCall("read_document", "handbook"))


def test_compose_uses_fixed_addresses_and_same_public_issuer(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(compose, "create_oidc_app", factory)
    assert compose.create_compose_app() is factory.return_value
    factory.assert_called_once()
    assert factory.call_args.args == (compose.POLICY_FILE,)
    assert factory.call_args.kwargs["jwks_url"] == compose.INTERNAL_JWKS
    assert isinstance(factory.call_args.kwargs["scoped_reader"], ScopedMemory)


def test_volume_setup_is_idempotent_and_updates_one_grant(tmp_path, monkeypatch):
    realm = tmp_path / "realm.json"
    policy = tmp_path / "permissions.json"
    monkeypatch.setattr(compose_lab, "REALM_FILE", realm)
    monkeypatch.setattr(compose_lab, "POLICY_FILE", policy)
    private = tmp_path / "private.pem"
    monkeypatch.setattr(compose_lab, "PRIVATE_KEY_FILE", private)
    monkeypatch.setattr(compose_lab, "PUBLIC_KEY_FILE", tmp_path / "public.pem")
    compose_lab.initialize()
    signing_key_before = private.read_bytes()
    realm_before = realm.read_bytes()
    reader = compose_lab.get_user("reader")
    reviewer = compose_lab.get_user("reviewer")
    compose_lab.set_report_access(False)
    compose_lab.initialize()
    assert realm.read_bytes() == realm_before
    assert private.read_bytes() == signing_key_before
    assert json.loads(policy.read_text()) == {
        reader["id"]: {"tenant": "coastal", "documents": ["handbook"]},
        reviewer["id"]: {"tenant": "coastal", "documents": ["handbook"]},
        compose_lab.get_user("partner")["id"]: {
            "tenant": "inland", "documents": ["handbook", "restricted_report"],
        },
    }
    compose_lab.set_report_access(True)
    assert "restricted_report" in json.loads(policy.read_text())[reviewer["id"]]["documents"]
    assert not list(Path(tmp_path).glob("tmp*"))


def test_compose_policy_rejects_an_unknown_tenant(tmp_path):
    from fastapi import HTTPException
    import pytest

    from agentguard.oidc import load_permissions

    policy = tmp_path / "permissions.json"
    policy.write_text(json.dumps({"subject": {"tenant": "outside", "documents": ["handbook"]}}))
    with pytest.raises(HTTPException) as raised:
        load_permissions(policy, "subject", require_tenant=True)
    assert raised.value.status_code == 503
