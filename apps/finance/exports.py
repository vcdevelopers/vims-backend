"""
Excel export of the finance invoice review screen (VIMS point 11).

Finance asked to be able to download the invoice view they are looking at,
"in Excel ... if it is not given, then it is PDF" (22 Dec review, 13:12) — so
this produces the same information the screen shows, as a workbook they can
file, forward or reconcile against SAP.

The PDF links go into the workbook as live hyperlinks (VIMS point 14), so the
invoice itself is one click away from the row that describes it.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.http import HttpResponse
from django.utils import timezone


# The header style already used by the vendor upload template, so a finance
# user sees one house style across every workbook VIMS produces.
HEADER_FILL = "1E3A5F"


def _fmt_datetime(value) -> str:
    """Local time, readable. openpyxl cannot store tz-aware datetimes."""
    if not value:
        return ""
    if isinstance(value, datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value)
        return value.strftime("%d %b %Y, %I:%M %p").replace(" 0", " ")
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    return str(value)


def _fmt_date(value) -> str:
    if not value:
        return ""
    if isinstance(value, datetime):
        return _fmt_datetime(value)
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    return str(value)


def _decimal(value) -> Decimal | None:
    if value in (None, "", False):
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _label(value) -> str:
    """'budget_reserved' -> 'Budget reserved'."""
    if not value:
        return ""
    return str(value).replace("_", " ").strip().capitalize()


def _actor(entry: dict) -> str:
    """Who did it — a name where we have one, else the email."""
    return (
        entry.get("actor_name")
        or entry.get("assigned_user_email")
        or entry.get("actor_email")
        or ""
    )


def safe_filename(invoice) -> str:
    number = getattr(invoice, "vendor_invoice_number", "") or ""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(number)).strip("-")
    stem = f"Invoice-{invoice.pk}" + (f"-{cleaned}" if cleaned else "")
    return f"{stem[:80]}.xlsx"


def build_invoice_review_workbook(payload: dict, invoice) -> HttpResponse:
    """
    Render the finance review payload as an .xlsx download.

    ``payload`` is what PublicFinanceTokenView._build_invoice_payload returns;
    ``invoice`` is the Invoice row, which carries the tax split that the
    payload does not.
    """
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    bold = Font(bold=True)
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor=HEADER_FILL)
    link_font = Font(color="0563C1", underline="single")
    wrap = Alignment(vertical="top", wrap_text=True)
    money = '#,##0.00'

    wb = openpyxl.Workbook()

    def _widths(ws, widths):
        for index, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(index)].width = width

    def _header(ws, headers):
        ws.append(headers)
        for column in range(1, len(headers) + 1):
            cell = ws.cell(row=ws.max_row, column=column)
            cell.font = header_font
            cell.fill = header_fill
        # Build the coordinate by hand: ws.cell() would create the row and
        # push every later append one row down.
        ws.freeze_panes = f"A{ws.max_row + 1}"

    invoice_data = payload.get("invoice") or {}
    vendor_data = payload.get("vendor") or {}
    handoff_data = payload.get("handoff") or {}

    # ---------------------------------------------------------------- Invoice
    ws = wb.active
    ws.title = "Invoice"
    _widths(ws, [34, 60])

    def _row(label, value, *, number=False, strong=False):
        ws.append([label, value])
        row = ws.max_row
        ws.cell(row=row, column=1).font = bold
        cell = ws.cell(row=row, column=2)
        cell.alignment = wrap
        if number:
            cell.number_format = money
        if strong:
            cell.font = bold
        return row

    def _section(title):
        if ws.max_row > 1:
            ws.append([])
        ws.append([title])
        ws.cell(row=ws.max_row, column=1).font = header_font
        ws.cell(row=ws.max_row, column=1).fill = header_fill
        ws.cell(row=ws.max_row, column=2).fill = header_fill

    _section("Invoice")
    _row("Invoice ID", invoice.pk)
    _row("Title", invoice_data.get("title") or invoice.title or "")
    _row("Vendor invoice number", invoice_data.get("vendor_invoice_number") or "")
    _row("Invoice date", _fmt_date(invoice_data.get("invoice_date")))
    _row("Due date", _fmt_date(invoice_data.get("due_date")))
    _row("PO number", invoice_data.get("po_number") or "")
    _row("Status", _label(invoice_data.get("status")))
    _row("Site / entity", invoice_data.get("scope_node_name") or "")
    _row("Description", invoice_data.get("description") or "")

    _section("Amounts")
    currency = invoice_data.get("currency") or invoice.currency or "INR"
    subtotal = _decimal(getattr(invoice, "subtotal_amount", None))
    tax = _decimal(getattr(invoice, "tax_amount", None))
    booked = _decimal(invoice_data.get("amount")) or _decimal(invoice.amount)

    _row("Currency", currency)
    _row("Subtotal (excluding tax)", subtotal if subtotal is not None else "", number=subtotal is not None)
    _row("Tax", tax if tax is not None else "", number=tax is not None)
    if subtotal is not None and tax is not None:
        _row("Invoice total (including tax)", subtotal + tax, number=True, strong=True)
    _row(
        "Amount applied to budget and split",
        booked if booked is not None else "",
        number=booked is not None,
        strong=True,
    )

    # The budget and the split run on the ex-tax figure. Where the stored
    # amount still carries the tax, say so here rather than let a reconciler
    # discover it by hand.
    if subtotal is not None and booked is not None and tax and booked != subtotal:
        difference = booked - subtotal
        if abs(difference - tax) <= Decimal("0.05"):
            _row(
                "Note",
                "The amount applied to the budget still includes tax of "
                f"{tax:,.2f}. The budget should carry {subtotal:,.2f}.",
            )

    _section("Finance hand-off")
    _row("Hand-off ID", handoff_data.get("id") or "")
    _row("Hand-off status", _label(handoff_data.get("status")))
    _row("Sent at", _fmt_datetime(handoff_data.get("sent_at")))
    _row("Finance reference", handoff_data.get("finance_reference_id") or "")
    recipients = handoff_data.get("recipient_emails") or []
    _row("Sent to", ", ".join(recipients) if recipients else "")

    ws.append([])
    ws.append(["Exported", _fmt_datetime(timezone.now())])
    ws.cell(row=ws.max_row, column=1).font = bold

    # -------------------------------------------------------------- Approvals
    ws = wb.create_sheet("Approvals")
    _widths(ws, [30, 16, 28, 34, 24, 46])
    # Status and Who are separate columns: a workflow step records a decision
    # and the address it sat with, while a log entry records a person. Putting
    # both through one column made "Approved" look like the approver's name.
    _header(ws, ["Step / event", "Status", "Who", "Email", "When", "Note"])

    workflow = payload.get("workflow") or {}
    for group in workflow.get("groups") or []:
        group_name = group.get("name") or ""
        for step in group.get("steps") or []:
            ws.append([
                f"{group_name} — {step.get('name') or ''}".strip(" —"),
                _label(step.get("status")),
                "",
                step.get("assigned_user_email") or "",
                _fmt_datetime(step.get("acted_at")),
                step.get("note") or "",
            ])
        for branch in group.get("branches") or []:
            ws.append([
                f"{group_name} — {branch.get('entity_name') or 'Branch'}".strip(" —"),
                _label(branch.get("status")),
                "",
                branch.get("assigned_user_email") or "",
                _fmt_datetime(branch.get("acted_at")),
                branch.get("note") or "",
            ])

    timeline = payload.get("timeline") or []
    if timeline:
        if ws.max_row > 1:
            ws.append([])
        ws.append(["Activity log"])
        ws.cell(row=ws.max_row, column=1).font = bold
        for entry in timeline:
            metadata = entry.get("metadata") or {}
            note = metadata.get("note") or metadata.get("comment") or ""
            ws.append([
                _label(entry.get("event_type")),
                "",
                _actor(entry) or "System",
                entry.get("actor_email") or "",
                _fmt_datetime(entry.get("created_at")),
                note,
            ])

    if ws.max_row == 1:
        ws.append(["No approval activity recorded yet."])

    for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
        for cell in row:
            cell.alignment = wrap

    # ------------------------------------------------------------------ Split
    ws = wb.create_sheet("Split")
    _widths(ws, [30, 26, 26, 26, 30, 16, 18, 34, 40])
    _header(ws, [
        "Entity", "Category", "Subcategory", "Campaign", "Budget",
        "Amount", "Status", "Approver", "Note",
    ])

    allocations = payload.get("allocations") or []
    total = Decimal("0")
    for allocation in allocations:
        amount = _decimal(allocation.get("amount"))
        if amount is not None:
            total += amount
        ws.append([
            allocation.get("entity_name") or "",
            allocation.get("category_name") or "",
            allocation.get("subcategory_name") or "",
            allocation.get("campaign_name") or "",
            allocation.get("budget_name") or "",
            amount if amount is not None else "",
            _label(allocation.get("status")),
            allocation.get("selected_approver_email") or "",
            allocation.get("note") or "",
        ])
        ws.cell(row=ws.max_row, column=6).number_format = money

    if allocations:
        ws.append(["Total", "", "", "", "", total, "", "", ""])
        ws.cell(row=ws.max_row, column=1).font = bold
        ws.cell(row=ws.max_row, column=6).font = bold
        ws.cell(row=ws.max_row, column=6).number_format = money
    else:
        ws.append(["This invoice has not been split yet."])

    # -------------------------------------------------------------- Documents
    ws = wb.create_sheet("Documents")
    _widths(ws, [46, 30, 16, 24, 70])
    _header(ws, ["File", "Type", "Belongs to", "Uploaded", "Link"])

    documents = payload.get("documents") or []
    for document in documents:
        ws.append([
            document.get("file_name") or "",
            _label(document.get("document_type")),
            _label(document.get("document_group")),
            _fmt_datetime(document.get("uploaded_at")),
            document.get("url") or "",
        ])
        url = document.get("url")
        if url:
            # VIMS point 14 — the invoice PDF is reachable from its row.
            cell = ws.cell(row=ws.max_row, column=5)
            cell.hyperlink = url
            cell.font = link_font

    if not documents:
        ws.append(["No documents attached."])

    # ----------------------------------------------------------------- Vendor
    ws = wb.create_sheet("Vendor")
    _widths(ws, [34, 60])
    if vendor_data:
        fields = [
            ("Vendor name", "vendor_name"),
            ("SAP vendor code", "sap_vendor_id"),
            ("Email", "email"),
            ("Phone", "phone"),
            ("GSTIN", "gstin"),
            ("PAN", "pan"),
            ("Preferred payment mode", "preferred_payment_mode"),
            ("Beneficiary name", "beneficiary_name"),
            ("Bank name", "bank_name"),
            ("Account number", "bank_account_number"),
            ("Account type", "bank_account_type"),
            ("IFSC", "ifsc"),
            ("MICR code", "micr_code"),
            ("NEFT code", "neft_code"),
            ("Branch address", "bank_branch_address_line1"),
            ("Branch city", "bank_branch_city"),
            ("Branch state", "bank_branch_state"),
            ("Branch pincode", "bank_branch_pincode"),
            ("Bank email", "bank_email"),
            ("Bank phone", "bank_phone"),
        ]
        for label, key in fields:
            value = vendor_data.get(key)
            if key == "bank_account_number" and not value:
                value = vendor_data.get("account_number") or vendor_data.get("beneficiary_account_number")
            ws.append([label, value if value not in (None, "") else ""])
            ws.cell(row=ws.max_row, column=1).font = bold
            ws.cell(row=ws.max_row, column=2).alignment = wrap
    else:
        ws.append(["No vendor is linked to this invoice."])

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{safe_filename(invoice)}"'
    wb.save(response)
    return response
