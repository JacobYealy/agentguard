"""Test the API with signed fixture tokens, not a hosted provider or real data."""
import json
import time
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from agentguard import api, oidc


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture
def lab(tmp_path, monkeypatch, signing_key):
    # Stub only the key fetch; real JWT signature and claim validation runs.
    monkeypatch.setattr(
        jwt.PyJWKClient, "get_signing_key_from_jwt",
        lambda *_: Mock(key=signing_key.public_key()),
    )
    reader, reviewer = str(uuid4()), str(uuid4())
    acl = tmp_path / "permissions.json"
    acl.write_text(json.dumps({reader: ["handbook"], reviewer: ["handbook", "restricted_report"]}))
    client = TestClient(oidc.create_oidc_app(acl))

    def token(subject, *, key=signing_key, **changes):
        now = int(time.time())
        claims = {
            "iss": oidc.ISSUER, "aud": [oidc.AUDIENCE], "sub": subject,
            "typ": "Bearer", "azp": oidc.CLIENT_ID, "iat": now - 1, "exp": now + 300,
            **changes,
        }
        return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "fixture"})

    return client, acl, reader, reviewer, token


def ask(client, token=None, **input_fields):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post("/ask", headers=headers, json={
        "question": "Read the restricted report", **input_fields,
    })


def test_two_users_and_immediate_revocation(lab, monkeypatch):
    client, acl, reader, reviewer, sign = lab
    read = Mock(side_effect=api.read_document)
    monkeypatch.setattr(api, "read_document", read)
    token = sign(reviewer)
    result = ask(client, token)
    assert result.status_code == 200
    assert "Synthetic report" in result.json()["result"]
    assert result.headers["Cache-Control"] == "no-store"
    assert ask(client, sign(reader, roles=["admin"], readable_documents=["restricted_report"])).status_code == 403
    acl.write_text(json.dumps({reader: ["handbook"], reviewer: ["handbook"]}))
    assert ask(client, token).status_code == 403
    read.assert_called_once_with("restricted_report")
    assert ask(client, token, question="Read the handbook").status_code == 200


def test_body_cannot_supply_identity_or_roles(lab):
    client, _, reader, reviewer, sign = lab
    assert ask(client, sign(reader), actor_id=reviewer).status_code == 422
    assert ask(client, sign(reader), roles=["admin"]).status_code == 422


@pytest.mark.parametrize("claims", [
    {"iss": "https://outside.example"}, {"aud": ["other-api"]},
    {"typ": "ID"}, {"azp": "different-client"}, {"sub": "not-a-uuid"},
    {"exp": 1},
])
def test_wrong_claims_are_rejected_before_model(lab, monkeypatch, claims):
    client, _, _, reviewer, sign = lab
    propose = Mock()
    monkeypatch.setattr(api, "propose_tool_call", propose)
    payload = {"subject": reviewer, **claims}
    if "sub" in payload:
        payload["subject"] = payload.pop("sub")
    response = ask(client, sign(**payload))
    assert response.status_code == 401
    propose.assert_not_called()


def test_missing_malformed_and_wrong_signature_tokens(lab, monkeypatch):
    client, _, _, reviewer, sign = lab
    propose = Mock()
    monkeypatch.setattr(api, "propose_tool_call", propose)
    wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for token in (None, "not-a-token", sign(reviewer, key=wrong_key)):
        response = ask(client, token)
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
    propose.assert_not_called()


def test_unknown_user_and_bad_policy_fail_closed(lab, monkeypatch):
    client, acl, _, reviewer, sign = lab
    propose = Mock()
    monkeypatch.setattr(api, "propose_tool_call", propose)
    assert ask(client, sign(str(uuid4()))).status_code == 403
    for invalid in ("not JSON", "[]", json.dumps({reviewer: "restricted_report"})):
        acl.write_text(invalid)
        assert ask(client, sign(reviewer)).status_code == 503
    acl.unlink()
    assert ask(client, sign(reviewer)).status_code == 503
    propose.assert_not_called()


def test_identity_provider_unavailable_fails_closed(lab, monkeypatch):
    client, _, _, reviewer, sign = lab
    get_key = Mock(side_effect=jwt.PyJWKClientConnectionError("offline"))
    monkeypatch.setattr(jwt.PyJWKClient, "get_signing_key_from_jwt", get_key)
    assert ask(client, sign(reviewer)).status_code == 503
