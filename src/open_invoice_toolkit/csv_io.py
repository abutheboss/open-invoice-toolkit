"""A CSV interchange format that preserves line items and payment history."""

import csv
from collections.abc import Iterable, Iterator
from typing import TextIO

from .models import Invoice, Item, Payment, decimal_text, iso_date, parse_decimal

FIELDS = (
    "type", "number", "seller", "customer", "issued", "due", "currency", "tax_rate",
    "description", "quantity", "unit_price", "paid_on", "amount",
)
FIELDS_BY_TYPE = {
    "invoice": FIELDS[2:8],
    "item": FIELDS[8:11],
    "payment": FIELDS[11:13],
}


def read_invoices(stream: TextIO) -> Iterator[Invoice]:
    reader = csv.DictReader(stream, strict=True)
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError("CSV header must be " + ",".join(FIELDS))

    invoice_row = None
    invoice_line = 0
    items: list[Item] = []
    payments: list[Payment] = []
    for row in reader:
        try:
            if None in row or None in row.values():
                raise ValueError(f"expected {len(FIELDS)} columns")
            kind = row["type"]
            if kind not in FIELDS_BY_TYPE:
                raise ValueError("type must be invoice, item or payment")
            fields = FIELDS_BY_TYPE[kind]
            if any(not row[field].strip() for field in ("number", *fields)):
                raise ValueError(f"{kind} rows require number and {', '.join(fields)}")
            if any(row[field] for field in FIELDS[2:] if field not in fields):
                raise ValueError(f"columns unrelated to a {kind} row must be empty")
            if kind != "invoice" and (invoice_row is None or row["number"] != invoice_row["number"]):
                raise ValueError(f"{kind} row must follow the matching invoice row")
            if kind == "item":
                items.append(Item(row["description"], parse_decimal(row["quantity"]), parse_decimal(row["unit_price"])))
            elif kind == "payment":
                payments.append(Payment(iso_date(row["paid_on"]), parse_decimal(row["amount"])))
        except ValueError as exc:
            raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc

        if kind == "invoice":
            if invoice_row is not None:
                yield _invoice(invoice_row, invoice_line, items, payments)
            invoice_row, invoice_line = row, reader.line_num
            items, payments = [], []

    if invoice_row is not None:
        yield _invoice(invoice_row, invoice_line, items, payments)


def _invoice(row: dict[str, str], line: int, items: list[Item], payments: list[Payment]) -> Invoice:
    try:
        return Invoice(
            number=row["number"], seller=row["seller"], customer=row["customer"],
            issued=iso_date(row["issued"]), due=iso_date(row["due"]), currency=row["currency"],
            tax_rate=parse_decimal(row["tax_rate"]), items=tuple(items), payments=tuple(payments),
        )
    except ValueError as exc:
        raise ValueError(f"CSV invoice on line {line}: {exc}") from exc


def write_invoices(stream: TextIO, invoices: Iterable[Invoice]) -> None:
    writer = csv.DictWriter(stream, fieldnames=FIELDS)
    writer.writeheader()
    for invoice in invoices:
        writer.writerow({
            "type": "invoice", "number": invoice.number, "seller": invoice.seller,
            "customer": invoice.customer, "issued": invoice.issued, "due": invoice.due,
            "currency": invoice.currency, "tax_rate": decimal_text(invoice.tax_rate),
        })
        for item in invoice.items:
            writer.writerow({
                "type": "item", "number": invoice.number, "description": item.description,
                "quantity": decimal_text(item.quantity), "unit_price": item.unit_price,
            })
        for payment in invoice.payments:
            writer.writerow({
                "type": "payment", "number": invoice.number, "paid_on": payment.on,
                "amount": payment.amount,
            })
