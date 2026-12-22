"""Offline, authorization-first RAG lab over fictional tenant documents."""
import re
from collections.abc import Callable
from dataclasses import dataclass

from agentguard.memory import document_etag
from agentguard.policy import (
    DocumentUnavailable, PolicyDenied, RequestContext, ToolCall, execute_tool,
)

# The same document identifiers exist under separate tenant namespaces.
# These are synthetic RAG-specific fixtures, not the other labs' records.
CORPUS = {
    "coastal": {
        "handbook": "Planning calendar: Coastal orientation is Tuesday.\n"
                    "Support desk: open at 9 AM.",
        "restricted_report": "Planning calendar: Coastal review is Friday.\n"
                             "Review status: synthetic estimate only.",
    },
    "inland": {
        "handbook": "Planning calendar: Inland orientation is Monday.\n"
                    "Support desk: open at 10 AM.",
        "restricted_report": "Planning calendar: Inland review is Thursday.\n"
                             "Review status: synthetic estimate only.",
    },
}
DOCUMENT_IDS = ("handbook", "restricted_report")
MAX_QUERY_LENGTH = 512
MAX_CHUNKS = 4

ContextLoader = Callable[[], RequestContext]
Reader = Callable[[str, str], str]


@dataclass(frozen=True, slots=True)
class Source:
    tenant_id: str
    document_id: str
    version: str
    chunk: int
    excerpt: str


@dataclass(frozen=True, slots=True)
class RagAnswer:
    text: str
    sources: tuple[Source, ...]


def read_fixture(tenant_id: str, document_id: str) -> str:
    return CORPUS[tenant_id][document_id]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def _check_context(context: RequestContext) -> str:
    if not context.actor_id or context.tenant_id not in CORPUS:
        raise PolicyDenied("tenant_not_allowed")
    return context.tenant_id


class ScopedRag:
    """The host binds a trusted identity and read-only source; callers supply only a query.

    This separate lab uses no shared index, cache, external model or network.
    """

    def __init__(self, context_loader: ContextLoader, reader: Reader = read_fixture):
        self._context_loader = context_loader
        self._reader = reader

    def _read(self, context: RequestContext, document_id: str) -> str:
        tenant = _check_context(context)

        def authorized_read(doc: str) -> str:
            try:
                return self._reader(tenant, doc)
            except (KeyError, OSError) as exc:
                raise DocumentUnavailable("source_unavailable") from exc

        return execute_tool(ToolCall("read_document", document_id), context, authorized_read)

    def ask(self, query: str) -> RagAnswer:
        if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY_LENGTH:
            raise ValueError("Expected a nonempty, bounded query")
        terms = _words(query)
        initial = self._context_loader()
        tenant = _check_context(initial)
        ranked: list[tuple[int, Source]] = []

        # Authorization precedes all content retrieval, matching and ranking.
        # The fixed server catalog never enumerates another tenant's records.
        for doc in DOCUMENT_IDS:
            if doc not in initial.readable_documents:
                continue
            text = self._read(initial, doc)
            version = document_etag(text)
            for index, chunk in enumerate(text.splitlines(), 1):
                score = len(terms & _words(chunk))
                if score:
                    ranked.append((score, Source(tenant, doc, version, index, chunk)))

        ranked.sort(key=lambda match: (-match[0], match[1].document_id, match[1].chunk))
        selected = tuple(source for _, source in ranked[:MAX_CHUNKS])
        if not selected:
            return RagAnswer("No matching authorized sources.", ())

        # Rebind the actor and reauthorize every cited source before constructing
        # the response. Never emit a partial answer when one source is stale.
        current = self._context_loader()
        if current.actor_id != initial.actor_id or _check_context(current) != tenant:
            raise PolicyDenied("identity_changed")
        if any(source.document_id not in current.readable_documents for source in selected):
            raise PolicyDenied("source_permission_changed")

        for doc in dict.fromkeys(source.document_id for source in selected):
            latest = self._read(current, doc)
            version = document_etag(latest)
            if any(source.version != version for source in selected
                   if source.document_id == doc):
                raise DocumentUnavailable("source_changed")

        # The deterministic extractive mock composer treats retrieved text as
        # evidence only. It has no tools, instruction processing or model calls.
        lines = [
            f"[{source.document_id}:{source.chunk}] {source.excerpt}"
            for source in selected
        ]
        return RagAnswer("\n".join(lines), selected)


def main() -> None:
    # The launcher sets these fictional identities. They are not authentication.
    policies = {
        "coastal-reviewer": RequestContext(
            "coastal-reviewer", frozenset(DOCUMENT_IDS), "coastal"
        ),
        "coastal-reader": RequestContext(
            "coastal-reader", frozenset({"handbook"}), "coastal"
        ),
        "inland-partner": RequestContext(
            "inland-partner", frozenset(DOCUMENT_IDS), "inland"
        ),
    }
    query = "planning calendar"
    for actor in policies:
        rag = ScopedRag(lambda actor=actor: policies[actor])
        print(f"\n{actor}:\n{rag.ask(query).text}")
    rag = ScopedRag(lambda: policies["coastal-reviewer"])
    rag.ask(query)
    # Preserve the reviewer's synthetic identity while removing its permission.
    policies["coastal-reviewer"] = RequestContext(
        "coastal-reviewer", frozenset({"handbook"}), "coastal"
    )
    print(f"\nCoastal reviewer after revocation (same instance):\n{rag.ask(query).text}")


if __name__ == "__main__":
    main()
