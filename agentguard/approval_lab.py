"""One-shot, offline demonstration of approval before a write tool runs."""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
from hmac import compare_digest
import json
from threading import Lock
from time import monotonic
from typing import Callable


@dataclass(frozen=True, slots=True)
class Actor:
    """Trusted caller context supplied by the demo, never by a model proposal."""

    account: str
    tenant: str
    can_review: bool = False


@dataclass(frozen=True, slots=True)
class Attachment:
    name: str
    text: str

    def __post_init__(self) -> None:
        if type(self.name) is not str or type(self.text) is not str:
            raise TypeError("attachment name and content must be text")


@dataclass(frozen=True, slots=True)
class Draft:
    recipients: tuple[str, ...]
    subject: str
    body: str
    attachments: tuple[Attachment, ...] = ()

    def __post_init__(self) -> None:
        # Copy collections so caller-owned input cannot change a reviewed draft.
        object.__setattr__(self, "recipients", tuple(self.recipients))
        object.__setattr__(self, "attachments", tuple(self.attachments))
        if any(type(value) is not str for value in (
            *self.recipients, self.subject, self.body,
        )) or any(type(item) is not Attachment for item in self.attachments):
            raise TypeError("draft requires text and immutable attachments")

    def canonical_bytes(self) -> bytes:
        return json.dumps(
            asdict(self), sort_keys=True, ensure_ascii=True, separators=(",", ":")
        ).encode("ascii")


@dataclass(frozen=True, slots=True)
class Preview:
    revision: int
    fingerprint: str
    draft: Draft


@dataclass(frozen=True, slots=True)
class _Approval:
    revision: int
    fingerprint: str
    expires_at: float


class ApprovalDenied(Exception):
    """A fixed, content-free rejection reason."""


class ApprovalLab:
    """A single-draft, single-send workflow with a process-local fake outbox."""

    def __init__(
        self, requester: Actor, *, clock: Callable[[], float] = monotonic
    ) -> None:
        self._requester = requester
        self._clock = clock
        self._lock = Lock()
        self._preview: Preview | None = None
        self._approval: _Approval | None = None
        self._outbox: tuple[Draft, ...] = ()

    @property
    def outbox(self) -> tuple[Draft, ...]:
        with self._lock:
            return self._outbox

    def stage(self, actor: Actor, draft: Draft) -> None:
        with self._lock:
            self._require_owner(actor)
            if self._outbox:
                raise ApprovalDenied("already_sent")
            revision = 1 if self._preview is None else self._preview.revision + 1
            self._preview = Preview(revision, self._fingerprint(draft), draft)
            self._approval = None

    def review(self, actor: Actor) -> Preview:
        with self._lock:
            self._require_reviewer(actor)
            if self._preview is None or self._outbox:
                raise ApprovalDenied("no_pending_draft")
            return self._preview

    def approve(self, actor: Actor, *, revision: int, fingerprint: str) -> None:
        with self._lock:
            self._require_reviewer(actor)
            if self._preview is None or self._outbox:
                raise ApprovalDenied("no_pending_draft")
            if not fingerprint.isascii() or (
                revision != self._preview.revision
                or not compare_digest(fingerprint, self._preview.fingerprint)
            ):
                raise ApprovalDenied("review_outdated")
            self._approval = _Approval(revision, fingerprint, self._clock() + 60)

    def send(self, actor: Actor, *, revision: int) -> None:
        """Accept a reference only. No caller-supplied draft reaches the outbox."""
        with self._lock:
            self._require_owner(actor)
            if self._outbox:
                raise ApprovalDenied("already_sent")
            if self._approval is None or self._preview is None:
                raise ApprovalDenied("approval_required")
            if self._clock() >= self._approval.expires_at:
                self._approval = None
                raise ApprovalDenied("approval_expired")
            if not (
                revision == self._approval.revision == self._preview.revision
                and compare_digest(
                    self._approval.fingerprint, self._fingerprint(self._preview.draft)
                )
            ):
                raise ApprovalDenied("approval_mismatch")
            self._outbox = (self._preview.draft,)
            self._approval = None

    def _require_owner(self, actor: Actor) -> None:
        if (actor.tenant, actor.account) != (
            self._requester.tenant, self._requester.account
        ):
            raise ApprovalDenied("not_draft_owner")

    def _require_reviewer(self, actor: Actor) -> None:
        if (
            not actor.can_review
            or actor.tenant != self._requester.tenant
            or actor.account == self._requester.account
        ):
            raise ApprovalDenied("review_not_allowed")

    @staticmethod
    def _fingerprint(draft: Draft) -> str:
        return sha256(draft.canonical_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edit-after-approval", action="store_true")
    options = parser.parse_args()
    requester = Actor("demo-agent-owner", "demo")
    reviewer = Actor("demo-human-reviewer", "demo", can_review=True)
    lab = ApprovalLab(requester)
    draft = Draft(
        ("team@example.org",),
        "Synthetic status update",
        "The practice report is ready to review.",
        (Attachment("status.txt", "Demo only."),),
    )
    lab.stage(requester, draft)
    preview = lab.review(reviewer)
    print(json.dumps(asdict(preview.draft), indent=2))
    print(f"Revision {preview.revision}; SHA-256 {preview.fingerprint}")
    try:
        response = input("Type Approve to approve this exact draft for 60 seconds: ")
    except (EOFError, KeyboardInterrupt):
        print("\nNot approved; fake outbox is empty.")
        return 0
    if response != "Approve":
        print("Not approved; fake outbox is empty.")
        return 0
    lab.approve(reviewer, revision=preview.revision, fingerprint=preview.fingerprint)
    if options.edit_after_approval:
        lab.stage(requester, Draft(draft.recipients, draft.subject, "Unreviewed edit."))
    try:
        lab.send(requester, revision=preview.revision)
    except ApprovalDenied as error:
        print(f"Blocked ({error}); fake outbox has {len(lab.outbox)} messages.")
        return 0 if options.edit_after_approval and not lab.outbox else 1
    print(f"Fake outbox has {len(lab.outbox)} message; no email was sent.")
    return 1 if options.edit_after_approval else 0


if __name__ == "__main__":
    raise SystemExit(main())
