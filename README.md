# Messy Business Data Cleaner

A working Python command-line tool that turns a messy Pakistani small-business
customer/sales CSV or Excel (`.xlsx`) file into clean, usable data and a
readable business report — with every bad row, possible duplicate, and
unusual amount reported instead of silently deleted.

It is deliberately narrow: **one customer/sales schema**, CSV or `.xlsx`.
CSV needs only the Python standard library (3.10+); Excel uses one optional
dependency, `openpyxl`.

**No machine learning, because none is needed here.** Phone numbers, dates,
and amounts follow clear rules; totals are arithmetic; "this amount looks
very different from the rest" is simple robust statistics. ML would only
earn its place with large amounts of real, human-labelled data and a
prediction the rules demonstrably get wrong. Forcing a model into this tool
would be decoration, not a function.

## The problem

Small businesses keep customer and sales data in spreadsheets, but the same
customer appears several times, phone numbers and dates use different
formats, amounts are written as text, and some rows are simply wrong. That
file cannot safely be used for reports, marketing, or a CRM.

## Before and after

From the synthetic demo file in `data/messy_sales_sample.csv` (fake people and
fake numbers only):

```text
 ali raza ,0300-0000001,ALI.RAZA@Example.COM,LHR,12/03/2026,"Rs 12,000/-",synthetic demo row
```

becomes, in `clean.csv`:

```text
2,Ali Raza,+923000000001,ali.raza@example.com,Lahore,2026-03-12,12000
```

The leading `2` is the source row — the CSV line number, or the actual Excel
row number — so any cleaned or rejected row can be found in the original
file.

## Run it

CSV, with nothing to install:

```bash
python3 -m messy_data_cleaner data/messy_sales_sample.csv --outdir output
```

```text
Input rows: 18
Clean rows: 10  -> output/clean.csv
Rejected rows: 8  -> output/rejected.csv
Duplicate candidate pairs: 3  -> output/duplicates.csv
Unusual amounts flagged for review: 1  -> output/unusual_amounts.csv
Total sales from clean rows (PKR): 20450301
Audit: output/audit.md and output/audit.json
Business report: output/business_report.md and output/business_report.json
```

Excel needs the optional extra. The demo workbook has an instructions sheet
first, title rows above the table, a blank row in the middle, native Excel
dates and numbers mixed with text, and one amount far larger than the rest:

```bash
pip install ".[excel]"
python3 -m messy_data_cleaner data/messy_sales_sample.xlsx --outdir output
```

```text
Sheet: 'Sales 2026', heading row 4
Input rows: 15
Clean rows: 12  -> output/clean.csv
Rejected rows: 3  -> output/rejected.csv
Duplicate candidate pairs: 1  -> output/duplicates.csv
Unusual amounts flagged for review: 1  -> output/unusual_amounts.csv
Total sales from clean rows (PKR): 1332250.5
Audit: output/audit.md and output/audit.json
Business report: output/business_report.md and output/business_report.json
```

Or install it as a command (`pip install .` for CSV only,
`pip install ".[excel]"` for both):

```bash
messy-data-cleaner your_file.xlsx --outdir output
messy-data-cleaner your_file.xlsx --sheet "Sales 2026" --header-row 4
```

The demo workbook can be regenerated with
`python3 scripts/make_demo_excel.py`.

## Finding the table in Excel

The first 50 rows of every sheet are searched for a heading row that names
all required fields, so title and blank rows above the table are skipped and
an instructions sheet is ignored. Blank rows inside the table are ignored
and counted in the audit. If **more than one** plausible table exists — two
sales sheets, or two heading rows — nothing is picked silently: the tool
lists what it found and you choose with `--sheet` and, if needed,
`--header-row`.

Native Excel dates are used as stored (they are unambiguous; a datetime
contributes its date part), while text numeric dates keep the day-first
policy below. Native numbers are read exactly as text: a decimal amount
stays `12500.5`, a phone number stored as a number (its leading zero already
lost in Excel) is read as the bare ten-digit form, and a negative amount is
rejected. Formulas are read as their last calculated value; a formula Excel
never calculated reads as blank and is rejected as missing, not guessed.
Data in columns without a heading is kept under its column letter, for
example `(blank column H)`, instead of being dropped.

## Outputs

| File | Contents |
|---|---|
| `clean.csv` | Standardized rows, ready for analysis, a dashboard, or CRM import |
| `rejected.csv` | Original bad rows with exact reasons such as `invalid_phone` or `missing_amount` |
| `duplicates.csv` | Possible duplicate pairs for human review, with match reasons |
| `unusual_amounts.csv` | Clean sales whose amount is far from the rest, with the median, bounds, and reason |
| `business_report.md` / `.json` | Total sales, sales by month and city, repeat customers, data-quality problems, reconciliation |
| `audit.md` / `audit.json` | Sheet and heading row, column mapping, counts, rejection reasons, fields changed |

Every input data row is accounted for in exactly one of `clean.csv` or
`rejected.csv`. Duplicates are never deleted automatically: in sales data,
the same phone number is often a genuine repeat customer.

## What it cleans

- **Columns:** documented heading aliases, for example `Mobile`, `Phone`, or
  `Contact Number` for phone; `Total`, `Amount`, or `Price` for amount. Name,
  phone, date, and amount are required; email and city are optional. A missing
  required column is a clear error naming what was accepted.
- **Pakistani mobiles:** `0300-0000001`, `+92 300 0000001`, `923000000001`,
  `00923000000001`, and the bare ten-digit form all become `+923000000001`.
  Landlines and short numbers are rejected, not guessed at. This is a
  structural check only; it does not verify an operator issued the number.
- **Dates:** text numeric dates are always **day-first**, the Pakistani
  convention: `12/03/2026` is 2026-03-12. ISO, named-month, and native Excel
  dates are accepted as written. `04/13/2026` is rejected rather than
  silently flipped to US order, so do not feed this tool a file known to use
  month-first text dates. Four-digit years only.
- **PKR amounts:** `Rs 12,000/-`, `PKR 8500`, South Asian grouping
  `1,25,000`, decimals, `75 thousand`, `1.5 lakh`, and `2 crore`, plus native
  Excel numbers. Negative and unparseable amounts are rejected; zero is
  allowed.
- **Names, emails, cities:** whitespace and case are standardized, malformed
  emails are rejected, and a small documented alias table maps `LHR` to
  Lahore, `KHI` to Karachi, and similar. Unknown cities are preserved.
- **Duplicate candidates:** same canonical phone, same email, very similar
  name in the same city, and same phone + date + amount (possible
  double-entered order).

## Unusual amounts

The standard Tukey interquartile-range rule on the clean rows: an amount
below `Q1 - 1.5*IQR` or above `Q3 + 1.5*IQR` (quartiles by linear
interpolation) is flagged as unusual **compared with the other clean sales
in the same file**. That is all the flag means — a genuine large sale, a
wholesale order, or a typing mistake such as extra zeros. It is never
called fraud, and no row is rejected or deleted because of this check; the
flagged sale stays in `clean.csv` and in the report totals.

Honest small-sample policy: with fewer than 8 clean rows quartiles are too
unstable to mean anything, and with an IQR of zero (at least half the sales
identical) the bounds would flag ordinary variation. In both cases nothing
is flagged and the audit and report say why. In the Excel demo the median
sale is Rs 12,250.25 and the ordinary range is Rs 4,156.25 to Rs 20,606.25,
so the single Rs 1,200,000 sale is flagged. The check compares all sales in
one file together; a business mixing retail and wholesale in one sheet will
get wholesale orders flagged, which is a reason to review, not a verdict.

## Business report

Built from clean rows only, with `Decimal` money end to end (JSON values are
exact decimal strings), so the month and city totals reconcile exactly with
total sales and the report shows those checks. It gives total sales, sales
by month, sales by city (a blank city stays visible as `(blank)`), repeat
customers, and the data-quality problems: rejected rows and reasons, blank
rows ignored, duplicate candidates, and the unusual-amount check.

A "repeat customer" is defined honestly as one canonical phone number with
two or more clean orders, with the names seen for that number. A phone can
be shared and a person can change numbers, so this is repeat business by
phone, not proof of identity. Duplicate candidates are not merged first, so
a double-entered order a human has not removed yet is still counted.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

26 tests (Excel tests skip cleanly without `openpyxl`): the 13 version-1
tests for phone forms, the day-first date policy, PKR amounts including
lakh/crore, city and email rules, column aliases, missing required columns,
duplicate reasons, and row accounting; plus Excel sheet and heading-row
finding, title and blank rows, native dates/numbers/formulas, ambiguous
workbooks, unusual-amount bounds and small-sample policy, and report
reconciliation.

## Design decisions

- **No silent data loss, no silent guesses.** Bad data is quarantined with
  reasons; duplicate candidates and unusual amounts are reported, never
  removed; an ambiguous workbook is an error that names the options.
- **Explicit policies over guessing.** The day-first date policy, the
  8-row minimum for the unusual-amount check, and the repeat-customer
  definition are stated in this README and in the outputs themselves.
- **Few dependencies.** No pandas or scikit-learn is needed to clean a
  spreadsheet correctly. CSV is standard library only; Excel adds
  `openpyxl` as an optional extra.
- **Rules and statistics, not forced ML.** See the top of this README.

## Limitations

- CSV or `.xlsx` only, one customer/sales schema, one table per run; no
  `.xls` (save it as `.xlsx` first), PDF, or arbitrary tables. The automatic
  heading search covers the first 50 rows of a sheet; use `--header-row`
  beyond that.
- Pakistani mobile numbers only; landlines are rejected.
- One row is rejected if any required field, or a present email, is invalid.
- The city alias table is small, and fuzzy duplicate detection compares all
  pairs of clean rows, so very large files will be slow.
- The unusual-amount check is one IQR over the whole file: no per-product or
  per-city comparison, and seasonal or wholesale sales may be flagged.
- Report totals count clean rows as they are, including possible duplicates
  and unusual amounts a human has not reviewed yet.
- Title-casing names is a display convention, not a claim about how a person
  spells their own name.
- The demo data is synthetic. Real files will contain mess this version has
  not seen; the audit and rejected files exist so that mess is visible.
