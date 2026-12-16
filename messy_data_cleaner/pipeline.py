"""End-to-end pipeline: messy CSV or Excel in, audited outputs out.

Row accounting is the core guarantee: every data row ends up in exactly
one of ``clean.csv`` or ``rejected.csv``; title, blank and footer rows
are counted separately in the audit (footers with their values).
Columns beyond the canonical six -- Product, Quantity, Invoice No,
Notes, unheaded Excel columns, CSV fields beyond the headings -- are
preserved in the outputs, not dropped.  Duplicate candidates and
unusual amounts are reported for human review and are never deleted,
and a business report is built from the clean rows.  Rules and simple
statistics only; no machine learning is needed for any of this.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from .analysis import (
    UNUSUAL_HEADERS,
    build_business_report,
    business_report_markdown,
    find_unusual_amounts,
)
from .duplicates import DUPLICATE_HEADERS, find_duplicate_candidates
from .inputs import load_input
from .normalize import (
    ALL_FIELDS,
    clean_amount,
    clean_city,
    clean_date,
    clean_email,
    clean_name,
    clean_phone,
)

CLEANERS = {
    "customer_name": clean_name,
    "phone": clean_phone,
    "email": clean_email,
    "city": clean_city,
    "order_date": clean_date,
    "amount_pkr": clean_amount,
}

CLEAN_HEADERS = ["source_row", *ALL_FIELDS]
OUTPUT_NAMES = [
    "clean.csv", "rejected.csv", "duplicates.csv", "unusual_amounts.csv",
    "audit.json", "audit.md", "business_report.json", "business_report.md",
]
DATE_POLICY = (
    "Text numeric dates are day-first (Pakistani convention): "
    "12/03/2026 = 2026-03-12, including text datetimes such as "
    "12/03/2026 14:30 (time validated, date kept). ISO and named-month "
    "dates are accepted as written, and native Excel dates are used as "
    "stored."
)
COUNTING_NOTE = (
    "input_rows counts data rows only, the same way for CSV and Excel. "
    "Title rows above the headings, blank rows up to the last data row, "
    "and footer/note rows are counted separately; footer values are "
    "preserved in footer_rows. Rejection reasons are occurrences: one "
    "row can have several, so they can sum to more than rejected_rows. "
    "Field-change counts cover clean rows only."
)
REJECTED_VALUES_NOTE = (
    "Rejected rows are shown as read. For CSV that is the original text; "
    "native Excel dates and numbers appear as ISO/plain text, because "
    "that is what the workbook stored."
)
FORMULA_SAFETY_NOTE = (
    "CSV text cells starting with =, +, - or @ are prefixed with an "
    "apostrophe so spreadsheet software cannot run them as formulas. "
    "Canonical +92 phone numbers are the one exception."
)


def _output_names(headers: list[str], reserved: list[str], prefix: str) -> dict[str, str]:
    """Stable output heading per input heading, collisions renamed."""
    used = set(reserved)
    names = {}
    for header in headers:
        name = header if header not in used else f"{prefix}: {header}"
        base, n = name, 2
        while name in used:
            name, n = f"{base} ({n})", n + 1
        used.add(name)
        names[header] = name
    return names


def _check_outputs(input_path: Path, outdir: Path, force: bool) -> None:
    resolved_input = input_path.resolve()
    for name in OUTPUT_NAMES:
        target = outdir / name
        same = target.resolve() == resolved_input or (
            target.exists() and input_path.exists()
            and os.path.samefile(target, input_path)
        )
        if same:
            raise ValueError(
                f"Refusing to overwrite the input file: {target} is the "
                "input. Choose a different --outdir."
            )
    existing = [n for n in OUTPUT_NAMES if (outdir / n).exists()]
    if existing and not force:
        raise ValueError(
            f"Outputs already exist in {outdir}: {', '.join(existing)}. "
            "Choose another --outdir, or pass --force to replace them."
        )


def clean_file(
    input_path: str | Path,
    outdir: str | Path,
    sheet: str | None = None,
    header_row: int | None = None,
    encoding: str | None = None,
    force: bool = False,
) -> dict:
    """Clean one CSV or .xlsx file, write all outputs, return the audit dict.

    ``sheet`` is Excel only, ``encoding`` CSV only; ``header_row`` works
    for both.  Existing outputs are replaced only with ``force``, and
    the input file itself is never overwritten.
    """
    input_path = Path(input_path)
    outdir = Path(outdir)
    _check_outputs(input_path, outdir, force)
    table = load_input(
        input_path, sheet=sheet, header_row=header_row, encoding=encoding
    )
    headers, mapping, raw_rows = table.headers, table.mapping, table.rows
    extra_headers = [h for h in headers if h not in mapping.values()]
    extra_names = _output_names(extra_headers, CLEAN_HEADERS, "extra")
    rejected_names = _output_names(headers, ["source_row", "reasons"], "input")

    clean_rows: list[dict[str, str]] = []
    rejected_rows: list[dict[str, str]] = []
    reason_counts: Counter[str] = Counter()
    change_counts: Counter[str] = Counter()

    for line_number, raw in raw_rows:
        cleaned: dict[str, str] = {"source_row": str(line_number)}
        reasons = []
        changed_fields = []
        for field in ALL_FIELDS:
            source_header = mapping.get(field)
            value = raw[source_header] if source_header else ""
            try:
                cleaned[field] = CLEANERS[field](value)
            except ValueError as exc:
                reasons.append(str(exc))
                cleaned[field] = ""
            else:
                if cleaned[field] != value.strip():
                    changed_fields.append(field)
        if reasons:
            reason_counts.update(reasons)
            rejected_rows.append({
                "source_row": str(line_number),
                "reasons": ";".join(reasons),
                **{rejected_names[h]: raw[h] for h in headers},
            })
        else:
            change_counts.update(changed_fields)
            # Product, Quantity, notes, unheaded data: kept as read.
            cleaned.update({extra_names[h]: raw[h] for h in extra_headers})
            clean_rows.append(cleaned)

    duplicates = find_duplicate_candidates(clean_rows)
    unusual, unusual_summary = find_unusual_amounts(clean_rows)
    rejection_reasons = dict(sorted(reason_counts.items()))
    report = build_business_report(
        input_file=input_path.name,
        metadata=table.metadata,
        input_rows=len(raw_rows),
        clean_rows=clean_rows,
        rejected_rows=rejected_rows,
        rejection_reasons=rejection_reasons,
        duplicate_candidate_groups=len(duplicates),
        unusual_summary=unusual_summary,
    )
    audit = {
        "input_file": input_path.name,
        **table.metadata,
        "date_policy": DATE_POLICY,
        "counting_note": COUNTING_NOTE,
        "rejected_values_note": REJECTED_VALUES_NOTE,
        "formula_safety_note": FORMULA_SAFETY_NOTE,
        "column_mapping": mapping,
        "preserved_extra_columns": extra_names,
        "input_rows": len(raw_rows),
        "clean_rows": len(clean_rows),
        "rejected_rows": len(rejected_rows),
        "duplicate_candidate_groups": len(duplicates),
        "unusual_amount_rows": len(unusual),
        "unusual_amount_check": unusual_summary,
        "total_sales_pkr": report["total_sales_pkr"],
        "row_accounting_ok": len(clean_rows) + len(rejected_rows) == len(raw_rows),
        "rejection_reason_occurrences": rejection_reasons,
        "field_change_counts_clean_rows": {
            field: change_counts.get(field, 0) for field in ALL_FIELDS
        },
    }

    outdir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".messy-cleaner-", dir=outdir))
    try:
        _write_csv(staging / "clean.csv",
                   CLEAN_HEADERS + [extra_names[h] for h in extra_headers],
                   clean_rows)
        _write_csv(staging / "rejected.csv",
                   ["source_row", "reasons"]
                   + [rejected_names[h] for h in headers], rejected_rows)
        _write_csv(staging / "duplicates.csv", DUPLICATE_HEADERS, duplicates)
        _write_csv(staging / "unusual_amounts.csv", UNUSUAL_HEADERS, unusual)
        (staging / "audit.json").write_text(
            json.dumps(audit, indent=2) + "\n", encoding="utf-8")
        (staging / "audit.md").write_text(_audit_markdown(audit), encoding="utf-8")
        (staging / "business_report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
        (staging / "business_report.md").write_text(
            business_report_markdown(report), encoding="utf-8")
        for name in OUTPUT_NAMES:  # each file lands atomically
            os.replace(staging / name, outdir / name)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return audit


_PHONE_RE = re.compile(r"\+92\d{10}(?:;\+92\d{10})*")


def _safe_cell(header: str, value: str) -> str:
    """Neutralize spreadsheet-formula injection in one CSV text cell."""
    if header in ("phone", "phones") and _PHONE_RE.fullmatch(value or ""):
        return value
    if value and (value[0] in "\t\r" or value.lstrip()[:1] in ("=", "+", "-", "@")):
        return "'" + value
    return value


def _write_csv(path: Path, headers: list[str], rows: list[dict[str, str]]) -> None:
    display = [_safe_cell("", h) for h in headers]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(display)
        for row in rows:
            writer.writerow([_safe_cell(h, row.get(h, "")) for h in headers])


def _audit_markdown(audit: dict) -> str:
    reasons = audit["rejection_reason_occurrences"] or {"none": 0}
    changes = audit["field_change_counts_clean_rows"]
    check = audit["unusual_amount_check"]
    lines = [
        "# Cleaning audit",
        "",
        f"- Input file: `{audit['input_file']}` ({audit['input_format']}"
        + (f", sheet `{audit['sheet']}`" if audit.get("sheet") else "")
        + f", heading row {audit['header_row']})",
    ]
    if audit.get("encoding"):
        lines.append(f"- CSV encoding: {audit['encoding']}; "
                     f"delimiter: {audit['delimiter']}")
    if audit.get("hidden_sheets_ignored"):
        lines.append(f"- Hidden sheets ignored: {audit['hidden_sheets_ignored']}")
    if audit.get("discovery_problems"):
        lines.append("- Plausible but unusable heading rows passed over: "
                     + "; ".join(audit["discovery_problems"]))
    lines += [
        f"- Title rows skipped: {audit.get('title_rows_skipped', 0)}",
        f"- Blank rows ignored: {audit['blank_rows_ignored']}",
        f"- Footer/note rows (values preserved in `audit.json`): "
        f"{audit.get('footer_rows_ignored', 0)}",
        f"- Counting: {audit['counting_note']}",
        f"- Date policy: {audit['date_policy']}",
        f"- Rejected values: {audit['rejected_values_note']}",
        f"- Formula safety: {audit['formula_safety_note']}",
        f"- Input data rows: {audit['input_rows']}",
        f"- Clean rows: {audit['clean_rows']}",
        f"- Rejected rows: {audit['rejected_rows']}",
        f"- Duplicate candidate groups (for human review, not deleted): "
        f"{audit['duplicate_candidate_groups']}",
        f"- Unusual amounts flagged for human review (not deleted): "
        f"{audit['unusual_amount_rows']} ({check['status']})",
    ]
    if check.get("note"):
        lines.append(f"  - {check['note']}")
    lines += [
        f"- Total sales from clean rows (PKR): {audit['total_sales_pkr']}",
        f"- Every data row accounted for: {audit['row_accounting_ok']}",
        "",
        "## Column mapping",
        "",
        *[f"- `{f}` ← `{h}`" for f, h in audit["column_mapping"].items()],
        "",
        "Preserved extra columns (input heading → output heading): "
        + (", ".join(f"`{k}` → `{v}`"
                     for k, v in audit["preserved_extra_columns"].items())
           or "none"),
    ]
    if audit.get("rows_with_extra_fields"):
        lines.append(
            f"Rows with fields beyond the headings, preserved under "
            f"{audit['extra_field_columns']}: {audit['rows_with_extra_fields']}"
        )
    lines += [
        "",
        "## Rejection reason occurrences",
        "",
        "One row can have several reasons, so these can sum to more than "
        "the rejected-row count.",
        "",
        *[f"- `{reason}`: {count}" for reason, count in reasons.items()],
        "",
        "## Fields changed during cleaning (clean rows only)",
        "",
        *[f"- `{field}`: {count}" for field, count in changes.items()],
        "",
    ]
    return "\n".join(lines)
