"""Read a messy customer/sales table from CSV or Excel (.xlsx).

Both readers return the same small structure so the cleaning rules in
``normalize.py`` are applied identically, whatever the file format:

* the column headings as written in the file,
* the mapping from canonical fields to those headings,
* data rows as ``(source_row, {heading: text})`` pairs, where
  ``source_row`` is the CSV line number or the actual Excel row number,
* metadata for the audit (format, sheet, header row, ignored blank rows).

Excel needs the optional ``openpyxl`` dependency (``pip install
".[excel]"``); CSV stays standard-library only.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from .normalize import COLUMN_ALIASES, REQUIRED_FIELDS, detect_columns
from .normalize import _normalise_header

# A sales table's headings are expected near the top of a sheet, below at
# most some title rows. Searching the whole sheet would let a repeated
# heading row deep in the data create confusion, so the automatic search
# is limited and documented; --header-row can point anywhere.
HEADER_SEARCH_ROWS = 50


@dataclass
class InputTable:
    headers: list[str]
    mapping: dict[str, str]
    rows: list[tuple[int, dict[str, str]]]
    metadata: dict = field(default_factory=dict)


def load_input(
    input_path: str | Path,
    sheet: str | None = None,
    header_row: int | None = None,
) -> InputTable:
    """Load one CSV or .xlsx file, dispatching on the file extension."""
    input_path = Path(input_path)
    if header_row is not None and header_row < 1:
        raise ValueError("--header-row must be 1 or greater.")
    suffix = input_path.suffix.lower()
    if suffix == ".csv":
        if sheet is not None or header_row is not None:
            raise ValueError("--sheet and --header-row only apply to Excel (.xlsx) input.")
        return _load_csv(input_path)
    if suffix == ".xlsx":
        return _load_xlsx(input_path, sheet=sheet, header_row=header_row)
    raise ValueError(
        f"Unsupported file type {suffix or '(none)'!r}: use a .csv or .xlsx "
        "file. Older .xls files must be saved as .xlsx or .csv first."
    )


# --------------------------------------------------------------------------
# CSV (version 1 behaviour, unchanged)
# --------------------------------------------------------------------------

def _load_csv(input_path: Path) -> InputTable:
    with input_path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        headers = reader.fieldnames or []
        if not headers:
            raise ValueError("Input CSV has no header row.")
        if len(set(headers)) != len(headers):
            raise ValueError(f"Input CSV has duplicate column headings: {headers}")
        mapping = detect_columns(headers)
        raw_rows = list(reader)

    # source_row is the CSV line number (header = line 1), so a person can
    # find the row in the original file.
    rows = [
        (line_number, {h: (raw.get(h) or "") for h in headers})
        for line_number, raw in enumerate(raw_rows, start=2)
    ]
    return InputTable(
        headers=headers,
        mapping=mapping,
        rows=rows,
        metadata={
            "input_format": "csv",
            "sheet": None,
            "header_row": 1,
            "blank_rows_ignored": 0,
        },
    )


# --------------------------------------------------------------------------
# Excel (.xlsx)
# --------------------------------------------------------------------------

def _cell_text(value: object) -> str:
    """Turn one Excel cell value into the text the cleaning rules expect.

    Native dates become ISO dates (they are unambiguous, so the day-first
    policy for *text* numeric dates does not apply to them); a native
    datetime contributes its date part. Whole numbers lose any ``.0`` so a
    phone number stored as a number (leading zero already lost in Excel)
    is read as the bare ten-digit form the phone rule accepts, and other
    numbers keep Python's shortest round-trip text rather than a binary
    float expansion. Formulas are read as their last calculated value
    (openpyxl ``data_only``); a formula Excel never calculated reads as
    blank and is rejected as missing, not guessed.
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return repr(value)
    return str(value)


def _column_label(index: int) -> str:
    """Excel column letters for a 0-based index: 0 -> A, 26 -> AA."""
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


_ALIAS_TO_FIELD = {
    alias: field_name
    for field_name, aliases in COLUMN_ALIASES.items()
    for alias in aliases
}


def _header_candidate(cells: list[str], where: str) -> tuple[list[str], dict[str, str]] | None:
    """Return (headings, mapping) if this row can be the table's headings.

    A row is *plausible* only when it names every required field. A
    plausible row with a real problem (two columns claiming one field, or
    a repeated heading) raises a clear error instead of being silently
    passed over for some other row or sheet. Blank headings inside the
    table are named by their Excel column so their data stays visible in
    rejected rows and the audit instead of being dropped.
    """
    trimmed = list(cells)
    while trimmed and not trimmed[-1].strip():
        trimmed.pop()
    if not trimmed:
        return None

    fields_present = {
        _ALIAS_TO_FIELD[_normalise_header(cell)]
        for cell in trimmed
        if _normalise_header(cell) in _ALIAS_TO_FIELD
    }
    if not set(REQUIRED_FIELDS) <= fields_present:
        return None

    headers = [
        cell.strip() if cell.strip() else f"(blank column {_column_label(i)})"
        for i, cell in enumerate(trimmed)
    ]
    if len(set(headers)) != len(headers):
        raise ValueError(
            f"The heading row at {where} has duplicate column headings: "
            f"{headers}. Rename one and re-run."
        )
    # detect_columns re-checks the mapping and raises if two different
    # headings both claim the same field (for example Mobile and Phone).
    try:
        mapping = detect_columns(headers)
    except ValueError as exc:
        raise ValueError(f"{exc} (heading row at {where})") from None
    return headers, mapping


def _load_xlsx(
    input_path: Path, sheet: str | None = None, header_row: int | None = None
) -> InputTable:
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ValueError(
            "Excel input needs the optional openpyxl dependency. Install it "
            'with: pip install ".[excel]"  (CSV input needs no extra packages.)'
        ) from None

    if not input_path.is_file():
        raise FileNotFoundError(f"No such file: {input_path}")
    try:
        workbook = load_workbook(input_path, read_only=True, data_only=True)
    except Exception as exc:  # corrupt zip, not really xlsx, ...
        raise ValueError(f"Could not read {input_path.name} as .xlsx: {exc}") from None

    try:
        sheet_names = list(workbook.sheetnames)
        if sheet is not None and sheet not in sheet_names:
            raise ValueError(
                f"No sheet named {sheet!r}. Sheets in this file: {sheet_names}"
            )
        chosen = [sheet] if sheet is not None else sheet_names
        sheet_rows: dict[str, list[list[str]]] = {}
        for name in chosen:
            worksheet = workbook[name]
            sheet_rows[name] = [
                [_cell_text(value) for value in row]
                for row in worksheet.iter_rows(values_only=True)
            ]
    finally:
        workbook.close()

    # Find every plausible heading row; never silently pick between them.
    candidates: list[tuple[str, int, list[str], dict[str, str]]] = []
    for name in chosen:
        rows = sheet_rows[name]
        if header_row is not None:
            search = [header_row] if header_row <= len(rows) else []
        else:
            search = list(range(1, min(len(rows), HEADER_SEARCH_ROWS) + 1))
        for row_number in search:
            found = _header_candidate(
                rows[row_number - 1], f"sheet {name!r} row {row_number}"
            )
            if found is not None:
                headers, mapping = found
                candidates.append((name, row_number, headers, mapping))

    if not candidates:
        where = f"sheet {sheet!r}" if sheet else f"any sheet {sheet_names}"
        searched = (
            f"row {header_row}"
            if header_row is not None
            else f"the first {HEADER_SEARCH_ROWS} rows"
        )
        raise ValueError(
            f"No customer/sales heading row found in {where} ({searched} "
            "searched). A heading row must name all of: "
            + ", ".join(REQUIRED_FIELDS)
            + " (documented aliases such as Mobile, Order Date and Total "
            "are accepted; see the README)."
        )
    if len(candidates) > 1:
        places = ", ".join(
            f"sheet {name!r} row {row_number}" for name, row_number, _, _ in candidates
        )
        raise ValueError(
            f"More than one plausible customer/sales table found ({places}). "
            "Nothing was picked silently: choose one with --sheet and, if "
            "needed, --header-row."
        )

    name, header_at, headers, mapping = candidates[0]
    data = sheet_rows[name][header_at:]  # rows below the headings

    # Data in columns beyond the last heading is kept under a column-letter
    # name, not silently dropped.
    width = len(headers)
    for cells in data:
        for index in range(len(cells) - 1, width - 1, -1):
            if cells[index].strip():
                width = max(width, index + 1)
                break
    headers = headers + [
        f"(blank column {_column_label(i)})" for i in range(len(headers), width)
    ]

    rows: list[tuple[int, dict[str, str]]] = []
    blank_rows_ignored = 0
    for offset, cells in enumerate(data):
        padded = (cells + [""] * width)[:width]
        if not any(cell.strip() for cell in padded):
            blank_rows_ignored += 1
            continue
        # source_row is the actual Excel row number.
        rows.append((header_at + 1 + offset, dict(zip(headers, padded))))

    return InputTable(
        headers=headers,
        mapping=mapping,
        rows=rows,
        metadata={
            "input_format": "xlsx",
            "sheet": name,
            "header_row": header_at,
            "blank_rows_ignored": blank_rows_ignored,
            "sheets_in_file": sheet_names,
        },
    )
