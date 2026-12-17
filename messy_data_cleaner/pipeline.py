"""End-to-end pipeline: messy CSV/Excel files in, audited outputs out.

One or more input files (for example January, February and March) are
cleaned with the same rules and merged.  Every clean/rejected row keeps
its ``source_file`` and ``source_row``; duplicate and unusual-amount
checks run on the combined clean rows, so problems across months are
found.  Row accounting is the core guarantee: every data row from every
input ends up in exactly one of ``clean.csv`` or ``rejected.csv``; title,
blank and footer rows are counted separately in the audit (footers with
their values).  Extra columns are the union across inputs, blank where a
file does not have that column.  Duplicate candidates, unusual amounts
and inactive repeat customers are reported for human review and are
never deleted or merged automatically.  Rules and simple statistics
only; no machine learning is needed for any of this.
"""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Iterable

from .analysis import (
    INACTIVE_HEADERS,
    UNUSUAL_HEADERS,
    build_business_report,
    business_report_markdown,
    find_inactive_customers,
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

CLEAN_HEADERS = ["source_file", "source_row", *ALL_FIELDS]
OUTPUT_NAMES = [
    "clean.csv", "rejected.csv", "duplicates.csv", "unusual_amounts.csv",
    "inactive_customers.csv", "audit.json", "audit.md",
    "business_report.json", "business_report.md",
]
DATE_POLICY = (
    "Text numeric dates are day-first (Pakistani convention): "
    "12/03/2026 = 2026-03-12, including text datetimes such as "
    "12/03/2026 14:30 (time validated, date kept). ISO and named-month "
    "dates are accepted as written, and native Excel dates are used as "
    "stored."
)
COUNTING_NOTE = (
    "input_rows counts data rows only, the same way for CSV and Excel, "
    "combined across all input files. Title rows above the headings, "
    "blank rows up to the last data row, and footer/note rows are "
    "counted separately per input; footer values are preserved in "
    "footer_rows with their source_file. Rejection reasons are "
    "occurrences: one row can have several, so they can sum to more "
    "than rejected_rows. Field-change counts cover clean rows only."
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
MULTI_INPUT_NOTE = (
    "Each input file is discovered independently (sheet/headings). "
    "--header-row applies to every input; --sheet is accepted only when "
    "every input is .xlsx and --encoding only when every input is .csv, "
    "so an option is never silently ignored for part of a mixed run. "
    "Extra columns and rejected raw headings are the union across "
    "inputs, blank where a file lacks that column. Duplicate, "
    "unusual-amount and inactive-customer checks run on the combined "
    "clean rows."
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


def _check_outputs(input_paths: list[Path], outdir: Path, force: bool) -> None:
    for name in OUTPUT_NAMES:
        target = outdir / name
        for input_path in input_paths:
            same = target.resolve() == input_path.resolve() or (
                target.exists() and input_path.exists()
                and os.path.samefile(target, input_path)
            )
            if same:
                raise ValueError(
                    f"Refusing to overwrite the input file: {target} is "
                    f"input {input_path}. Choose a different --outdir."
                )
    existing = [n for n in OUTPUT_NAMES if (outdir / n).exists()]
    if existing and not force:
        raise ValueError(
            f"Outputs already exist in {outdir}: {', '.join(existing)}. "
            "Choose another --outdir, or pass --force to replace them."
        )


def _source_labels(input_paths: list[Path]) -> list[str]:
    """Basenames, disambiguated stably when different folders collide."""
    basename_counts = Counter(path.name for path in input_paths)
    labels = []
    for path in input_paths:
        if basename_counts[path.name] == 1:
            labels.append(path.name)
        elif path.parent.name:
            labels.append(f"{path.parent.name}/{path.name}")
        else:
            labels.append(path.name)
    # Same parent folder name too (a/shop/sales.csv, b/shop/sales.csv),
    # or the same file passed twice: number them in input order.
    label_counts = Counter(labels)
    seen: Counter[str] = Counter()
    unique = []
    for label in labels:
        if label_counts[label] == 1:
            unique.append(label)
        else:
            seen[label] += 1
            unique.append(f"{label} ({seen[label]})")
    return unique


def _validate_run_options(
    input_paths: list[Path],
    sheet: str | None,
    encoding: str | None,
    inactive_days: int,
    as_of: str | date | None,
) -> None:
    suffixes = [path.suffix.lower() for path in input_paths]
    if sheet is not None and any(suffix != ".xlsx" for suffix in suffixes):
        raise ValueError(
            "--sheet only applies to Excel (.xlsx) input, and only when "
            "every input is .xlsx; remove it for a mixed CSV/XLSX run so "
            "each workbook's table is discovered independently."
        )
    if encoding is not None and any(suffix != ".csv" for suffix in suffixes):
        raise ValueError(
            "--encoding only applies to CSV input, and only when every "
            "input is .csv; remove it for a mixed CSV/XLSX run."
        )
    if isinstance(inactive_days, bool) or not isinstance(inactive_days, int) \
            or inactive_days < 1:
        raise ValueError("--inactive-days must be a positive whole number.")
    if isinstance(as_of, str):
        try:
            parsed = date.fromisoformat(as_of)
        except ValueError:
            raise ValueError(
                "--as-of must be an ISO date such as 2026-04-30."
            ) from None
        if parsed.isoformat() != as_of:
            raise ValueError("--as-of must be an ISO date such as 2026-04-30.")


def clean_files(
    input_paths: Iterable[str | Path],
    outdir: str | Path,
    sheet: str | None = None,
    header_row: int | None = None,
    encoding: str | None = None,
    force: bool = False,
    inactive_days: int = 90,
    as_of: str | date | None = None,
) -> dict:
    """Clean and merge one or more CSV/.xlsx files; return the audit dict.

    ``header_row`` applies to every input.  ``sheet`` is accepted only
    when every input is .xlsx and ``encoding`` only when every input is
    .csv.  Existing outputs are replaced only with ``force``, and no
    input file is ever overwritten.
    """
    paths = [Path(path) for path in input_paths]
    if not paths:
        raise ValueError("At least one input file is required.")
    outdir = Path(outdir)
    _validate_run_options(paths, sheet, encoding, inactive_days, as_of)
    _check_outputs(paths, outdir, force)
    labels = _source_labels(paths)

    tables = []
    for path in paths:
        try:
            tables.append(load_input(
                path, sheet=sheet, header_row=header_row, encoding=encoding
            ))
        except (OSError, ValueError) as exc:
            raise type(exc)(f"{path.name}: {exc}") from exc

    # Union of extra columns and of rejected raw headings, in the order
    # first seen across inputs.  A file without a column leaves it blank.
    extra_union: list[str] = []
    rejected_union: list[str] = []
    for table in tables:
        for header in table.headers:
            if header not in rejected_union:
                rejected_union.append(header)
            if header not in table.mapping.values() \
                    and header not in extra_union:
                extra_union.append(header)
    extra_names = _output_names(extra_union, CLEAN_HEADERS, "extra")
    rejected_names = _output_names(
        rejected_union, ["source_file", "source_row", "reasons"], "input"
    )

    clean_rows: list[dict[str, str]] = []
    rejected_rows: list[dict[str, str]] = []
    reason_counts: Counter[str] = Counter()
    change_counts: Counter[str] = Counter()
    inputs_audit: list[dict] = []

    for input_index, (path, label, table) in enumerate(zip(paths, labels, tables)):
        headers, mapping, raw_rows = table.headers, table.mapping, table.rows
        extra_headers = [h for h in headers if h not in mapping.values()]
        file_clean = file_rejected = 0
        file_reasons: Counter[str] = Counter()
        file_changes: Counter[str] = Counter()

        for line_number, raw in raw_rows:
            cleaned: dict[str, str] = {
                "source_file": label,
                "source_row": str(line_number),
                "_input_index": str(input_index),
            }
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
                file_reasons.update(reasons)
                rejected_rows.append({
                    "source_file": label,
                    "source_row": str(line_number),
                    "_input_index": str(input_index),
                    "reasons": ";".join(reasons),
                    **{rejected_names[h]: raw[h] for h in headers},
                })
                file_rejected += 1
            else:
                file_changes.update(changed_fields)
                # Product, Quantity, notes, unheaded data: kept as read.
                cleaned.update({extra_names[h]: raw[h] for h in extra_headers})
                clean_rows.append(cleaned)
                file_clean += 1

        reason_counts.update(file_reasons)
        change_counts.update(file_changes)
        footer_rows = [
            {"source_file": label, **footer}
            for footer in table.metadata.get("footer_rows", [])
        ]
        inputs_audit.append({
            "source_file": label,
            "input_file": path.name,
            "input_path": str(path),
            **{k: v for k, v in table.metadata.items() if k != "footer_rows"},
            "footer_rows": footer_rows,
            "column_mapping": mapping,
            "preserved_extra_columns": {
                h: extra_names[h] for h in extra_headers
            },
            "input_rows": len(raw_rows),
            "clean_rows": file_clean,
            "rejected_rows": file_rejected,
            "row_accounting_ok": file_clean + file_rejected == len(raw_rows),
            "rejection_reason_occurrences": dict(sorted(file_reasons.items())),
            "field_change_counts_clean_rows": {
                field: file_changes.get(field, 0) for field in ALL_FIELDS
            },
        })

    duplicates = find_duplicate_candidates(clean_rows)
    unusual, unusual_summary = find_unusual_amounts(clean_rows)
    inactive, inactive_summary = find_inactive_customers(
        clean_rows, inactive_days=inactive_days, as_of=as_of
    )
    rejection_reasons = dict(sorted(reason_counts.items()))
    total_input_rows = sum(item["input_rows"] for item in inputs_audit)
    formats = {item["input_format"] for item in inputs_audit}
    aggregate_metadata = {
        "input_format": formats.pop() if len(formats) == 1 else "mixed",
        "sheet": inputs_audit[0].get("sheet") if len(inputs_audit) == 1 else None,
        "header_row": (
            inputs_audit[0]["header_row"] if len(inputs_audit) == 1 else None
        ),
        "blank_rows_ignored": sum(
            item.get("blank_rows_ignored", 0) for item in inputs_audit
        ),
        "footer_rows_ignored": sum(
            item.get("footer_rows_ignored", 0) for item in inputs_audit
        ),
    }
    report_inputs = [{
        "source_file": item["source_file"],
        "input_format": item["input_format"],
        "sheet": item.get("sheet"),
        "header_row": item["header_row"],
        "input_rows": item["input_rows"],
        "clean_rows": item["clean_rows"],
        "rejected_rows": item["rejected_rows"],
    } for item in inputs_audit]
    report = build_business_report(
        input_file="; ".join(labels),
        metadata=aggregate_metadata,
        input_rows=total_input_rows,
        clean_rows=clean_rows,
        rejected_rows=rejected_rows,
        rejection_reasons=rejection_reasons,
        duplicate_candidate_groups=len(duplicates),
        unusual_summary=unusual_summary,
        inputs=report_inputs,
        inactive_customers=inactive,
        inactive_summary=inactive_summary,
    )
    audit = {
        "input_file": "; ".join(labels),
        "input_files": labels,
        "inputs": inputs_audit,
        "input_format": aggregate_metadata["input_format"],
        "sheet": aggregate_metadata["sheet"],
        "header_row": aggregate_metadata["header_row"],
        "multi_input_note": MULTI_INPUT_NOTE,
        "date_policy": DATE_POLICY,
        "counting_note": COUNTING_NOTE,
        "rejected_values_note": REJECTED_VALUES_NOTE,
        "formula_safety_note": FORMULA_SAFETY_NOTE,
        "column_mapping": (
            inputs_audit[0]["column_mapping"] if len(inputs_audit) == 1 else {}
        ),
        "column_mapping_by_file": {
            item["source_file"]: item["column_mapping"] for item in inputs_audit
        },
        "preserved_extra_columns": extra_names,
        "input_rows": total_input_rows,
        "clean_rows": len(clean_rows),
        "rejected_rows": len(rejected_rows),
        "duplicate_candidate_groups": len(duplicates),
        "unusual_amount_rows": len(unusual),
        "unusual_amount_check": unusual_summary,
        "inactive_customers": len(inactive),
        "inactive_customer_summary": inactive_summary,
        "total_sales_pkr": report["total_sales_pkr"],
        "row_accounting_ok": (
            len(clean_rows) + len(rejected_rows) == total_input_rows
            and all(item["row_accounting_ok"] for item in inputs_audit)
        ),
        "blank_rows_ignored": aggregate_metadata["blank_rows_ignored"],
        "footer_rows_ignored": aggregate_metadata["footer_rows_ignored"],
        "footer_rows": [
            footer for item in inputs_audit for footer in item["footer_rows"]
        ],
        "rejection_reason_occurrences": rejection_reasons,
        "field_change_counts_clean_rows": {
            field: change_counts.get(field, 0) for field in ALL_FIELDS
        },
    }
    if len(inputs_audit) == 1:
        # Keep the familiar single-file top-level discovery fields.
        only = inputs_audit[0]
        for key in (
            "encoding", "delimiter", "title_rows_skipped",
            "hidden_sheets_ignored", "discovery_problems",
            "extra_field_columns", "rows_with_extra_fields",
            "sheets_in_file", "selected_sheet_hidden",
        ):
            if key in only:
                audit[key] = only[key]

    outdir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".messy-cleaner-", dir=outdir))
    try:
        _write_csv(staging / "clean.csv",
                   CLEAN_HEADERS + [extra_names[h] for h in extra_union],
                   clean_rows)
        _write_csv(staging / "rejected.csv",
                   ["source_file", "source_row", "reasons"]
                   + [rejected_names[h] for h in rejected_union],
                   rejected_rows)
        _write_csv(staging / "duplicates.csv", DUPLICATE_HEADERS, duplicates)
        _write_csv(staging / "unusual_amounts.csv", UNUSUAL_HEADERS, unusual)
        _write_csv(staging / "inactive_customers.csv", INACTIVE_HEADERS, inactive)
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


def clean_file(
    input_path: str | Path | Iterable[str | Path],
    outdir: str | Path,
    sheet: str | None = None,
    header_row: int | None = None,
    encoding: str | None = None,
    force: bool = False,
    inactive_days: int = 90,
    as_of: str | date | None = None,
) -> dict:
    """Clean one file (or, given an iterable, merge several)."""
    if isinstance(input_path, (str, Path)):
        paths: Iterable[str | Path] = [input_path]
    else:
        paths = input_path
    return clean_files(
        paths, outdir, sheet=sheet, header_row=header_row,
        encoding=encoding, force=force, inactive_days=inactive_days,
        as_of=as_of,
    )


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
    inactive = audit["inactive_customer_summary"]
    lines = ["# Cleaning audit", "", "## Inputs", ""]
    for item in audit["inputs"]:
        lines.append(
            f"- `{item['source_file']}` ({item['input_format']}"
            + (f", sheet `{item['sheet']}`" if item.get("sheet") else "")
            + f", heading row {item['header_row']}): input "
            f"{item['input_rows']}, clean {item['clean_rows']}, rejected "
            f"{item['rejected_rows']}"
        )
        if item.get("encoding"):
            lines.append(f"  - CSV encoding: {item['encoding']}; "
                         f"delimiter: {item['delimiter']}")
        if item.get("hidden_sheets_ignored"):
            lines.append(
                f"  - Hidden sheets ignored: {item['hidden_sheets_ignored']}"
            )
        if item.get("discovery_problems"):
            lines.append(
                "  - Plausible but unusable heading rows passed over: "
                + "; ".join(item["discovery_problems"])
            )
        lines.append(
            f"  - Title rows skipped: {item.get('title_rows_skipped', 0)}; "
            f"blank rows ignored: {item['blank_rows_ignored']}; "
            f"footer/note rows: {item.get('footer_rows_ignored', 0)} "
            "(values preserved in `audit.json`)"
        )
        lines.append(
            "  - Column mapping: "
            + ", ".join(
                f"`{f}` ← `{h}`" for f, h in item["column_mapping"].items()
            )
        )
        lines.append(
            "  - Preserved extra columns: "
            + (", ".join(
                f"`{k}` → `{v}`"
                for k, v in item["preserved_extra_columns"].items()
            ) or "none")
        )
        if item.get("rows_with_extra_fields"):
            lines.append(
                f"  - Rows with fields beyond the headings, preserved "
                f"under {item['extra_field_columns']}: "
                f"{item['rows_with_extra_fields']}"
            )
    lines += [
        "",
        "## Combined",
        "",
        f"- Merging: {audit['multi_input_note']}",
        f"- Counting: {audit['counting_note']}",
        f"- Date policy: {audit['date_policy']}",
        f"- Rejected values: {audit['rejected_values_note']}",
        f"- Formula safety: {audit['formula_safety_note']}",
        f"- Input data rows: {audit['input_rows']}",
        f"- Clean rows: {audit['clean_rows']}",
        f"- Rejected rows: {audit['rejected_rows']}",
        f"- Duplicate candidate groups (combined, for human review, not "
        f"deleted): {audit['duplicate_candidate_groups']}",
        f"- Unusual amounts flagged for human review (not deleted): "
        f"{audit['unusual_amount_rows']} ({check['status']})",
    ]
    if check.get("note"):
        lines.append(f"  - {check['note']}")
    lines += [
        f"- Inactive repeat customers: {audit['inactive_customers']} "
        f"(at least {inactive['inactive_days']} days before "
        f"{inactive['as_of'] or '(no clean rows)'}; "
        f"{inactive['as_of_source']}; see `inactive_customers.csv`)",
        f"  - {inactive['definition']}",
        f"- Total sales from clean rows (PKR): {audit['total_sales_pkr']}",
        f"- Every data row accounted for: {audit['row_accounting_ok']}",
        "",
        "Preserved extra columns across all inputs (input heading → "
        "output heading): "
        + (", ".join(f"`{k}` → `{v}`"
                     for k, v in audit["preserved_extra_columns"].items())
           or "none"),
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
