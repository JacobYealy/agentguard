import pytest

from agentguard.memory import document_etag
from agentguard.policy import DocumentUnavailable, PolicyDenied, RequestContext
from agentguard.rag_lab import ScopedRag, read_fixture

QUERY = "planning calendar"


def context(tenant="coastal", documents=("handbook", "restricted_report"), actor="reader"):
    return RequestContext(actor, frozenset(documents), tenant)


def test_multi_source_answer_has_exact_provenance():
    answer = ScopedRag(context).ask(QUERY)
    assert "Coastal orientation is Tuesday" in answer.text
    assert "Coastal review is Friday" in answer.text
    assert {s.document_id for s in answer.sources} == {"handbook", "restricted_report"}
    for source in answer.sources:
        text = read_fixture(source.tenant_id, source.document_id)
        assert source.tenant_id == "coastal"
        assert source.version == document_etag(text)
        assert source.excerpt == text.splitlines()[source.chunk - 1]


def test_unauthorized_documents_never_read_or_ranked():
    calls = []

    def read(tenant, doc):
        calls.append((tenant, doc))
        return read_fixture(tenant, doc)

    answer = ScopedRag(lambda: context(documents=("handbook",)), read).ask(QUERY)
    assert "Coastal orientation" in answer.text
    assert "Coastal review" not in answer.text
    assert calls == [("coastal", "handbook"), ("coastal", "handbook")]


def test_same_query_and_document_ids_are_tenant_scoped():
    answer = ScopedRag(lambda: context("inland")).ask(QUERY)
    assert "Inland orientation is Monday" in answer.text
    assert "Inland review is Thursday" in answer.text
    assert "Coastal" not in answer.text
    assert {s.tenant_id for s in answer.sources} == {"inland"}


def test_revocation_on_same_instance_drops_restricted_source():
    current = context()
    rag = ScopedRag(lambda: current)
    assert "Coastal review" in rag.ask(QUERY).text
    current = context(documents=("handbook",))
    assert "Coastal review" not in rag.ask(QUERY).text


def test_mid_request_revocation_fails_without_partial_response():
    contexts = iter((context(), context(documents=("handbook",))))
    with pytest.raises(PolicyDenied, match="source_permission_changed"):
        ScopedRag(lambda: next(contexts)).ask(QUERY)


@pytest.mark.parametrize("changed", [context("inland"), context(actor="other")])
def test_mid_request_identity_change_fails_closed(changed):
    contexts = iter((context(), changed))
    with pytest.raises(PolicyDenied, match="identity_changed"):
        ScopedRag(lambda: next(contexts)).ask(QUERY)


def test_source_change_during_request_aborts_entire_answer():
    seen = set()

    def read(tenant, doc):
        text = read_fixture(tenant, doc)
        if doc == "restricted_report" and doc in seen:
            return text + "\nNew version."
        seen.add(doc)
        return text

    with pytest.raises(DocumentUnavailable, match="source_changed"):
        ScopedRag(context, read).ask(QUERY)


def test_source_unavailable_during_revalidation_has_no_cached_fallback():
    calls = 0

    def read(tenant, doc):
        nonlocal calls
        calls += 1
        if calls == 4:
            raise OSError("fixture offline")
        return read_fixture(tenant, doc)

    with pytest.raises(DocumentUnavailable, match="source_unavailable"):
        ScopedRag(context, read).ask(QUERY)


def test_no_match_and_no_permission_do_not_fabricate_an_answer():
    assert ScopedRag(context).ask("volcano").sources == ()
    assert ScopedRag(lambda: context(documents=())).ask(QUERY).sources == ()


def test_missing_tenant_fails_before_read():
    def read(*_):
        pytest.fail("reader must not be called")

    with pytest.raises(PolicyDenied):
        ScopedRag(lambda: context(None), read).ask(QUERY)


@pytest.mark.parametrize("query", ["", " ", "x" * 513, " " * 513 + "x", None])
def test_invalid_query_rejected(query):
    with pytest.raises(ValueError):
        ScopedRag(context).ask(query)


def test_audit_never_includes_query_or_retrieved_excerpt(caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="agentguard.audit"):
        result = ScopedRag(context).ask(QUERY)
    assert "authorization_decision" in caplog.text
    assert "read_result" in caplog.text
    assert QUERY not in caplog.text
    for source in result.sources:
        assert source.excerpt not in caplog.text


def test_relevance_order_is_deterministic_and_bounded():
    def read(tenant, doc):
        return "\n".join(["planning detail"] * 8 + ["planning calendar"])

    answer = ScopedRag(context, read).ask(QUERY)
    assert len(answer.sources) == 4
    assert [(s.document_id, s.chunk) for s in answer.sources][:2] == [
        ("handbook", 9), ("restricted_report", 9)
    ]


def test_lost_policy_during_recheck_fails_closed():
    snapshots = 0

    def load():
        nonlocal snapshots
        snapshots += 1
        if snapshots > 1:
            raise PolicyDenied("policy_unavailable")
        return context()

    with pytest.raises(PolicyDenied, match="policy_unavailable"):
        ScopedRag(load).ask(QUERY)
