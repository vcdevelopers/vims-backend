"""Horizon asked for the invoice heading to be correctable.

The imports carried typos and stray non-breaking spaces into the title, and the
title is what staff read an invoice by. Everything else about a historical
invoice stays immutable, so these tests pin down exactly how far the exception
goes.
"""
import pytest
from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.core.models import Organization, ScopeNode, NodeType
from apps.invoices.models import Invoice, InvoiceStatus, InvoiceEntrySource

User = get_user_model()


@pytest.fixture
def org(db):
    return Organization.objects.create(name="Acme Corp", code="acme")


@pytest.fixture
def company(org):
    return ScopeNode.objects.create(
        org=org, parent=None, name="HQ", code="hq",
        node_type=NodeType.COMPANY, path="/acme/hq", depth=0,
    )


@pytest.fixture
def creator(db):
    return User.objects.create_user(email="creator@acme.com", password="pass")


@pytest.fixture
def historical_invoice(company, creator):
    return Invoice.objects.create(
        scope_node=company,
        title="Sahibabad Timelapse Capture -  Dated 13 Apr 2026",
        amount=Decimal("25000.00"), currency="INR",
        status=InvoiceStatus.HISTORICAL_POSTED,
        entry_source=InvoiceEntrySource.HISTORICAL_IMPORT,
        created_by=creator,
    )


@pytest.fixture
def client_as_creator(creator):
    client = APIClient()
    client.force_authenticate(creator)
    return client


class TestHistoricalInvoiceTitleEdit:
    def test_title_can_be_corrected(self, client_as_creator, historical_invoice):
        response = client_as_creator.patch(
            f"/api/v1/invoices/{historical_invoice.pk}/",
            {"title": "Sahibabad Timelapse Capture - Dated 13 Apr 2026"},
            format="json",
        )
        assert response.status_code == 200, response.content
        historical_invoice.refresh_from_db()
        assert historical_invoice.title == "Sahibabad Timelapse Capture - Dated 13 Apr 2026"

    def test_the_edit_is_recorded(self, client_as_creator, historical_invoice, creator):
        from apps.audit.models import AuditLog

        before = historical_invoice.title
        client_as_creator.patch(
            f"/api/v1/invoices/{historical_invoice.pk}/",
            {"title": "Corrected heading"}, format="json",
        )
        entry = AuditLog.objects.filter(action="invoice_title_edited").last()
        assert entry is not None, "a change to a posted invoice must leave a trail"
        assert entry.metadata["from"] == before
        assert entry.metadata["to"] == "Corrected heading"

    @pytest.mark.parametrize("payload", [
        {"amount": "1.00"},
        {"vendor_invoice_number": "INV-9999"},
        {"invoice_date": "2026-01-01"},
        {"description": "something else"},
        {"title": "New heading", "amount": "1.00"},
    ])
    def test_everything_else_stays_immutable(
        self, client_as_creator, historical_invoice, payload
    ):
        before_title = historical_invoice.title
        before_amount = historical_invoice.amount
        response = client_as_creator.patch(
            f"/api/v1/invoices/{historical_invoice.pk}/", payload, format="json",
        )
        assert response.status_code == 400
        assert "immutable" in response.json()["detail"].lower()
        historical_invoice.refresh_from_db()
        assert historical_invoice.title == before_title
        assert historical_invoice.amount == before_amount

    def test_an_empty_patch_is_still_refused(self, client_as_creator, historical_invoice):
        response = client_as_creator.patch(
            f"/api/v1/invoices/{historical_invoice.pk}/", {}, format="json",
        )
        assert response.status_code == 400

    def test_put_cannot_be_used_to_slip_past_the_rule(
        self, client_as_creator, historical_invoice
    ):
        """A full replace would blank every other field, so only PATCH is allowed."""
        response = client_as_creator.put(
            f"/api/v1/invoices/{historical_invoice.pk}/",
            {"title": "New heading"}, format="json",
        )
        assert response.status_code == 400

    def test_a_stranger_still_cannot_edit_the_title(self, historical_invoice):
        outsider = User.objects.create_user(email="outsider@acme.com", password="pass")
        client = APIClient()
        client.force_authenticate(outsider)
        response = client.patch(
            f"/api/v1/invoices/{historical_invoice.pk}/",
            {"title": "Hijacked"}, format="json",
        )
        assert response.status_code in (403, 404)
        historical_invoice.refresh_from_db()
        assert historical_invoice.title != "Hijacked"
