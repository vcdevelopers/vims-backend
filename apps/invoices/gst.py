"""
GST place-of-supply checks (VIMS point 8).

An intra-state supply is taxed with CGST + SGST; an inter-state supply with
IGST. Vendors regularly pick the wrong pair, so this works out which one the
invoice should carry — from the vendor's GSTIN state code, falling back to
their registered state — and flags a mismatch.

Example from the brief: a Bangalore (Karnataka, 29) vendor billing a Horizon
entity in Maharashtra (27) must charge IGST. CGST + SGST on that invoice is an
error.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from django.conf import settings

#: GSTIN state codes (first two digits) → state / UT name.
GST_STATE_CODES: dict[str, str] = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab",
    "04": "Chandigarh", "05": "Uttarakhand", "06": "Haryana", "07": "Delhi",
    "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam",
    "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "25": "Daman and Diu", "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra", "28": "Andhra Pradesh", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu",
    "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}

#: Extra spellings and major cities that people type into the state field.
_STATE_ALIASES: dict[str, str] = {
    "jammu kashmir": "01", "j&k": "01", "srinagar": "01", "jammu": "01",
    "himachal": "02", "shimla": "02",
    "punjab": "03", "ludhiana": "03", "amritsar": "03", "mohali": "03",
    "chandigarh": "04",
    "uttarakhand": "05", "uttaranchal": "05", "dehradun": "05",
    "haryana": "06", "gurgaon": "06", "gurugram": "06", "faridabad": "06", "panipat": "06",
    "delhi": "07", "new delhi": "07", "ncr": "07",
    "rajasthan": "08", "jaipur": "08", "jodhpur": "08", "udaipur": "08",
    "uttar pradesh": "09", "up": "09", "noida": "09", "greater noida": "09",
    "ghaziabad": "09", "lucknow": "09", "kanpur": "09", "agra": "09", "varanasi": "09",
    "bihar": "10", "patna": "10",
    "sikkim": "11", "gangtok": "11",
    "arunachal pradesh": "12", "itanagar": "12",
    "nagaland": "13", "kohima": "13", "dimapur": "13",
    "manipur": "14", "imphal": "14",
    "mizoram": "15", "aizawl": "15",
    "tripura": "16", "agartala": "16",
    "meghalaya": "17", "shillong": "17",
    "assam": "18", "guwahati": "18", "dispur": "18",
    "west bengal": "19", "wb": "19", "kolkata": "19", "calcutta": "19", "howrah": "19",
    "jharkhand": "20", "ranchi": "20", "jamshedpur": "20",
    "odisha": "21", "orissa": "21", "bhubaneswar": "21", "cuttack": "21",
    "chhattisgarh": "22", "chattisgarh": "22", "raipur": "22",
    "madhya pradesh": "23", "mp": "23", "bhopal": "23", "indore": "23", "gwalior": "23",
    "gujarat": "24", "ahmedabad": "24", "surat": "24", "vadodara": "24",
    "baroda": "24", "rajkot": "24", "gandhinagar": "24",
    "daman and diu": "25", "daman": "25", "diu": "25",
    "dadra and nagar haveli": "26", "silvassa": "26",
    "maharashtra": "27", "mh": "27", "mumbai": "27", "bombay": "27",
    "pune": "27", "nagpur": "27", "nashik": "27", "thane": "27",
    "navi mumbai": "27", "aurangabad": "27", "bhiwandi": "27", "chakan": "27",
    "andhra pradesh": "37", "ap": "37", "visakhapatnam": "37", "vizag": "37",
    "vijayawada": "37", "guntur": "37", "amaravati": "37", "tirupati": "37",
    "karnataka": "29", "ka": "29", "bangalore": "29", "bengaluru": "29",
    "mysore": "29", "mysuru": "29", "mangalore": "29", "hubli": "29", "belgaum": "29",
    "goa": "30", "panaji": "30", "panjim": "30", "vasco": "30",
    "lakshadweep": "31",
    "kerala": "32", "kochi": "32", "cochin": "32", "trivandrum": "32",
    "thiruvananthapuram": "32", "calicut": "32", "kozhikode": "32", "ernakulam": "32",
    "tamil nadu": "33", "tamilnadu": "33", "tn": "33", "chennai": "33",
    "madras": "33", "coimbatore": "33", "madurai": "33", "hosur": "33",
    "tiruchirappalli": "33", "trichy": "33", "sriperumbudur": "33",
    "puducherry": "34", "pondicherry": "34",
    "andaman and nicobar islands": "35", "andaman": "35", "port blair": "35",
    "telangana": "36", "ts": "36", "hyderabad": "36", "secunderabad": "36",
    "warangal": "36",
    "ladakh": "38", "leh": "38",
}

_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")

#: normalized_data keys holding each component.
CGST_KEYS = ("cgst_amount", "cgst", "cgst_value")
SGST_KEYS = ("sgst_amount", "sgst", "sgst_value", "utgst_amount", "utgst")
IGST_KEYS = ("igst_amount", "igst", "igst_value")

DEFAULT_HOME_STATE_CODE = "27"  # Maharashtra


def normalize_state(value: str | None) -> str:
    """Lowercase, collapse punctuation/whitespace — for alias lookups."""
    if not value:
        return ""
    cleaned = re.sub(r"[^a-z0-9& ]+", " ", str(value).lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def state_code_from_gstin(gstin: str | None) -> str:
    """First two digits of a GSTIN are its state code. '' when unusable."""
    if not gstin:
        return ""
    cleaned = re.sub(r"\s+", "", str(gstin)).upper()
    if len(cleaned) < 2 or not cleaned[:2].isdigit():
        return ""
    code = cleaned[:2]
    return code if code in GST_STATE_CODES else ""


def state_code_from_name(name: str | None) -> str:
    """Resolve a state (or well-known city) name to its GST state code."""
    normalized = normalize_state(name)
    if not normalized:
        return ""
    if normalized in _STATE_ALIASES:
        return _STATE_ALIASES[normalized]
    for code, state_name in GST_STATE_CODES.items():
        if normalize_state(state_name) == normalized:
            return code
    return ""


#: normalized_data keys that may carry the invoice's own place of supply.
PLACE_OF_SUPPLY_KEYS = ("place_of_supply", "place_of_supply_state", "pos")


def resolve_state_in_text(value: str | None) -> str:
    """
    Find a state in a free-text "Place of Supply" value.

    Extraction picks up neighbouring words — real examples from Horizon's
    invoices are "MaharashtraTax Invoi" and "Mumbai  Bill Date" — so an exact
    lookup is not enough. Try the whole value, then its start, then any known
    name inside it, longest first so "Andhra Pradesh" is not beaten by a
    shorter alias sitting within it.

    Two-letter aliases such as "ap" or "mh" are only honoured when they are
    the entire value, so a stray word cannot be read as a state.
    """
    normalized = normalize_state(value)
    if not normalized:
        return ""

    direct = state_code_from_name(normalized)
    if direct:
        return direct

    names: dict[str, str] = dict(_STATE_ALIASES)
    for code, name in GST_STATE_CODES.items():
        names.setdefault(normalize_state(name), code)

    longest = sorted(names, key=len, reverse=True)
    for name in longest:
        if len(name) >= 4 and normalized.startswith(name):
            return names[name]
    for name in longest:
        if len(name) >= 4 and re.search(rf"\b{re.escape(name)}\b", normalized):
            return names[name]
    return ""


def place_of_supply_code(normalized_data: dict, scope_node=None) -> tuple[str, str]:
    """
    Where this supply is received, and how we know.

    Returns ``(state_code, source)`` with source either ``"invoice"`` — the
    invoice states it, which is the authority — or ``"configured"``, meaning
    we fell back to a setting and are really only assuming.

    The distinction matters. Horizon receives supplies in several states:
    VSol4U bills place of supply Maharashtra with CGST+SGST and Karnataka
    with IGST, both correctly. Judging those against one configured home
    state would flag correct invoices as wrong, so callers must not compare
    states on a "configured" answer.
    """
    data = normalized_data or {}
    for key in PLACE_OF_SUPPLY_KEYS:
        code = resolve_state_in_text(data.get(key))
        if code:
            return code, "invoice"
    return home_state_code(scope_node), "configured"


def is_valid_gstin(gstin: str | None) -> bool:
    if not gstin:
        return False
    return bool(_GSTIN_RE.match(re.sub(r"\s+", "", str(gstin)).upper()))


def state_name(code: str) -> str:
    return GST_STATE_CODES.get(code, "")


def home_state_code(scope_node=None) -> str:
    """
    The state Horizon is receiving the supply in.

    Resolution order:
      1. ``GST_SCOPE_NODE_STATE_CODES`` — {scope node code: state code}
      2. ``GST_HOME_STATE_CODE``
      3. Maharashtra (27)
    """
    if scope_node is not None:
        overrides = getattr(settings, "GST_SCOPE_NODE_STATE_CODES", None) or {}
        for key in (getattr(scope_node, "code", None), str(getattr(scope_node, "pk", ""))):
            if key and str(key) in overrides:
                candidate = str(overrides[str(key)]).zfill(2)
                if candidate in GST_STATE_CODES:
                    return candidate

    configured = str(getattr(settings, "GST_HOME_STATE_CODE", "") or "").strip()
    if configured:
        candidate = configured.zfill(2)
        if candidate in GST_STATE_CODES:
            return candidate
        resolved = state_code_from_name(configured)
        if resolved:
            return resolved
    return DEFAULT_HOME_STATE_CODE


def vendor_state_code(vendor) -> str:
    """Vendor's GST state — GSTIN first, then their registered state/region."""
    if vendor is None:
        return ""
    code = state_code_from_gstin(getattr(vendor, "gstin", ""))
    if code:
        return code

    submission = getattr(vendor, "onboarding_submission", None)
    if submission is not None:
        code = state_code_from_gstin(getattr(submission, "normalized_gstin", ""))
        if code:
            return code

    for value in (
        getattr(vendor, "state", ""),
        getattr(submission, "normalized_state", "") if submission else "",
        getattr(vendor, "region", ""),
    ):
        code = state_code_from_name(value)
        if code:
            return code
    return ""


def _to_decimal(value) -> Decimal | None:
    if value in (None, "", False):
        return None
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _sum_keys(data: dict, keys) -> Decimal:
    total = Decimal("0")
    for key in keys:
        amount = _to_decimal(data.get(key))
        if amount:
            total += amount
    return total


def gst_breakup(normalized_data: dict) -> dict:
    """CGST / SGST / IGST amounts present on the invoice."""
    data = normalized_data or {}
    return {
        "cgst": _sum_keys(data, CGST_KEYS),
        "sgst": _sum_keys(data, SGST_KEYS),
        "igst": _sum_keys(data, IGST_KEYS),
    }


def total_tax_from_breakup(normalized_data: dict) -> Decimal:
    """CGST + SGST + IGST, for when only the breakup was captured."""
    breakup = gst_breakup(normalized_data)
    return breakup["cgst"] + breakup["sgst"] + breakup["igst"]


def expected_tax_type(vendor_code: str, home_code: str) -> str:
    """'intra' → CGST + SGST, 'inter' → IGST, '' when it cannot be decided."""
    if not vendor_code or not home_code:
        return ""
    return "intra" if vendor_code == home_code else "inter"


def gst_tax_warnings(normalized_data: dict, vendor, scope_node=None) -> list[dict]:
    """
    Compare the CGST/SGST/IGST breakup against the place of supply.

    These are **warnings, not errors**: they are surfaced to the user as a
    prompt and never stop a submission. The user may know something the system
    does not, so the decision stays with them (VIMS point 8).

    Returns a list of ``{"code", "field", "title", "message"}`` dicts. Empty
    means no objection — including when there is not enough information to
    judge, so an unknown state never raises a false prompt.
    """
    warnings: list[dict] = []

    # Two switches, because the checks below rest on two different things.
    #
    # The structural ones -- IGST together with CGST/SGST, half a pair, an
    # unequal pair -- are facts of GST arithmetic. They hold whatever Horizon's
    # registration turns out to be, so they are on by default.
    #
    # Deciding *which* of the two should have been charged needs the place of
    # supply, and Anurag asked (0:06:28 on 22 Dec) for that rule to be
    # reconfirmed before it is enforced. That half stays off.
    structural_on = getattr(settings, "GST_STRUCTURAL_VALIDATION", True)
    place_of_supply_on = getattr(settings, "GST_TAX_TYPE_VALIDATION", False)

    if not (structural_on or place_of_supply_on):
        return warnings

    data = normalized_data or {}

    breakup = gst_breakup(data)
    has_cgst = breakup["cgst"] > 0
    has_sgst = breakup["sgst"] > 0
    has_igst = breakup["igst"] > 0

    if not (has_cgst or has_sgst or has_igst):
        return warnings  # single tax_amount only — nothing to cross-check

    if structural_on and has_igst and (has_cgst or has_sgst):
        warnings.append({
            "code": "igst_with_cgst_sgst",
            "field": "igst_amount",
            "title": "IGST and CGST/SGST on the same invoice",
            "message": (
                "This invoice carries IGST together with CGST/SGST. Normally an "
                "invoice has either IGST (inter-state) or CGST + SGST "
                "(intra-state), not both. Please check before continuing."
            ),
        })
        return warnings

    if structural_on and has_cgst != has_sgst:
        missing = "SGST" if has_cgst else "CGST"
        warnings.append({
            "code": "incomplete_cgst_sgst_pair",
            "field": "sgst_amount" if has_cgst else "cgst_amount",
            "title": f"{missing} appears to be missing",
            "message": (
                f"{missing} has not been entered. On an intra-state supply CGST "
                "and SGST are normally charged together. Please check before "
                "continuing."
            ),
        })

    # CGST and SGST are two halves of a single rate, so they are always equal.
    # A rupee of slack for rounding; anything wider is a typo or a real error.
    if structural_on and has_cgst and has_sgst:
        gap = abs(breakup["cgst"] - breakup["sgst"])
        if gap > Decimal("1"):
            warnings.append({
                "code": "cgst_sgst_unequal",
                "field": "sgst_amount",
                "title": "CGST and SGST do not match",
                "message": (
                    f"CGST is {breakup['cgst']:,.2f} and SGST is "
                    f"{breakup['sgst']:,.2f}. They are two halves of one rate "
                    "and are normally equal. Please check before continuing."
                ),
            })

    if not place_of_supply_on:
        return warnings

    vendor_code = vendor_state_code(vendor)
    home_code, pos_source = place_of_supply_code(data, scope_node)

    if pos_source != "invoice":
        # We would only be guessing where the supply was received. Horizon
        # takes supplies in several states, so comparing against a configured
        # default would condemn correct invoices — VSol4U's Karnataka bills
        # carry IGST and are right. The structural checks above still stand;
        # the state comparison is skipped.
        return warnings

    expected = expected_tax_type(vendor_code, home_code)
    if not expected:
        return warnings  # vendor state unknown — do not guess

    vendor_state = state_name(vendor_code)
    home_state = state_name(home_code)

    if expected == "inter" and (has_cgst or has_sgst):
        warnings.append({
            "code": "inter_state_expects_igst",
            "field": "cgst_amount" if has_cgst else "sgst_amount",
            "title": "This looks like an inter-state supply",
            "message": (
                f"The vendor is registered in {vendor_state} and this invoice "
                f"states the place of supply as {home_state}, so IGST would "
                "normally apply rather than CGST/SGST. Please check before "
                "continuing."
            ),
        })
    elif expected == "intra" and has_igst:
        warnings.append({
            "code": "intra_state_expects_cgst_sgst",
            "field": "igst_amount",
            "title": "This looks like an intra-state supply",
            "message": (
                f"The vendor is registered in {vendor_state} and this invoice "
                f"states the place of supply as {home_state} — the same state "
                "— so CGST and SGST would normally apply rather than IGST. "
                "Please check before continuing."
            ),
        })

    return warnings


# Kept as the former name so existing callers and tests keep working.
validate_gst_tax_type = gst_tax_warnings


def vendor_is_gst_registered(vendor) -> bool:
    """
    True when this vendor charges GST.

    The onboarding answer alone is not trustworthy: MW Events answered "No"
    while holding a valid GSTIN and invoicing with IGST. A valid GSTIN is
    itself proof of registration, so either signal is enough.

    When neither is on file the honest answer is "unknown", and this returns
    False — callers use it to decide whether to *demand* tax, so an unknown
    vendor must never be blocked on the strength of a guess.
    """
    if vendor is None:
        return False

    submission = getattr(vendor, "onboarding_submission", None)

    for stated in (
        getattr(vendor, "gst_registered", None),
        getattr(submission, "normalized_gst_registered", None) if submission else None,
    ):
        if stated is True:
            return True

    for gstin in (
        getattr(vendor, "gstin", ""),
        getattr(submission, "normalized_gstin", "") if submission else "",
    ):
        if is_valid_gstin(gstin):
            return True

    return False


def gst_context(vendor, scope_node=None, normalized_data: dict | None = None) -> dict:
    """
    What the UI needs to show the right tax fields before anything is typed.
    """
    vendor_code = vendor_state_code(vendor)
    home_code, pos_source = place_of_supply_code(normalized_data, scope_node)
    expected = expected_tax_type(vendor_code, home_code) if pos_source == "invoice" else ""
    return {
        "place_of_supply_source": pos_source,
        "vendor_state_code": vendor_code,
        "vendor_state": state_name(vendor_code),
        "place_of_supply_state_code": home_code,
        "place_of_supply_state": state_name(home_code),
        "supply_type": expected,
        "expected_taxes": (
            ["CGST", "SGST"] if expected == "intra"
            else ["IGST"] if expected == "inter" else []
        ),
    }
