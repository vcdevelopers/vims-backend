"""
MSME Declaration Form — printable PDF.

VIMS point 6: vendors are asked to upload a signed MSME Declaration Form but had
no way to obtain it. This builds the form (pre-filled from whatever the vendor
has already entered) so they can print it, sign it and upload it back.

The wording deliberately keeps the markers that
``apps.vendors.services._looks_like_msme_declaration`` looks for, so a scan of
the signed form passes the upload check.
"""
from __future__ import annotations

import io
from datetime import date

from django.http import HttpResponse

_BRAND_FULL = "Horizon Industrial Parks"

_ENTERPRISE_TYPES = ("Micro", "Small", "Medium")

_DECLARATION_PARAGRAPHS = (
    "I/We hereby declare that the information furnished above is true and correct to the "
    "best of my/our knowledge and belief.",
    "I/We further declare that our enterprise is registered under the Micro, Small and Medium "
    "Enterprises Development (MSMED) Act, 2006, and that the Udyam Registration Number quoted "
    "above is valid and subsisting as on the date of this declaration.",
    "I/We undertake to inform {brand} in writing, without delay, of any change in the "
    "registration status, enterprise category or any other particulars declared above.",
    "I/We understand that this declaration is relied upon by {brand} for determining the "
    "applicability of the MSMED Act, 2006, including payment timelines, and that any "
    "mis-declaration may attract consequences under the said Act and under our contract.",
)


def _vendor_context(submission=None, vendor=None, invitation=None) -> dict:
    """Collect whatever identifying details we already hold, for pre-filling."""

    def pick(*values) -> str:
        for value in values:
            if value in (None, "", False):
                continue
            return str(value).strip()
        return ""

    enterprise_type = ""
    msme_number = ""
    msme_registered = None

    if submission is not None:
        enterprise_type = pick(submission.normalized_msme_enterprise_type)
        msme_number = pick(submission.normalized_msme_registration_number)
        msme_registered = submission.normalized_msme_registered
    if vendor is not None:
        enterprise_type = enterprise_type or pick(vendor.msme_enterprise_type)
        msme_number = msme_number or pick(vendor.msme_registration_number)
        if msme_registered is None:
            msme_registered = vendor.msme_registered

    address_parts = []
    if submission is not None:
        address_parts = [
            pick(submission.normalized_address_line1),
            pick(submission.normalized_address_line2),
            pick(submission.normalized_address_line3),
            ", ".join(
                part for part in (
                    pick(submission.normalized_city),
                    pick(submission.normalized_state),
                    pick(submission.normalized_pincode),
                ) if part
            ),
            pick(submission.normalized_country),
        ]
    address = "\n".join(part for part in address_parts if part)

    vendor_name = ""
    if submission is not None:
        vendor_name = pick(submission.normalized_vendor_name)
    if vendor is not None:
        vendor_name = vendor_name or pick(vendor.vendor_name)
    if invitation is not None:
        vendor_name = vendor_name or pick(invitation.vendor_name_hint)

    signatory = ""
    if submission is not None:
        signatory = pick(submission.normalized_authorized_signatory_name)

    gstin = pan = email = phone = ""
    if submission is not None:
        gstin = pick(submission.normalized_gstin)
        pan = pick(submission.normalized_pan)
        email = pick(submission.normalized_email)
        phone = pick(submission.normalized_phone)
    if vendor is not None:
        gstin = gstin or pick(getattr(vendor, "gstin", ""))
        pan = pan or pick(getattr(vendor, "pan", ""))
        email = email or pick(getattr(vendor, "email", ""))
        phone = phone or pick(getattr(vendor, "phone", ""))
    if invitation is not None:
        email = email or pick(invitation.vendor_email)

    return {
        "vendor_name": vendor_name,
        "address": address,
        "gstin": gstin,
        "pan": pan,
        "email": email,
        "phone": phone,
        "signatory": signatory,
        "msme_number": msme_number,
        "enterprise_type": enterprise_type,
        "msme_registered": msme_registered,
    }


def _filename(ctx: dict) -> str:
    base = ctx.get("vendor_name") or "Vendor"
    safe = "".join(ch if (ch.isalnum() or ch in (" ", "-", "_")) else "" for ch in base)
    safe = "_".join(safe.split()) or "Vendor"
    return f"MSME_Declaration_Form_{safe}.pdf"


def generate_msme_declaration_form(submission=None, vendor=None, invitation=None) -> HttpResponse:
    """Build the printable MSME Declaration Form as a PDF response."""
    ctx = _vendor_context(submission=submission, vendor=vendor, invitation=invitation)

    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.colors import HexColor, white
        from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
        from reportlab.platypus import (
            SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable,
        )
    except ImportError:
        return _msme_form_fallback(ctx)

    NAVY = HexColor("#7C2D12")
    LIGHT = HexColor("#FFF7ED")
    BORDER = HexColor("#FED7AA")
    GREY = HexColor("#6B7280")
    RULE = HexColor("#9CA3AF")

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=16 * mm,
        title="MSME Declaration Form",
        author=_BRAND_FULL,
    )

    def ps(name, **kw):
        return ParagraphStyle(name, **kw)

    title_s = ps("t", fontSize=15, leading=19, textColor=white,
                 alignment=TA_CENTER, fontName="Helvetica-Bold")
    sub_s = ps("st", fontSize=8.5, leading=11, textColor=LIGHT,
               alignment=TA_CENTER, fontName="Helvetica")
    h_s = ps("h", fontSize=9.5, leading=12, textColor=NAVY, fontName="Helvetica-Bold")
    label_s = ps("l", fontSize=8.5, leading=11, fontName="Helvetica-Bold")
    value_s = ps("v", fontSize=8.5, leading=11, fontName="Helvetica")
    body_s = ps("b", fontSize=8.5, leading=12.5, alignment=TA_JUSTIFY, fontName="Helvetica")
    note_s = ps("n", fontSize=7.5, leading=10, textColor=GREY, fontName="Helvetica-Oblique")
    foot_s = ps("f", fontSize=7, leading=9, textColor=GREY, alignment=TA_CENTER,
                fontName="Helvetica")

    els = []

    # Header band
    header = Table(
        [[Paragraph("MSME DECLARATION FORM", title_s)],
         [Paragraph(
             "Declaration under the Micro, Small and Medium Enterprises "
             "Development (MSMED) Act, 2006", sub_s)],
         [Paragraph(_BRAND_FULL + " &middot; AgileTrack Vendor Portal", sub_s)]],
        colWidths=[doc.width],
    )
    header.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (0, 0), 9),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 8),
    ]))
    els += [header, Spacer(1, 6 * mm)]

    def blank(value: str, width: int = 34) -> str:
        return value if value else "_" * width

    # Section A — enterprise particulars
    els.append(Paragraph("A. Particulars of the Enterprise", h_s))
    els.append(Spacer(1, 2 * mm))

    rows = [
        ("Name of the Enterprise / Vendor", blank(ctx["vendor_name"], 40)),
        ("Registered Address", blank(ctx["address"].replace("\n", ", "), 40)),
        ("Udyam Registration Number (UAN)", blank(ctx["msme_number"])),
        ("GSTIN", blank(ctx["gstin"])),
        ("PAN", blank(ctx["pan"])),
        ("Email Address", blank(ctx["email"])),
        ("Contact Number", blank(ctx["phone"])),
    ]
    table = Table(
        [[Paragraph(k, label_s), Paragraph(v, value_s)] for k, v in rows],
        colWidths=[doc.width * 0.38, doc.width * 0.62],
    )
    table.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, 0), (0, -1), LIGHT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    els += [table, Spacer(1, 5 * mm)]

    # Section B — category
    els.append(Paragraph("B. Category of the Enterprise", h_s))
    els.append(Spacer(1, 2 * mm))
    selected = (ctx["enterprise_type"] or "").strip().lower()
    cells = []
    for name in _ENTERPRISE_TYPES:
        mark = "X" if selected == name.lower() else " "
        cells.append(Paragraph(f"[ {mark} ]&nbsp; {name} Enterprise", value_s))
    cat = Table([cells], colWidths=[doc.width / 3.0] * 3)
    cat.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
    ]))
    els += [cat, Spacer(1, 2 * mm)]
    els.append(Paragraph("Tick the applicable category. Attach a copy of the Udyam "
                         "Registration Certificate along with this declaration.", note_s))
    els += [Spacer(1, 5 * mm)]

    # Section C — declaration
    els.append(Paragraph("C. Declaration", h_s))
    els.append(Spacer(1, 2 * mm))
    for idx, para in enumerate(_DECLARATION_PARAGRAPHS, start=1):
        els.append(Paragraph(f"{idx}.&nbsp;&nbsp;{para.format(brand=_BRAND_FULL)}", body_s))
        els.append(Spacer(1, 2 * mm))

    els += [Spacer(1, 3 * mm), HRFlowable(width="100%", thickness=0.5, color=RULE),
            Spacer(1, 4 * mm)]

    # Section D — signature
    els.append(Paragraph("D. Authorised Signatory", h_s))
    els.append(Spacer(1, 3 * mm))
    sign_rows = [
        [Paragraph("Name of Authorised Signatory", label_s),
         Paragraph(blank(ctx["signatory"]), value_s)],
        [Paragraph("Designation", label_s), Paragraph("_" * 34, value_s)],
        [Paragraph("Place", label_s), Paragraph("_" * 34, value_s)],
        [Paragraph("Date", label_s), Paragraph("_" * 34, value_s)],
        [Paragraph("Signature &amp; Company Seal", label_s), Paragraph("<br/><br/>" + "_" * 34, value_s)],
    ]
    sign = Table(sign_rows, colWidths=[doc.width * 0.38, doc.width * 0.62])
    sign.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, BORDER),
        ("BACKGROUND", (0, 0), (0, -1), LIGHT),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    els += [sign, Spacer(1, 5 * mm)]

    els.append(Paragraph(
        "Print this form, complete the blanks, sign and stamp it, then upload the scanned "
        "copy to the vendor portal under <b>MSME Declaration Form</b>. "
        "Accepted upload formats: PDF, DOCX, JPG or PNG.", note_s))
    els += [Spacer(1, 4 * mm), HRFlowable(width="100%", thickness=0.5, color=RULE),
            Spacer(1, 2 * mm)]
    els.append(Paragraph(
        f"{_BRAND_FULL} &middot; AgileTrack Vendor Portal &middot; "
        f"Generated {date.today().strftime('%d %b %Y')}", foot_s))

    doc.build(els)
    buffer.seek(0)

    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{_filename(ctx)}"'
    return response


def _msme_form_fallback(ctx: dict) -> HttpResponse:
    """Plain-text form when reportlab is unavailable."""
    def line(label, value, width=40):
        return f"  {label:<36}: {value or '_' * width}"

    body = [
        "MSME DECLARATION FORM",
        "Declaration under the Micro, Small and Medium Enterprises Development (MSMED) Act, 2006",
        _BRAND_FULL + " - AgileTrack Vendor Portal",
        "=" * 78,
        "",
        "A. PARTICULARS OF THE ENTERPRISE",
        line("Name of the Enterprise / Vendor", ctx["vendor_name"]),
        line("Registered Address", ctx["address"].replace("\n", ", ")),
        line("Udyam Registration Number (UAN)", ctx["msme_number"]),
        line("GSTIN", ctx["gstin"]),
        line("PAN", ctx["pan"]),
        line("Email Address", ctx["email"]),
        line("Contact Number", ctx["phone"]),
        "",
        "B. CATEGORY OF THE ENTERPRISE  (tick one)",
    ]
    selected = (ctx["enterprise_type"] or "").strip().lower()
    for name in _ENTERPRISE_TYPES:
        body.append(f"  [ {'X' if selected == name.lower() else ' '} ] {name} Enterprise")
    body += ["", "C. DECLARATION"]
    for idx, para in enumerate(_DECLARATION_PARAGRAPHS, start=1):
        body.append(f"  {idx}. {para.format(brand=_BRAND_FULL)}")
    body += [
        "",
        "D. AUTHORISED SIGNATORY",
        line("Name of Authorised Signatory", ctx["signatory"]),
        line("Designation", ""),
        line("Place", ""),
        line("Date", ""),
        line("Signature & Company Seal", ""),
        "",
        "Print, complete, sign and stamp this form, then upload the scanned copy to the",
        "vendor portal under 'MSME Declaration Form'. Accepted: PDF, DOCX, JPG, PNG.",
    ]
    response = HttpResponse("\n".join(body), content_type="text/plain; charset=utf-8")
    name = _filename(ctx).replace(".pdf", ".txt")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response
