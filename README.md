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

## Repeat invoices monthly

Turn an existing invoice into a schedule by choosing a name, a first issue date, and the number of days from issue to payment due.

```sh
open-invoice recurring add STUDIO DEMO-001 --start 2026-01-31 --terms 15
open-invoice recurring list
open-invoice recurring preview --through 2026-02-28
open-invoice recurring run --through 2026-02-28
open-invoice show STUDIO-2026-02
```

The first run creates `STUDIO-2026-01` and `STUDIO-2026-02` with the source invoice's line items, parties, currency, and tax rate. Each new invoice has its own due date and starts with an empty payment history. When a month is shorter than the scheduled day, the invoice uses that month's last day and returns to the scheduled day in the next month that has it.

Run the command whenever you want to generate invoices. It catches up through the chosen date, which defaults to today. Repeating a run through the same date creates zero duplicate invoices. If an invoice number is already in use, that run rolls back. Use `open-invoice recurring stop STUDIO` to end future generation for a schedule. Previously generated invoices remain available.

## Review outstanding balances and draft reminders

```sh
open-invoice aging --as-of 2026-01-21
open-invoice reminder DEMO-001 --as-of 2026-01-21
```

The aging report totals open balances separately for each currency and groups them into current, 1-30, 31-60, 61-90, and 91+ days overdue. The due date itself is current. Payments dated after the reporting date are excluded from the balance calculation.

The reminder command prints a subject and message you can review, copy, and send to the customer. It uses the remaining balance on the chosen date and requires an overdue invoice with a positive balance. Both commands default to today.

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

CSV exports include generated invoices and their payments. Keep a copy of the SQLite database if you also need to restore recurring schedules and their next issue dates.

## Run the tests

```sh
python -m pip install -e ".[test]"
python -m unittest discover -s tests -v
```

See [CONTRIBUTING.md](CONTRIBUTING.md) to report bugs or submit a change. Open Invoice Toolkit is released under the [MIT License](LICENSE).
