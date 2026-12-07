"""SQLite persistence. Each operation uses a single transaction."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from .models import Invoice, Item, Payment
from .recurring import MonthlySchedule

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
CREATE TABLE IF NOT EXISTS recurring_schedules (
    name TEXT PRIMARY KEY NOT NULL,
    source_number TEXT NOT NULL REFERENCES invoices(number),
    starts_on TEXT NOT NULL,
    terms_days INTEGER NOT NULL CHECK (terms_days >= 0),
    next_issue TEXT
);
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

    def add_schedule(self, schedule: MonthlySchedule) -> None:
        source = self.get(schedule.source_number)
        first = schedule.make_invoice(source, schedule.starts_on)
        self._check_recurring_number(first.number)
        cursor = self.db.execute(
            """INSERT INTO recurring_schedules (name, source_number, starts_on, terms_days, next_issue)
               VALUES (?, ?, ?, ?, ?) ON CONFLICT(name) DO NOTHING""",
            (schedule.name, source.number, schedule.starts_on.isoformat(), schedule.terms_days, first.issued.isoformat()),
        )
        if not cursor.rowcount:
            raise ValueError(f"schedule {schedule.name!r} already exists")

    def schedules(self) -> Iterator[tuple[MonthlySchedule, date | None]]:
        for row in self.db.execute("SELECT * FROM recurring_schedules ORDER BY name"):
            schedule = MonthlySchedule(
                row["name"], row["source_number"], date.fromisoformat(row["starts_on"]), row["terms_days"],
            )
            next_issue = date.fromisoformat(row["next_issue"]) if row["next_issue"] else None
            yield schedule, next_issue

    def stop_schedule(self, name: str) -> None:
        cursor = self.db.execute("UPDATE recurring_schedules SET next_issue = NULL WHERE name = ?", (name,))
        if not cursor.rowcount:
            raise ValueError(f"schedule {name!r} was not found")

    def _check_recurring_number(self, invoice_number: str) -> None:
        if self.db.execute("SELECT 1 FROM invoices WHERE number = ?", (invoice_number,)).fetchone():
            raise ValueError(f"recurring invoice number {invoice_number!r} is already in use")

    def recurring_invoices(self, through: date, *, create: bool) -> list[Invoice]:
        invoices = []
        for schedule, issued in list(self.schedules()):
            if issued is None or issued > through:
                continue
            source = self.get(schedule.source_number)
            while issued is not None and issued <= through:
                invoice = schedule.make_invoice(source, issued)
                if create:
                    self.add(invoice)
                else:
                    self._check_recurring_number(invoice.number)
                invoices.append(invoice)
                issued = schedule.next_after(issued)
            if create:
                self.db.execute(
                    "UPDATE recurring_schedules SET next_issue = ? WHERE name = ?",
                    (issued.isoformat() if issued else None, schedule.name),
                )
        return invoices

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
            # Lock before reading balances or schedule positions that a write depends on.
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield Ledger(db)
