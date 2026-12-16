"""Field-level cleaning rules.

Every function here either returns one canonical value or raises
``ValueError`` with a short machine-readable reason. Nothing in this
module guesses at data it cannot interpret unambiguously.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# --------------------------------------------------------------------------
# Column aliases
# --------------------------------------------------------------------------

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "customer_name": (
        "customer name", "name", "full name", "customer", "client name",
        "client", "buyer name", "buyer",
    ),
    "phone": (
        "mobile", "phone", "contact", "mobile number", "phone number",
        "contact number", "cell", "cell number", "whatsapp", "whatsapp number",
    ),
    "email": ("email", "e mail", "email address", "mail"),
    "city": ("city", "town", "location", "customer city"),
    "order_date": (
        "date", "order date", "sale date", "sales date", "invoice date",
        "purchase date",
    ),
    "amount_pkr": (
        "amount", "total", "price", "total amount", "sale amount",
        "sales amount", "invoice amount", "amount pkr", "amount rs",
        "total rs", "bill amount", "value",
    ),
}

REQUIRED_FIELDS = ("customer_name", "phone", "order_date", "amount_pkr")
OPTIONAL_FIELDS = ("email", "city")
ALL_FIELDS = (
    "customer_name", "phone", "email", "city", "order_date", "amount_pkr",
)


def _normalise_header(header: str) -> str:
    """Lower-case a header and collapse punctuation/whitespace to spaces."""
    return re.sub(r"[^a-z0-9]+", " ", header.strip().lower()).strip()


def detect_columns(headers: list[str]) -> dict[str, str]:
    """Map canonical field names to the actual headers found in the file.

    Raises ``ValueError`` naming any missing required field, or any field
    that two different columns both claim to be.
    """
    alias_to_field = {
        alias: field
        for field, aliases in COLUMN_ALIASES.items()
        for alias in aliases
    }
    mapping: dict[str, str] = {}
    for header in headers:
        field = alias_to_field.get(_normalise_header(header))
        if field is None:
            continue  # Unrecognised columns are ignored, and noted in the audit.
        if field in mapping:
            raise ValueError(
                f"Two columns both look like {field!r}: "
                f"{mapping[field]!r} and {header!r}. Rename one and re-run."
            )
        mapping[field] = header

    missing = [f for f in REQUIRED_FIELDS if f not in mapping]
    if missing:
        accepted = "; ".join(
            f"{f} (accepted: {', '.join(COLUMN_ALIASES[f])})" for f in missing
        )
        raise ValueError(
            f"Missing required column(s): {', '.join(missing)}. "
            f"Headers found: {headers}. {accepted}"
        )
    return mapping


# --------------------------------------------------------------------------
# Names, emails, cities
# --------------------------------------------------------------------------

def clean_name(raw: str) -> str:
    name = " ".join(raw.split())
    if not name:
        raise ValueError("missing_name")
    # Title-case is a display convention, not a claim about how a person
    # spells their own name; it keeps "ALI RAZA" and "ali raza" together.
    return name.title()


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def clean_email(raw: str) -> str:
    """Return a lower-cased email, "" if blank, or raise if malformed."""
    email = raw.strip().lower()
    if not email:
        return ""
    if not _EMAIL_RE.match(email):
        raise ValueError("invalid_email")
    return email


# Small, documented alias table. Unknown cities are preserved (whitespace
# and case tidied), never dropped or replaced with a guess.
CITY_ALIASES: dict[str, str] = {
    "lhr": "Lahore", "lahore": "Lahore",
    "khi": "Karachi", "karachi": "Karachi",
    "isb": "Islamabad", "islamabad": "Islamabad",
    "rwp": "Rawalpindi", "rawalpindi": "Rawalpindi", "pindi": "Rawalpindi",
    "fsd": "Faisalabad", "faisalabad": "Faisalabad",
    "mux": "Multan", "multan": "Multan",
    "pew": "Peshawar", "peshawar": "Peshawar",
    "qta": "Quetta", "quetta": "Quetta",
    "skt": "Sialkot", "sialkot": "Sialkot",
    "gujranwala": "Gujranwala", "gujrat": "Gujrat",
    "hyd": "Hyderabad", "hyderabad": "Hyderabad",
    "bwp": "Bahawalpur", "bahawalpur": "Bahawalpur",
    "sgd": "Sargodha", "sargodha": "Sargodha",
    "ryk": "Rahim Yar Khan", "rahim yar khan": "Rahim Yar Khan",
    "dg khan": "Dera Ghazi Khan", "dera ghazi khan": "Dera Ghazi Khan",
    "sahiwal": "Sahiwal", "okara": "Okara", "kasur": "Kasur",
    "sheikhupura": "Sheikhupura", "jhelum": "Jhelum",
    "abbottabad": "Abbottabad", "mardan": "Mardan",
    "sukkur": "Sukkur", "larkana": "Larkana",
}


def clean_city(raw: str) -> str:
    city = " ".join(raw.split())
    if not city:
        return ""
    return CITY_ALIASES.get(city.lower(), city.title())


# --------------------------------------------------------------------------
# Pakistani mobile numbers
# --------------------------------------------------------------------------

def clean_phone(raw: str) -> str:
    """Canonicalise a Pakistani mobile number to ``+923XXXXXXXXX``.

    Accepted shapes include ``0300 1234567``, ``0300-1234567``,
    ``+92 300 1234567``, ``923001234567``, ``00923001234567`` and the bare
    ten-digit ``3001234567``. This is a structural check only (country code,
    length, mobile leading 3); it does not verify that an operator has
    actually issued the number. Landlines and anything else are rejected,
    not repaired by guessing.
    """
    text = raw.strip()
    if not text:
        raise ValueError("missing_phone")
    digits = re.sub(r"[\s\-()]", "", text)
    if digits.startswith("+"):
        digits = digits[1:]
    if not digits.isdigit():
        raise ValueError("invalid_phone")

    if digits.startswith("0092"):
        national = digits[4:]
    elif digits.startswith("92") and len(digits) == 12:
        national = digits[2:]
    elif digits.startswith("0") and len(digits) == 11:
        national = digits[1:]
    elif len(digits) == 10:
        national = digits
    else:
        raise ValueError("invalid_phone")

    if len(national) != 10 or not national.startswith("3"):
        raise ValueError("invalid_phone")
    return f"+92{national}"


# --------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------
# Day/month policy (also in the README):
#   * ISO dates (2026-04-03) and dates with a named month (3 Apr 2026,
#     Apr 3, 2026) are unambiguous and always accepted.
#   * Numeric dates are ALWAYS read DAY-FIRST, the Pakistani convention:
#     12/03/2026 is 12 March 2026 and 03/04/2026 is 3 April 2026.
#     This policy is stated up front, so no row is guessed at silently;
#     do not feed this tool a file known to use US month-first dates.
#   * 04/13/2026 is not silently flipped to US order; under a day-first
#     policy month 13 does not exist, so it is invalid_date.
#   * Four-digit years only; 13/04/26 is rejected rather than assuming a
#     century.

_NAMED_MONTH_FORMATS = (
    "%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y",
    "%d-%b-%Y", "%d-%B-%Y",
)
_NUMERIC_DATE_RE = re.compile(r"^(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")


def clean_date(raw: str) -> str:
    text = " ".join(raw.strip().replace(",", " ").split())
    if not text:
        raise ValueError("missing_date")

    iso = _ISO_DATE_RE.match(text)
    if iso:
        year, month, day = (int(part) for part in iso.groups())
        return _make_date(year, month, day)

    numeric = _NUMERIC_DATE_RE.match(text)
    if numeric:
        day, month, year = (int(part) for part in numeric.groups())
        return _make_date(year, month, day)

    for fmt in _NAMED_MONTH_FORMATS:
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    raise ValueError("invalid_date")


def _make_date(year: int, month: int, day: int) -> str:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        raise ValueError("invalid_date") from None


# --------------------------------------------------------------------------
# Amounts in PKR
# --------------------------------------------------------------------------

_AMOUNT_UNITS = {
    "thousand": Decimal(1_000),
    "lakh": Decimal(100_000),
    "lakhs": Decimal(100_000),
    "lac": Decimal(100_000),
    "lacs": Decimal(100_000),
    "crore": Decimal(10_000_000),
    "crores": Decimal(10_000_000),
    "cr": Decimal(10_000_000),
}

_AMOUNT_RE = re.compile(
    r"^(?:rs\.?|pkr)?\s*"
    r"(?P<number>\d[\d,]*(?:\.\d+)?|\.\d+)"
    r"\s*(?P<unit>thousand|lakhs?|lacs?|crores?|cr)?"
    r"\s*(?:rs\.?|pkr)?\s*(?:/-)?$",
    re.IGNORECASE,
)


def clean_amount(raw: str) -> str:
    """Parse a PKR amount to a plain decimal string, e.g. ``150000``.

    Handles ``Rs 12,500/-``, ``PKR 1,25,000`` (South Asian comma grouping),
    ``12500.50``, ``1.5 lakh``, ``75 thousand`` and ``2 crore``. Negative
    amounts (including accounting parentheses) and unparseable text are
    rejected. Zero is allowed; whether a zero sale is meaningful is a
    business question, not a parsing one.
    """
    text = " ".join(raw.strip().split())
    if not text:
        raise ValueError("missing_amount")
    if text.startswith("-") or (text.startswith("(") and text.endswith(")")):
        raise ValueError("negative_amount")

    match = _AMOUNT_RE.match(text)
    if not match:
        raise ValueError("invalid_amount")
    try:
        value = Decimal(match.group("number").replace(",", ""))
    except InvalidOperation:
        raise ValueError("invalid_amount") from None
    unit = match.group("unit")
    if unit:
        value *= _AMOUNT_UNITS[unit.lower()]
    if value < 0:
        raise ValueError("negative_amount")
    # Plain string, no exponent, no trailing zeros: 150000, 12500.5
    return format(value.normalize(), "f")
