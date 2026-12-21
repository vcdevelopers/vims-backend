"""Budget is consumed on the taxable value, not the GST-inclusive total.

GST is recoverable as input credit, so a 25,000 + GST invoice costs the
business 25,000. The historical imports were loaded on that basis; an uploaded
invoice has to match or the two halves of the year stop being comparable.
"""
from decimal import Decimal

import pytest

from apps.invoices.services import _invoice_net_amount


class TestNetAmount:
    def test_prefers_the_stated_subtotal(self):
        nd = {"subtotal_amount": "25000.00", "tax_amount": "4500.00",
              "total_amount": "29500.00"}
        assert _invoice_net_amount(nd) == Decimal("25000.00")

    def test_falls_back_to_total_minus_tax(self):
        """Some extractions capture the total and the tax but no subtotal."""
        nd = {"tax_amount": "4500.00", "total_amount": "29500.00"}
        assert _invoice_net_amount(nd) == Decimal("25000.00")

    def test_uses_the_gst_breakup_when_there_is_no_tax_total(self):
        nd = {"total_amount": "29500.00", "cgst_amount": "2250.00",
              "sgst_amount": "2250.00"}
        assert _invoice_net_amount(nd) == Decimal("25000.00")

    def test_a_vendor_outside_gst_is_unchanged(self):
        nd = {"total_amount": "25000.00"}
        assert _invoice_net_amount(nd) == Decimal("25000.00")

    def test_a_zero_subtotal_is_not_treated_as_the_answer(self):
        nd = {"subtotal_amount": "0", "tax_amount": "4500.00",
              "total_amount": "29500.00"}
        assert _invoice_net_amount(nd) == Decimal("25000.00")

    def test_never_returns_more_than_the_invoice(self):
        """A tax figure larger than the total would otherwise go negative."""
        nd = {"total_amount": "1000.00", "tax_amount": "5000.00"}
        assert _invoice_net_amount(nd) == Decimal("1000.00")

    @pytest.mark.parametrize("nd", [
        {"subtotal_amount": "", "total_amount": "29500.00", "tax_amount": "4500.00"},
        {"subtotal_amount": None, "total_amount": "29500.00", "tax_amount": "4500.00"},
        {"subtotal_amount": "not a number", "total_amount": "29500.00",
         "tax_amount": "4500.00"},
    ])
    def test_a_missing_or_unreadable_subtotal_falls_back(self, nd):
        assert _invoice_net_amount(nd) == Decimal("25000.00")

    def test_an_empty_submission_does_not_explode(self):
        assert _invoice_net_amount({}) == Decimal("0")
