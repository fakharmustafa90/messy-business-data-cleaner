# Changelog

## 0.3.0

Audit-fix release. The minor version moves because output schemas and
policies changed: duplicates are groups rather than pairs, extra columns
are preserved, existing outputs need `--force`, and blank/footer counting
is defined the same way for CSV and Excel.

- Preserve Product/Quantity/Invoice No/Notes, unheaded Excel columns and
  CSV fields beyond the headings; collisions are renamed stably.
- Physical CSV source lines, title-row and delimiter discovery, UTF-8 /
  cp1252 handling with `--encoding`, text datetimes and `Sept`.
- Refuse to overwrite the input; `--force` for existing outputs; staged,
  per-file atomic writes.
- Common headings (`Mobile No`, `OrderDate`, `Grand Total`,
  `Total Amount (Rs)`); Total beats Price and City beats Location, with
  the loser preserved. Full alias table in the README.
- Hidden Excel sheets are never chosen silently; a bad sheet no longer
  blocks a good one; TOTAL/thank-you/note footers are reported separately.
- Bare `Cr` is no longer crore; malformed comma grouping, duplicate
  currency markers and malformed emails are rejected.
- Duplicate candidates are groups (100 orders from one customer are one
  group, not 4,950 pairs). Zero-IQR unusual amounts use a documented
  ten-times-the-median fallback; IQR bounds are called fences.
- Spreadsheet-formula injection neutralized in CSV text cells, canonical
  +92 phones excepted. Honest Decimal/Excel-float wording and count
  terminology throughout.
- `--version`, CI, synthetic example outputs, Windows instructions and
  fuller package metadata. No licence has been chosen yet.

## 0.2.0

- Excel `.xlsx` input with sheet/heading-row discovery, IQR
  unusual-amount flags for human review, and a business report.
  Rules and statistics only; no ML, because none is needed here.

## 0.1.0

- Messy Pakistani customer/sales CSV cleaner: canonical phones, day-first
  dates, PKR amounts, rejected rows with reasons, duplicate candidates
  and an audit report, with synthetic demo data and tests.
