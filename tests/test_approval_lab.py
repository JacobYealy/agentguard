from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
import unittest
from unittest.mock import patch

from agentguard.approval_lab import (
    Actor, ApprovalDenied, ApprovalLab, Attachment, Draft, main,
)


class TestApprovalLab(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.owner = Actor("owner", "coastal")
        self.reviewer = Actor("reviewer", "coastal", can_review=True)
        self.draft = Draft(
            ("ops@example.org",), "Status", "Synthetic draft.", (Attachment("a", "b"),)
        )
        self.lab = ApprovalLab(self.owner, clock=lambda: self.now)
        self.lab.stage(self.owner, self.draft)

    def approve_current(self):
        preview = self.lab.review(self.reviewer)
        self.lab.approve(
            self.reviewer, revision=preview.revision, fingerprint=preview.fingerprint
        )
        return preview

    def test_no_approval_never_writes(self):
        with self.assertRaisesRegex(ApprovalDenied, "^approval_required$"):
            self.lab.send(self.owner, revision=1)
        self.assertEqual(self.lab.outbox, ())

    def test_one_exact_write_then_replay_denied(self):
        preview = self.approve_current()
        self.lab.send(self.owner, revision=preview.revision)
        self.assertEqual(self.lab.outbox, (self.draft,))
        with self.assertRaisesRegex(ApprovalDenied, "^already_sent$"):
            self.lab.send(self.owner, revision=preview.revision)
        self.assertEqual(self.lab.outbox, (self.draft,))

    def test_edit_invalidates_review_and_approval_even_when_edited_back(self):
        original = self.approve_current()
        self.lab.stage(self.owner, replace(self.draft, body="New body"))
        self.lab.stage(self.owner, self.draft)
        current = self.lab.review(self.reviewer)
        self.assertEqual(original.fingerprint, current.fingerprint)
        self.assertNotEqual(original.revision, current.revision)
        with self.assertRaisesRegex(ApprovalDenied, "^review_outdated$"):
            self.lab.approve(
                self.reviewer, revision=original.revision, fingerprint=original.fingerprint
            )
        with self.assertRaisesRegex(ApprovalDenied, "^approval_required$"):
            self.lab.send(self.owner, revision=current.revision)
        current = self.approve_current()
        self.lab.send(self.owner, revision=current.revision)
        self.assertEqual(self.lab.outbox, (self.draft,))

    def test_recipient_subject_body_attachment_name_and_content_are_bound(self):
        original = self.lab.review(self.reviewer)
        for edit in (
            {"recipients": ("other@example.org",)},
            {"subject": "Different subject"},
            {"body": "Different body"},
            {"attachments": (Attachment("changed name", "b"),)},
            {"attachments": (Attachment("a", "changed content"),)},
        ):
            with self.subTest(edit=edit):
                self.lab.stage(self.owner, replace(self.draft, **edit))
                current = self.lab.review(self.reviewer)
                self.assertNotEqual(original.fingerprint, current.fingerprint)
                with self.assertRaisesRegex(ApprovalDenied, "^review_outdated$"):
                    self.lab.approve(
                        self.reviewer, revision=current.revision,
                        fingerprint=original.fingerprint,
                    )
        self.assertEqual(self.lab.outbox, ())

    def test_draft_copies_caller_owned_collections(self):
        recipients = ["one@example.org"]
        attachments = [Attachment("status.txt", "original")]
        draft = Draft(recipients, "S", "B", attachments)
        self.lab.stage(self.owner, draft)
        preview = self.approve_current()
        recipients[0] = "changed@example.org"
        attachments.clear()
        self.lab.send(self.owner, revision=preview.revision)
        self.assertEqual(self.lab.outbox[0].recipients, ("one@example.org",))
        self.assertEqual(self.lab.outbox[0].attachments, (Attachment("status.txt", "original"),))

    def test_unauthorized_reviewers_cannot_read_or_approve(self):
        preview = self.lab.review(self.reviewer)
        for actor in (
            self.owner,
            replace(self.owner, can_review=True),
            Actor("reader", "coastal"),
            Actor("reviewer", "inland", can_review=True),
        ):
            with self.subTest(actor=actor):
                with self.assertRaisesRegex(ApprovalDenied, "^review_not_allowed$"):
                    self.lab.review(actor)
                with self.assertRaisesRegex(ApprovalDenied, "^review_not_allowed$"):
                    self.lab.approve(
                        actor, revision=preview.revision, fingerprint=preview.fingerprint
                    )
        self.assertEqual(self.lab.outbox, ())

    def test_other_actors_cannot_stage_or_send(self):
        preview = self.approve_current()
        for actor in (self.reviewer, Actor("owner", "inland")):
            with self.subTest(actor=actor):
                with self.assertRaisesRegex(ApprovalDenied, "^not_draft_owner$"):
                    self.lab.stage(actor, self.draft)
                with self.assertRaisesRegex(ApprovalDenied, "^not_draft_owner$"):
                    self.lab.send(actor, revision=preview.revision)
        self.assertEqual(self.lab.outbox, ())

    def test_approval_expires_at_sixty_seconds(self):
        preview = self.approve_current()
        self.now = 60
        with self.assertRaisesRegex(ApprovalDenied, "^approval_expired$"):
            self.lab.send(self.owner, revision=preview.revision)
        self.assertEqual(self.lab.outbox, ())

    def test_send_cannot_substitute_a_revision(self):
        preview = self.approve_current()
        with self.assertRaisesRegex(ApprovalDenied, "^approval_mismatch$"):
            self.lab.send(self.owner, revision=preview.revision + 1)
        self.assertEqual(self.lab.outbox, ())

    def test_concurrent_attempts_enqueue_exactly_one(self):
        preview = self.approve_current()
        barrier = Barrier(2)

        def send():
            barrier.wait(timeout=5)
            try:
                self.lab.send(self.owner, revision=preview.revision)
            except ApprovalDenied as denied:
                return str(denied)
            return "sent"

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(lambda _: send(), range(2)), ["sent", "already_sent"])
        self.assertEqual(self.lab.outbox, (self.draft,))

    def test_cli_approve_decline_eof_and_edit(self):
        for flags, response, expected in (
            ([], "Approve", "Fake outbox has 1 message; no email was sent."),
            ([], "No", "Not approved; fake outbox is empty."),
            ([], EOFError(), "\nNot approved; fake outbox is empty."),
            (["--edit-after-approval"], "Approve", "Blocked (approval_required); fake outbox has 0 messages."),
        ):
            with self.subTest(flags=flags, response=response):
                input_kwargs = (
                    {"side_effect": response} if isinstance(response, EOFError)
                    else {"return_value": response}
                )
                with (
                    patch("sys.argv", ["agentguard.approval_lab", *flags]),
                    patch("builtins.input", **input_kwargs),
                    patch("builtins.print") as output,
                ):
                    self.assertEqual(main(), 0)
                    output.assert_any_call(expected)
