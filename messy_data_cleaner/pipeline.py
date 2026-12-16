"""End-to-end cleaning pipeline: messy CSV in, audited outputs out.

Row accounting is the core guarantee: every input data row ends up in
exactly one of ``clean.csv`` or ``rejected.csv``. Duplicate candidates are
reported in a third file for human review and are never deleted.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

from .duplicates import find_duplicate_candidates
from .normalize import (
    ALL_FIELDS,
    clean_amount,
    clean_city,
    clean_date,
    clean_email,
    clean_name,
    clean_phone,
    detect_columns,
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
DUPLICATE_HEADERS = [
    "source_row_a", "source_row_b", "match_reasons", "name_similarity",
    "name_a", "name_b", "phone_a", "phone_b", "email_a", "email_b",
    "city_a", "city_b", "order_date_a", "order_date_b",
    "amount_pkr_a", "amount_pkr_b",
]
DATE_POLICY = (
    "Numeric dates are day-first (Pakistani convention): "
    "12/03/2026 = 2026-03-12. ISO and named-month dates are accepted as written."
)


def clean_file(input_path: str | Path, outdir: str | Path) -> dict:
    """Clean one CSV file, write all outputs, and return the audit dict."""
    input_path = Path(input_path)
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)

    with input_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        if not headers:
            raise ValueError("Input CSV has no header row.")
        if len(set(headers)) != len(headers):
            raise ValueError(f"Input CSV has duplicate column headings: {headers}")
        mapping = detect_columns(headers)
        raw_rows = list(reader)

    clean_rows: list[dict[str, str]] = []
    rejected_rows: list[dict[str, str]] = []
    reason_counts: Counter[str] = Counter()
    change_counts: Counter[str] = Counter()

    # source_row is the CSV line number, so a person can find the row in
    # the original file (header = line 1, first data row = line 2).
    for line_number, raw in enumerate(raw_rows, start=2):
        raw = {h: (raw.get(h) or "") for h in headers}
        if not any(value.strip() for value in raw.values()):
            reasons = ["empty_row"]
            reason_counts.update(reasons)
            rejected_rows.append(
                {"source_row": str(line_number), "reasons": ";".join(reasons), **raw}
            )
            continue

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
            rejected_rows.append(
                {"source_row": str(line_number), "reasons": ";".join(reasons), **raw}
            )
        else:
            change_counts.update(changed_fields)
            clean_rows.append(cleaned)

    duplicates = find_duplicate_candidates(clean_rows)
    audit = {
        "input_file": input_path.name,
        "date_policy": DATE_POLICY,
        "column_mapping": mapping,
        "ignored_columns": [h for h in headers if h not in mapping.values()],
        "input_rows": len(raw_rows),
        "clean_rows": len(clean_rows),
        "rejected_rows": len(rejected_rows),
        "duplicate_candidate_pairs": len(duplicates),
        "row_accounting_ok": len(clean_rows) + len(rejected_rows) == len(raw_rows),
        "rejection_reasons": dict(sorted(reason_counts.items())),
        "field_change_counts": {
            field: change_counts.get(field, 0) for field in ALL_FIELDS
        },
    }

    _write_csv(outdir / "clean.csv", CLEAN_HEADERS, clean_rows)
    _write_csv(outdir / "rejected.csv", ["source_row", "reasons", *headers], rejected_rows)
    _write_csv(outdir / "duplicates.csv", DUPLICATE_HEADERS, duplicates)
    (outdir / "audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
    (outdir / "audit.md").write_text(_audit_markdown(audit), encoding="utf-8")
    return audit


def _write_csv(path: Path, headers: list[str], rows: list[dict[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)


def _audit_markdown(audit: dict) -> str:
    reasons = audit["rejection_reasons"] or {"none": 0}
    changes = audit["field_change_counts"]
    mapping = audit["column_mapping"]
    lines = [
        "# Cleaning audit",
        "",
        f"- Input file: `{audit['input_file']}`",
        f"- Date policy: {audit['date_policy']}",
        f"- Input rows: {audit['input_rows']}",
        f"- Clean rows: {audit['clean_rows']}",
        f"- Rejected rows: {audit['rejected_rows']}",
        f"- Duplicate candidate pairs (for human review, not deleted): "
        f"{audit['duplicate_candidate_pairs']}",
        f"- Every input row accounted for: {audit['row_accounting_ok']}",
        "",
        "## Column mapping",
        "",
        *[f"- `{field}` ← `{header}`" for field, header in mapping.items()],
        "",
        f"Ignored columns: {audit['ignored_columns'] or 'none'}",
        "",
        "## Rejection reasons",
        "",
        *[f"- `{reason}`: {count}" for reason, count in reasons.items()],
        "",
        "## Fields changed during cleaning",
        "",
        *[f"- `{field}`: {count}" for field, count in changes.items()],
        "",
    ]
    return "\n".join(lines)
