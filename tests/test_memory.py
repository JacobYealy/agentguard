import json
from io import BytesIO
from unittest.mock import Mock
from urllib.error import HTTPError
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from agentguard import compose, oidc
from agentguard.api import DocumentUnavailable
from agentguard.memory import MAX_ENTRIES, TTL_SECONDS, ScopedMemory, SourceDocument, document_etag
from agentguard.policy import RequestContext, ToolCall

REPORT = "restricted_report"
TOOL = ToolCall("read_document", REPORT)


def document(text):
    return SourceDocument(text, document_etag(text))


def context(actor="first", tenant="coastal"):
    return RequestContext(actor, frozenset({REPORT}), tenant)


def test_cache_isolated_by_actor_tenant_tool_and_document():
    source = Mock(return_value=document("synthetic"))
    memory = ScopedMemory(source)
    original = context()
    memory(original, TOOL)
    for scope, call in (
        (context("second"), TOOL),
        (context(tenant="inland"), TOOL),
        (original, ToolCall("different_tool", REPORT)),
        (original, ToolCall(TOOL.name, "handbook")),
    ):
        assert not memory(scope, call).revalidated
        source.assert_called_with(scope, call, None)

    source.return_value = None  # the authorized source confirms the same version
    assert memory(original, TOOL).revalidated
    source.assert_called_with(original, TOOL, document_etag("synthetic"))


def test_missing_provenance_cannot_be_reused():
    source = Mock(return_value=SourceDocument("fresh only", None))
    memory = ScopedMemory(source)
    scope = context()
    for _ in range(2):
        assert not memory(scope, TOOL).revalidated
        source.assert_called_with(scope, TOOL, None)


def test_document_changes_replace_the_candidate():
    source = Mock(side_effect=[document("old"), document("new"), None])
    memory = ScopedMemory(source)
    scope = context()
    assert memory(scope, TOOL).text == "old"
    assert memory(scope, TOOL).text == "new"
    source.assert_called_with(scope, TOOL, document_etag("old"))
    assert memory(scope, TOOL).text == "new"
    source.assert_called_with(scope, TOOL, document_etag("new"))


def test_memory_expires_and_eviction_is_bounded():
    clock = Mock(return_value=0)
    source = Mock(return_value=document("synthetic"))
    memory = ScopedMemory(source, clock=clock)
    first = context()
    memory(first, TOOL)
    for i in range(MAX_ENTRIES):
        memory(context(str(i)), TOOL)
    memory(first, TOOL)
    source.assert_called_with(first, TOOL, None)  # evicted oldest entry
    clock.return_value = TTL_SECONDS
    memory(first, TOOL)
    source.assert_called_with(first, TOOL, None)  # exact expiry boundary


def test_live_policy_runs_before_memory_including_for_hot_answers(tmp_path, monkeypatch):
    # Fake only the already-verified subject derivation and the source. Real
    # policy loading, /ask dispatch, and the cache wrapper run together.
    reviewer, reader, inland = (str(uuid4()) for _ in range(3))
    monkeypatch.setattr(oidc.jwt.PyJWKClient, "get_signing_key_from_jwt", lambda *_: Mock())
    monkeypatch.setattr(oidc.jwt, "decode", lambda token, *_args, **_kwargs: {
        "typ": "Bearer", "azp": oidc.CLIENT_ID, "sub": token,
    })
    acl = tmp_path / "policy.json"
    entries = {
        reviewer: {"tenant": "coastal", "documents": [REPORT]},
        reader: {"tenant": "coastal", "documents": ["handbook"]},
        inland: {"tenant": "inland", "documents": [REPORT]},
    }
    acl.write_text(json.dumps(entries))

    def fetch(scope, call, previous):
        current = document(scope.tenant_id + " fixture")
        return None if previous == current.etag else current

    source = Mock(side_effect=fetch)
    client = TestClient(oidc.create_oidc_app(acl, scoped_reader=ScopedMemory(source)))

    def ask(user):
        return client.post("/ask", headers={"Authorization": f"Bearer {user}"},
                           json={"question": "Read the restricted report"})

    first, again = ask(reviewer), ask(reviewer)
    assert first.json() == again.json() == {"status": "allowed", "result": "coastal fixture"}
    assert first.headers["X-AgentGuard-Answer"] == "fresh"
    assert again.headers["X-AgentGuard-Answer"] == "revalidated"
    assert again.headers["Cache-Control"] == "no-store"
    denied = ask(reader)
    assert denied.status_code == 403 and "result" not in denied.json()
    assert source.call_count == 2

    assert ask(inland).json()["result"] == "inland fixture"
    assert source.call_args.args[-1] is None
    entries[reviewer]["documents"] = []
    acl.write_text(json.dumps(entries))
    revoked = ask(reviewer)
    assert revoked.status_code == 403 and "result" not in revoked.json()
    acl.unlink()
    assert ask(reviewer).status_code == 503
    assert source.call_count == 3


@pytest.mark.parametrize("sent,matches,success", [(True, True, True), (True, False, False), (False, True, False)])
def test_304_requires_an_exact_candidate_and_source_validator(monkeypatch, sent, matches, success):
    validator = document_etag("candidate")
    monkeypatch.setattr(compose, "issue", Mock(return_value="synthetic-grant"))
    reply = HTTPError(compose.DOCUMENT_URL, 304, "Not Modified",
                      {"ETag": validator if matches else document_etag("other")}, BytesIO())
    open_request = Mock(side_effect=reply)
    monkeypatch.setattr(compose.opener, "open", open_request)
    candidate = validator if sent else None
    if success:
        assert compose.read_remote_document(context(), TOOL, candidate) is None
    else:
        with pytest.raises(DocumentUnavailable):
            compose.read_remote_document(context(), TOOL, candidate)
    assert open_request.call_args.args[0].get_header("If-none-match") == candidate
