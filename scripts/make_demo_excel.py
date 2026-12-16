"""Regenerate the synthetic Excel demo: data/messy_sales_sample.xlsx.

The workbook is deliberately like a real small-business file: an
instructions sheet first, title rows above the table, a blank row in the
middle, native Excel dates and numbers mixed with text dates and text
amounts, a repeat customer, three bad rows, and one amount far larger
than the rest (the classic extra-zeros typing mistake) for the
unusual-amount check to flag. All people, phone numbers and emails are
fake.

Usage: python scripts/make_demo_excel.py [output.xlsx]
Requires the optional Excel dependency: python -m pip install ".[excel]"
"""

from __future__ import annotations

import sys
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font

ROWS = [
    # Customer Name, Mobile, Email, City, Order Date, Total, Notes
    [" ali raza ", "0300-0000001", "ALI.RAZA@Example.COM", "LHR",
     "12/03/2026", "Rs 12,000/-", "text date, day-first"],
    ["Ayesha Khan", "0321 0000002", "ayesha.khan@example.com", "KHI",
     date(2026, 3, 15), 15000, "native Excel date and number"],
    ["Ali Raza", "+92 300 0000001", "ali.raza@example.com", "lahore ",
     date(2026, 3, 20), 8500, "repeat customer"],
    ["Muhammad Ahmed", "0333-0000003", "m.ahmed@example.com", "ISB",
     "13/04/2026", 12500.50, "decimal amount"],
    ["Fatima Noor", "0301-0000004", "fatima.noor@example.com", "FSD",
     datetime(2026, 4, 18, 14, 30), 9800, "native datetime"],
    [],  # blank row in the middle of the table
    ["Bilal Hussain", "00923020000005", "bilal@example.com", "RWP",
     "02/05/2026", 14250, "2 May under the day-first policy"],
    ["Zainab Tariq", 3050000006, "zainab@example.com", "Chiniot",
     date(2026, 5, 3), 11000, "phone stored as a number, leading zero lost"],
    ["Hassan Ali", "0312-0000007", None, None,
     "21-05-2026", 13500, "no email, no city"],
    ["Sana Iqbal", "0300-0000008", "sana@example.com", "Lahore",
     date(2026, 5, 23), 1200000, "far larger than every other sale"],
    ["Omar Farooq", "0300-0000009", "omar@example.com", "Karachi",
     date(2026, 6, 2), 10500, None],
    ["Noor Jahan", "0300-0000010", "noor@example.com", "Multan",
     "09/06/2026", "16 thousand", "text amount"],
    ["Kamran Shah", "0300-0000011", "kamran@example.com", "Quetta",
     date(2026, 6, 14), 9200, None],
    ["Usman Ghani", "0300-0000012", "usman-at-example.com", "Lahore",
     date(2026, 6, 15), 15000, "invalid email"],
    ["Iqra Bibi", "0300-0000013", "iqra@example.com", "SGD",
     "04/13/2026", 7000, "month 13 under the day-first policy"],
    ["Danish Ali", "0300-123", "danish@example.com", "Lahore",
     date(2026, 6, 16), 7000, "short phone"],
]


def build(output: Path) -> Path:
    workbook = Workbook()
    instructions = workbook.active
    instructions.title = "Instructions"
    instructions["A1"] = "Synthetic demo workbook. The sales table is on the next sheet."
    instructions["A2"] = "All people, phone numbers and emails are fake."

    sheet = workbook.create_sheet("Sales 2026")
    sheet.merge_cells("A1:G1")
    sheet["A1"] = "Example Traders - customer sales register"
    sheet["A1"].font = Font(bold=True, size=14)
    sheet["A2"] = "Synthetic demo data only; do not use as a real sales record."
    # Row 3 stays blank; the headings are on row 4.
    headers = ["Customer Name", "Mobile", "Email", "City", "Order Date", "Total", "Notes"]
    for column, header in enumerate(headers, start=1):
        cell = sheet.cell(row=4, column=column, value=header)
        cell.font = Font(bold=True)
    for offset, row in enumerate(ROWS):
        for column, value in enumerate(row, start=1):
            if value is not None:
                sheet.cell(row=5 + offset, column=column, value=value)

    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output)
    return output


if __name__ == "__main__":
    default = Path(__file__).resolve().parents[1] / "data" / "messy_sales_sample.xlsx"
    print(build(Path(sys.argv[1]) if len(sys.argv) > 1 else default))
