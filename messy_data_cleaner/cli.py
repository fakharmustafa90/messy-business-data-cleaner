"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .pipeline import clean_file


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="messy-data-cleaner",
        description=(
            "Clean a messy Pakistani small-business customer/sales CSV or "
            "Excel (.xlsx) file into clean.csv, rejected.csv, "
            "duplicates.csv, unusual_amounts.csv, an audit report and a "
            "business report. Rules and simple statistics only, no ML. "
            "Text numeric dates are read day-first (12/03/2026 = "
            "2026-03-12); native Excel dates are used as stored."
        ),
    )
    parser.add_argument("input", help="Path to the messy .csv or .xlsx file")
    parser.add_argument(
        "--outdir", default="output", help="Output directory (default: output)"
    )
    parser.add_argument(
        "--sheet",
        default=None,
        help=(
            "Excel only: sheet to read. By default the one sheet containing "
            "a customer/sales table is found automatically, and an "
            "ambiguous workbook is an error rather than a silent guess."
        ),
    )
    parser.add_argument(
        "--header-row",
        type=int,
        default=None,
        help=(
            "Excel only: 1-based row number of the column headings. By "
            "default the first 50 rows are searched, skipping title and "
            "blank rows above the table."
        ),
    )
    args = parser.parse_args(argv)

    try:
        audit = clean_file(
            args.input, args.outdir, sheet=args.sheet, header_row=args.header_row
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    outdir = Path(args.outdir)
    if audit.get("sheet"):
        print(f"Sheet: {audit['sheet']!r}, heading row {audit['header_row']}")
    print(f"Input rows: {audit['input_rows']}")
    print(f"Clean rows: {audit['clean_rows']}  -> {outdir / 'clean.csv'}")
    print(f"Rejected rows: {audit['rejected_rows']}  -> {outdir / 'rejected.csv'}")
    print(
        f"Duplicate candidate pairs: {audit['duplicate_candidate_pairs']}"
        f"  -> {outdir / 'duplicates.csv'}"
    )
    check = audit["unusual_amount_check"]
    if check["status"] == "evaluated":
        print(
            f"Unusual amounts flagged for review: {audit['unusual_amount_rows']}"
            f"  -> {outdir / 'unusual_amounts.csv'}"
        )
    else:
        print(f"Unusual-amount check: {check['note']}")
    print(f"Total sales from clean rows (PKR): {audit['total_sales_pkr']}")
    print(f"Audit: {outdir / 'audit.md'} and {outdir / 'audit.json'}")
    print(
        f"Business report: {outdir / 'business_report.md'} "
        f"and {outdir / 'business_report.json'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
