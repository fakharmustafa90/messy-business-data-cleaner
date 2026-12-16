"""Field-level cleaning rules.

Every function here either returns one canonical value or raises
``ValueError`` with a short machine-readable reason. Nothing in this
module guesses at data it cannot interpret unambiguously.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, getcontext

# Ordinary money needs far less than this; the wider context stops a long
# (if unlikely) decimal amount being rounded by Decimal's 28-digit default.
getcontext().prec = max(getcontext().prec, 50)

# --------------------------------------------------------------------------
# Column aliases
# --------------------------------------------------------------------------

COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "customer_name": (
        "customer name", "name", "full name", "client name", "buyer name",
        "customer", "client", "buyer",
    ),
    "phone": (
        "mobile", "phone", "mobile number", "phone number", "mobile no",
        "phone no", "mobile num", "cell", "cell number", "cell no",
        "contact number", "contact no", "contact", "whatsapp",
        "whatsapp number", "whatsapp no",
    ),
    "email": ("email", "e mail", "email address", "mail"),
    "city": ("city", "customer city", "town", "location"),
    "order_date": (
        "order date", "sale date", "sales date", "invoice date",
        "purchase date", "date",
    ),
    "amount_pkr": (
        "grand total", "total amount rs", "total amount pkr", "total amount",
        "invoice total", "net total", "bill total", "total rs", "total pkr",
        "total", "amount", "sale amount", "sales amount", "invoice amount",
        "amount pkr", "amount rs", "bill amount", "value", "price",
        "unit price", "rate",
    ),
}

# When several headings claim one field, a clearly more specific heading
# wins and the others stay as preserved extra columns.  This is what makes
# an ordinary Price + Qty + Total sheet work: Total is the sale amount and
# Price is kept, not discarded.  A tie at the top (Mobile + Phone, say) is
# still a genuine ambiguity and an error.  Unlisted aliases score 50.
_ALIAS_PRIORITY: dict[str, int] = {
    # amount: grand total > other totals > plain amounts > unit price
    "grand total": 100, "total amount rs": 90, "total amount pkr": 90,
    "total amount": 90, "invoice total": 90, "net total": 90,
    "bill total": 90, "total rs": 90, "total pkr": 90, "total": 90,
    "amount": 60, "sale amount": 60, "sales amount": 60,
    "invoice amount": 60, "amount pkr": 60, "amount rs": 60,
    "bill amount": 60, "value": 40, "price": 20, "unit price": 10,
    "rate": 10,
    # city / date / name / email / phone specificity
    "city": 90, "customer city": 90, "town": 50, "location": 40,
    "date": 40,
    "customer name": 90, "full name": 90, "name": 80, "client name": 80,
    "buyer name": 80, "customer": 40, "client": 40, "buyer": 40,
    "mail": 40,
    "contact": 40, "contact number": 45, "contact no": 45,
    "whatsapp": 30, "whatsapp number": 30, "whatsapp no": 30,
}

REQUIRED_FIELDS = ("customer_name", "phone", "order_date", "amount_pkr")
OPTIONAL_FIELDS = ("email", "city")
ALL_FIELDS = (
    "customer_name", "phone", "email", "city", "order_date", "amount_pkr",
)


def _normalise_header(header: str) -> str:
    """Lower-case a header and collapse punctuation/whitespace to spaces.

    CamelCase is split first, so ``OrderDate`` reads as ``order date`` and
    ``Total Amount (Rs)`` as ``total amount rs``.
    """
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", header.strip())
    return re.sub(r"[^a-z0-9]+", " ", spaced.lower()).strip()


def detect_columns(headers: list[str]) -> dict[str, str]:
    """Map canonical field names to the actual headers found in the file.

    A more specific heading beats a less specific one (Total over Price,
    City over Location); the loser remains a preserved extra column.
    Raises ``ValueError`` naming any missing required field, or any field
    that two equally specific columns both claim to be.
    """
    alias_to_field = {
        alias: field
        for field, aliases in COLUMN_ALIASES.items()
        for alias in aliases
    }
    candidates: dict[str, list[tuple[int, str]]] = {}
    for header in headers:
        alias = _normalise_header(header)
        field = alias_to_field.get(alias)
        if field is not None:
            candidates.setdefault(field, []).append(
                (_ALIAS_PRIORITY.get(alias, 50), header)
            )
    mapping: dict[str, str] = {}
    for field, options in candidates.items():
        best = max(score for score, _ in options)
        winners = [h for score, h in options if score == best]
        if len(winners) > 1:
            raise ValueError(
                f"Two columns both look like {field!r}: "
                f"{winners[0]!r} and {winners[1]!r}. Rename one and re-run."
            )
        mapping[field] = winners[0]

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


# Dot-separated local atoms and domain labels that neither start nor end
# with a hyphen; this rejects a@..com, .a@b.com, a.@b.com and a@-b.com.
# It is a shape check only and never claims the mailbox exists.
_EMAIL_RE = re.compile(
    r"^[A-Za-z0-9_%+-]+(?:\.[A-Za-z0-9_%+-]+)*"
    r"@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,}$"
)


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
# A time after a text date (12/03/2026 14:30, 2026-03-12T2:30 PM) is
# validated, then only the date is kept, matching native Excel datetimes.
_TIME_SUFFIX_RE = re.compile(
    r"^(?P<date>.+?)[ T](?P<hour>\d{1,2}):(?P<minute>\d{2})"
    r"(?::(?P<second>\d{2}))?\s*(?P<ampm>[AaPp][Mm])?$"
)


def clean_date(raw: str) -> str:
    text = " ".join(raw.strip().replace(",", " ").split())
    if not text:
        raise ValueError("missing_date")
    timed = _TIME_SUFFIX_RE.match(text)
    if timed:
        hour, minute = int(timed["hour"]), int(timed["minute"])
        second = int(timed["second"] or 0)
        if timed["ampm"]:
            valid = 1 <= hour <= 12
        else:
            valid = 0 <= hour <= 23
        if not (valid and minute <= 59 and second <= 59):
            raise ValueError("invalid_date")
        text = timed["date"].strip()
    text = re.sub(r"\bSept\b", "Sep", text, flags=re.IGNORECASE)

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
    # Bare "cr" is deliberately absent: in accounting data Cr means
    # credit, so "5000 Cr" must be rejected, not read as 5,000 crore.
}

# Plain digits, Western grouping (1,250,000) or South Asian grouping
# (12,50,000).  Malformed commas such as 12,,000, 1,2,3 or 12000, match
# none of these and are rejected rather than tidied into a guess.
_NUMBER = (
    r"(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})"
    r"(?:\.\d+)?|\.\d+"
)
_CURRENCY = r"(?:rs\.?|pkr)"
_UNIT = r"(?:thousand|lakhs?|lacs?|crores?)"
# One currency marker at most: before the number, or after it (and any
# unit), never both, so Rs12,000PKR/- is invalid.  "/-" may end either.
_AMOUNT_RE = re.compile(
    rf"^(?:{_CURRENCY}\s*(?P<pnumber>{_NUMBER})\s*(?P<punit>{_UNIT})?"
    rf"|(?P<number>{_NUMBER})\s*(?P<unit>{_UNIT})?\s*(?:{_CURRENCY})?)"
    r"\s*(?:/-)?$",
    re.IGNORECASE,
)
_NEGATIVE_RE = re.compile(
    rf"^(?:{_CURRENCY}\s*)?(?:-\s*.+|\(.+\))$", re.IGNORECASE
)


def clean_amount(raw: str) -> str:
    """Parse a PKR amount to a plain decimal string, e.g. ``150000``.

    Handles ``Rs 12,500/-``, ``PKR 1,25,000`` (South Asian comma grouping),
    ``12500.50``, ``1.5 lakh``, ``75 thousand`` and ``2 crore``. Negative
    amounts (including ``Rs -500`` and accounting parentheses), malformed
    comma grouping, duplicate currency markers and unparseable text are
    rejected. Zero is allowed; whether a zero sale is meaningful is a
    business question, not a parsing one.
    """
    text = " ".join(raw.strip().split())
    if not text:
        raise ValueError("missing_amount")
    if _NEGATIVE_RE.match(text):
        raise ValueError("negative_amount")

    match = _AMOUNT_RE.match(text)
    if not match:
        raise ValueError("invalid_amount")
    number = match.group("pnumber") or match.group("number")
    unit = match.group("punit") or match.group("unit")
    try:
        value = Decimal(number.replace(",", ""))
    except InvalidOperation:
        raise ValueError("invalid_amount") from None
    if unit:
        value *= _AMOUNT_UNITS[unit.lower()]
    if value < 0:
        raise ValueError("negative_amount")
    # Plain string, no exponent, no trailing zeros: 150000, 12500.5
    return format(value.normalize(), "f")
