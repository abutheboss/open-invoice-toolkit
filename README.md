# Open Invoice Toolkit

A Python command-line tool for creating invoices, generating PDFs, and tracking payments in a local SQLite ledger. It calculates invoice totals and tax, detects overdue balances, and imports and exports invoices with their line items and payment history.

## Install

Use Python 3.10 or later. From a terminal, clone the repository and create a virtual environment.

```sh
git clone https://github.com/abutheboss/open-invoice-toolkit.git
cd open-invoice-toolkit
python -m venv .venv
```

Activate it for your shell and install the toolkit.

| Shell | Activation |
| --- | --- |
| macOS or Linux | `source .venv/bin/activate` |
| Windows PowerShell | `.venv\Scripts\Activate.ps1` |
| Windows Command Prompt | `.venv\Scripts\activate.bat` |

```sh
python -m pip install .
open-invoice --help
```

`python -m open_invoice_toolkit` also works in the activated environment. The CLI creates `invoices.sqlite3` in the current directory by default. To use another file, put `--db PATH` before the command. All invoice data stays in your database and any files you export.

## Create an invoice and track payments

```sh
open-invoice add DEMO-001 --seller "Example Studio" --customer "Sample Workshop" --issued 2026-01-05 --due 2026-01-20 --currency USD --tax-rate 8.25 --item "Design consultation" 2 75.00 --item "Printed proof" 1 25.00
open-invoice pay DEMO-001 50.00 --date 2026-01-15
open-invoice show DEMO-001
open-invoice overdue --as-of 2026-01-21
open-invoice pdf DEMO-001 demo-invoice.pdf
```

This example produces a subtotal of USD 175.00, tax of USD 14.44, and a total of USD 189.44. The payment leaves USD 139.44 outstanding. The invoice appears in the overdue report on January 21.

Repeat `--item` for each line. `pay` records each payment separately and rejects any amount that would exceed the invoice total. `list` and `overdue` default to today's local date. For historical reports, `--as-of` includes only invoices issued through that date and counts payments dated through that date. An invoice is overdue starting the day after its due date while it has an outstanding balance.

Enter decimal amounts with a dot. Each quantity can have up to three decimal places. The toolkit rounds each line amount to two decimals using round-half-up, sums the rounded lines, and applies the tax percentage once to that subtotal. Tax is rounded the same way. Use currencies with two decimal places. The built-in PDF fonts support Western European text.

## Import and export CSV

```sh
open-invoice export-csv backup.csv
open-invoice --db restored.sqlite3 import-csv backup.csv
open-invoice --db sample.sqlite3 import-csv examples/sample-invoices.csv
open-invoice --db sample.sqlite3 list --as-of 2026-01-22
```

Use the [sample CSV](examples/sample-invoices.csv) or an export as a template. The file is UTF-8 and uses this header.

```csv
type,number,seller,customer,issued,due,currency,tax_rate,description,quantity,unit_price,paid_on,amount
```

| Row type | Required columns besides `type` and `number` |
| --- | --- |
| `invoice` | `seller`, `customer`, `issued`, `due`, `currency`, `tax_rate` |
| `item` | `description`, `quantity`, `unit_price` |
| `payment` | `paid_on`, `amount` |

Start each group with an `invoice` row, followed by at least one `item` row and any `payment` rows for the same number. Leave unused cells empty. Dates use `YYYY-MM-DD` and tax rates are percentages such as `8.25`. The import is all-or-nothing. An invalid row or duplicate invoice number rolls back the file's changes. Use a new output filename for each PDF or CSV export.

## Run the tests

```sh
python -m pip install -e ".[test]"
python -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) to report bugs or submit a change. Open Invoice Toolkit is released under the [MIT License](LICENSE).
