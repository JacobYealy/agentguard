"""Bounded, per-process memory for one-source answers in the authenticated lab."""
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
from time import monotonic

from agentguard.policy import RequestContext, ToolCall

TTL_SECONDS = 60
MAX_ENTRIES = 128
Scope = tuple[str, str, str, str]


def document_etag(text: str) -> str:
    return '"' + sha256(text.encode("utf-8")).hexdigest() + '"'


@dataclass(frozen=True, slots=True)
class SourceDocument:
    text: str
    etag: str | None


@dataclass(frozen=True, slots=True)
class DocumentAnswer:
    text: str
    revalidated: bool = False


@dataclass(frozen=True, slots=True)
class Entry:
    text: str
    etag: str
    expires_at: float


SourceReader = Callable[[RequestContext, ToolCall, str | None], SourceDocument | None]


class ScopedMemory:
    """Called only after fresh API authorization; the source still checks a grant."""

    def __init__(self, source: SourceReader, *, clock: Callable[[], float] = monotonic) -> None:
        self._source = source
        self._clock = clock
        self._lock = Lock()
        self._entries: OrderedDict[Scope, Entry] = OrderedDict()

    def __call__(self, context: RequestContext, call: ToolCall) -> DocumentAnswer:
        if context.tenant_id is None:
            raise ValueError("Scoped memory requires a verified tenant")
        scope = (context.actor_id, context.tenant_id, call.name, call.document_id)
        with self._lock:
            now = self._clock()
            # Bounded by MAX_ENTRIES; drop expired data as the cache is used.
            for key in list(self._entries):
                if self._entries[key].expires_at <= now:
                    del self._entries[key]
            previous = self._entries.get(scope)
            if previous is not None:
                self._entries.move_to_end(scope)

        # A cache hit is conditional, not a substitute for contacting the source.
        # The source must independently authorize and explicitly confirm the version.
        document = self._source(context, call, previous.etag if previous else None)
        if document is None:
            if previous is None:
                raise RuntimeError("Source returned not-modified without a candidate")
            return DocumentAnswer(previous.text, revalidated=True)

        with self._lock:
            self._entries.pop(scope, None)
            if document.etag is not None:
                self._entries[scope] = Entry(document.text, document.etag, self._clock() + TTL_SECONDS)
                if len(self._entries) > MAX_ENTRIES:
                    self._entries.popitem(last=False)
        return DocumentAnswer(document.text)
