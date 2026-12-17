"""Unusual-amount flags and the business report: statistics, not ML.

Nothing in this module needs machine learning. Amounts, dates and phone
numbers follow clear rules, totals are arithmetic, and "this amount looks
very different from the rest" is a simple robust-statistics question. ML
would only earn its place with large amounts of real, human-labelled data
and a prediction the rules demonstrably get wrong; forcing it in here
would add a model nobody needs.

Money is handled with ``Decimal`` after parsing and written to JSON as
plain strings, so totals reconcile to the paisa.  Excel itself stores
numbers as binary floats, so precision Excel already discarded cannot be
recovered; the README says so rather than claiming exactness end to end.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, getcontext
from statistics import median

getcontext().prec = max(getcontext().prec, 50)

# --------------------------------------------------------------------------
# Unusual sale amounts (for human review, never deleted)
# --------------------------------------------------------------------------
# Method: the standard Tukey interquartile-range rule on the clean rows.
# An amount below Q1 - 1.5*IQR or above Q3 + 1.5*IQR is flagged as
# unusual *compared with the other clean sales in the same file*. That is
# all the flag means: a flagged order may be a genuine large sale, a
# wholesale order, or a typing mistake such as extra zeros. It is never
# called fraud, and no row is rejected or deleted because of this check.
#
# Honest small-sample policy: with fewer than 8 clean rows quartiles are
# too unstable to mean anything, so nothing is flagged.  With an IQR of
# zero (a fixed-price business, say) IQR fences would collapse onto one
# value, so a conservative documented fallback is used instead: flag only
# amounts more than ten times the median, or under a tenth of it.  That
# catches the extra-zeros typing mistake without flagging ordinary
# variation.  A zero median gets no fallback, because any paid sale would
# look infinitely unusual.

MIN_ROWS_FOR_UNUSUAL_CHECK = 8
IQR_MULTIPLIER = Decimal("1.5")
UNUSUAL_METHOD = (
    "Tukey interquartile range on clean rows: flag amounts below "
    "Q1 - 1.5*IQR or above Q3 + 1.5*IQR (quartiles by linear "
    "interpolation). Needs at least 8 clean rows. If the IQR is zero and "
    "the median is positive, a conservative fallback flags only amounts "
    "more than 10x the median or under a tenth of it."
)

UNUSUAL_HEADERS = [
    "source_file", "source_row", "customer_name", "phone", "city",
    "order_date", "amount_pkr", "median_pkr", "lower_bound_pkr",
    "upper_bound_pkr", "reason",
]

INACTIVE_HEADERS = [
    "phone", "names_seen", "cities_seen", "order_count",
    "total_spent_pkr", "average_order_pkr", "first_order_date",
    "last_order_date", "days_since_last_order", "typical_gap_days",
    "source_files",
]
INACTIVE_DEFINITION = (
    "A repeat customer (one canonical phone number with at least two "
    "clean orders) whose last clean order is at least the chosen number "
    "of days before the as-of date. By default the threshold is 90 days "
    "and the as-of date is the latest clean order date in the combined "
    "data, not today. This is repeat business by phone, not proof of "
    "identity: a phone can be shared and a person can change numbers."
)


def _decimal_text(value: Decimal) -> str:
    """Exact plain text: 12000.50 -> '12000.5', 1000000 -> '1000000'."""
    return format(value.normalize(), "f")


def _quantile(sorted_values: list[Decimal], fraction: Decimal) -> Decimal:
    """Linear-interpolation quantile (the Excel/NumPy default), in Decimal."""
    position = Decimal(len(sorted_values) - 1) * fraction
    lower = int(position)
    if lower + 1 >= len(sorted_values):
        return sorted_values[-1]
    remainder = position - lower
    return sorted_values[lower] + remainder * (
        sorted_values[lower + 1] - sorted_values[lower]
    )


def find_unusual_amounts(
    clean_rows: list[dict[str, str]],
) -> tuple[list[dict[str, str]], dict]:
    """Return (flagged rows for unusual_amounts.csv, check summary)."""
    amounts = sorted(Decimal(row["amount_pkr"]) for row in clean_rows)
    summary: dict = {
        "method": UNUSUAL_METHOD,
        "status": "insufficient_data",
        "clean_rows": len(amounts),
        "minimum_rows_needed": MIN_ROWS_FOR_UNUSUAL_CHECK,
        "median_pkr": None,
        "q1_pkr": None,
        "q3_pkr": None,
        "iqr_pkr": None,
        "lower_bound_pkr": None,
        "upper_bound_pkr": None,
        "flagged_rows": 0,
        "note": None,
    }
    if amounts:
        summary["median_pkr"] = _decimal_text(_quantile(amounts, Decimal("0.5")))
    if len(amounts) < MIN_ROWS_FOR_UNUSUAL_CHECK:
        summary["note"] = (
            f"Only {len(amounts)} clean row(s); at least "
            f"{MIN_ROWS_FOR_UNUSUAL_CHECK} are needed before quartiles mean "
            "anything, so no amount was flagged."
        )
        return [], summary

    q1 = _quantile(amounts, Decimal("0.25"))
    q3 = _quantile(amounts, Decimal("0.75"))
    iqr = q3 - q1
    summary.update(
        q1_pkr=_decimal_text(q1), q3_pkr=_decimal_text(q3),
        iqr_pkr=_decimal_text(iqr),
    )
    median = Decimal(summary["median_pkr"])
    if iqr == 0 and median == 0:
        summary["status"] = "zero_spread"
        summary["note"] = (
            "The interquartile range and the median are both zero, so "
            "neither IQR fences nor the ten-times-the-median fallback can "
            "say anything useful; no amount was flagged."
        )
        return [], summary
    if iqr == 0:
        lower, upper = median / 10, median * 10
        summary.update(
            status="evaluated_zero_iqr_fallback",
            lower_bound_pkr=_decimal_text(lower),
            upper_bound_pkr=_decimal_text(upper),
            note=(
                "The interquartile range is zero (at least half the clean "
                "sales have the same amount), so the conservative fallback "
                "was used: only amounts more than ten times the median, or "
                "under a tenth of it, are flagged."
            ),
        )
    else:
        lower = q1 - IQR_MULTIPLIER * iqr
        upper = q3 + IQR_MULTIPLIER * iqr
        summary.update(
            status="evaluated",
            lower_bound_pkr=_decimal_text(lower),
            upper_bound_pkr=_decimal_text(upper),
            note=(
                "Bounds are 1.5*IQR fences, not an ordinary price range; "
                "a lower fence below zero simply means no non-negative "
                "sale can cross it."
            ),
        )

    flagged = []
    for row in clean_rows:
        amount = Decimal(row["amount_pkr"])
        if amount > upper:
            reason = "above_upper_bound"
        elif amount < lower:
            reason = "below_lower_bound"
        else:
            continue
        flagged.append(
            {
                "source_file": row.get("source_file", ""),
                "source_row": row["source_row"],
                "customer_name": row["customer_name"],
                "phone": row["phone"],
                "city": row["city"],
                "order_date": row["order_date"],
                "amount_pkr": row["amount_pkr"],
                "median_pkr": summary["median_pkr"],
                "lower_bound_pkr": summary["lower_bound_pkr"],
                "upper_bound_pkr": summary["upper_bound_pkr"],
                "reason": reason,
            }
        )
    summary["flagged_rows"] = len(flagged)
    return flagged, summary


# --------------------------------------------------------------------------
# Inactive repeat customers
# --------------------------------------------------------------------------

def _parse_as_of(value: str | date | None) -> date | None:
    if value is None or isinstance(value, date):
        return value
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("--as-of must be an ISO date such as 2026-04-30.") from None
    if parsed.isoformat() != value:
        raise ValueError("--as-of must be an ISO date such as 2026-04-30.")
    return parsed


def find_inactive_customers(
    clean_rows: list[dict[str, str]],
    inactive_days: int = 90,
    as_of: str | date | None = None,
) -> tuple[list[dict[str, str]], dict]:
    """Repeat customers whose last clean order is old enough to review.

    Sorted by days since last order (most inactive first), then total
    spent (highest value first), then phone for a stable order.
    ``typical_gap_days`` is the median gap between that phone's clean
    order dates; with at least two orders it is always computable,
    including zero when orders share a date.
    """
    if isinstance(inactive_days, bool) or not isinstance(inactive_days, int) \
            or inactive_days < 1:
        raise ValueError("--inactive-days must be a positive whole number.")
    supplied_as_of = _parse_as_of(as_of)
    by_phone: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in clean_rows:
        if row.get("phone"):
            by_phone[row["phone"]].append(row)
    repeat = {phone: rows for phone, rows in by_phone.items() if len(rows) >= 2}
    latest = max(
        (date.fromisoformat(row["order_date"]) for row in clean_rows),
        default=None,
    )
    effective_as_of = supplied_as_of or latest

    inactive: list[dict[str, str]] = []
    if effective_as_of is not None:
        for phone, rows in repeat.items():
            dates = sorted(date.fromisoformat(row["order_date"]) for row in rows)
            days_since = (effective_as_of - dates[-1]).days
            if days_since < inactive_days:
                continue
            total = sum(
                (Decimal(row["amount_pkr"]) for row in rows), Decimal(0)
            )
            average = (total / len(rows)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            gaps = [
                (later - earlier).days
                for earlier, later in zip(dates, dates[1:])
            ]
            typical_gap = median(gaps)
            source_files: list[str] = []
            for row in sorted(
                rows,
                key=lambda r: (
                    int(r.get("_input_index", 0)), int(r["source_row"])
                ),
            ):
                source = row.get("source_file", "")
                if source and source not in source_files:
                    source_files.append(source)
            inactive.append({
                "phone": phone,
                "names_seen": ";".join(sorted({r["customer_name"] for r in rows})),
                "cities_seen": ";".join(sorted(
                    {r["city"] for r in rows if r.get("city")}
                )),
                "order_count": str(len(rows)),
                "total_spent_pkr": _decimal_text(total),
                "average_order_pkr": _decimal_text(average),
                "first_order_date": dates[0].isoformat(),
                "last_order_date": dates[-1].isoformat(),
                "days_since_last_order": str(days_since),
                "typical_gap_days": _decimal_text(Decimal(str(typical_gap))),
                "source_files": ";".join(source_files),
            })
    inactive.sort(key=lambda c: (
        -int(c["days_since_last_order"]),
        -Decimal(c["total_spent_pkr"]),
        c["phone"],
    ))
    summary = {
        "definition": INACTIVE_DEFINITION,
        "inactive_days": inactive_days,
        "as_of": effective_as_of.isoformat() if effective_as_of else None,
        "as_of_source": (
            "user_supplied" if supplied_as_of
            else "latest_clean_order_date" if latest else "no_clean_rows"
        ),
        "minimum_orders": 2,
        "repeat_customers_considered": len(repeat),
        "inactive_customers": len(inactive),
        "inactive_total_spent_pkr": _decimal_text(sum(
            (Decimal(c["total_spent_pkr"]) for c in inactive), Decimal(0)
        )),
        "sort": (
            "days_since_last_order descending, total_spent_pkr descending, "
            "phone ascending"
        ),
    }
    return inactive, summary


# --------------------------------------------------------------------------
# Business report
# --------------------------------------------------------------------------

def build_business_report(
    *,
    input_file: str,
    metadata: dict,
    input_rows: int,
    clean_rows: list[dict[str, str]],
    rejected_rows: list[dict[str, str]],
    rejection_reasons: dict[str, int],
    duplicate_candidate_groups: int,
    unusual_summary: dict,
    inputs: list[dict] | None = None,
    inactive_customers: list[dict[str, str]] | None = None,
    inactive_summary: dict | None = None,
) -> dict:
    """Totals and breakdowns from the clean rows only, exactly reconciled.

    Rejected rows contribute nothing to sales figures (their amounts may
    not even parse); they are reported as data-quality problems instead.
    A "repeat customer" is defined honestly as one canonical phone number
    with two or more clean orders: a phone can be shared, and one person
    can change numbers, so this is repeat business by phone, not proof of
    identity. Duplicate candidates are not merged first, so a
    double-entered order a human has not yet removed is still counted.
    """
    total = sum((Decimal(r["amount_pkr"]) for r in clean_rows), Decimal(0))

    by_month: dict[str, list] = defaultdict(lambda: [0, Decimal(0)])
    by_city: dict[str | None, list] = defaultdict(lambda: [0, Decimal(0)])
    by_phone: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in clean_rows:
        amount = Decimal(row["amount_pkr"])
        month = by_month[row["order_date"][:7]]  # ISO date -> YYYY-MM
        month[0] += 1
        month[1] += amount
        city = by_city[row["city"] or None]  # blank city stays visible
        city[0] += 1
        city[1] += amount
        by_phone[row["phone"]].append(row)

    repeat_customers = []
    for phone, rows in by_phone.items():
        if len(rows) < 2:
            continue
        dates = sorted(r["order_date"] for r in rows)
        repeat_customers.append(
            {
                "phone": phone,
                "names_seen": sorted({r["customer_name"] for r in rows}),
                "orders": len(rows),
                "total_pkr": _decimal_text(
                    sum((Decimal(r["amount_pkr"]) for r in rows), Decimal(0))
                ),
                "first_order_date": dates[0],
                "last_order_date": dates[-1],
            }
        )
    repeat_customers.sort(key=lambda c: (-Decimal(c["total_pkr"]), c["phone"]))

    sales_by_month = [
        {"month": month, "orders": count, "total_pkr": _decimal_text(amount)}
        for month, (count, amount) in sorted(by_month.items())
    ]
    sales_by_city = [
        {"city": city, "orders": count, "total_pkr": _decimal_text(amount)}
        for city, (count, amount) in sorted(
            by_city.items(), key=lambda item: (-item[1][1], item[0] or "")
        )
    ]
    dates = sorted(r["order_date"] for r in clean_rows)
    month_total = sum((v[1] for v in by_month.values()), Decimal(0))
    city_total = sum((v[1] for v in by_city.values()), Decimal(0))

    if inactive_customers is None or inactive_summary is None:
        inactive_customers, inactive_summary = find_inactive_customers(clean_rows)
    return {
        "input_file": input_file,
        "input_files": inputs or [{
            "source_file": input_file,
            "input_format": metadata.get("input_format"),
            "sheet": metadata.get("sheet"),
            "header_row": metadata.get("header_row"),
            "input_rows": input_rows,
            "clean_rows": len(clean_rows),
            "rejected_rows": len(rejected_rows),
        }],
        "input_format": metadata.get("input_format"),
        "sheet": metadata.get("sheet"),
        "header_row": metadata.get("header_row"),
        "money_note": (
            "PKR values are Decimal strings computed after parsing, from "
            "clean rows only; rejected rows are excluded from sales "
            "figures. Excel stores numbers as binary floats, so precision "
            "Excel already discarded cannot be recovered."
        ),
        "input_rows": input_rows,
        "clean_rows": len(clean_rows),
        "rejected_rows": len(rejected_rows),
        "total_sales_pkr": _decimal_text(total),
        "clean_order_date_range": (
            {"first": dates[0], "last": dates[-1]} if dates else None
        ),
        "sales_by_month": sales_by_month,
        "sales_by_city": sales_by_city,
        "repeat_customer_definition": (
            "One canonical phone number with two or more clean orders. A "
            "phone can be shared and a person can change numbers, so this "
            "is repeat business by phone, not proof of identity."
        ),
        "repeat_customers": repeat_customers,
        "inactive_customer_summary": inactive_summary,
        "inactive_customers": inactive_customers,
        "data_quality": {
            "rejected_rows": len(rejected_rows),
            # Occurrences, not rows: one row can have several reasons,
            # so these can sum to more than the rejected-row count.
            "rejection_reason_occurrences": rejection_reasons,
            "blank_rows_ignored": metadata.get("blank_rows_ignored", 0),
            "footer_rows_ignored": metadata.get("footer_rows_ignored", 0),
            "duplicate_candidate_groups": duplicate_candidate_groups,
            "unusual_amount_check": unusual_summary,
        },
        "reconciliation": {
            "clean_plus_rejected_equals_input": (
                len(clean_rows) + len(rejected_rows) == input_rows
            ),
            "month_totals_equal_total_sales": month_total == total,
            "city_totals_equal_total_sales": city_total == total,
            "month_orders_equal_clean_rows": (
                sum(v[0] for v in by_month.values()) == len(clean_rows)
            ),
            "city_orders_equal_clean_rows": (
                sum(v[0] for v in by_city.values()) == len(clean_rows)
            ),
        },
    }


def _pkr(text: str) -> str:
    return f"Rs {format(Decimal(text), ',f')}"


def _md(text: str) -> str:
    return text.replace("|", "\\|")


def business_report_markdown(report: dict) -> str:
    lines = ["# Business report", ""]
    input_files = report.get("input_files") or []
    if len(input_files) == 1:
        only = input_files[0]
        lines.append(
            f"- Input file: `{only['source_file']}` ({only['input_format']}"
            + (f", sheet `{only['sheet']}`" if only.get("sheet") else "")
            + f", heading row {only['header_row']})"
        )
    else:
        lines.append(f"- Input files merged: {len(input_files)}")
        for item in input_files:
            lines.append(
                f"  - `{item['source_file']}` ({item['input_format']}"
                + (f", sheet `{item['sheet']}`" if item.get("sheet") else "")
                + f", heading row {item['header_row']}; "
                f"input {item['input_rows']}, clean {item['clean_rows']}, "
                f"rejected {item['rejected_rows']})"
            )
    lines += [
        f"- Input rows: {report['input_rows']} "
        f"(clean {report['clean_rows']}, rejected {report['rejected_rows']})",
        f"- **Total sales from clean rows: {_pkr(report['total_sales_pkr'])}**",
    ]
    if report["clean_order_date_range"]:
        span = report["clean_order_date_range"]
        lines.append(f"- Clean order dates: {span['first']} to {span['last']}")
    lines += [
        "",
        "Sales figures use clean rows only. Rejected rows, possible "
        "duplicates and unusual amounts are listed under data quality; "
        "nothing was deleted or merged automatically, so a double-entered "
        "order a human has not removed yet is still counted here.",
        "",
        "## Sales by month",
        "",
    ]
    if report["sales_by_month"]:
        lines += ["| Month | Orders | Sales |", "|---|---:|---:|"]
        lines += [
            f"| {r['month']} | {r['orders']} | {_pkr(r['total_pkr'])} |"
            for r in report["sales_by_month"]
        ]
    else:
        lines.append("No clean rows, so there are no sales to report.")
    lines += ["", "## Sales by city", ""]
    if report["sales_by_city"]:
        lines += ["| City | Orders | Sales |", "|---|---:|---:|"]
        lines += [
            f"| {_md(r['city']) if r['city'] else '(blank)'} | {r['orders']} "
            f"| {_pkr(r['total_pkr'])} |"
            for r in report["sales_by_city"]
        ]
    else:
        lines.append("No clean rows, so there are no sales to report.")

    lines += [
        "",
        "## Repeat customers (by phone number)",
        "",
        report["repeat_customer_definition"],
        "",
    ]
    if report["repeat_customers"]:
        lines += [
            "| Phone | Names seen | Orders | Sales | First | Last |",
            "|---|---|---:|---:|---|---|",
        ]
        lines += [
            f"| {c['phone']} | {_md(', '.join(c['names_seen']))} | {c['orders']} "
            f"| {_pkr(c['total_pkr'])} | {c['first_order_date']} "
            f"| {c['last_order_date']} |"
            for c in report["repeat_customers"]
        ]
    else:
        lines.append("No phone number has two or more clean orders.")

    inactive_summary = report.get("inactive_customer_summary") or {}
    inactive = report.get("inactive_customers") or []
    lines += [
        "",
        "## Inactive repeat customers",
        "",
        inactive_summary.get("definition", INACTIVE_DEFINITION),
        "",
        f"- Threshold: at least {inactive_summary.get('inactive_days', 90)} "
        f"days before as-of date {inactive_summary.get('as_of') or '(none)'} "
        f"({inactive_summary.get('as_of_source', 'latest_clean_order_date')})",
        f"- Inactive repeat customers: {len(inactive)} "
        "(see `inactive_customers.csv`; sorted most inactive first, then "
        "highest total spent)",
    ]
    if inactive:
        lines += [
            "",
            "| Phone | Names seen | Orders | Total spent | Last order | Days since | Typical gap |",
            "|---|---|---:|---:|---|---:|---:|",
        ]
        lines += [
            f"| {c['phone']} | {_md(c['names_seen'].replace(';', ', '))} "
            f"| {c['order_count']} | {_pkr(c['total_spent_pkr'])} "
            f"| {c['last_order_date']} | {c['days_since_last_order']} "
            f"| {c['typical_gap_days']} |"
            for c in inactive
        ]

    quality = report["data_quality"]
    unusual = quality["unusual_amount_check"]
    lines += [
        "",
        "## Data quality problems",
        "",
        f"- Rejected rows: {quality['rejected_rows']} "
        "(see `rejected.csv` for each row as read and its reasons; native Excel dates/numbers appear as ISO/plain text)",
    ]
    lines.append("  - Reason occurrences (one row can have several reasons):")
    lines += [
        f"    - `{reason}`: {count}"
        for reason, count in quality["rejection_reason_occurrences"].items()
    ] or ["  - none"]
    lines += [
        f"- Blank rows ignored: {quality['blank_rows_ignored']}",
        f"- Footer/note rows below the table (preserved in the audit): "
        f"{quality['footer_rows_ignored']}",
        f"- Possible duplicate groups for human review: "
        f"{quality['duplicate_candidate_groups']} (see `duplicates.csv`)",
    ]
    if unusual["status"].startswith("evaluated"):
        if unusual["status"] == "evaluated_zero_iqr_fallback":
            bounds = (
                f"zero-IQR fallback fences {_pkr(unusual['lower_bound_pkr'])} "
                f"to {_pkr(unusual['upper_bound_pkr'])} "
                "(a tenth of, to ten times, the median)"
            )
        elif Decimal(unusual["lower_bound_pkr"]) < 0:
            bounds = (
                "the lower 1.5*IQR fence is below Rs 0 (so no non-negative "
                f"sale can cross it) and the upper fence is "
                f"{_pkr(unusual['upper_bound_pkr'])}"
            )
        else:
            bounds = (
                f"1.5*IQR fences {_pkr(unusual['lower_bound_pkr'])} to "
                f"{_pkr(unusual['upper_bound_pkr'])}"
            )
        lines.append(
            f"- Unusual amounts flagged for human review: "
            f"{unusual['flagged_rows']} (see `unusual_amounts.csv`). "
            f"Median sale {_pkr(unusual['median_pkr'])}; {bounds}. "
            "Fences are a statistics rule, not an ordinary price range. "
            "Unusual means different from the other sales in this file, "
            "not wrong and not fraud."
        )
        if unusual.get("note"):
            lines.append(f"  - {unusual['note']}")
    else:
        lines.append(f"- Unusual-amount check: {unusual['note']}")

    checks = report["reconciliation"]
    lines += [
        "",
        "## Reconciliation",
        "",
        *[f"- {name.replace('_', ' ')}: {ok}" for name, ok in checks.items()],
        "",
    ]
    return "\n".join(lines)
