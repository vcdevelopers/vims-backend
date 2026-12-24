"""
An invoice raised from a vendor submission showed "No document attached yet".

The vendor's PDF lives on VendorInvoiceSubmission.source_file and nothing ever
copies it into an InvoiceDocument, so the serializer -- which only looked at
obj.documents -- reported nothing. On 24 Dec 2026 that was all 22 invoices
created from a submission: approvers could not open any of the bills they were
being asked to approve.
"""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.core.models import Organization, ScopeNode, NodeType
from apps.users.models import User
from apps.invoices.models import (
    Invoice, InvoiceStatus, InvoiceDocument, VendorInvoiceSubmission,
)
from apps.invoices.api.serializers import InvoiceSerializer
from apps.vendors.models import Vendor


@pytest.fixture
def org(db):
    return Organization.objects.create(name="Doc Org", code="doc-org")


@pytest.fixture
def entity(org):
    return ScopeNode.objects.create(
        org=org, parent=None, name="Marketing", code="mkt",
        node_type=NodeType.COMPANY, path="/doc-org/mkt", depth=0,
    )


@pytest.fixture
def user(db):
    return User.objects.create_user(email="doc@x.com", password="pass")


@pytest.fixture
def vendor(org, entity):
    return Vendor.objects.create(org=org, vendor_name="PARASHIFT", scope_node=entity)


@pytest.fixture
def submission(entity, vendor, user):
    return VendorInvoiceSubmission.objects.create(
        vendor=vendor, scope_node=entity, submitted_by=user,
        source_file=SimpleUploadedFile("bill.pdf", b"%PDF-1.4 fake", content_type="application/pdf"),
        source_file_name="173_Hiparks Media Repository.pdf",
        source_file_type="pdf",
    )


def _ser(invoice):
    request = APIRequestFactory().get("/")
    force_authenticate(request, user=None)
    return InvoiceSerializer(invoice, context={"request": None}).data


class TestInvoiceDocumentFallsBackToSubmission:
    def test_submission_pdf_is_offered_when_no_invoice_document(self, entity, user, vendor, submission):
        inv = Invoice.objects.create(
            title="PT/173/26-27", amount="375000.00", currency="INR",
            scope_node=entity, created_by=user, vendor=vendor,
            status=InvoiceStatus.IN_REVIEW,
        )
        submission.final_invoice = inv
        submission.save(update_fields=["final_invoice"])
        data = _ser(inv)
        assert data["document_url"], "the vendor's PDF must be reachable"
        assert data["document_name"] == "173_Hiparks Media Repository.pdf"
        # no InvoiceDocument exists, so there is no id to give -- and the UI
        # never reads one
        assert data["document_id"] is None

    def test_a_real_invoice_document_still_wins(self, entity, user, vendor, submission):
        """The fallback must not shadow a document attached to the invoice."""
        inv = Invoice.objects.create(
            title="x", amount="1.00", currency="INR", scope_node=entity,
            created_by=user, vendor=vendor, status=InvoiceStatus.IN_REVIEW,
        )
        submission.final_invoice = inv
        submission.save(update_fields=["final_invoice"])
        doc = InvoiceDocument.objects.create(
            invoice=inv,
            file=SimpleUploadedFile("real.pdf", b"%PDF-1.4 real", content_type="application/pdf"),
            file_name="real.pdf", file_type="pdf", uploaded_by=user,
        )
        data = _ser(inv)
        assert data["document_id"] == doc.id
        assert data["document_name"] == "real.pdf"

    def test_invoice_with_no_submission_and_no_document_says_nothing(self, entity, user, vendor):
        inv = Invoice.objects.create(
            title="manual", amount="90000.00", currency="INR", scope_node=entity,
            created_by=user, vendor=vendor, status=InvoiceStatus.HISTORICAL_POSTED,
        )
        data = _ser(inv)
        assert data["document_id"] is None
        assert data["document_url"] is None
        assert data["document_name"] is None

    def test_submission_without_a_file_does_not_invent_one(self, entity, user, vendor):
        sub = VendorInvoiceSubmission.objects.create(
            vendor=vendor, scope_node=entity, submitted_by=user,
        )
        inv = Invoice.objects.create(
            title="y", amount="5.00", currency="INR", scope_node=entity,
            created_by=user, vendor=vendor, status=InvoiceStatus.IN_REVIEW,
        )
        sub.final_invoice = inv
        sub.save(update_fields=["final_invoice"])
        data = _ser(inv)
        assert data["document_url"] is None
        assert data["document_name"] is None

    def test_name_falls_back_cleanly_when_submission_has_no_stored_name(
        self, entity, user, vendor
    ):
        sub = VendorInvoiceSubmission.objects.create(
            vendor=vendor, scope_node=entity, submitted_by=user,
            source_file=SimpleUploadedFile("n.pdf", b"%PDF", content_type="application/pdf"),
            source_file_name="",
        )
        inv = Invoice.objects.create(
            title="z", amount="7.00", currency="INR", scope_node=entity,
            created_by=user, vendor=vendor, status=InvoiceStatus.IN_REVIEW,
        )
        sub.final_invoice = inv
        sub.save(update_fields=["final_invoice"])
        data = _ser(inv)
        assert data["document_url"], "file is there, so it must still be offered"
        assert data["document_name"] is None
