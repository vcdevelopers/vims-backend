"""
Mandatory-field rules for vendor onboarding (VIMS points 2 and 4).

The onboarding form stars its mandatory fields but the server only ever checked
vendor name, email and attachments, so a vendor could skip a starred field and
still finalize. These rules are the single source of truth: the form calls
``/validate/`` to show the "required details are missing" popup, and
``finalize_submission`` enforces exactly the same rules so nothing slips past.

Point 4: the government registrations ticked on the first page decide what is
mandatory on the second. Say "GST registered: No" and GSTIN is not asked for;
say "Yes" and the GSTIN and the certificate both become mandatory.

``REQUIRED_FIELDS`` is deliberately declarative so it can be lined up against
the form and corrected in one place.
"""
from __future__ import annotations

from django.conf import settings


class Rule:
    """One mandatory-field rule.

    field    — submission attribute to check (None when only any_of applies)
    label    — wording shown to the vendor
    any_of   — satisfied when any one of these attributes has a value
    requires — only applies when this attribute is truthy (the page-1 answer)
    """

    __slots__ = ("field", "label", "any_of", "requires", "section")

    def __init__(self, field=None, label="", any_of=None, requires=None, section=""):
        self.field = field
        self.label = label
        self.any_of = tuple(any_of or ())
        self.requires = requires
        self.section = section

    def applies_to(self, submission) -> bool:
        if self.requires is None:
            return True
        return bool(getattr(submission, self.requires, None))

    def is_satisfied(self, submission) -> bool:
        candidates = self.any_of or ((self.field,) if self.field else ())
        for name in candidates:
            value = getattr(submission, name, None)
            if isinstance(value, bool):
                if value:
                    return True
                continue
            if value not in (None, "", [], {}):
                return True
        return False


#: The fields the onboarding form itself stars as mandatory.
#: Taken from the built frontend, where each of these renders with a trailing
#: "*" — the form showed the star but never enforced it, which is the whole of
#: VIMS point 2. Labels match the on-screen wording so a vendor can find them.
_CORE_RULES = [
    Rule("normalized_title", "Title", section="Business Details"),
    Rule("normalized_vendor_name", "Vendor Name", section="Business Details"),
    Rule("normalized_vendor_type", "Type of Vendor", section="Business Details"),
    Rule("normalized_email", "Email Id", section="Business Details"),
    Rule("normalized_pan", "PAN No.", section="Tax Details"),
    Rule("normalized_address_line1", "Address Line 1", section="Billing Address"),
    Rule("normalized_city", "City", section="Billing Address"),
    Rule("normalized_state", "State", section="Billing Address"),
    Rule("normalized_pincode", "Pin Code", section="Billing Address"),
    Rule("normalized_country", "Country", section="Billing Address"),
    Rule(
        "normalized_preferred_payment_mode",
        "Preferred Payment Mode",
        section="Payment Details",
    ),
]

#: Conditional on the government registrations chosen earlier in the form
#: (point 4). GSTIN is starred, but only shown once GST Registration is
#: "Registered"; the MSME details likewise appear only when MSME is ticked.
_CONDITIONAL_RULES = [
    Rule(
        "normalized_gstin",
        "GSTIN Number",
        requires="normalized_gst_registered",
        section="Tax Details",
    ),
    Rule(
        "normalized_msme_registration_number",
        "MSME Registration Number",
        requires="normalized_msme_registered",
        section="MSME Declaration",
    ),
    Rule(
        "normalized_msme_enterprise_type",
        "MSME Enterprise Type",
        requires="normalized_msme_registered",
        section="MSME Declaration",
    ),
]

REQUIRED_FIELDS: list[Rule] = _CORE_RULES + _CONDITIONAL_RULES

def _disabled_field_names() -> set[str]:
    """Labels listed in VENDOR_OPTIONAL_FIELDS are not enforced."""
    configured = getattr(settings, "VENDOR_OPTIONAL_FIELDS", None) or ()
    return {str(name).strip().lower() for name in configured if str(name).strip()}


def missing_required_fields(submission) -> list[dict]:
    """
    Mandatory fields the vendor has not filled in.

    Returns ``[{"field", "label", "section"}]`` — empty when nothing is missing.
    """
    skip = _disabled_field_names()
    missing = []
    for rule in REQUIRED_FIELDS:
        if rule.label.lower() in skip:
            continue
        if not rule.applies_to(submission):
            continue
        if rule.is_satisfied(submission):
            continue
        missing.append({
            "field": rule.field or (rule.any_of[0] if rule.any_of else ""),
            "label": rule.label,
            "section": rule.section,
        })
    return missing


def missing_required_attachments(submission) -> list[dict]:
    """
    Required documents not yet uploaded.

    Delegates to ``get_required_attachment_types``, which already varies the
    list with the vendor's page-1 GST and MSME answers (point 4).
    """
    from apps.vendors.models import VENDOR_ATTACHMENT_DOCUMENT_TYPE_LABELS
    from apps.vendors.services import get_required_attachment_types

    uploaded = set(
        submission.attachments.exclude(document_type="")
        .values_list("document_type", flat=True)
    )
    return [
        {
            "document_type": doc_type,
            "label": VENDOR_ATTACHMENT_DOCUMENT_TYPE_LABELS.get(
                doc_type, doc_type.replace("_", " ").title()
            ),
        }
        for doc_type in get_required_attachment_types(submission)
        if doc_type not in uploaded
    ]


def validate_submission_completeness(submission) -> dict:
    """
    Everything still outstanding on a submission.

    The onboarding form calls this before moving on, so it can show one popup
    listing exactly what is missing instead of letting the vendor continue.
    """
    fields = missing_required_fields(submission)
    attachments = missing_required_attachments(submission)
    return {
        "is_complete": not fields and not attachments,
        "missing_fields": fields,
        "missing_attachments": attachments,
        "message": _build_message(fields, attachments),
    }


def _build_message(fields, attachments) -> str:
    if not fields and not attachments:
        return "All required details have been provided."
    parts = []
    if fields:
        parts.append(", ".join(item["label"] for item in fields))
    if attachments:
        parts.append(", ".join(item["label"] for item in attachments))
    return "Required details are missing: " + "; ".join(parts) + "."
