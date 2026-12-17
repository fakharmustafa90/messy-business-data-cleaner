# Messy Business Data Cleaner

[![tests](https://github.com/fakharmustafa90/messy-business-data-cleaner/actions/workflows/tests.yml/badge.svg)](https://github.com/fakharmustafa90/messy-business-data-cleaner/actions/workflows/tests.yml)

A working Python command-line tool that turns one or more messy Pakistani
small-business customer/sales CSV or Excel (`.xlsx`) files — January,
February and March, say — into one clean, usable dataset and a readable
business report, with bad rows, possible duplicates, unusual amounts and
inactive repeat customers reported instead of silently deleted, and extra
columns such as Product, Quantity, Invoice No and Notes preserved.

It is deliberately narrow: **one customer/sales schema**, CSV or `.xlsx`.
CSV needs only the Python standard library (3.10+); Excel uses one optional
dependency, `openpyxl`.

**No machine learning, because none is needed here.** Phone numbers, dates
and amounts follow clear rules; totals are arithmetic; "this amount looks
very different from the rest" is simple robust statistics. ML would only
earn its place with large amounts of real, human-labelled data and a
prediction the rules demonstrably get wrong. Forcing a model into this tool
would be decoration, not a function.

See the synthetic output without running anything:
[examples/clean.csv](examples/clean.csv) and
[examples/business_report.md](examples/business_report.md), generated from
the Excel demo and checked against a fresh run by a test.

> **Never commit real customer data** to this or any repository. Every demo
> person, phone number and email here is fake.

## The problem

Small businesses keep customer and sales data in spreadsheets, but the same
customer appears several times, phone numbers and dates use different
formats, amounts are written as text, and some rows are simply wrong. That
file cannot safely be used for reports, marketing, or a CRM.

## Before and after

From `data/messy_sales_sample.csv` (synthetic only):

```text
 ali raza ,0300-0000001,ALI.RAZA@Example.COM,LHR,12/03/2026,"Rs 12,000/-",synthetic demo row
```

becomes, in `clean.csv` (the Notes column is kept):

```text
messy_sales_sample.csv,2,Ali Raza,+923000000001,ali.raza@example.com,Lahore,2026-03-12,12000,synthetic demo row
```

Every row keeps its `source_file` and `source_row` (the physical CSV line
on which the record starts, or the actual Excel row number), so merged
rows can always be traced back to the file they came from.

## Run it

```bash
git clone https://github.com/fakharmustafa90/messy-business-data-cleaner.git
cd messy-business-data-cleaner
python -m messy_data_cleaner data/messy_sales_sample.csv --outdir output-csv
```

On Windows use `py` instead of `python` if `python` is not on your PATH, and
always install with `python -m pip` (or `py -m pip`) so packages land in the
interpreter you are actually running.

```text
Input messy_sales_sample.csv: csv, heading row 1, 18 rows (clean 10, rejected 8)
Input rows: 18
Clean rows: 10  -> output-csv/clean.csv
Rejected rows: 8  -> output-csv/rejected.csv
Duplicate candidate groups: 4  -> output-csv/duplicates.csv
Unusual amounts flagged for review: 1  -> output-csv/unusual_amounts.csv
Inactive repeat customers: 0 (>= 90 days before 2026-05-21)  -> output-csv/inactive_customers.csv
Total sales from clean rows (PKR): 20450301
Audit: output-csv/audit.md and output-csv/audit.json
Business report: output-csv/business_report.md and output-csv/business_report.json
```

The CSV total is dominated by a deliberate `2 crore` demo sale, which the
unusual-amount check flags. Excel needs the optional extra; the demo workbook
has an instructions sheet, title rows, a blank row, native dates and numbers
mixed with text, and one amount far larger than the rest:

```bash
python -m pip install ".[excel]"
python -m messy_data_cleaner data/messy_sales_sample.xlsx --outdir output-xlsx
```

```text
Input messy_sales_sample.xlsx: xlsx, sheet 'Sales 2026', heading row 4, 15 rows (clean 12, rejected 3)
Input rows: 15
Clean rows: 12  -> output-xlsx/clean.csv
Rejected rows: 3  -> output-xlsx/rejected.csv
Duplicate candidate groups: 1  -> output-xlsx/duplicates.csv
Unusual amounts flagged for review: 1  -> output-xlsx/unusual_amounts.csv
Inactive repeat customers: 0 (>= 90 days before 2026-06-14)  -> output-xlsx/inactive_customers.csv
Total sales from clean rows (PKR): 1332250.5
Audit: output-xlsx/audit.md and output-xlsx/audit.json
Business report: output-xlsx/business_report.md and output-xlsx/business_report.json
```

Merge several months in one run (CSV and `.xlsx` can be mixed; each file's
table is discovered independently, extra columns become the union across
files, and duplicate/inactive checks run on the combined rows):

```bash
python -m messy_data_cleaner January.xlsx February.xlsx March.csv --outdir output-q1
python -m messy_data_cleaner January.xlsx February.xlsx --inactive-days 60 --as-of 2026-04-30
```

`--header-row` applies to every input. `--sheet` is accepted only when every
input is `.xlsx`, and `--encoding` only when every input is `.csv`, so an
option is never silently ignored for part of a mixed run. If two inputs from
different folders share a basename, `source_file` is disambiguated stably
(for example `shop/sales.csv (1)` and `shop/sales.csv (2)`).

Existing outputs are never replaced silently: choose another `--outdir` or
pass `--force`. No input file is ever overwritten, with or without
`--force`. Outputs are staged and moved into place file by file.

Or install it as a command (`python -m pip install .` for CSV only,
`python -m pip install ".[excel]"` for both):

```bash
messy-data-cleaner --version
messy-data-cleaner your_file.xlsx --outdir output
messy-data-cleaner your_file.xlsx --sheet "Sales 2026" --header-row 4
messy-data-cleaner your_file.csv --encoding cp1252
messy-data-cleaner jan.xlsx feb.xlsx mar.xlsx --outdir output-q1
```

The demo workbook can be regenerated with `python scripts/make_demo_excel.py`.

## Finding the table

The first 50 rows/records are searched for a heading row naming every
required field, so title and blank rows above the table are skipped in both
CSV and Excel. CSV delimiters comma, semicolon, tab and pipe are detected;
encoding is UTF-8 (with or without BOM), falling back to cp1252 for
Windows/Excel exports, recorded in the audit and overridable with
`--encoding`. Hidden Excel sheets are never chosen silently (naming one with
`--sheet` overrules that), and a plausible but unusable sheet is reported in
the audit instead of blocking a good one. If more than one plausible table
exists, nothing is picked silently: choose with `--sheet` and/or
`--header-row`.

Native Excel dates are used as stored; a datetime contributes its date part.
Excel stores numbers as binary floats, so precision Excel already discarded
cannot be recovered, but ordinary amounts such as `12500.5` read normally and
money is `Decimal` after parsing. Formulas are read as their last calculated
value; an uncalculated formula reads as blank and is rejected, not guessed.

Counting is identical for CSV and Excel: input rows are data rows only.
Title rows, blank rows up to the last data row, and footer/note rows are
counted separately. Labelled TOTAL/thank-you rows that are not full sales,
and trailing one-cell notes after real data, are footers; their values are
preserved in `audit.json`, not dropped and not counted as rejected sales.

## Outputs

| File | Contents |
|---|---|
| `clean.csv` | Standardized rows plus every preserved extra column |
| `rejected.csv` | Rows as read, with reasons such as `invalid_phone` |
| `duplicates.csv` | Duplicate-candidate groups for human review, with `source_references` such as `jan.csv:2;feb.csv:2` |
| `unusual_amounts.csv` | Flagged clean sales with source file/row, median, fences and reason |
| `inactive_customers.csv` | Repeat customers (≥2 clean orders by phone) whose last clean order is at least `--inactive-days` (default 90) before `--as-of` |
| `business_report.md` / `.json` | Per-input counts, totals, month/city sales, repeat and inactive customers, data quality, reconciliation |
| `audit.md` / `.json` | Per-input discovery, mapping, preserved columns and counts, plus combined counts, reason occurrences, clean-row field changes |

Every data row from every input is in exactly one of `clean.csv` or
`rejected.csv`, carrying its `source_file` and `source_row`. Extra
headed columns keep their heading where possible; unheaded Excel data is
named by column letter, CSV fields beyond the headings become
`(extra field 1)` and so on, and a heading colliding with an output name is
renamed stably (for example `extra: source_row`). Rejected Excel values are
as read: native dates/numbers appear as ISO/plain text. CSV text cells
starting with `=`, `+`, `-` or `@` are prefixed with an apostrophe so
spreadsheet software cannot run them as formulas; canonical `+92` phones are
the one exception. Rejection reasons are occurrences — one row can have
several — and field-change counts cover clean rows only.

## Accepted column headings

Case, punctuation and CamelCase are normalised first (`OrderDate` and
`Total Amount (Rs)` work). Name, phone, date and amount are required; email
and city are optional. A more specific heading beats a less specific one, so
`Price + Qty + Total` uses Total and preserves Price, and `City` beats
`Location`; equally specific rivals such as `Mobile` and `Phone` are an error.

| Field | Accepted aliases |
|---|---|
| customer_name | customer name, name, full name, client name, buyer name, customer, client, buyer |
| phone | mobile, phone, mobile number, phone number, mobile no, phone no, mobile num, cell, cell number, cell no, contact number, contact no, contact, whatsapp, whatsapp number, whatsapp no |
| email | email, e mail, email address, mail |
| city | city, customer city, town, location |
| order_date | order date, sale date, sales date, invoice date, purchase date, date |
| amount_pkr | grand total, total amount rs, total amount pkr, total amount, invoice total, net total, bill total, total rs, total pkr, total, amount, sale amount, sales amount, invoice amount, amount pkr, amount rs, bill amount, value, price, unit price, rate |

## What it cleans

- **Pakistani mobiles:** `0300-0000001`, `+92 300 0000001`, `923000000001`,
  `00923000000001` and the bare ten-digit form all become `+923000000001`.
  Landlines and short numbers are rejected. This is a structural check only;
  it does not verify an operator issued the number.
- **Dates:** text numeric dates are always **day-first**: `12/03/2026` is
  2026-03-12, including `12/03/2026 14:30` (time validated, date kept). ISO,
  named-month (including `3 Sept 2026`) and native Excel dates are accepted
  as written. `04/13/2026` is rejected rather than flipped to US order.
  Four-digit years only.
- **PKR amounts:** `Rs 12,000/-`, `PKR 8500`, Western and South Asian grouping
  (`1,250,000`, `1,25,000`), decimals, `75 thousand`, `1.5 lakh`, `2 crore`.
  Bare `Cr` is rejected, because in accounting it means credit, not crore.
  Malformed commas (`12,,000`, `1,2,3`), duplicate currency markers and
  negatives including `Rs -500` are rejected; zero is allowed.
- **Names, emails, cities:** whitespace and case are standardized, malformed
  email shapes such as `a@..com` are rejected (a shape check, not proof a
  mailbox exists), and a small alias table maps `LHR` to Lahore and similar.
  Unknown cities are preserved.
- **Duplicate groups:** one `same_phone` group per repeat phone (100 orders
  are one group, not 4,950 pairs), plus stronger groups for same
  phone+date+amount, one email under different phones, and very similar
  names in the same city under different phones. With several inputs the
  check runs on the combined rows, so the same order entered in two months
  is found. Nothing is merged or deleted.
- **Inactive repeat customers:** one canonical phone with at least two clean
  orders whose last clean order is at least `--inactive-days` (default 90)
  before `--as-of`. `--as-of` defaults to the latest clean order date in the
  combined data, not today, so re-running old files gives the same answer.
  `inactive_customers.csv` shows names/cities seen, order count, total and
  average spent, first/last order, days since last order, the median
  (`typical_gap_days`) gap between orders and the source files, sorted most
  inactive first, then highest total spent.

## Unusual amounts

Tukey interquartile range on clean rows: below `Q1 - 1.5*IQR` or above
`Q3 + 1.5*IQR` is flagged as different from the other sales in the same file.
Those bounds are statistics fences, not an ordinary price range; a lower
fence below zero simply means no non-negative sale can cross it. A flag is
never called fraud and the sale stays in `clean.csv` and the totals.

Fewer than 8 clean rows flags nothing. If the IQR is zero and the median is
positive — a fixed-price business — a conservative fallback flags only
amounts more than ten times the median or under a tenth of it, so seven sales
of Rs 100 and one of Rs 100,000 does flag the extra-zeros mistake without
flagging ordinary variation. A zero median gets no fallback. In the Excel
demo the median is Rs 12,250.25, the fences are Rs 4,156.25 to Rs 20,606.25,
and the single Rs 1,200,000 sale is flagged. One whole-file check means
wholesale or seasonal sales may be flagged: a reason to review, not a verdict.

## Business report

Clean rows only, `Decimal` after parsing (JSON money as decimal strings), so
month and city totals reconcile with total sales and the report shows those
checks. It gives per-input counts, total, month and city sales (blank city
stays `(blank)`), repeat customers, inactive repeat customers and
data-quality problems. A repeat customer is one
canonical phone with two or more clean orders — repeat business by phone, not
proof of identity. Unreviewed duplicates and unusual amounts are still counted.

## Tests

```bash
python -m unittest discover -s tests -v
```

49 tests (Excel tests skip cleanly without `openpyxl`), also run in CI on
Python 3.10–3.13: the original cleaning, Excel, unusual-amount and report
tests, regression tests for every audit fix — preserved extras, physical
CSV lines, overwrite refusal, common headings, hidden/bad sheets, footers,
amount/email/date validation, duplicate groups, zero-IQR fallback, CSV
variants, formula injection, count terminology and the example outputs —
plus multi-file merging (union columns, provenance, cross-file duplicates,
mixed CSV/XLSX, duplicate basenames) and inactive-customer tests.

## Limitations

- CSV or `.xlsx` only, one customer/sales schema, one table per input file
  (several files can be merged in one run); no `.xls`, PDF or arbitrary
  tables. Automatic heading search covers the first 50 rows/records of each
  file; use `--header-row` beyond that.
- Pakistani mobile numbers only; landlines are rejected.
- A row is rejected if any required field, or a present email, is invalid,
  so duplicate checking sees clean rows only.
- The city alias table is small, and fuzzy name checking compares pairs
  within a city, so very large single-city files will be slow.
- The unusual-amount check is over all combined clean rows: no per-product
  or per-city comparison. Totals include unreviewed duplicates and unusual
  amounts.
- Inactive means inactive *in the supplied files*: orders outside the merged
  period, rejected rows, or a changed phone number are invisible to it.
- Footer detection is conservative and documented above; an unlabelled
  multi-cell note below a table can still be rejected as a bad data row,
  visibly, rather than silently dropped.
- Title-casing names is a display convention, not a claim about spelling.
- Demo data is synthetic. Real files will contain unseen mess; the audit and
  rejected files exist so that mess is visible.
- No licence has been chosen yet, so the code is not yet offered under
  open-source terms despite being public.
