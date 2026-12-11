import time
from unittest.mock import Mock
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from agentguard import documents, grants
from agentguard.memory import document_etag


@pytest.fixture
def lab(tmp_path):
    key = Ed25519PrivateKey.generate()
    private, public = tmp_path / "private.pem", tmp_path / "public.pem"
    private.write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ))
    public.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
    ))
    return key, private, public, TestClient(documents.create_document_app(public))


def read(client, token=None, *, tenant="coastal", resource="restricted_report", etag=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if etag is not None:
        headers["If-None-Match"] = etag
    return client.get("/document", params={"tenant_id": tenant, "document_id": resource}, headers=headers)


def test_same_document_id_is_tenant_specific(lab):
    _, private, _, client = lab
    actors = {tenant: str(uuid4()) for tenant in grants.TENANTS}

    def token(tenant):
        return grants.issue(private, actor=actors[tenant], tenant=tenant,
                            tool=grants.TOOL, document="restricted_report")

    coastal = read(client, token("coastal"))
    inland = read(client, token("inland"), tenant="inland")
    assert coastal.status_code == inland.status_code == 200
    assert coastal.json()["text"].startswith("Synthetic report.")
    assert inland.json()["text"].startswith("Inland synthetic report.")
    assert read(client, token("coastal"), tenant="inland").status_code == 403


@pytest.mark.parametrize("case,status", [
    ("missing", 401), ("wrong-key", 401), ("wrong-issuer", 401),
    ("wrong-audience", 401), ("wrong-type", 401), ("expired", 401),
    ("future", 401), ("overlong", 401), ("invalid-actor", 401),
    ("wrong-tenant", 403), ("wrong-action", 403), ("wrong-document", 403),
    ("missing-verifier", 503),
])
def test_denied_or_unverifiable_grant_never_reaches_storage(lab, monkeypatch, case, status):
    key, _, public, client = lab
    reader = Mock()
    monkeypatch.setattr(documents, "read_record", reader)
    now = int(time.time())
    claims = {"iss": grants.ISSUER, "aud": grants.AUDIENCE, "sub": str(uuid4()),
              "tenant": "coastal", "tool": grants.TOOL, "resource": "restricted_report",
              "iat": now, "exp": now + grants.TTL_SECONDS}
    changes = {
        "wrong-issuer": {"iss": "other"}, "wrong-audience": {"aud": "other"},
        "expired": {"iat": now - 40, "exp": now - 20},
        "future": {"iat": now + 10, "exp": now + 20},
        "overlong": {"exp": now + 3600}, "invalid-actor": {"sub": "not-a-uuid"},
        "wrong-tenant": {"tenant": "inland"}, "wrong-action": {"tool": "update_document"},
        "wrong-document": {"resource": "handbook"},
    }
    claims.update(changes.get(case, {}))
    if case == "wrong-key":
        key = Ed25519PrivateKey.generate()
    if case == "missing-verifier":
        public.unlink()
    kind = "JWT" if case == "wrong-type" else grants.TOKEN_TYPE
    token = jwt.encode(claims, key, algorithm="EdDSA", headers={"typ": kind})
    response = read(client, None if case == "missing" else token,
                    etag=document_etag(documents.RECORDS["coastal"]["restricted_report"]))
    assert response.status_code == status
    assert "text" not in response.json()
    reader.assert_not_called()


def test_service_checks_current_document_before_not_modified(lab, monkeypatch):
    _, private, _, client = lab
    token = grants.issue(private, actor=str(uuid4()), tenant="coastal",
                         tool=grants.TOOL, document="restricted_report")
    current = read(client, token)
    assert current.status_code == 200
    etag = current.headers["ETag"]
    confirmed = read(client, token, etag=etag)
    assert confirmed.status_code == 304
    assert confirmed.content == b""
    assert confirmed.headers["ETag"] == etag
    assert confirmed.headers["Cache-Control"] == "no-store"

    monkeypatch.setattr(documents, "read_record", lambda *_: "updated synthetic text")
    updated = read(client, token, etag=etag)
    assert updated.status_code == 200
    assert updated.json() == {"text": "updated synthetic text"}
    assert updated.headers["ETag"] != etag

    monkeypatch.setattr(documents, "read_record", Mock(side_effect=KeyError))
    assert read(client, token, etag=etag).status_code == 404
