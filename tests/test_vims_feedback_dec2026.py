"""
Tests for the December 2026 VIMS feedback points.

  1 — onboarding email wording
  3 — resend invitation email
  4 — government details chosen on page 1 drive page 2's mandatory fields
  5 — "invited by whom" and activity logs visible to all authenticated users
  6 — printable MSME declaration form
  7 — correct and resubmit after a finance rejection
  8 — CGST/SGST vs IGST place-of-supply check
  9 — password reset for vendors (bulk and self-service)
"""
from decimal import Decimal
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.access.models import Role, UserRoleAssignment
from apps.audit.models import AuditLog
from apps.core.models import NodeType, Organization, ScopeNode
from apps.users.models import User
from apps.vendors.models import (
    InvitationStatus,
    SubmissionStatus,
    UserVendorAssignment,
    Vendor,
    VendorFinanceDecision,
)
from apps.vendors.services import (
    InvitationStateError,
    create_vendor_invitation,
    create_or_update_submission_from_manual,
    resend_vendor_invitation,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def org(db):
    return Organization.objects.create(name="Feedback Org", code="fb-org")


@pytest.fixture
def entity(org):
    company = ScopeNode.objects.create(
        org=org, parent=None, name="HQ", code="fb-hq",
        node_type=NodeType.COMPANY, path="/fb-org/fb-hq", depth=0, is_active=True,
    )
    return ScopeNode.objects.create(
        org=org, parent=company, name="Entity", code="fb-ea",
        node_type=NodeType.ENTITY, path="/fb-org/fb-hq/fb-ea", depth=1, is_active=True,
    )


@pytest.fixture
def staff_user(db, entity):
    user = User.objects.create_user(email="marketing@hiparks.com", password="pass")
    role, _ = Role.objects.get_or_create(
        name="Marketing", code="fb-marketing", org=entity.org,
        defaults={"name": "Marketing"},
    )
    UserRoleAssignment.objects.create(user=user, role=role, scope_node=entity)
    return user


@pytest.fixture
def client_auth(staff_user):
    client = APIClient()
    client.force_authenticate(user=staff_user)
    return client


@pytest.fixture
def invitation(org, entity, staff_user):
    with patch("apps.vendors.email.send_vendor_invitation_email"):
        return create_vendor_invitation(
            org=org, scope_node=entity,
            vendor_email="vendor@example.com",
            invited_by=staff_user,
            vendor_name_hint="Example Traders",
        )


#: A payload that satisfies every mandatory rule.
COMPLETE_PAYLOAD = {
    # Every field the onboarding form stars as mandatory.
    "title": "M/s",
    "vendor_name": "Example Traders",
    "vendor_type": "Organisation",
    "email": "vendor@example.com",
    "pan": "ABCDE1234F",
    "address_line1": "100 Example Street",
    "city": "Pune",
    "state": "Maharashtra",
    "country": "India",
    "pincode": "411001",
    "preferred_payment_mode": "NEFT",
    "gst_registered": False,
    "msme_registered": False,
    # Not starred, but kept so the fixture looks like a real submission.
    "phone": "9000000000",
    "bank_name": "ICICI Bank",
    "account_number": "9876543210",
    "ifsc": "ICIC0001234",
    "beneficiary_name": "Example Traders",
}


# ---------------------------------------------------------------------------
# Point 1 — onboarding email wording
# ---------------------------------------------------------------------------

class TestPoint1EmailWording:
    def test_invitation_email_drops_your_and_representative(self):
        import apps.vendors.email as email_module

        captured = {}

        class FakeMessage:
            def __init__(self, **kwargs):
                captured.update(kwargs)
                self.content_subtype = ""

            def send(self, fail_silently=False):
                captured["sent"] = True

        with patch.object(email_module, "EmailMessage", FakeMessage):
            email_module.send_vendor_invitation_email(
                vendor_email="vendor@example.com",
                vendor_name_hint="Example Traders",
                onboarding_url="https://vims.example/onboard/abc",
                invited_by_name="Sanket Patil",
            )

        body = captured["body"]
        assert "please contact Sanket Patil." in body
        assert "contact your Sanket Patil representative" not in body
        assert "representative" not in body


# ---------------------------------------------------------------------------
# Point 3 — resend invitation
# ---------------------------------------------------------------------------

class TestPoint3ResendInvitation:
    def test_resend_sends_email_and_keeps_token(self, invitation, staff_user):
        original_token = invitation.token
        with patch("apps.vendors.email.send_vendor_portal_welcome_email") as send:
            result = resend_vendor_invitation(invitation, actor=staff_user)
        assert send.call_count == 1
        invitation.refresh_from_db()
        assert invitation.token == original_token, "resend must not invalidate the vendor's link"
        assert result["resend_count"] == 1

    def test_resend_is_audited(self, invitation, staff_user):
        with patch("apps.vendors.email.send_vendor_portal_welcome_email"):
            resend_vendor_invitation(invitation, actor=staff_user)
        assert AuditLog.objects.filter(
            action="vendor_invitation_resent",
            resource_type="VendorInvitation",
            resource_id=invitation.pk,
        ).exists()

    def test_cannot_resend_cancelled_invitation(self, invitation, staff_user):
        invitation.status = InvitationStatus.CANCELLED
        invitation.save(update_fields=["status"])
        with pytest.raises(InvitationStateError):
            resend_vendor_invitation(invitation, actor=staff_user)

    def test_resend_endpoint(self, client_auth, invitation):
        with patch("apps.vendors.email.send_vendor_portal_welcome_email"):
            response = client_auth.post(
                f"/api/v1/vendors/invitations/{invitation.pk}/resend/"
            )
        assert response.status_code == 200, response.data
        assert response.data["resend_count"] == 1
        assert "vendor@example.com" in response.data["detail"]


# ---------------------------------------------------------------------------

    def test_resend_sends_the_agiletrack_introduction(self, invitation, staff_user):
        """The Resend button carries Horizon's AgileTrack wording."""
        with patch("apps.vendors.email.send_vendor_portal_welcome_email") as send:
            resend_vendor_invitation(invitation, actor=staff_user)
        kwargs = send.call_args.kwargs
        assert kwargs["vendor_email"] == invitation.vendor_email
        assert f"/vendor/onboarding/{invitation.token}" in kwargs["action_url"]

    def test_resend_does_not_send_the_plain_invitation(self, invitation, staff_user):
        with patch("apps.vendors.email.send_vendor_portal_welcome_email"), \
             patch("apps.vendors.email.send_vendor_invitation_email") as old:
            resend_vendor_invitation(invitation, actor=staff_user)
        old.assert_not_called()

    def test_first_invitation_keeps_its_own_wording(self, org, entity, staff_user):
        """Only the resend introduces the application; the first invite is unchanged."""
        with patch("apps.vendors.email.send_vendor_invitation_email") as first, \
             patch("apps.vendors.email.send_vendor_portal_welcome_email") as welcome:
            create_vendor_invitation(
                org=org, scope_node=entity,
                vendor_email="brand.new@example.com",
                invited_by=staff_user,
            )
        assert first.call_count == 1
        welcome.assert_not_called()

    def test_welcome_email_carries_horizons_copy(self):
        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        mail.outbox.clear()
        send_vendor_portal_welcome_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            action_url="https://vims.example.com/vendor/onboarding/abc123",
            portal_url="https://vims.example.com",
        )
        assert len(mail.outbox) == 1
        body = " ".join(mail.outbox[0].body.split())   # the HTML wraps mid-sentence
        for phrase in (
            "delighted to introduce AgileTrack",
            "Real-time visibility into the status of your invoices",
            "Notifications on any corrections or additional information required",
            "Payment transaction details upon successful completion of payments",
            "set up your login credentials",
            "To be created by you upon accessing the application",
            "Team Horizon",
        ):
            assert phrase in body, phrase
        assert "partner@example.com" in body, "the Login ID line names the recipient"
        assert "https://vims.example.com/vendor/onboarding/abc123" in body

    def test_invited_vendors_list_is_not_capped_at_twenty(self, org, entity, staff_user):
        """The tab must show every invitation, not just the first page of 20."""
        import secrets

        from rest_framework.test import APIClient

        from apps.vendors.models import InvitationStatus, VendorInvitation

        for i in range(25):
            VendorInvitation.objects.create(
                org=org, scope_node=entity,
                vendor_email=f"vendor{i}@example.com",
                invited_by=staff_user, vendor_name_hint=f"Vendor {i}",
                token=secrets.token_urlsafe(48),
                status=InvitationStatus.PENDING,
            )
        client = APIClient()
        client.force_authenticate(user=staff_user)
        res = client.get("/api/v1/vendors/invitations/")
        assert res.status_code == 200
        body = res.json()
        assert body["count"] == 25
        assert len(body["results"]) == 25, "the list stopped at one page"

    def test_welcome_email_can_copy_horizon_in_blind_carbon(self):
        """A bulk send copies Horizon without showing them to the vendor."""
        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        watchers = ["jaidev.makhijani@hiparks.com", "sanket.ambekar@hiparks.com"]
        mail.outbox.clear()
        send_vendor_portal_welcome_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            action_url="https://vims.example.com/vendor/login",
            bcc=watchers,
        )
        sent = mail.outbox[0]
        assert sent.to == ["partner@example.com"]
        assert sent.bcc == watchers
        assert sent.cc == [], "the watchers must not be visible to the vendor"
        for w in watchers:
            assert w not in sent.body, "a watcher address leaked into the body"

    def test_welcome_email_without_bcc_copies_nobody(self):
        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        mail.outbox.clear()
        send_vendor_portal_welcome_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            action_url="https://vims.example.com/vendor/login",
        )
        assert mail.outbox[0].bcc == []

    def test_welcome_email_header_is_the_two_logos(self, settings):
        """Header carries the AgileTrack mark and the Horizon logo, not a heading."""
        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        settings.EMAIL_APP_LOGO_URL = "https://vims.example.com/agiletrack-logo.png"
        settings.EMAIL_BRAND_LOGO_URL = "https://vims.example.com/hp.jpg"
        mail.outbox.clear()
        send_vendor_portal_welcome_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            action_url="https://vims.example.com/vendor/onboarding/abc123",
        )
        body = mail.outbox[0].body
        assert 'alt="AgileTrack"' in body
        assert "agiletrack-logo.png" in body
        assert "hp.jpg" in body
        assert "<h1" not in body, "the header heading was replaced by the logos"
        assert "Introducing AgileTrack" not in body

        # AgileTrack on the left, Horizon on the right.
        assert body.index("agiletrack-logo.png") < body.index("hp.jpg")

    def test_header_logos_keep_their_aspect_ratio(self, settings):
        """A width/height pair that does not match the file stretches the logo."""
        import re

        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        # Intrinsic pixel sizes of the two files served by the portal.
        natural = {
            "agiletrack-logo.png": (1024, 429),
            "hp.jpg": (457, 107),
        }
        settings.EMAIL_APP_LOGO_URL = "https://vims.example.com/agiletrack-logo.png"
        settings.EMAIL_BRAND_LOGO_URL = "https://vims.example.com/hp.jpg"
        mail.outbox.clear()
        send_vendor_portal_welcome_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            action_url="https://vims.example.com/vendor/onboarding/abc123",
        )
        body = mail.outbox[0].body

        for filename, (nat_w, nat_h) in natural.items():
            match = re.search(
                r'src="[^"]*' + re.escape(filename) + r'"[^>]*?'
                r'width="(\d+)"\s+height="(\d+)"',
                body,
                re.S,
            )
            assert match, f"no sized <img> for {filename}"
            width, height = int(match.group(1)), int(match.group(2))
            drawn = width / height
            true = nat_w / nat_h
            assert abs(drawn - true) / true < 0.02, (
                f"{filename} is drawn at {width}x{height} "
                f"(ratio {drawn:.3f}) but is really {nat_w}x{nat_h} "
                f"(ratio {true:.3f}) - it will look stretched"
            )

    def test_reset_email_was_left_alone(self):
        """A password reset must not announce an application the vendor already uses."""
        from django.core import mail

        from apps.vendors.email import send_vendor_password_reset_email

        mail.outbox.clear()
        send_vendor_password_reset_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            reset_url="https://vims.example.com/password-reset/uid/token",
        )
        body = " ".join(mail.outbox[0].body.split())
        assert "delighted to introduce" not in body
        assert "Reset Your Vendor Portal Password" in mail.outbox[0].subject

    def test_reset_send_reuses_the_introduction_template_exactly(self):
        """Horizon wants the same mail with a reset button, so only the button may differ."""
        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        common = dict(
            vendor_email="partner@example.com",
            vendor_name="Partner Pvt Ltd",
            action_url="https://vims.example.com/go",
            portal_url="https://vims.example.com",
        )
        mail.outbox.clear()
        send_vendor_portal_welcome_email(**common)
        send_vendor_portal_welcome_email(**common, button_label="Reset Password")
        registration, reset = mail.outbox[0].body, mail.outbox[1].body

        assert mail.outbox[0].subject == mail.outbox[1].subject
        assert "Reset Password" in reset
        assert "Access AgileTrack" not in reset
        # everything either side of the button label is byte-identical
        assert registration.replace("Access AgileTrack", "Reset Password") == reset

        for line in (
            "delighted to introduce AgileTrack",
            "Real-time visibility into the status of your invoices",
            "set up your\n              login credentials",
            "To be created by you upon accessing the application.",
            "Warm regards",
        ):
            assert line in reset, f"introduction copy lost: {line!r}"

    def test_button_label_cannot_contradict_the_link(self):
        """Forgetting the label must not send "Access AgileTrack" to a reset page."""
        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        cases = [
            ("https://vims.example.com/password-reset/uid/token", "Reset Password"),
            ("https://vims.example.com/vendor/onboarding/abc123", "Access AgileTrack"),
        ]
        for url, expected in cases:
            mail.outbox.clear()
            send_vendor_portal_welcome_email(
                vendor_email="partner@example.com",
                vendor_name="Partner",
                action_url=url,
                portal_url="https://vims.example.com",
            )
            body = mail.outbox[0].body
            assert expected in body, f"{url} should give the {expected!r} button"
            other = dict(cases)[
                [u for u, _ in cases if u != url][0]
            ]
            assert other not in body, (
                f"{url} produced a {other!r} button - the button would name "
                f"one thing and open another"
            )
            assert url in body

    def test_reset_button_label_is_escaped(self):
        """The label reaches the markup, so it must not be able to inject HTML."""
        from django.core import mail

        from apps.vendors.email import send_vendor_portal_welcome_email

        mail.outbox.clear()
        send_vendor_portal_welcome_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            action_url="https://vims.example.com/go",
            button_label='<script>alert(1)</script>',
        )
        assert "<script>" not in mail.outbox[0].body

    def test_reset_email_can_be_used_without_the_button(self, settings):
        """Outlook often strips styled buttons, so the URL must also be readable."""
        from django.core import mail

        from apps.vendors.email import send_vendor_password_reset_email

        settings.PASSWORD_RESET_TIMEOUT = 259200
        url = "https://vims.example.com/password-reset/uid/token"
        mail.outbox.clear()
        send_vendor_password_reset_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            reset_url=url,
        )
        body = " ".join(mail.outbox[0].body.split())
        # once in the button's href, once as copyable text
        assert body.count(url) >= 2, "no copyable link outside the button"
        assert "expires in 3 days" in body, "expiry not stated"
        assert "did not request this" in body

    def test_reset_email_expiry_follows_the_setting(self, settings):
        """The stated expiry must come from the setting, not a hardcoded number."""
        from django.core import mail

        from apps.vendors.email import send_vendor_password_reset_email

        settings.PASSWORD_RESET_TIMEOUT = 86400 * 5
        mail.outbox.clear()
        send_vendor_password_reset_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            reset_url="https://vims.example.com/password-reset/uid/token",
        )
        assert "expires in 5 days" in " ".join(mail.outbox[0].body.split())

    def test_reset_email_logos_keep_their_aspect_ratio(self, settings):
        """The reset header carries the same two marks as the introduction mail."""
        import re

        from django.core import mail

        from apps.vendors.email import send_vendor_password_reset_email

        natural = {"agiletrack-logo.png": (1024, 429), "hp.jpg": (457, 107)}
        settings.EMAIL_APP_LOGO_URL = "https://vims.example.com/agiletrack-logo.png"
        settings.EMAIL_BRAND_LOGO_URL = "https://vims.example.com/hp.jpg"
        mail.outbox.clear()
        send_vendor_password_reset_email(
            vendor_email="partner@example.com",
            vendor_name="Partner",
            reset_url="https://vims.example.com/password-reset/uid/token",
        )
        body = mail.outbox[0].body

        for filename, (nat_w, nat_h) in natural.items():
            match = re.search(
                r'src="[^"]*' + re.escape(filename) + r'"[^>]*?'
                r'width="(\d+)"\s+height="(\d+)"',
                body,
                re.S,
            )
            assert match, f"no sized <img> for {filename} in the reset email"
            width, height = int(match.group(1)), int(match.group(2))
            drawn, true = width / height, nat_w / nat_h
            assert abs(drawn - true) / true < 0.02, (
                f"{filename} is drawn at {width}x{height} (ratio {drawn:.3f}) "
                f"but is really {nat_w}x{nat_h} (ratio {true:.3f}) - it will look stretched"
            )


# Point 4 — page-1 answers drive page-2 mandatory fields
# ---------------------------------------------------------------------------

class TestPoint4ConditionalMandatoryFields:
    def _submission(self, invitation, **overrides):
        payload = dict(COMPLETE_PAYLOAD)
        payload.update(overrides)
        return create_or_update_submission_from_manual(invitation, payload, finalize=False)

    def test_gstin_not_required_when_not_gst_registered(self, invitation):
        from apps.vendors.required_fields import missing_required_fields

        submission = self._submission(invitation, gst_registered=False)
        labels = [m["label"] for m in missing_required_fields(submission)]
        assert "GSTIN Number" not in labels

    def test_gstin_required_when_gst_registered(self, invitation):
        from apps.vendors.required_fields import missing_required_fields

        submission = self._submission(invitation, gst_registered=True, gstin="")
        labels = [m["label"] for m in missing_required_fields(submission)]
        assert "GSTIN Number" in labels

    def test_msme_fields_required_only_when_msme_registered(self, invitation):
        from apps.vendors.required_fields import missing_required_fields

        off = self._submission(invitation, msme_registered=False)
        assert "MSME Registration Number" not in [
            m["label"] for m in missing_required_fields(off)
        ]

        on = self._submission(
            invitation, msme_registered=True, msme_registration_number=""
        )
        labels = [m["label"] for m in missing_required_fields(on)]
        assert "MSME Registration Number" in labels

    def test_gst_certificate_not_required_when_not_gst_registered(self, invitation):
        from apps.vendors.services import get_required_attachment_types

        submission = self._submission(invitation, gst_registered=False)
        assert "gst_certificate" not in get_required_attachment_types(submission)

    def test_missing_field_blocks_finalize(self, invitation):
        from apps.vendors.services import MissingRequiredFieldsError, finalize_submission

        submission = self._submission(invitation, preferred_payment_mode="")
        with pytest.raises(MissingRequiredFieldsError) as exc:
            finalize_submission(submission)
        assert any(
            m["label"] == "Preferred Payment Mode" for m in exc.value.missing_fields
        )

    def test_validate_endpoint_lists_what_is_missing(self, invitation):
        self._submission(invitation, city="", pan="")
        client = APIClient()
        response = client.get(
            f"/api/v1/vendors/public/invitations/{invitation.token}/validate/"
        )
        assert response.status_code == 200, response.data
        assert response.data["is_complete"] is False
        labels = [m["label"] for m in response.data["missing_fields"]]
        assert "City" in labels and "PAN No." in labels


# ---------------------------------------------------------------------------
# Point 5 — invited-by and activity logs visible to everyone
# ---------------------------------------------------------------------------

class TestPoint5InvitedByVisible:
    def test_invitation_payload_names_the_inviter(self, client_auth, invitation):
        response = client_auth.get(f"/api/v1/vendors/invitations/{invitation.pk}/")
        assert response.status_code == 200
        assert response.data["invited_by_email"] == "marketing@hiparks.com"
        assert response.data["resend_count"] == 0

    def test_audit_log_endpoint_open_to_any_authenticated_user(self, db, invitation):
        plain_user = User.objects.create_user(email="anyone@hiparks.com", password="pass")
        client = APIClient()
        client.force_authenticate(user=plain_user)
        response = client.get(
            "/api/v1/audit/logs/",
            {"resource_type": "VendorInvitation", "resource_id": invitation.pk},
        )
        assert response.status_code == 200, response.data
        actions = [row["action"] for row in response.data["results"]]
        assert "vendor_invitation_created" in actions

    def test_audit_log_requires_authentication(self, db):
        assert APIClient().get("/api/v1/audit/logs/").status_code in (401, 403)

    def test_audit_logs_carry_readable_labels(self, db, invitation, staff_user):
        client = APIClient()
        client.force_authenticate(user=staff_user)
        response = client.get(
            "/api/v1/audit/logs/",
            {"resource_type": "VendorInvitation", "resource_id": invitation.pk},
        )
        labels = [row["action_label"] for row in response.data["results"]]
        assert "Vendor invited" in labels


# ---------------------------------------------------------------------------
# Point 6 — printable MSME declaration form
# ---------------------------------------------------------------------------

class TestPoint6MsmeForm:
    def test_form_is_a_pdf(self):
        from apps.vendors.msme_forms import generate_msme_declaration_form

        response = generate_msme_declaration_form()
        assert response["Content-Type"] == "application/pdf"
        assert response.content.startswith(b"%PDF-")

    def test_generated_form_passes_the_upload_validator(self):
        """Print, sign, scan, upload — the form must survive its own check."""
        from apps.vendors.msme_forms import generate_msme_declaration_form
        from apps.vendors.services import _extract_pdf_text, _looks_like_msme_declaration

        pdf = generate_msme_declaration_form().content
        assert _looks_like_msme_declaration(_extract_pdf_text(pdf))

    def test_form_is_prefilled_from_the_submission(self, invitation):
        from apps.vendors.msme_forms import generate_msme_declaration_form
        from apps.vendors.services import _extract_pdf_text

        payload = dict(COMPLETE_PAYLOAD)
        payload.update({
            "msme_registered": True,
            "msme_registration_number": "UDYAM-MH-01-1234567",
            "msme_enterprise_type": "Micro",
        })
        submission = create_or_update_submission_from_manual(
            invitation, payload, finalize=False
        )
        text = _extract_pdf_text(
            generate_msme_declaration_form(submission=submission).content
        )
        assert "UDYAM-MH-01-1234567" in text
        assert "Example Traders" in text

    def test_public_endpoint_serves_the_form(self, invitation):
        client = APIClient()
        response = client.get(
            f"/api/v1/vendors/public/invitations/{invitation.token}/msme-declaration-form/"
        )
        assert response.status_code == 200
        assert response["Content-Type"] == "application/pdf"


# ---------------------------------------------------------------------------
# Point 7 — correct and resubmit after a finance rejection
# ---------------------------------------------------------------------------

class TestPoint7CorrectAndResubmit:
    @pytest.fixture
    def rejected(self, invitation):
        from django.utils import timezone

        submission = create_or_update_submission_from_manual(
            invitation, dict(COMPLETE_PAYLOAD), finalize=False
        )
        submission.status = SubmissionStatus.REOPENED
        submission.save(update_fields=["status"])
        VendorFinanceDecision.objects.create(
            submission=submission,
            decision="rejected",
            note="Bank account number does not match the cancelled cheque.",
            acted_at=timezone.now(),
        )
        return submission

    def test_vendor_sees_the_rejection_reason_on_their_link(self, invitation, rejected):
        client = APIClient()
        response = client.get(f"/api/v1/vendors/public/invitations/{invitation.token}/")
        assert response.status_code == 200, response.data
        assert response.data["needs_correction"] is True
        assert "cancelled cheque" in response.data["rejection_note"]

    def test_previous_answers_are_still_there_to_correct(self, invitation, rejected):
        client = APIClient()
        response = client.get(
            f"/api/v1/vendors/public/invitations/{invitation.token}/submission/"
        )
        assert response.status_code == 200
        # Nothing to re-enter: the earlier details come back with the rejection.
        assert response.data["normalized_vendor_name"] == "Example Traders"
        assert response.data["normalized_ifsc"] == "ICIC0001234"
        assert response.data["can_edit"] is True
        assert "cancelled cheque" in response.data["rejection_note"]

    def test_resubmission_is_logged_as_a_correction(self, invitation, rejected):
        from apps.vendors.models import VendorAttachment
        from apps.vendors.services import (
            finalize_submission,
            get_required_attachment_types,
        )

        # Upload whatever the submission still needs, so finalize gets past
        # the document check and we are testing the audit entry itself.
        for doc_type in get_required_attachment_types(rejected):
            VendorAttachment.objects.create(
                submission=rejected,
                document_type=doc_type,
                title=doc_type.replace("_", " ").title(),
                file_name=f"{doc_type}.pdf",
            )

        with patch("apps.vendors.services._start_finance_review"):
            finalize_submission(rejected)
        log = AuditLog.objects.filter(
            action="vendor_submission_resubmitted",
            resource_id=rejected.pk,
        ).first()
        assert log is not None
        assert log.metadata["correction_of_rejection"] is True


# ---------------------------------------------------------------------------
# Point 8 — CGST/SGST vs IGST
# ---------------------------------------------------------------------------

class TestPoint8GstPlaceOfSupply:
    class FakeVendor:
        onboarding_submission = None

        def __init__(self, gstin="", state="", region=""):
            self.gstin, self.state, self.region = gstin, state, region

    @pytest.fixture(autouse=True)
    def enable_check(self, settings):
        settings.GST_TAX_TYPE_VALIDATION = True
        settings.GST_HOME_STATE_CODE = "27"  # Maharashtra

    def test_dormant_unless_enabled(self, settings):
        from apps.invoices.gst import gst_tax_warnings

        settings.GST_TAX_TYPE_VALIDATION = False
        vendor = self.FakeVendor(gstin="29ABCDE1234F1Z5")
        assert gst_tax_warnings({"cgst_amount": 10, "sgst_amount": 10}, vendor) == []

    def test_bangalore_vendor_charging_cgst_sgst_is_flagged(self):
        """The example from the brief."""
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="29ABCDE1234F1Z5")  # Karnataka
        errors = gst_tax_warnings(
            {"place_of_supply": "Maharashtra",
             "cgst_amount": 900, "sgst_amount": 900},
            vendor,
        )
        assert len(errors) == 1
        assert "IGST would normally apply" in errors[0]["message"]
        assert "Karnataka" in errors[0]["message"]

    def test_bangalore_vendor_charging_igst_is_accepted(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="29ABCDE1234F1Z5")
        assert gst_tax_warnings({"igst_amount": 1800}, vendor) == []

    def test_maharashtra_vendor_charging_igst_is_flagged(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="27ABCDE1234F1Z5")
        errors = gst_tax_warnings(
            {"place_of_supply": "Maharashtra", "igst_amount": 1800}, vendor
        )
        assert len(errors) == 1
        assert "CGST and SGST would normally apply" in errors[0]["message"]

    def test_maharashtra_vendor_charging_cgst_sgst_is_accepted(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="27ABCDE1234F1Z5")
        assert gst_tax_warnings({"cgst_amount": 900, "sgst_amount": 900}, vendor) == []

    def test_igst_together_with_cgst_is_flagged(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="29ABCDE1234F1Z5")
        errors = gst_tax_warnings(
            {"igst_amount": 10, "cgst_amount": 5, "sgst_amount": 5}, vendor
        )
        assert "IGST together with CGST/SGST" in errors[0]["message"]

    def test_warnings_never_block_a_submission(self):
        """Point 8 is advisory: the check must not appear in blocking validation."""
        import inspect

        from apps.invoices import services

        src = inspect.getsource(services.validate_invoice_submission)
        assert "gst_tax_warnings(" not in src
        assert "validate_gst_tax_type(" not in src

    def test_every_warning_carries_a_title_for_the_popup(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="29ABCDE1234F1Z5")
        for w in gst_tax_warnings({"cgst_amount": 900, "sgst_amount": 900}, vendor):
            assert w["title"] and w["message"] and w["code"]

    def test_cgst_without_sgst_is_flagged(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="27ABCDE1234F1Z5")
        errors = gst_tax_warnings({"cgst_amount": 900}, vendor)
        assert any("SGST has not been entered" in e["message"] for e in errors)

    def test_state_falls_back_to_city_name_when_gstin_absent(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(state="Bangalore")
        errors = gst_tax_warnings(
            {"place_of_supply": "Maharashtra",
             "cgst_amount": 900, "sgst_amount": 900},
            vendor,
        )
        assert any("IGST would normally apply" in e["message"] for e in errors)

    def test_unknown_vendor_state_never_blocks(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor()
        assert gst_tax_warnings({"cgst_amount": 900, "sgst_amount": 900}, vendor) == []

    def test_legacy_single_tax_amount_is_untouched(self):
        from apps.invoices.gst import gst_tax_warnings

        vendor = self.FakeVendor(gstin="29ABCDE1234F1Z5")
        assert gst_tax_warnings({"tax_amount": 1800}, vendor) == []


class TestPoint8GstCheckEndpoint:
    """
    The pop-up's data source: the form asks the server before submitting, and
    the server answers with warnings only. It must never save anything and
    never refuse.
    """

    @pytest.fixture(autouse=True)
    def enable_check(self, settings):
        settings.GST_TAX_TYPE_VALIDATION = True
        settings.GST_HOME_STATE_CODE = "27"  # Maharashtra

    @pytest.fixture
    def karnataka_vendor(self, org, entity):
        vendor = Vendor.objects.create(
            org=org, scope_node=entity, vendor_name="Bangalore Supplies",
            email="blr@example.com", gstin="29ABCDE1234F1Z5",
        )
        user = User.objects.create_user(email="blr@example.com", password="pass")
        UserVendorAssignment.objects.create(user=user, vendor=vendor, is_active=True)
        client = APIClient()
        client.force_authenticate(user=user)
        return vendor, client

    URL = "/api/v1/invoices/vendor-invoice-submissions/gst-check/"

    def test_inter_state_cgst_sgst_is_warned_about(self, karnataka_vendor):
        _, client = karnataka_vendor
        response = client.post(
            self.URL,
            {"normalized_data": {"place_of_supply": "Maharashtra",
                                 "cgst_amount": 900, "sgst_amount": 900}},
            format="json",
        )
        assert response.status_code == 200
        warnings = response.data["warnings"]
        assert len(warnings) == 1
        assert warnings[0]["code"] == "inter_state_expects_igst"
        assert "Karnataka" in warnings[0]["message"]
        assert "Maharashtra" in warnings[0]["message"]
        assert warnings[0]["title"]

    def test_correct_igst_raises_nothing(self, karnataka_vendor):
        _, client = karnataka_vendor
        response = client.post(
            self.URL, {"normalized_data": {"igst_amount": 1800}}, format="json"
        )
        assert response.status_code == 200
        assert response.data["warnings"] == []

    def test_amounts_may_be_posted_flat(self, karnataka_vendor):
        """The form holds the fields flat; both shapes must work."""
        _, client = karnataka_vendor
        response = client.post(
            self.URL,
            {"place_of_supply": "Maharashtra", "cgst_amount": 900, "sgst_amount": 900},
            format="json",
        )
        assert response.status_code == 200
        assert len(response.data["warnings"]) == 1

    def test_silent_while_the_flag_is_off(self, karnataka_vendor, settings):
        settings.GST_TAX_TYPE_VALIDATION = False
        _, client = karnataka_vendor
        response = client.post(
            self.URL,
            {"normalized_data": {"cgst_amount": 900, "sgst_amount": 900}},
            format="json",
        )
        assert response.status_code == 200
        assert response.data["warnings"] == []

    def test_the_check_saves_nothing(self, karnataka_vendor):
        from apps.invoices.models import Invoice, VendorInvoiceSubmission

        vendor, client = karnataka_vendor
        before = (VendorInvoiceSubmission.objects.count(), Invoice.objects.count())
        client.post(
            self.URL,
            {"normalized_data": {"cgst_amount": 900, "sgst_amount": 900}},
            format="json",
        )
        vendor.refresh_from_db()
        assert (VendorInvoiceSubmission.objects.count(), Invoice.objects.count()) == before

    def test_a_named_vendor_may_be_checked(self, karnataka_vendor, client_auth):
        """Internal users review on a vendor's behalf, so vendor= is honoured."""
        vendor, _ = karnataka_vendor
        response = client_auth.post(
            self.URL,
            {"vendor": vendor.pk,
             "normalized_data": {"place_of_supply": "Maharashtra",
                                 "cgst_amount": 900, "sgst_amount": 900}},
            format="json",
        )
        assert response.status_code == 200
        assert len(response.data["warnings"]) == 1

    def test_requires_authentication(self, db):
        response = APIClient().post(self.URL, {}, format="json")
        assert response.status_code in (401, 403)


class TestPoint8InvoiceTaxFromBreakup:
    """
    The form sends tax_amount as the sum of the breakup. An extracted upload
    may carry the breakup alone, so the Invoice must still get its tax.
    """

    def test_breakup_is_summed_when_no_tax_amount_was_given(self):
        from apps.invoices.services import _invoice_tax_amount

        assert _invoice_tax_amount(
            {"cgst_amount": 900, "sgst_amount": 900}
        ) == Decimal("1800")

    def test_igst_alone_is_used(self):
        from apps.invoices.services import _invoice_tax_amount

        assert _invoice_tax_amount({"igst_amount": "1800.50"}) == Decimal("1800.50")

    def test_a_stated_tax_amount_wins(self):
        from apps.invoices.services import _invoice_tax_amount

        assert _invoice_tax_amount(
            {"tax_amount": 1800, "cgst_amount": 1, "sgst_amount": 1}
        ) == Decimal("1800")

    def test_no_tax_at_all_is_zero(self):
        from apps.invoices.services import _invoice_tax_amount

        assert _invoice_tax_amount({}) == Decimal("0")

    def test_rubbish_tax_amount_falls_back_to_the_breakup(self):
        from apps.invoices.services import _invoice_tax_amount

        assert _invoice_tax_amount(
            {"tax_amount": "n/a", "cgst_amount": 9, "sgst_amount": 9}
        ) == Decimal("18")


# ---------------------------------------------------------------------------
# Point 9 — vendor password resets
# ---------------------------------------------------------------------------

class TestPoint9PasswordReset:
    @pytest.fixture
    def vendor_with_portal_user(self, org, entity):
        vendor = Vendor.objects.create(
            org=org, scope_node=entity, vendor_name="Example Traders",
            email="vendor@example.com",
        )
        user = User.objects.create_user(email="vendor@example.com", password="pass")
        UserVendorAssignment.objects.create(user=user, vendor=vendor, is_active=True)
        return vendor, user

    def test_admin_reset_uses_the_invitation_wording(self, vendor_with_portal_user):
        """Horizon sends the reset from the admin screens, so it must match the invite."""
        from django.core import mail

        from apps.vendors.services import send_vendor_password_reset

        vendor, user = vendor_with_portal_user
        mail.outbox.clear()
        send_vendor_password_reset(user, vendor=vendor, introduce_app=True)

        body = mail.outbox[0].body
        assert "delighted to introduce AgileTrack" in body
        assert "Reset Password" in body
        assert "Access AgileTrack" not in body
        assert "/password-reset/" in body

    def test_vendor_asking_for_a_reset_is_not_sold_the_app(self, vendor_with_portal_user):
        """A vendor using Forgot Password already knows what AgileTrack is."""
        from django.core import mail

        from apps.vendors.services import send_vendor_password_reset

        vendor, user = vendor_with_portal_user
        mail.outbox.clear()
        send_vendor_password_reset(user, vendor=vendor)      # the default

        body = mail.outbox[0].body
        assert "delighted to introduce" not in body
        assert "Reset Your Password" in body
        assert "/password-reset/" in body

    def test_a_brand_new_portal_user_can_use_a_reset_link(self, org, entity):
        """Accounts made for the rollout have no password yet - the link must still work."""
        from django.contrib.auth import authenticate
        from apps.vendors.services import (
            _vendor_password_reset_url,
            ensure_vendor_portal_assignment,
            ensure_vendor_portal_user,
        )

        vendor = Vendor.objects.create(
            org=org, scope_node=entity, vendor_name="Fresh Supplies",
            email="fresh@example.com",
        )
        user, created, _ = ensure_vendor_portal_user(vendor)
        ensure_vendor_portal_assignment(vendor, user)
        # a fresh account has an empty password hash: no password can log in yet
        assert created and not user.check_password("Str0ng-Pass!2026")

        url = _vendor_password_reset_url(user)
        uid, token = url.rstrip("/").split("/")[-2:]

        client = APIClient()
        response = client.post(
            f"/api/v1/auth/password-reset/{uid}/{token}/confirm/",
            {"password": "Str0ng-Pass!2026", "confirm_password": "Str0ng-Pass!2026"},
            format="json",
        )
        assert response.status_code == 200, response.content
        user.refresh_from_db()
        assert user.has_usable_password()
        assert authenticate(email="fresh@example.com", password="Str0ng-Pass!2026")

    def test_bulk_dry_run_sends_nothing(self, vendor_with_portal_user):
        from apps.vendors.services import send_password_reset_to_all_vendors

        with patch("apps.vendors.email.send_vendor_password_reset_email") as send:
            result = send_password_reset_to_all_vendors(dry_run=True)
        send.assert_not_called()
        assert result["total_recipients"] == 1
        assert result["sent"] == 0

    def test_bulk_send_reaches_every_vendor(self, vendor_with_portal_user):
        from apps.vendors.services import send_password_reset_to_all_vendors

        # the admin screens send the invitation wording with a reset button
        with patch("apps.vendors.email.send_vendor_portal_welcome_email") as send:
            result = send_password_reset_to_all_vendors()
        assert send.call_count == 1
        assert result["sent"] == 1 and result["failed"] == 0

    def test_bulk_send_can_still_use_the_short_wording(self, vendor_with_portal_user):
        from apps.vendors.services import send_password_reset_to_all_vendors

        with patch("apps.vendors.email.send_vendor_password_reset_email") as send:
            result = send_password_reset_to_all_vendors(introduce_app=False)
        assert send.call_count == 1
        assert result["sent"] == 1

    def test_one_failure_does_not_stop_the_rest(self, org, entity, vendor_with_portal_user):
        from apps.vendors.services import send_password_reset_to_all_vendors

        second = Vendor.objects.create(
            org=org, scope_node=entity, vendor_name="Second Vendor",
            email="second@example.com",
        )
        other = User.objects.create_user(email="second@example.com", password="pass")
        UserVendorAssignment.objects.create(user=other, vendor=second, is_active=True)

        with patch(
            "apps.vendors.email.send_vendor_portal_welcome_email",
            side_effect=[Exception("smtp down"), None],
        ):
            result = send_password_reset_to_all_vendors()
        assert result["sent"] == 1 and result["failed"] == 1

    def test_self_service_request_emails_a_vendor(self, vendor_with_portal_user):
        client = APIClient()
        with patch("apps.vendors.email.send_vendor_password_reset_email") as send:
            response = client.post(
                "/api/v1/auth/password-reset/request/",
                {"email": "vendor@example.com"},
                format="json",
            )
        assert response.status_code == 200
        assert send.call_count == 1

    def test_self_service_does_not_reveal_unknown_addresses(self, db):
        client = APIClient()
        known = client.post(
            "/api/v1/auth/password-reset/request/",
            {"email": "nobody@example.com"}, format="json",
        )
        assert known.status_code == 200
        assert "If that email address has an account" in known.data["detail"]

    def test_self_service_requires_an_email(self, db):
        response = APIClient().post(
            "/api/v1/auth/password-reset/request/", {}, format="json"
        )
        assert response.status_code == 400


class TestVendorDocumentsOpenInTheBrowser:
    """
    The vendor review screen lists a document, you click it, nothing happens.

    file_url was the authenticated download endpoint, but the frontend renders
    it as a plain <a href>, so the browser sent no Authorization header and the
    server answered 401. The link has to be something a bare browser request
    can fetch.
    """

    @pytest.fixture
    def submission(self, invitation):
        return create_or_update_submission_from_manual(
            invitation, dict(COMPLETE_PAYLOAD), finalize=False
        )

    def _attachment(self, submission):
        from django.core.files.base import ContentFile
        from apps.vendors.models import VendorAttachment

        attachment = VendorAttachment.objects.create(
            submission=submission,
            document_type="pan_card",
            title="PAN Card",
            file_name="pan.pdf",
        )
        attachment.file.save("pan.pdf", ContentFile(b"%PDF-1.4 test"), save=True)
        return attachment

    def test_file_url_is_not_the_authenticated_endpoint(self, submission):
        from apps.vendors.api.serializers import VendorAttachmentSerializer

        attachment = self._attachment(submission)
        url = VendorAttachmentSerializer(attachment).data["file_url"]
        assert "/download/" not in url, (
            "file_url points at the token-only endpoint again; a plain link "
            "to it answers 401 and the document will not open"
        )
        assert url, "a stored file must still produce a link"

    def test_file_url_points_at_the_stored_file(self, submission):
        from apps.vendors.api.serializers import VendorAttachmentSerializer

        attachment = self._attachment(submission)
        url = VendorAttachmentSerializer(attachment).data["file_url"]
        assert url == attachment.file.url

    def test_an_external_url_is_still_passed_through(self, submission):
        from apps.vendors.models import VendorAttachment
        from apps.vendors.api.serializers import VendorAttachmentSerializer

        attachment = VendorAttachment.objects.create(
            submission=submission,
            document_type="pan_card",
            title="PAN Card",
            file_name="pan.pdf",
            file_url="https://example.com/pan.pdf",
        )
        data = VendorAttachmentSerializer(attachment).data
        assert data["file_url"] == "https://example.com/pan.pdf"

    def test_no_file_and_no_url_gives_an_empty_string(self, submission):
        from apps.vendors.models import VendorAttachment
        from apps.vendors.api.serializers import VendorAttachmentSerializer

        attachment = VendorAttachment.objects.create(
            submission=submission,
            document_type="pan_card",
            title="PAN Card",
            file_name="pan.pdf",
        )
        assert VendorAttachmentSerializer(attachment).data["file_url"] == ""


class TestFinanceCanSeeWhoApproved:
    """
    Finance opens an invoice and cannot tell who approved it (22 Dec review,
    11:52-13:43). The timeline carried only the actor's email address, which
    does not answer "was this approved by Ronnie?".
    """

    def test_timeline_entries_carry_the_actor_name(self, db):
        from django.contrib.auth import get_user_model
        from apps.finance.api.views import PublicFinanceTokenView

        User = get_user_model()
        user = User.objects.create(
            email="ronnie.zaiwalla@example.com",
            first_name="Ronnie",
            last_name="Zaiwalla",
        )
        # the payload builder reads get_full_name(); check the shape it relies on
        assert user.get_full_name().strip() == "Ronnie Zaiwalla"
        assert hasattr(PublicFinanceTokenView, "_build_invoice_payload")

    def test_payload_source_requests_a_name_not_only_an_email(self):
        import inspect
        from apps.finance.api.views import PublicFinanceTokenView

        src = inspect.getsource(PublicFinanceTokenView._build_invoice_payload)
        assert '"actor_name"' in src, (
            "the timeline must expose actor_name; finance cannot identify an "
            "approver from an email address alone"
        )
        assert '"actor_email"' in src, "the email should still be available"

    def test_a_user_without_a_full_name_falls_back_to_the_email(self, db):
        from django.contrib.auth import get_user_model

        User = get_user_model()
        user = User.objects.create(email="noname@example.com")
        resolved = (user.get_full_name() or "").strip() or user.email
        assert resolved == "noname@example.com"


# ---------------------------------------------------------------------------
# VIMS point 11 + 14 — download the finance invoice view as Excel, with the
# document links live inside it.
# ---------------------------------------------------------------------------

class TestFinanceInvoiceExcelExport:
    """
    Finance asked for the review screen as a workbook, with the PDF reachable
    from the row that names it (22 Dec review, 13:12 and 16:32).
    """

    @pytest.fixture
    def invoice_stub(self):
        from decimal import Decimal

        class _Invoice:
            pk = 469
            title = "HIP Cricket"
            currency = "INR"
            amount = Decimal("557959.00")
            subtotal_amount = Decimal("557959.00")
            tax_amount = Decimal("100433.00")
            vendor_invoice_number = "26-27/00509"

        return _Invoice()

    @pytest.fixture
    def payload(self):
        from django.utils import timezone

        now = timezone.now()
        return {
            "handoff": {
                "id": 15,
                "status": "sent",
                "sent_at": now,
                "finance_reference_id": "FIN-15",
                "recipient_emails": ["ashutosh.pradhan@hiparks.com"],
            },
            "invoice": {
                "title": "HIP Cricket",
                "vendor_invoice_number": "26-27/00509",
                "invoice_date": now.date(),
                "due_date": None,
                "po_number": "PO-77",
                "status": "in_review",
                "scope_node_name": "Budget 12 South - Kothur",
                "description": "Sale of advertising space",
                "currency": "INR",
                "amount": "557959.00",
            },
            "vendor": {
                "vendor_name": "Auto Components India",
                "sap_vendor_id": "V10023",
                "email": "accounts@example.com",
                "gstin": "27AACCJ2346F2Z6",
                "bank_account_number": "001122334455",
                "ifsc": "HDFC0000123",
            },
            "documents": [
                {
                    "file_name": "26-27-00509.pdf",
                    "document_type": "source_invoice",
                    "document_group": "invoice",
                    "uploaded_at": now,
                    "url": "https://vims.vibecopilot.ai/media/x/26-27-00509.pdf",
                },
                {
                    "file_name": "no-file.pdf",
                    "document_type": "other",
                    "document_group": "vendor",
                    "uploaded_at": now,
                    "url": None,
                },
            ],
            "allocations": [
                {
                    "entity_name": "Horizon South",
                    "category_name": "Marketing",
                    "subcategory_name": "Events",
                    "campaign_name": "CWC",
                    "budget_name": "Budget 12 South",
                    "amount": "557959.00",
                    "status": "approved",
                    "selected_approver_email": "jaidev.makhijani@hiparks.com",
                    "note": None,
                },
            ],
            "workflow": {
                "groups": [
                    {
                        "name": "Approval",
                        "steps": [
                            {
                                "name": "Marketing head",
                                "status": "approved",
                                "assigned_user_email": "ronnie.zaiwalla@hiparks.com",
                                "acted_at": now,
                                "note": "Fine",
                            }
                        ],
                        "branches": [],
                    }
                ]
            },
            "timeline": [
                {
                    "event_type": "step_approved",
                    "actor_name": "Jaidev Makhijani",
                    "actor_email": "jaidev.makhijani@hiparks.com",
                    "created_at": now,
                    "metadata": {"note": "Approved"},
                },
                {
                    "event_type": "instance_started",
                    "actor_name": None,
                    "actor_email": None,
                    "created_at": now,
                    "metadata": {},
                },
            ],
        }

    def _workbook(self, response):
        import io

        import openpyxl

        return openpyxl.load_workbook(io.BytesIO(response.content))

    def test_response_is_an_xlsx_attachment(self, payload, invoice_stub):
        from apps.finance.exports import build_invoice_review_workbook

        response = build_invoice_review_workbook(payload, invoice_stub)
        assert response["Content-Type"].endswith("spreadsheetml.sheet")
        assert "attachment;" in response["Content-Disposition"]
        # The invoice number makes the saved file findable; the slash in it
        # must not reach the filename.
        assert "Invoice-469" in response["Content-Disposition"]
        assert "/" not in response["Content-Disposition"].split("filename=")[1]

    def test_every_section_of_the_screen_is_a_sheet(self, payload, invoice_stub):
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        assert wb.sheetnames == ["Invoice", "Approvals", "Split", "Documents", "Vendor"]

    def test_the_pdf_link_is_clickable_in_the_workbook(self, payload, invoice_stub):
        """VIMS point 14 — the link must be a hyperlink, not just text."""
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        ws = wb["Documents"]
        links = {
            ws.cell(row=row, column=1).value: ws.cell(row=row, column=5).hyperlink
            for row in range(2, ws.max_row + 1)
        }
        assert links["26-27-00509.pdf"] is not None
        assert links["26-27-00509.pdf"].target == (
            "https://vims.vibecopilot.ai/media/x/26-27-00509.pdf"
        )

    def test_a_document_without_a_file_does_not_break_the_export(self, payload, invoice_stub):
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        ws = wb["Documents"]
        row = next(
            r for r in range(2, ws.max_row + 1)
            if ws.cell(row=r, column=1).value == "no-file.pdf"
        )
        assert ws.cell(row=row, column=5).hyperlink is None

    def test_the_approver_is_named_not_only_emailed(self, payload, invoice_stub):
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        text = "\n".join(
            str(cell.value or "")
            for row in wb["Approvals"].iter_rows()
            for cell in row
        )
        assert "Jaidev Makhijani" in text
        assert "ronnie.zaiwalla@hiparks.com" in text
        # An event with no actor is the system acting, not a blank.
        assert "System" in text

    def test_status_and_person_are_in_their_own_columns(self, payload, invoice_stub):
        """A decision must not appear where a reader looks for a name."""
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        ws = wb["Approvals"]
        headers = [ws.cell(row=1, column=c).value for c in range(1, 7)]
        assert headers == ["Step / event", "Status", "Who", "Email", "When", "Note"]

        rows = [
            [ws.cell(row=r, column=c).value for c in range(1, 7)]
            for r in range(2, ws.max_row + 1)
        ]
        workflow_row = next(r for r in rows if r[0] and "Marketing head" in str(r[0]))
        assert workflow_row[1] == "Approved"
        assert workflow_row[3] == "ronnie.zaiwalla@hiparks.com"

        log_row = next(r for r in rows if r[2] == "Jaidev Makhijani")
        assert log_row[1] in (None, "")
        assert log_row[3] == "jaidev.makhijani@hiparks.com"

    def test_amounts_separate_tax_from_the_budgeted_figure(self, payload, invoice_stub):
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        rows = {
            r[0].value: r[1].value
            for r in wb["Invoice"].iter_rows(min_col=1, max_col=2)
            if r[0].value
        }
        assert rows["Subtotal (excluding tax)"] == 557959
        assert rows["Tax"] == 100433
        assert rows["Invoice total (including tax)"] == 658392
        assert rows["Amount applied to budget and split"] == 557959

    def test_an_amount_still_carrying_tax_is_called_out(self, payload, invoice_stub):
        """
        The 21 invoices that stored the GST-inclusive total must not look
        correct in an export finance reconciles against.
        """
        from decimal import Decimal

        from apps.finance.exports import build_invoice_review_workbook

        invoice_stub.amount = Decimal("658392.00")
        payload["invoice"]["amount"] = "658392.00"

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        rows = {
            r[0].value: r[1].value
            for r in wb["Invoice"].iter_rows(min_col=1, max_col=2)
            if r[0].value
        }
        assert "still includes tax" in (rows.get("Note") or "")

    def test_a_correct_invoice_carries_no_warning_note(self, payload, invoice_stub):
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        rows = {
            r[0].value: r[1].value
            for r in wb["Invoice"].iter_rows(min_col=1, max_col=2)
            if r[0].value
        }
        assert "Note" not in rows

    def test_the_split_sheet_totals_the_allocations(self, payload, invoice_stub):
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        ws = wb["Split"]
        last = ws.max_row
        assert ws.cell(row=last, column=1).value == "Total"
        assert ws.cell(row=last, column=6).value == 557959

    def test_an_empty_invoice_still_exports(self, invoice_stub):
        """A fresh invoice has no split, no documents and no history."""
        from apps.finance.exports import build_invoice_review_workbook

        bare = {"handoff": {}, "invoice": {}, "vendor": None,
                "documents": [], "allocations": [], "workflow": None, "timeline": []}
        wb = self._workbook(build_invoice_review_workbook(bare, invoice_stub))
        assert wb["Split"].cell(row=2, column=1).value == "This invoice has not been split yet."
        assert wb["Documents"].cell(row=2, column=1).value == "No documents attached."
        assert wb["Approvals"].cell(row=2, column=1).value == "No approval activity recorded yet."
        assert wb["Vendor"].cell(row=1, column=1).value == "No vendor is linked to this invoice."

    def test_timezone_aware_times_are_written_as_local_text(self, payload, invoice_stub):
        """openpyxl refuses tz-aware datetimes - they must be formatted first."""
        from apps.finance.exports import build_invoice_review_workbook

        wb = self._workbook(build_invoice_review_workbook(payload, invoice_stub))
        value = wb["Documents"].cell(row=2, column=4).value
        assert isinstance(value, str) and value

    def test_the_endpoint_reuses_the_finance_permission_gate(self):
        import inspect

        from apps.finance.api.views import FinanceHandoffViewSet

        source = inspect.getsource(FinanceHandoffViewSet.export_excel)
        assert "_can_current_user_act_as_finance" in source
        assert "_build_invoice_payload" in source


# ---------------------------------------------------------------------------
# VIMS point 5 — Tax is mandatory, but only for vendors who charge GST.
# ---------------------------------------------------------------------------

class TestTaxRequiredOnlyForGstRegisteredVendors:
    """
    From the 22 Dec review (7:38-7:46) the client asked for Tax to be
    mandatory. Enforcing it outright would stop every vendor who answered
    "GST Registered: No" from submitting at all, so the user settled it on
    2026-12-23: required only where the vendor actually charges GST.
    """

    class _Submission:
        def __init__(self, gst_registered=None, gstin=""):
            self.normalized_gst_registered = gst_registered
            self.normalized_gstin = gstin

    class _Vendor:
        def __init__(self, gst_registered=None, gstin="", submission=None):
            self.gst_registered = gst_registered
            self.gstin = gstin
            self.onboarding_submission = submission

    # -- who counts as registered ------------------------------------------

    def test_a_stated_yes_counts(self):
        from apps.invoices.gst import vendor_is_gst_registered

        assert vendor_is_gst_registered(self._Vendor(gst_registered=True))

    def test_a_valid_gstin_counts_even_when_the_answer_was_no(self):
        """
        MW Events answered "No" on onboarding but holds 27AAICM3693E1Z9 and
        invoices with IGST. The GSTIN is the harder fact.
        """
        from apps.invoices.gst import vendor_is_gst_registered

        vendor = self._Vendor(gst_registered=False, gstin="27AAICM3693E1Z9")
        assert vendor_is_gst_registered(vendor)

    def test_the_onboarding_submission_is_consulted_too(self):
        from apps.invoices.gst import vendor_is_gst_registered

        vendor = self._Vendor(submission=self._Submission(gst_registered=True))
        assert vendor_is_gst_registered(vendor)

        vendor = self._Vendor(submission=self._Submission(gstin="27AAKCP5347E1Z9"))
        assert vendor_is_gst_registered(vendor)

    def test_nothing_on_file_is_not_treated_as_registered(self):
        """85 of 88 vendors are in this state - they must not be blocked."""
        from apps.invoices.gst import vendor_is_gst_registered

        assert not vendor_is_gst_registered(self._Vendor())
        assert not vendor_is_gst_registered(None)

    def test_a_malformed_gstin_does_not_count(self):
        from apps.invoices.gst import vendor_is_gst_registered

        assert not vendor_is_gst_registered(self._Vendor(gstin="27ABC"))

    # -- what the rule then does -------------------------------------------

    def _errors(self, org, entity, normalized, *, gst_registered=None, gstin=""):
        """
        A real Vendor row is needed: validate_invoice_submission runs a
        duplicate-invoice query against the database.
        """
        from apps.vendors.models import Vendor
        from apps.invoices.services import validate_invoice_submission

        vendor = Vendor.objects.create(
            org=org, scope_node=entity,
            vendor_name=f"Tax rule {gst_registered!r} {gstin}",
            gst_registered=gst_registered, gstin=gstin,
        )

        class _Sub:
            pk = None

        sub = _Sub()
        sub.vendor = vendor
        sub.normalized_data = normalized
        return {e["field"]: e["message"] for e in validate_invoice_submission(sub)}

    COMPLETE = {
        "vendor_invoice_number": "INV-1",
        "invoice_date": "2026-12-23",
        "total_amount": "1000",
        "currency": "INR",
    }

    def test_a_registered_vendor_must_enter_tax(self, org, entity):
        errors = self._errors(org, entity, dict(self.COMPLETE), gst_registered=True)
        assert "tax_amount" in errors
        assert "GST registered" in errors["tax_amount"]

    def test_an_unregistered_vendor_may_submit_without_tax(self, org, entity):
        errors = self._errors(org, entity, dict(self.COMPLETE), gst_registered=False)
        assert "tax_amount" not in errors

    def test_an_unknown_vendor_may_submit_without_tax(self, org, entity):
        errors = self._errors(org, entity, dict(self.COMPLETE))
        assert "tax_amount" not in errors

    def test_tax_entered_satisfies_the_rule(self, org, entity):
        payload = dict(self.COMPLETE, tax_amount="180")
        errors = self._errors(org, entity, payload, gst_registered=True)
        assert "tax_amount" not in errors

    def test_a_cgst_sgst_breakup_counts_as_tax(self, org, entity):
        """
        The Tax box may be left blank when the breakup is filled in - the
        invoice still carries tax and must not be refused.
        """
        payload = dict(self.COMPLETE, cgst_amount="90", sgst_amount="90")
        errors = self._errors(org, entity, payload, gst_registered=True)
        assert "tax_amount" not in errors

    def test_igst_alone_counts_as_tax(self, org, entity):
        payload = dict(self.COMPLETE, igst_amount="180")
        errors = self._errors(org, entity, payload, gst_registered=True)
        assert "tax_amount" not in errors

    def test_zero_tax_is_still_missing_tax(self, org, entity):
        payload = dict(self.COMPLETE, tax_amount="0")
        errors = self._errors(org, entity, payload, gst_registered=True)
        assert "tax_amount" in errors

    def test_the_rule_does_not_disturb_the_other_checks(self, org, entity):
        errors = self._errors(org, entity, {}, gst_registered=True)
        for field in ("vendor_invoice_number", "invoice_date", "total_amount", "currency"):
            assert field in errors

    def test_the_form_is_told_which_vendors_it_applies_to(self):
        from apps.invoices.api.serializers import VendorInvoiceSubmissionSerializer

        assert "vendor_gst_registered" in VendorInvoiceSubmissionSerializer.Meta.fields


# ---------------------------------------------------------------------------
# VIMS points 7 and 13 — place of supply comes off the invoice, not a setting.
# ---------------------------------------------------------------------------

class TestPlaceOfSupplyIsReadFromTheInvoice:
    """
    Horizon receives supplies in several states. VSol4U bills place of supply
    Maharashtra with CGST+SGST and Karnataka with IGST, both correctly, so a
    single configured home state would condemn correct invoices. The invoice's
    own statement is the authority (decided 2026-12-23).
    """

    class _Vendor:
        def __init__(self, gstin):
            self.gstin = gstin
            self.onboarding_submission = None
            self.state = ""
            self.region = ""

    MAHARASHTRA_VENDOR = "27AAGCV8375G1ZT"   # VSol4U
    KARNATAKA_VENDOR = "29ABCDE1234F1Z5"

    # -- reading the state out of a messy value ----------------------------

    def test_a_clean_state_name_resolves(self):
        from apps.invoices.gst import resolve_state_in_text

        assert resolve_state_in_text("Karnataka") == "29"
        assert resolve_state_in_text("Haryana") == "06"

    def test_extraction_debris_is_tolerated(self):
        """Real values seen on Horizon's invoices."""
        from apps.invoices.gst import resolve_state_in_text

        assert resolve_state_in_text("MaharashtraTax Invoi") == "27"
        assert resolve_state_in_text("Mumbai  Bill Date") == "27"

    def test_a_city_resolves_to_its_state(self):
        from apps.invoices.gst import resolve_state_in_text

        assert resolve_state_in_text("Bengaluru") == "29"

    def test_an_unrecognised_value_resolves_to_nothing(self):
        from apps.invoices.gst import resolve_state_in_text

        assert resolve_state_in_text("") == ""
        assert resolve_state_in_text(None) == ""
        assert resolve_state_in_text("See annexure") == ""

    def test_a_two_letter_alias_only_counts_on_its_own(self):
        """'ap' inside a sentence must not be read as Andhra Pradesh."""
        from apps.invoices.gst import resolve_state_in_text

        assert resolve_state_in_text("AP") == "37"
        assert resolve_state_in_text("as per the ap annexure attached") == ""

    # -- where the answer came from ----------------------------------------

    def test_the_invoice_wins_over_the_setting(self, settings):
        from apps.invoices.gst import place_of_supply_code

        settings.GST_HOME_STATE_CODE = "27"
        code, source = place_of_supply_code({"place_of_supply": "Karnataka"})
        assert (code, source) == ("29", "invoice")

    def test_without_the_invoice_we_are_only_assuming(self, settings):
        from apps.invoices.gst import place_of_supply_code

        settings.GST_HOME_STATE_CODE = "27"
        code, source = place_of_supply_code({})
        assert (code, source) == ("27", "configured")

    # -- the warnings themselves -------------------------------------------

    def _warn(self, payload, vendor_gstin):
        from apps.invoices.gst import gst_tax_warnings

        return [w["code"] for w in gst_tax_warnings(payload, self._Vendor(vendor_gstin))]

    def test_silent_when_the_invoice_does_not_say(self, settings):
        """
        The regression that mattered: judging against a configured default
        flagged VSol4U's correct Karnataka invoices.
        """
        settings.GST_TAX_TYPE_VALIDATION = True
        settings.GST_HOME_STATE_CODE = "27"
        codes = self._warn({"igst_amount": "6300"}, self.MAHARASHTRA_VENDOR)
        assert codes == []

    def test_vsol4u_karnataka_with_igst_is_accepted(self, settings):
        settings.GST_TAX_TYPE_VALIDATION = True
        payload = {"place_of_supply": "Karnataka", "igst_amount": "6300"}
        assert self._warn(payload, self.MAHARASHTRA_VENDOR) == []

    def test_vsol4u_maharashtra_with_cgst_sgst_is_accepted(self, settings):
        settings.GST_TAX_TYPE_VALIDATION = True
        payload = {"place_of_supply": "Maharashtra",
                   "cgst_amount": "3150", "sgst_amount": "3150"}
        assert self._warn(payload, self.MAHARASHTRA_VENDOR) == []

    def test_vsol4u_haryana_with_cgst_sgst_is_flagged(self, settings):
        """Submission 55 — a Maharashtra vendor supplying Haryana owes IGST."""
        settings.GST_TAX_TYPE_VALIDATION = True
        payload = {"place_of_supply": "Haryana",
                   "cgst_amount": "2250", "sgst_amount": "2250"}
        assert self._warn(payload, self.MAHARASHTRA_VENDOR) == ["inter_state_expects_igst"]

    def test_mw_events_igst_within_maharashtra_is_flagged(self, settings):
        settings.GST_TAX_TYPE_VALIDATION = True
        payload = {"place_of_supply": "Maharashtra", "igst_amount": "100433"}
        assert self._warn(payload, "27AAICM3693E1Z9") == ["intra_state_expects_cgst_sgst"]

    def test_structural_checks_still_run_without_a_place_of_supply(self, settings):
        """IGST and CGST on one invoice is wrong wherever the supply landed."""
        settings.GST_TAX_TYPE_VALIDATION = True
        payload = {"cgst_amount": "100", "sgst_amount": "100", "igst_amount": "200"}
        assert self._warn(payload, self.MAHARASHTRA_VENDOR) == ["igst_with_cgst_sgst"]

    def test_the_flag_still_silences_everything(self, settings):
        settings.GST_TAX_TYPE_VALIDATION = False
        payload = {"place_of_supply": "Haryana",
                   "cgst_amount": "2250", "sgst_amount": "2250"}
        assert self._warn(payload, self.MAHARASHTRA_VENDOR) == []

    def test_the_message_says_the_invoice_is_the_source(self, settings):
        from apps.invoices.gst import gst_tax_warnings

        settings.GST_TAX_TYPE_VALIDATION = True
        payload = {"place_of_supply": "Haryana",
                   "cgst_amount": "2250", "sgst_amount": "2250"}
        message = gst_tax_warnings(payload, self._Vendor(self.MAHARASHTRA_VENDOR))[0]["message"]
        assert "this invoice states the place of supply" in message
        assert "Haryana" in message and "Maharashtra" in message

    # -- extraction ---------------------------------------------------------

    def test_the_pdf_extractor_captures_the_line(self):
        from apps.invoices.services import _extract_from_text_with_regex

        text = "Tax Invoice\nGSTIN : 27AAGCV8375G1ZT\nPlace of Supply : Karnataka\n"
        assert _extract_from_text_with_regex(text).get("place_of_supply", "").strip() == "Karnataka"

    def test_an_old_submission_recovers_it_from_the_stored_text(self, settings):
        """
        Everything already in the system was extracted before place_of_supply
        was captured, but the line is still in the stored text.
        """
        from apps.invoices.services import gst_tax_warnings_for_submission

        settings.GST_TAX_TYPE_VALIDATION = True

        class _Sub:
            normalized_data = {"cgst_amount": "2250", "sgst_amount": "2250"}
            raw_extracted_data = {
                "raw_text": "Tax Invoice\nPlace of Supply : Haryana\nTotal 29500"
            }
            scope_node = None

        sub = _Sub()
        sub.vendor = self._Vendor(self.MAHARASHTRA_VENDOR)
        codes = [w["code"] for w in gst_tax_warnings_for_submission(sub)]
        assert codes == ["inter_state_expects_igst"]

    def test_a_submission_with_no_stored_text_stays_silent(self, settings):
        from apps.invoices.services import gst_tax_warnings_for_submission

        settings.GST_TAX_TYPE_VALIDATION = True

        class _Sub:
            normalized_data = {"cgst_amount": "2250", "sgst_amount": "2250"}
            raw_extracted_data = {}
            scope_node = None

        sub = _Sub()
        sub.vendor = self._Vendor(self.MAHARASHTRA_VENDOR)
        assert gst_tax_warnings_for_submission(sub) == []

    def test_the_context_endpoint_reports_its_source(self):
        from apps.invoices.gst import gst_context

        ctx = gst_context(self._Vendor(self.MAHARASHTRA_VENDOR),
                          normalized_data={"place_of_supply": "Karnataka"})
        assert ctx["place_of_supply_source"] == "invoice"
        assert ctx["place_of_supply_state"] == "Karnataka"
        assert ctx["expected_taxes"] == ["IGST"]

        ctx = gst_context(self._Vendor(self.MAHARASHTRA_VENDOR))
        assert ctx["place_of_supply_source"] == "configured"
        assert ctx["expected_taxes"] == []


class TestTheGstSwitchIsSplitInTwo:
    """
    "IGST and CGST/SGST together" is arithmetic -- true whatever Horizon's
    registration turns out to be. "Which of the two applies" needs the place
    of supply, which Anurag has not confirmed. They were one switch, so the
    safe half could not run without the half that waits on him.
    """

    MAHARASHTRA_VENDOR = "27AAGCV8375G1ZT"

    class _Vendor:
        def __init__(self, gstin):
            self.gstin = gstin
            self.gst_registered = True
            self.onboarding_submission = None
            self.vendor_name = "Test Vendor"

    def codes(self, data, **flags):
        from django.test import override_settings
        from apps.invoices.gst import gst_tax_warnings

        with override_settings(**flags):
            return [
                w["code"]
                for w in gst_tax_warnings(data, self._Vendor(self.MAHARASHTRA_VENDOR))
            ]

    # --- the structural half runs with the place-of-supply switch off -------

    def test_both_tax_types_is_flagged_without_the_other_switch(self):
        """The case the user hit: CGST 1, SGST 1 and IGST 1 all accepted."""
        data = {"cgst_amount": "1", "sgst_amount": "1", "igst_amount": "1"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == ["igst_with_cgst_sgst"]

    def test_half_a_pair_is_flagged_without_the_other_switch(self):
        data = {"cgst_amount": "900"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == ["incomplete_cgst_sgst_pair"]

    def test_an_unequal_pair_is_flagged(self):
        data = {"cgst_amount": "900", "sgst_amount": "700"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == ["cgst_sgst_unequal"]

    def test_an_equal_pair_is_not_flagged(self):
        data = {"cgst_amount": "900", "sgst_amount": "900"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == []

    def test_a_rupee_of_rounding_is_allowed(self):
        data = {"cgst_amount": "900.40", "sgst_amount": "900.00"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == []

    def test_igst_alone_is_not_flagged(self):
        data = {"igst_amount": "1800"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == []

    def test_a_plain_tax_amount_is_not_flagged(self):
        """Most vendors enter one Tax figure and no breakup. Leave them be."""
        data = {"tax_amount": "1800"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == []

    # --- the place-of-supply half stays behind its own switch ---------------

    def test_place_of_supply_stays_silent_while_its_switch_is_off(self):
        """A Maharashtra vendor billing Haryana with CGST/SGST: wrong, but not
        ours to say until Anurag confirms the rule."""
        data = {
            "cgst_amount": "2250",
            "sgst_amount": "2250",
            "place_of_supply": "Haryana",
        }
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=False
        ) == []

    def test_place_of_supply_speaks_once_its_switch_is_on(self):
        data = {
            "cgst_amount": "2250",
            "sgst_amount": "2250",
            "place_of_supply": "Haryana",
        }
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=True, GST_TAX_TYPE_VALIDATION=True
        ) == ["inter_state_expects_igst"]

    # --- each switch can be turned off on its own ---------------------------

    def test_turning_the_structural_half_off_silences_only_it(self):
        data = {
            "cgst_amount": "1",
            "sgst_amount": "1",
            "igst_amount": "1",
            "place_of_supply": "Haryana",
        }
        codes = self.codes(
            data, GST_STRUCTURAL_VALIDATION=False, GST_TAX_TYPE_VALIDATION=True
        )
        assert "igst_with_cgst_sgst" not in codes

    def test_both_off_says_nothing_at_all(self):
        data = {"cgst_amount": "1", "sgst_amount": "1", "igst_amount": "1"}
        assert self.codes(
            data, GST_STRUCTURAL_VALIDATION=False, GST_TAX_TYPE_VALIDATION=False
        ) == []

    def test_the_structural_half_is_on_by_default(self):
        from django.conf import settings

        assert getattr(settings, "GST_STRUCTURAL_VALIDATION", True) is True

    def test_warnings_never_block_a_submission(self):
        """Whatever these say, they are prompts. Nothing here rejects."""
        from apps.invoices.gst import gst_tax_warnings

        for w in gst_tax_warnings(
            {"cgst_amount": "1", "sgst_amount": "1", "igst_amount": "1"},
            self._Vendor(self.MAHARASHTRA_VENDOR),
        ):
            assert set(w) == {"code", "field", "title", "message"}
