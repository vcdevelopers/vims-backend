"""
An admin resending a staff set-password link can copy someone else openly.

Kishor Barua said his link never arrived and his manager asked to be copied on
the resend. cc rather than bcc: the recipient can see who else is on it, which
is the point of a handover.
"""
import pytest
from django.core import mail

from apps.users.models import User
from apps.users.services import send_password_reset_for_user


@pytest.fixture
def target(db):
    return User.objects.create_user(
        email="kishor.barua@example.com", password="x", first_name="Kishor", last_name="Barua",
    )


@pytest.fixture
def admin(db):
    return User.objects.create_user(email="admin@example.com", password="x")


class TestPasswordResetCc:
    def test_cc_lands_on_the_message(self, target, admin):
        mail.outbox = []
        result = send_password_reset_for_user(
            target_user=target, requested_by=admin, cc=["manager@example.com"],
        )
        assert len(mail.outbox) == 1
        msg = mail.outbox[0]
        assert msg.to == [target.email]
        assert msg.cc == ["manager@example.com"]
        assert result["cc"] == ["manager@example.com"]

    def test_no_cc_still_works(self, target, admin):
        mail.outbox = []
        send_password_reset_for_user(target_user=target, requested_by=admin)
        assert len(mail.outbox) == 1
        assert not mail.outbox[0].cc

    def test_the_recipient_is_never_cced_to_themselves(self, target, admin):
        mail.outbox = []
        send_password_reset_for_user(
            target_user=target, requested_by=admin,
            cc=[target.email.upper(), "manager@example.com"],
        )
        assert mail.outbox[0].cc == ["manager@example.com"]

    def test_blank_entries_are_dropped(self, target, admin):
        mail.outbox = []
        send_password_reset_for_user(
            target_user=target, requested_by=admin, cc=["", "  ", None, " m@x.com "],
        )
        assert mail.outbox[0].cc == ["m@x.com"]

    def test_the_link_still_reaches_the_user(self, target, admin):
        """The whole point: the set-password URL must be in the body."""
        mail.outbox = []
        send_password_reset_for_user(target_user=target, requested_by=admin, cc=["m@x.com"])
        body = mail.outbox[0].body
        assert "/password-reset/" in body
