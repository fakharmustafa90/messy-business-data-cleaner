"""Read a messy customer/sales table from CSV or Excel (.xlsx).

Both readers return the same small structure so the cleaning rules in
``normalize.py`` are applied identically, whatever the file format:

* the column headings as written in the file, including extra and
  unheaded columns (their values are preserved, never dropped),
* the mapping from canonical fields to those headings,
* data rows as ``(source_row, {heading: text})`` pairs, where
  ``source_row`` is the physical CSV line on which the record starts or
  the actual Excel row number,
* metadata for the audit (format, sheet, header row, blank and footer
  rows, encoding/delimiter, hidden sheets, discovery problems).

Counting is the same for both formats: ``input_rows`` downstream means
data rows only.  Title rows above the headings, blank rows up to the last
data row, and footer/note rows are each counted separately and described
in the audit; none of them is silently thrown away.

Excel needs the optional ``openpyxl`` dependency; CSV stays
standard-library only.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from .normalize import COLUMN_ALIASES, REQUIRED_FIELDS, detect_columns
from .normalize import _normalise_header

# A sales table's headings are expected near the top, below at most some
# title rows. Searching the whole file would let a repeated heading row
# deep in the data create confusion, so the automatic search is limited
# and documented; --header-row can point anywhere.
HEADER_SEARCH_ROWS = 50
CSV_DELIMITERS = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}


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
    encoding: str | None = None,
) -> InputTable:
    """Load one CSV or .xlsx file, dispatching on the file extension."""
    input_path = Path(input_path)
    if header_row is not None and header_row < 1:
        raise ValueError("--header-row must be 1 or greater.")
    suffix = input_path.suffix.lower()
    if suffix == ".csv":
        if sheet is not None:
            raise ValueError("--sheet only applies to Excel (.xlsx) input.")
        return _load_csv(input_path, header_row=header_row, encoding=encoding)
    if suffix == ".xlsx":
        if encoding is not None:
            raise ValueError("--encoding only applies to CSV input.")
        return _load_xlsx(input_path, sheet=sheet, header_row=header_row)
    raise ValueError(
        f"Unsupported file type {suffix or '(none)'!r}: use a .csv or .xlsx "
        "file. Older .xls files must be saved as .xlsx or .csv first."
    )


# --------------------------------------------------------------------------
# Shared heading, footer and counting policy
# --------------------------------------------------------------------------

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


def _blank_heading(index: int, kind: str) -> str:
    if kind == "xlsx":
        return f"(blank column {_column_label(index)})"
    return f"(blank column {index + 1})"


def _header_candidate(
    cells: list[str], where: str, kind: str
) -> tuple[list[str], dict[str, str]] | None:
    """Return (headings, mapping) if this row can be the table's headings.

    A row is *plausible* only when it names every required field.  A
    plausible row with a real problem (two equally specific columns
    claiming one field, or a repeated heading) raises ``ValueError``;
    callers collect that as a discovery problem so one bad sheet or row
    cannot block a good table elsewhere, and report it in the audit.
    Blank headings are named by position so their data stays visible.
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
        cell.strip() if cell.strip() else _blank_heading(i, kind)
        for i, cell in enumerate(trimmed)
    ]
    if len(set(headers)) != len(headers):
        raise ValueError(
            f"The heading row at {where} has duplicate column headings: "
            f"{headers}. Rename one and re-run."
        )
    try:
        mapping = detect_columns(headers)
    except ValueError as exc:
        raise ValueError(f"{exc} (heading row at {where})") from None
    return headers, mapping


_FOOTER_LABELS = {
    "total", "grand total", "subtotal", "sub total", "total sales",
    "total amount", "thank you", "thanks", "end", "end of report",
    "note", "notes",
}


def _is_explicit_footer(row: dict[str, str], mapping: dict[str, str]) -> bool:
    """A labelled TOTAL / thank-you style row that is not a full sale.

    Conservative on purpose: the first non-blank cell must be a known
    footer label (or start with "thank you") *and* the row must be
    missing at least one required field, so a real customer who happens
    to be called "Total Traders" with a phone, date and amount stays data.
    """
    values = [v.strip() for v in row.values() if v.strip()]
    if not values:
        return False
    label = _normalise_header(values[0])
    if label not in _FOOTER_LABELS and not label.startswith("thank you"):
        return False
    required_present = sum(
        bool(row.get(mapping[f], "").strip()) for f in REQUIRED_FIELDS
    )
    return required_present < len(REQUIRED_FIELDS)


def _finish_table(
    headers: list[str],
    mapping: dict[str, str],
    numbered_cells: list[tuple[int, list[str]]],
    *,
    kind: str,
    metadata: dict,
) -> InputTable:
    """Apply extra-column, blank-row and footer policy to raw rows."""
    original_width = len(headers)
    width = original_width
    extra_field_rows = []
    for source_row, cells in numbered_cells:
        for index in range(len(cells) - 1, original_width - 1, -1):
            if cells[index].strip():
                width = max(width, index + 1)
                extra_field_rows.append(source_row)
                break
    if kind == "xlsx":
        extra_names = [
            _blank_heading(i, kind) for i in range(original_width, width)
        ]
    else:
        extra_names = [
            f"(extra field {i - original_width + 1})"
            for i in range(original_width, width)
        ]
    headers = headers + extra_names

    entries = []  # [source_row, row dict, kind]
    for source_row, cells in numbered_cells:
        padded = (cells + [""] * width)[:width]
        row = dict(zip(headers, padded))
        if not any(v.strip() for v in padded):
            entries.append([source_row, row, "blank"])
        elif _is_explicit_footer(row, mapping):
            entries.append([source_row, row, "footer"])
        else:
            entries.append([source_row, row, "data"])

    # Trailing one-cell rows after real data are notes below the table
    # ("Thank you", "Prepared by ..."), not sales missing every field.
    # They are preserved in the audit, with their values, not dropped.
    data = [e for e in entries if e[2] == "data"]
    while len(data) > 1:
        last = data[-1]
        nonblank = sum(bool(v.strip()) for v in last[1].values())
        earlier_real = any(
            sum(bool(v.strip()) for v in e[1].values()) >= 2 for e in data[:-1]
        )
        if nonblank <= 1 and earlier_real:
            last[2] = "footer"
            data.pop()
        else:
            break

    last_data_index = max(
        (i for i, e in enumerate(entries) if e[2] == "data"), default=-1
    )
    blank_rows_ignored = sum(
        1 for e in entries[: last_data_index + 1] if e[2] == "blank"
    )
    footers = [
        {
            "source_row": source_row,
            "values": {h: v for h, v in row.items() if v.strip()},
        }
        for source_row, row, entry_kind in entries
        if entry_kind == "footer"
    ]
    metadata = {
        **metadata,
        "blank_rows_ignored": blank_rows_ignored,
        "footer_rows_ignored": len(footers),
        "footer_rows": footers,
        "extra_field_columns": extra_names,
        "rows_with_extra_fields": extra_field_rows,
    }
    return InputTable(
        headers=headers,
        mapping=mapping,
        rows=[(n, row) for n, row, k in entries if k == "data"],
        metadata=metadata,
    )


def _no_table_error(where: str, searched: str, problems: list[str]) -> ValueError:
    message = (
        f"No customer/sales heading row found in {where} ({searched} "
        "searched). A heading row must name all of: "
        + ", ".join(REQUIRED_FIELDS)
        + " (the full accepted alias table is in the README)."
    )
    if problems:
        message += " Plausible but unusable heading row(s): " + "; ".join(problems)
    return ValueError(message)


# --------------------------------------------------------------------------
# CSV
# --------------------------------------------------------------------------

def _decode_csv(raw: bytes, encoding: str | None) -> tuple[str, str]:
    """UTF-8 (with or without BOM), else cp1252; or an explicit encoding.

    cp1252 is the usual Windows/Excel CSV export encoding in this
    context.  The encoding actually used is recorded in the audit, and
    --encoding overrides the choice instead of leaving it to fallback.
    """
    if encoding is not None:
        try:
            return raw.decode(encoding), encoding
        except (UnicodeDecodeError, LookupError) as exc:
            raise ValueError(
                f"Could not read the CSV as {encoding!r}: {exc}. "
                "Try --encoding utf-8-sig or --encoding cp1252."
            ) from None
    try:
        return raw.decode("utf-8-sig"), "utf-8-sig"
    except UnicodeDecodeError:
        return raw.decode("cp1252"), "cp1252"


def _csv_records(text: str, delimiter: str) -> list[tuple[int, list[str]]]:
    """(first physical line, cells) per record, blank lines included."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    records = []
    previous_line = 0
    for cells in reader:
        records.append((previous_line + 1, cells))
        previous_line = reader.line_num
    return records


def _load_csv(
    input_path: Path, header_row: int | None = None, encoding: str | None = None
) -> InputTable:
    text, used_encoding = _decode_csv(input_path.read_bytes(), encoding)
    if not text.strip():
        raise ValueError("Input CSV is empty.")

    candidates = []  # (delimiter, record index, line, headers, mapping, records)
    problems: list[str] = []
    for delimiter in CSV_DELIMITERS:
        records = _csv_records(text, delimiter)
        if header_row is not None:
            search = [i for i, (line, _) in enumerate(records) if line == header_row]
        else:
            search = list(range(min(len(records), HEADER_SEARCH_ROWS)))
        for index in search:
            line, cells = records[index]
            try:
                found = _header_candidate(cells, f"CSV line {line}", "csv")
            except ValueError as exc:
                if str(exc) not in problems:
                    problems.append(str(exc))
                continue
            if found is not None:
                candidates.append((delimiter, index, line, *found, records))

    if not candidates:
        searched = (
            f"line {header_row}"
            if header_row is not None
            else f"the first {HEADER_SEARCH_ROWS} records"
        )
        raise _no_table_error("the CSV", searched, problems)
    if len(candidates) > 1:
        places = ", ".join(
            f"line {line} ({CSV_DELIMITERS[d]}-delimited)"
            for d, _, line, *_ in candidates
        )
        raise ValueError(
            f"More than one plausible customer/sales table found ({places}). "
            "Nothing was picked silently: choose one with --header-row."
        )

    delimiter, index, line, headers, mapping, records = candidates[0]
    return _finish_table(
        headers,
        mapping,
        records[index + 1:],
        kind="csv",
        metadata={
            "input_format": "csv",
            "sheet": None,
            "header_row": line,
            "title_rows_skipped": index,
            "encoding": used_encoding,
            "delimiter": CSV_DELIMITERS[delimiter],
            "hidden_sheets_ignored": [],
            "discovery_problems": problems,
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
    numbers keep Python's shortest round-trip text.  Excel itself stores
    numbers as binary floats, so a value with more precision than Excel
    kept cannot be recovered here. Formulas are read as their last
    calculated value (openpyxl ``data_only``); a formula Excel never
    calculated reads as blank and is rejected as missing, not guessed.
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


def _load_xlsx(
    input_path: Path, sheet: str | None = None, header_row: int | None = None
) -> InputTable:
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ValueError(
            "Excel input needs the optional openpyxl dependency. Install it "
            'with: python -m pip install ".[excel]"  '
            "(CSV input needs no extra packages.)"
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
        hidden = [
            name for name in sheet_names
            if workbook[name].sheet_state != "visible"
        ]
        # A hidden sheet is never chosen silently: it is usually old data.
        # Naming it explicitly with --sheet is the user overruling that.
        if sheet is not None:
            chosen, hidden_ignored = [sheet], []
        else:
            chosen = [n for n in sheet_names if n not in hidden]
            hidden_ignored = hidden
        sheet_rows: dict[str, list[list[str]]] = {}
        for name in chosen:
            worksheet = workbook[name]
            sheet_rows[name] = [
                [_cell_text(value) for value in row]
                for row in worksheet.iter_rows(values_only=True)
            ]
    finally:
        workbook.close()

    # Find every plausible heading row; never silently pick between them,
    # and never let one bad sheet abort discovery of a good one.
    candidates: list[tuple[str, int, list[str], dict[str, str]]] = []
    problems: list[str] = []
    for name in chosen:
        rows = sheet_rows[name]
        if header_row is not None:
            search = [header_row] if header_row <= len(rows) else []
        else:
            search = list(range(1, min(len(rows), HEADER_SEARCH_ROWS) + 1))
        for row_number in search:
            try:
                found = _header_candidate(
                    rows[row_number - 1], f"sheet {name!r} row {row_number}",
                    "xlsx",
                )
            except ValueError as exc:
                problems.append(str(exc))
                continue
            if found is not None:
                headers, mapping = found
                candidates.append((name, row_number, headers, mapping))

    if not candidates:
        where = f"sheet {sheet!r}" if sheet else f"any visible sheet {chosen}"
        searched = (
            f"row {header_row}"
            if header_row is not None
            else f"the first {HEADER_SEARCH_ROWS} rows"
        )
        raise _no_table_error(where, searched, problems)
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
    numbered = [
        (header_at + 1 + offset, cells)
        for offset, cells in enumerate(sheet_rows[name][header_at:])
    ]
    return _finish_table(
        headers,
        mapping,
        numbered,
        kind="xlsx",
        metadata={
            "input_format": "xlsx",
            "sheet": name,
            "header_row": header_at,
            "title_rows_skipped": header_at - 1,
            "sheets_in_file": sheet_names,
            "hidden_sheets_ignored": hidden_ignored,
            "selected_sheet_hidden": name in hidden,
            "discovery_problems": problems,
        },
    )
