"""Command-line interface for the local ledger."""

import argparse
import csv
import sqlite3
import sys
from datetime import date
from io import StringIO
from pathlib import Path

from .csv_io import read_invoices, write_invoices
from .ledger import Ledger, open_ledger
from .models import Invoice, Item, Payment, decimal_text, iso_date, parse_decimal
from .pdf import invoice_pdf


def _date(value: str) -> date:
    try:
        return iso_date(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _add(args: argparse.Namespace, ledger: Ledger) -> str:
    invoice = Invoice(
        number=args.number, seller=args.seller, customer=args.customer, issued=args.issued,
        due=args.due, currency=args.currency, tax_rate=parse_decimal(args.tax_rate),
        items=tuple(
            Item(description, parse_decimal(quantity), parse_decimal(price))
            for description, quantity, price in args.item
        ),
    )
    ledger.add(invoice)
    return f"Added {invoice.number} ({invoice.currency} {invoice.total:.2f})"


def _pay(args: argparse.Namespace, ledger: Ledger) -> str:
    invoice = ledger.record_payment(args.number, Payment(args.date, parse_decimal(args.amount)))
    return (
        f"Recorded payment for {invoice.number}\n"
        f"Current balance: {invoice.currency} {invoice.balance(date.today()):.2f}"
    )


def _show(args: argparse.Namespace, ledger: Ledger) -> None:
    invoice = ledger.get(args.number)
    print(f"Invoice {invoice.number}\nFrom: {invoice.seller}\nBill to: {invoice.customer}")
    print(f"Issued: {invoice.issued}\nDue: {invoice.due}")
    for item in invoice.items:
        print(f"  {item.description}  {decimal_text(item.quantity)} x {item.unit_price:.2f} = {item.total:.2f}")
    as_of = date.today()
    print(f"Subtotal: {invoice.currency} {invoice.subtotal:.2f}")
    print(f"Tax ({decimal_text(invoice.tax_rate)}%): {invoice.currency} {invoice.tax:.2f}")
    print(f"Total: {invoice.currency} {invoice.total:.2f}")
    print(f"Paid through {as_of}: {invoice.currency} {invoice.paid(as_of):.2f}")
    print(f"Balance: {invoice.currency} {invoice.balance(as_of):.2f}")
    print(f"Status: {invoice.status(as_of)}{' (overdue)' if invoice.is_overdue(as_of) else ''}")
    if invoice.payments:
        print("Payments:")
        for payment in invoice.payments:
            print(f"  {payment.on}  {invoice.currency} {payment.amount:.2f}")


def _list(args: argparse.Namespace, ledger: Ledger) -> None:
    print("Number\tDue\tCustomer\tCurrency\tTotal\tPaid\tBalance\tStatus\tOverdue")
    for invoice in ledger.all():
        if invoice.issued > args.as_of:
            continue
        overdue = invoice.is_overdue(args.as_of)
        if args.command == "overdue" and not overdue:
            continue
        print(
            f"{invoice.number}\t{invoice.due}\t{invoice.customer}\t{invoice.currency}\t"
            f"{invoice.total:.2f}\t{invoice.paid(args.as_of):.2f}\t{invoice.balance(args.as_of):.2f}\t"
            f"{invoice.status(args.as_of)}\t{'yes' if overdue else 'no'}"
        )


def _write_output(path: Path, data: bytes) -> None:
    stream = path.open("xb")
    try:
        with stream:
            stream.write(data)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    print(f"Wrote {path}")


def _pdf(args: argparse.Namespace, ledger: Ledger) -> None:
    _write_output(args.output, invoice_pdf(ledger.get(args.number), date.today()))


def _import(args: argparse.Namespace, ledger: Ledger) -> str:
    count = 0
    with args.file.open(encoding="utf-8-sig", newline="") as stream:
        for invoice in read_invoices(stream):
            ledger.add(invoice)
            count += 1
    return f"Imported {count} invoice(s)"


def _export(args: argparse.Namespace, ledger: Ledger) -> None:
    stream = StringIO(newline="")
    write_invoices(stream, ledger.all())
    _write_output(args.file, stream.getvalue().encode("utf-8"))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="open-invoice", description="Manage a local invoice ledger.")
    parser.add_argument("--db", type=Path, default=Path("invoices.sqlite3"), help="SQLite file (default: invoices.sqlite3)")
    commands = parser.add_subparsers(dest="command", required=True)
    parser.set_defaults(write=False)

    add = commands.add_parser("add", help="create an invoice")
    add.add_argument("number")
    add.add_argument("--seller", required=True)
    add.add_argument("--customer", required=True)
    add.add_argument("--issued", type=_date, default=date.today(), help="issue date, defaults to today")
    add.add_argument("--due", type=_date, required=True, help="due date in YYYY-MM-DD format")
    add.add_argument("--currency", default="USD", help="three-letter currency code (default: USD)")
    add.add_argument("--tax-rate", default="0", help="tax percentage, e.g. 8.25")
    add.add_argument(
        "--item", nargs=3, metavar=("DESCRIPTION", "QUANTITY", "UNIT_PRICE"), action="append", required=True,
    )
    add.set_defaults(run=_add, write=True)

    pay = commands.add_parser("pay", help="record a payment")
    pay.add_argument("number")
    pay.add_argument("amount")
    pay.add_argument("--date", type=_date, default=date.today(), help="payment date, defaults to today")
    pay.set_defaults(run=_pay, write=True)

    show = commands.add_parser("show", help="show invoice details and payment history")
    show.add_argument("number")
    show.set_defaults(run=_show)

    for name, help_text in (("list", "list invoices"), ("overdue", "list invoices past due with a balance")):
        listing = commands.add_parser(name, help=help_text)
        listing.add_argument("--as-of", type=_date, default=date.today(), help="reporting date, defaults to today")
        listing.set_defaults(run=_list)

    pdf = commands.add_parser("pdf", help="generate an invoice PDF")
    pdf.add_argument("number")
    pdf.add_argument("output", type=Path)
    pdf.set_defaults(run=_pdf)

    for name, run, help_text in (
        ("import-csv", _import, "import invoices and payments from a CSV"),
        ("export-csv", _export, "export invoices and payments to a CSV"),
    ):
        csv_parser = commands.add_parser(name, help=help_text)
        csv_parser.add_argument("file", type=Path)
        csv_parser.set_defaults(run=run, write=name == "import-csv")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        with open_ledger(args.db, write=args.write) as ledger:
            message = args.run(args, ledger)
    except (ValueError, OSError, csv.Error, sqlite3.Error) as exc:
        print(f"open-invoice: {exc}", file=sys.stderr)
        return 1
    if message:
        print(message)
    return 0
