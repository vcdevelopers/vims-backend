"""Searching by the invoice id the detail page shows.

The detail screen identifies an invoice as "#449", so that is what people type
into the search box -- and until now it matched nothing, because the search
looked only at title, vendor invoice number, PO number, finance reference and
vendor name.
"""
import pytest
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.access.models import Permission, PermissionAction, PermissionResource, Role
from apps.access.services import assign_user_role, grant_permission_to_role
from apps.core.models import NodeType, Organization, ScopeNode
from apps.invoices.api.views import InvoiceViewSet
from apps.invoices.models import Invoice, InvoiceStatus
from apps.users.models import User


@pytest.fixture
def factory():
    return APIRequestFactory()


@pytest.fixture
def org(db):
    return Organization.objects.create(name="Search Org", code="search-org")


@pytest.fixture
def company(org):
    return ScopeNode.objects.create(
        org=org, parent=None, name="HQ", code="hq",
        node_type=NodeType.COMPANY, path="/search-org/hq", depth=0,
    )


@pytest.fixture
def entity(org, company):
    return ScopeNode.objects.create(
        org=org, parent=company, name="Entity A", code="ea",
        node_type=NodeType.ENTITY, path="/search-org/hq/ea", depth=1,
    )


@pytest.fixture
def reader(db, org, entity):
    user = User.objects.create_user(email="searcher@example.com", password="pass")
    permission = Permission.objects.get_or_create(
        action=PermissionAction.READ, resource=PermissionResource.INVOICE
    )[0]
    role = Role.objects.create(org=org, name="Invoice Reader", code="search-reader")
    grant_permission_to_role(role, permission)
    assign_user_role(user, role, entity)
    return user


@pytest.fixture
def invoice(org, entity, reader):
    return Invoice.objects.create(
        title="Cricket tournament branding", amount="28320.00", currency="INR",
        scope_node=entity, created_by=reader, status=InvoiceStatus.DRAFT,
        vendor_invoice_number="HIP-26-27-00509",
    )


@pytest.mark.django_db
class TestSearchingByInvoiceId:
    def search(self, factory, user, term):
        request = factory.get("/invoices/", {"search": term})
        force_authenticate(request, user=user)
        response = InvoiceViewSet.as_view({"get": "list"})(request)
        assert response.status_code == 200, response.status_code
        rows = response.data.get("results", response.data)
        return [row["id"] for row in rows]

    def test_a_bare_id_finds_that_invoice(self, factory, reader, invoice):
        assert invoice.pk in self.search(factory, reader, str(invoice.pk))

    def test_the_hash_form_finds_it_too(self, factory, reader, invoice):
        """#449 is literally what the screen shows."""
        assert invoice.pk in self.search(factory, reader, f"#{invoice.pk}")

    def test_surrounding_spaces_are_ignored(self, factory, reader, invoice):
        assert invoice.pk in self.search(factory, reader, f"  #{invoice.pk} ")

    def test_an_unrelated_id_does_not_match(self, factory, reader, invoice):
        assert invoice.pk not in self.search(factory, reader, str(invoice.pk + 5000))

    def test_the_invoice_number_search_still_works(self, factory, reader, invoice):
        assert invoice.pk in self.search(factory, reader, "HIP-26-27-00509")

    def test_the_title_search_still_works(self, factory, reader, invoice):
        assert invoice.pk in self.search(factory, reader, "Cricket")

    def test_a_number_too_big_for_the_column_does_not_crash(self, factory, reader, invoice):
        """A phone number pasted into the box must not blow up the query."""
        assert self.search(factory, reader, "9876543210123") == []

    def test_digits_can_still_match_inside_an_invoice_number(self, factory, reader, invoice):
        """Adding the id match must not cost the substring behaviour."""
        assert invoice.pk in self.search(factory, reader, "00509")

    def test_an_empty_search_returns_everything(self, factory, reader, invoice):
        assert invoice.pk in self.search(factory, reader, "")
