"""
The invoice detail header is fed by /invoices/{id}/control-tower/, not by
InvoiceSerializer. Two things were wrong in that payload:

1. It carried no subtotal_amount or tax_amount, so the header could not say
   whether the figure shown was before or after tax.
2. Its document fallback read invoice.vendor_submission -- not a relation on
   Invoice (the reverse of VendorInvoiceSubmission.final_invoice is named
   `submission`). getattr returned None every time, so the branch never ran and
   every invoice raised from a vendor submission reported no document.
"""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.core.models import Organization, ScopeNode, NodeType
from apps.users.models import User
from apps.access.models import Role
from apps.access.services import assign_user_role
from apps.invoices.models import (
    Invoice, InvoiceStatus, InvoiceDocument, VendorInvoiceSubmission,
)
from apps.vendors.models import Vendor
from apps.dashboard.services import get_invoice_control_tower_payload


@pytest.fixture
def org(db):
    return Organization.objects.create(name="CT Org", code="ct-org")


@pytest.fixture
def entity(org):
    return ScopeNode.objects.create(
        org=org, parent=None, name="Marketing", code="mkt",
        node_type=NodeType.COMPANY, path="/ct-org/mkt", depth=0,
    )


@pytest.fixture
def user(db, org, entity):
    u = User.objects.create_user(email="ct@x.com", password="pass")
    role = Role.objects.create(org=org, name="Viewer", code="viewer")
    assign_user_role(u, role, entity)
    return u


@pytest.fixture
def vendor(org, entity):
    return Vendor.objects.create(org=org, vendor_name="PARASHIFT", scope_node=entity)


def _invoice(entity, user, vendor, amount, subtotal, tax):
    return Invoice.objects.create(
        title="PT/173/26-27", amount=amount, subtotal_amount=subtotal,
        tax_amount=tax, currency="INR", scope_node=entity,
        created_by=user, vendor=vendor, status=InvoiceStatus.IN_REVIEW,
    )


class TestControlTowerHeader:
    def test_header_carries_the_tax_figures(self, entity, user, vendor):
        inv = _invoice(entity, user, vendor, "375000.00", "375000.00", "67500.00")
        header = get_invoice_control_tower_payload(inv, user)["invoice"]
        assert header["amount"] == "375000.00"
        assert header["subtotal_amount"] == "375000.00"
        assert header["tax_amount"] == "67500.00"

    def test_header_tolerates_an_invoice_with_no_tax(self, entity, user, vendor):
        inv = _invoice(entity, user, vendor, "90000.00", None, None)
        header = get_invoice_control_tower_payload(inv, user)["invoice"]
        assert header["subtotal_amount"] is None
        assert header["tax_amount"] is None

    def test_vendor_pdf_on_the_submission_is_offered(self, entity, user, vendor):
        inv = _invoice(entity, user, vendor, "375000.00", "375000.00", "67500.00")
        VendorInvoiceSubmission.objects.create(
            vendor=vendor, scope_node=entity, submitted_by=user, final_invoice=inv,
            source_file=SimpleUploadedFile("bill.pdf", b"%PDF-1.4", content_type="application/pdf"),
            source_file_name="173_Hiparks Media Repository.pdf",
        )
        inv.refresh_from_db()
        header = get_invoice_control_tower_payload(inv, user)["invoice"]
        assert header["document_url"], "the vendor's upload must be reachable"
        assert header["document_name"] == "173_Hiparks Media Repository.pdf"

    def test_an_invoice_document_still_wins(self, entity, user, vendor):
        inv = _invoice(entity, user, vendor, "1.00", "1.00", "0.18")
        VendorInvoiceSubmission.objects.create(
            vendor=vendor, scope_node=entity, submitted_by=user, final_invoice=inv,
            source_file=SimpleUploadedFile("sub.pdf", b"%PDF", content_type="application/pdf"),
            source_file_name="from-submission.pdf",
        )
        InvoiceDocument.objects.create(
            invoice=inv,
            file=SimpleUploadedFile("real.pdf", b"%PDF real", content_type="application/pdf"),
            file_name="real.pdf", file_type="pdf", uploaded_by=user,
        )
        inv.refresh_from_db()
        header = get_invoice_control_tower_payload(inv, user)["invoice"]
        assert header["document_name"] == "real.pdf"

    def test_no_submission_and_no_document_reports_nothing(self, entity, user, vendor):
        inv = _invoice(entity, user, vendor, "500.00", None, None)
        header = get_invoice_control_tower_payload(inv, user)["invoice"]
        assert header["document_url"] is None
        assert header["document_name"] is None
