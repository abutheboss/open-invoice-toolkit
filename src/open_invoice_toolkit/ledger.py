"""SQLite persistence. Each operation uses a single transaction."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from .models import Invoice, Item, Payment

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    number TEXT PRIMARY KEY NOT NULL,
    seller TEXT NOT NULL,
    customer TEXT NOT NULL,
    issued TEXT NOT NULL,
    due TEXT NOT NULL,
    currency TEXT NOT NULL,
    tax_rate TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    invoice_number TEXT NOT NULL REFERENCES invoices(number),
    position INTEGER NOT NULL,
    description TEXT NOT NULL,
    quantity TEXT NOT NULL,
    unit_price TEXT NOT NULL,
    PRIMARY KEY (invoice_number, position)
);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY,
    invoice_number TEXT NOT NULL REFERENCES invoices(number),
    paid_on TEXT NOT NULL,
    amount TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS payments_by_invoice ON payments(invoice_number, paid_on, id);
"""


class Ledger:
    def __init__(self, db: sqlite3.Connection) -> None:
        self.db = db

    def add(self, invoice: Invoice) -> None:
        cursor = self.db.execute(
            "INSERT INTO invoices VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(number) DO NOTHING",
            (invoice.number, invoice.seller, invoice.customer, invoice.issued.isoformat(),
             invoice.due.isoformat(), invoice.currency, str(invoice.tax_rate)),
        )
        if not cursor.rowcount:
            raise ValueError(f"invoice {invoice.number!r} already exists")
        self.db.executemany(
            "INSERT INTO items VALUES (?, ?, ?, ?, ?)",
            ((invoice.number, position, item.description, str(item.quantity), str(item.unit_price))
             for position, item in enumerate(invoice.items)),
        )
        for payment in invoice.payments:
            self._insert_payment(invoice.number, payment)

    def _insert_payment(self, invoice_number: str, payment: Payment) -> None:
        self.db.execute(
            "INSERT INTO payments (invoice_number, paid_on, amount) VALUES (?, ?, ?)",
            (invoice_number, payment.on.isoformat(), str(payment.amount)),
        )

    def record_payment(self, invoice_number: str, payment: Payment) -> Invoice:
        invoice = self.get(invoice_number)
        updated = replace(invoice, payments=(*invoice.payments, payment))
        self._insert_payment(invoice_number, payment)
        return updated

    def get(self, invoice_number: str) -> Invoice:
        row = self.db.execute("SELECT * FROM invoices WHERE number = ?", (invoice_number,)).fetchone()
        if row is None:
            raise ValueError(f"invoice {invoice_number!r} was not found")
        return self._load(row)

    def all(self) -> Iterator[Invoice]:
        for row in self.db.execute("SELECT * FROM invoices ORDER BY due, number"):
            yield self._load(row)

    def _load(self, row: sqlite3.Row) -> Invoice:
        invoice_number = row["number"]
        items = self.db.execute(
            "SELECT description, quantity, unit_price FROM items WHERE invoice_number = ? ORDER BY position",
            (invoice_number,),
        )
        payments = self.db.execute(
            "SELECT paid_on, amount FROM payments WHERE invoice_number = ? ORDER BY paid_on, id",
            (invoice_number,),
        )
        return Invoice(
            number=invoice_number, seller=row["seller"], customer=row["customer"],
            issued=date.fromisoformat(row["issued"]), due=date.fromisoformat(row["due"]),
            currency=row["currency"], tax_rate=Decimal(row["tax_rate"]),
            items=tuple(Item(description, Decimal(quantity), Decimal(price)) for description, quantity, price in items),
            payments=tuple(Payment(date.fromisoformat(on), Decimal(amount)) for on, amount in payments),
        )


@contextmanager
def open_ledger(path: Path, *, write: bool = False) -> Iterator[Ledger]:
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        with db:
            # Acquire the write lock before checking the balance to serialize concurrent payments.
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield Ledger(db)
