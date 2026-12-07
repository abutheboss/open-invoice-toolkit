import contextlib
import csv
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from threading import Barrier

from pypdf import PdfReader

from open_invoice_toolkit.cli import main
from open_invoice_toolkit.csv_io import read_invoices, write_invoices
from open_invoice_toolkit.ledger import open_ledger
from open_invoice_toolkit.models import Invoice, Item, Payment, iso_date
from open_invoice_toolkit.pdf import invoice_pdf

D = Decimal
ISSUED = date(2026, 1, 5)
DUE = date(2026, 1, 20)
LATE = date(2026, 1, 21)
SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sample-invoices.csv"


def sample_invoice(**changes):
    invoice = Invoice(
        number="DEMO-001", seller="Example Studio", customer="Sample Workshop",
        issued=ISSUED, due=DUE, currency="USD", tax_rate=D("8.25"),
        items=(Item("Design consultation", D("2"), D("75.00")), Item("Printed proof", D("1"), D("25.00"))),
    )
    return replace(invoice, **changes)


class InvoiceTests(unittest.TestCase):
    def test_totals_and_tax(self):
        invoice = sample_invoice()
        self.assertEqual(invoice.subtotal, D("175.00"))
        self.assertEqual(invoice.tax, D("14.44"))
        self.assertEqual(invoice.total, D("189.44"))

    def test_line_and_tax_round_half_up(self):
        item = Item("Half-priced sample", D("0.5"), D("0.05"))
        invoice = sample_invoice(items=(item,) * 2, tax_rate=D("25"))
        self.assertEqual(item.total, D("0.03"))
        self.assertEqual(invoice.subtotal, D("0.06"))
        self.assertEqual(invoice.tax, D("0.02"))
        self.assertEqual(invoice.total, D("0.08"))

    def test_due_date_and_dated_payments(self):
        invoice = sample_invoice(payments=(Payment(DUE, D("50")), Payment(date(2026, 1, 22), D("139.44"))))
        self.assertEqual(invoice.status(ISSUED), "unpaid")
        self.assertEqual(invoice.status(DUE), "partial")
        self.assertFalse(invoice.is_overdue(DUE))
        self.assertTrue(invoice.is_overdue(LATE))
        self.assertEqual(invoice.balance(LATE), D("139.44"))
        self.assertEqual(invoice.status(date(2026, 1, 22)), "paid")
        self.assertFalse(invoice.is_overdue(date(2026, 1, 22)))

    def test_zero_total_has_no_outstanding_balance(self):
        invoice = sample_invoice(items=(Item("Complimentary", D("1"), D("0")),))
        self.assertEqual(invoice.status(LATE), "paid")
        self.assertFalse(invoice.is_overdue(LATE))

    def test_invalid_item_amounts(self):
        for quantity, price in [("0", "1"), ("0.0001", "1"), ("1", "-1"), ("1", "1.001"), ("1", "NaN")]:
            with self.subTest(quantity=quantity, price=price), self.assertRaises(ValueError):
                Item("Item", D(quantity), D(price))

    def test_invalid_invoices_and_payments(self):
        for changes in [
            {"number": "../demo"}, {"currency": "$$$"}, {"due": date(2026, 1, 4)},
            {"tax_rate": D("100.01")}, {"items": ()}, {"customer": ""},
            {"payments": (Payment(date(2026, 1, 4), D("1")),)},
            {"payments": (Payment(DUE, D("190")),)},
        ]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                sample_invoice(**changes)
        for invalid in ("-1", "0", "0.001", "Infinity"):
            with self.subTest(amount=invalid), self.assertRaises(ValueError):
                Payment(ISSUED, D(invalid))

    def test_invalid_dates(self):
        for invalid in ("2026-02-30", "20260101", "2026-W02-1"):
            with self.subTest(value=invalid), self.assertRaises(ValueError):
                iso_date(invalid)


class CSVTests(unittest.TestCase):
    def test_round_trip_preserves_matched_records_and_quoted_text(self):
        first = sample_invoice(
            customer='Café, "Sample"', items=(Item("Épreuve & delivery", D("1.25"), D("80")),),
            payments=(Payment(ISSUED, D("20.00")), Payment(DUE, D("12.34"))),
        )
        second = sample_invoice(number="DEMO-002")
        stream = StringIO(newline="")
        write_invoices(stream, [first, second])
        stream.seek(0)
        self.assertEqual(list(read_invoices(stream)), [first, second])

    def test_malformed_csv_is_rejected(self):
        header, invoice, item, *_ = SAMPLE.read_text(encoding="utf-8").splitlines()
        for content in ("wrong,header\n", f"{header}\n{invoice}\n{item},extra\n",
                        f"{header}\n{item}\n", f'{header}\n"unfinished'):
            with self.subTest(value=content), self.assertRaises((ValueError, csv.Error)):
                list(read_invoices(StringIO(content)))


class PDFTests(unittest.TestCase):
    def test_pdf_includes_invoice_details(self):
        invoice = sample_invoice(seller="Café & Co.", payments=(Payment(ISSUED, D("50")),))
        reader = PdfReader(BytesIO(invoice_pdf(invoice, LATE)))
        self.assertEqual(len(reader.pages), 1)
        self.assertEqual(reader.metadata.title, "Invoice DEMO-001")
        text = reader.pages[0].extract_text()
        for value in ("Café & Co.", "Design consultation", "2026-01-20", "8.25%", "189.44", "139.44", "Page 1"):
            with self.subTest(value=value):
                self.assertIn(value, text)

    def test_multipage_pdf_repeats_headers_and_includes_final_total(self):
        items = tuple(Item(f"Line {i:03} " + "Extended description " * 6, D("1"), D("1")) for i in range(90))
        reader = PdfReader(BytesIO(invoice_pdf(sample_invoice(items=items), LATE)))
        pages = [page.extract_text() for page in reader.pages]
        self.assertGreater(len(pages), 1)
        for i, page in enumerate(pages, start=1):
            self.assertIn(f"Page {i}", page)
            if "Line " in page:
                self.assertIn("Amount (USD)", page)
        self.assertIn("Line 089", pages[-1])
        self.assertIn("USD 97.43", pages[-1])


class LedgerAndCLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "ledger.sqlite3"

    def invoke(self, *args, db=None, expected=0):
        stdout, stderr = StringIO(), StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = main(["--db", str(db or self.db), *args])
        self.assertEqual(status, expected, stderr.getvalue())
        return stdout.getvalue() if status == 0 else stderr.getvalue()

    def test_cli_workflow(self):
        self.invoke("add", "DEMO-001", "--seller", "Example Studio", "--customer", "Sample Workshop",
                    "--issued", str(ISSUED), "--due", str(DUE), "--tax-rate", "8.25",
                    "--item", "Design consultation", "2", "75.00", "--item", "Printed proof", "1", "25.00")
        self.invoke("pay", "DEMO-001", "50.00", "--date", str(DUE))
        self.assertIn("DEMO-001", self.invoke("list", "--as-of", str(DUE)))
        self.assertNotIn("DEMO-001", self.invoke("list", "--as-of", "2026-01-01"))
        self.assertNotIn("DEMO-001", self.invoke("overdue", "--as-of", str(DUE)))
        self.assertIn("139.44\tpartial\tyes", self.invoke("overdue", "--as-of", str(LATE)))
        self.assertIn("Tax (8.25%): USD 14.44", self.invoke("show", "DEMO-001"))
        pdf = self.root / "invoice.pdf"
        self.invoke("pdf", "DEMO-001", str(pdf))
        self.assertEqual(PdfReader(pdf).metadata.title, "Invoice DEMO-001")
        self.invoke("pay", "DEMO-001", "139.44", "--date", str(LATE))
        self.assertNotIn("DEMO-001", self.invoke("overdue", "--as-of", str(LATE)))

    def test_export_and_restore_sample(self):
        self.invoke("import-csv", str(SAMPLE))
        exported = self.root / "export.csv"
        restored = self.root / "restored.sqlite3"
        self.invoke("export-csv", str(exported))
        self.invoke("import-csv", str(exported), db=restored)
        with open_ledger(self.db) as original, open_ledger(restored) as copy:
            self.assertEqual(list(original.all()), list(copy.all()))

    def test_import_rolls_back_on_duplicate(self):
        with open_ledger(self.db, write=True) as ledger:
            ledger.add(sample_invoice(number="DEMO-002"))
        self.assertIn("already exists", self.invoke("import-csv", str(SAMPLE), expected=1))
        self.assertNotIn("DEMO-001", self.invoke("list", "--as-of", str(LATE)))

    def test_overpayment_keeps_the_ledger_intact(self):
        self.invoke("import-csv", str(SAMPLE))
        error = self.invoke("pay", "DEMO-001", "140", "--date", str(DUE), expected=1)
        self.assertIn("exceed the invoice total", error)
        self.assertIn("139.44\tpartial\tyes", self.invoke("overdue", "--as-of", str(LATE)))

    def test_exports_preserve_existing_files(self):
        self.invoke("import-csv", str(SAMPLE))
        original = self.db.read_bytes()
        self.invoke("export-csv", str(self.db), expected=1)
        self.invoke("pdf", "DEMO-001", str(self.db), expected=1)
        self.assertEqual(self.db.read_bytes(), original)

    def test_concurrent_payments_cannot_overpay(self):
        with open_ledger(self.db, write=True) as ledger:
            ledger.add(sample_invoice())
        ready = Barrier(2, timeout=5)

        def attempt_payment():
            ready.wait()
            try:
                with open_ledger(self.db, write=True) as ledger:
                    ledger.record_payment("DEMO-001", Payment(DUE, D("100")))
            except ValueError as exc:
                return str(exc)
            return "recorded"

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = [executor.submit(attempt_payment) for _ in range(2)]
            self.assertCountEqual((result.result() for result in results), ["recorded", "payments exceed the invoice total"])
        with open_ledger(self.db) as ledger:
            self.assertEqual(ledger.get("DEMO-001").balance(DUE), D("89.44"))

    def test_monthly_preview_and_run_preserve_the_schedule_anchor(self):
        self.invoke("import-csv", str(SAMPLE))
        self.invoke("recurring", "add", "STUDIO", "DEMO-001", "--start", "2028-01-31", "--terms", "15")

        preview = self.invoke("recurring", "preview", "--through", "2028-03-31")
        self.assertIn("Would create 3", preview)
        self.assertIn("STUDIO-2028-01\t2028-01-31\t2028-02-15", preview)
        self.assertIn("STUDIO-2028-02\t2028-02-29\t2028-03-15", preview)
        self.assertIn("STUDIO-2028-03\t2028-03-31\t2028-04-15", preview)
        self.assertNotIn("STUDIO-2028", self.invoke("list", "--as-of", "2028-03-31"))
        self.assertIn("15\t2028-01-31", self.invoke("recurring", "list"))

        self.assertIn("Created 3", self.invoke("recurring", "run", "--through", "2028-03-31"))
        self.assertIn("Created 0", self.invoke("recurring", "run", "--through", "2028-03-31"))
        self.assertIn("15\t2028-04-30", self.invoke("recurring", "list"))
        with open_ledger(self.db) as ledger:
            source = ledger.get("DEMO-001")
            generated = ledger.get("STUDIO-2028-02")
        self.assertEqual(generated, replace(
            source, number="STUDIO-2028-02", issued=date(2028, 2, 29), due=date(2028, 3, 15), payments=(),
        ))
        pdf = self.root / "recurring.pdf"
        self.invoke("pdf", generated.number, str(pdf))
        self.assertEqual(PdfReader(pdf).metadata.title, "Invoice STUDIO-2028-02")

    def test_a_recurring_run_rolls_back_on_a_number_collision(self):
        self.invoke("import-csv", str(SAMPLE))
        self.invoke("recurring", "add", "STUDIO", "DEMO-001", "--start", "2026-01-31", "--terms", "0")
        with open_ledger(self.db, write=True) as ledger:
            ledger.add(sample_invoice(number="STUDIO-2026-03"))
        self.assertIn("already in use", self.invoke("recurring", "preview", "--through", "2026-03-31", expected=1))
        self.assertIn("already exists", self.invoke("recurring", "run", "--through", "2026-03-31", expected=1))
        self.assertIn("0\t2026-01-31", self.invoke("recurring", "list"))
        self.assertNotIn("STUDIO-2026-01", self.invoke("list", "--as-of", "2026-03-31"))
        self.assertNotIn("STUDIO-2026-02", self.invoke("list", "--as-of", "2026-03-31"))

    def test_stopped_schedules_preserve_generated_invoices(self):
        self.invoke("import-csv", str(SAMPLE))
        self.invoke("recurring", "add", "STUDIO", "DEMO-001", "--start", "2026-01-31", "--terms", "0")
        self.invoke("recurring", "run", "--through", "2026-02-01")
        self.invoke("recurring", "stop", "STUDIO")
        self.assertIn("inactive", self.invoke("recurring", "list"))
        self.assertIn("Created 0", self.invoke("recurring", "run", "--through", "2026-03-31"))
        self.assertIn("STUDIO-2026-01", self.invoke("list", "--as-of", "2026-03-31"))

    def test_invalid_monthly_schedules_are_rejected(self):
        self.invoke("import-csv", str(SAMPLE))
        prefix = ("recurring", "add")
        self.assertIn("schedule name", self.invoke(*prefix, "bad/name", "DEMO-001", "--start", str(DUE), "--terms", "0", expected=1))
        self.assertIn("was not found", self.invoke(*prefix, "STUDIO", "MISSING", "--start", str(DUE), "--terms", "0", expected=1))
        self.assertIn("zero days or more", self.invoke(*prefix, "STUDIO", "DEMO-001", "--start", str(DUE), "--terms", "-1", expected=1))
        self.assertIn("supported calendar", self.invoke(*prefix, "STUDIO", "DEMO-001", "--start", str(date.max), "--terms", "1", expected=1))

    def test_concurrent_runs_create_one_invoice_per_period(self):
        self.invoke("import-csv", str(SAMPLE))
        self.invoke("recurring", "add", "STUDIO", "DEMO-001", "--start", str(DUE), "--terms", "15")
        ready = Barrier(2, timeout=5)

        def generate():
            ready.wait()
            with open_ledger(self.db, write=True) as ledger:
                return [invoice.number for invoice in ledger.recurring_invoices(DUE, create=True)]

        with ThreadPoolExecutor(max_workers=2) as executor:
            runs = [executor.submit(generate) for _ in range(2)]
            self.assertCountEqual((tuple(run.result()) for run in runs), [(), ("STUDIO-2026-01",)])

    def test_aging_groups_overdue_day_boundaries_by_currency(self):
        as_of = date(2026, 6, 1)
        with open_ledger(self.db, write=True) as ledger:
            for index, days_overdue in enumerate((-1, 0, 1, 30, 31, 60, 61, 90, 91)):
                ledger.add(sample_invoice(
                    number=f"USD-{index}", due=as_of - timedelta(days=days_overdue), tax_rate=D("0"),
                    items=(Item("Service", D("1"), D("10")),),
                ))
            ledger.add(sample_invoice(number="EUR-1", currency="EUR", due=as_of))
        report = self.invoke("aging", "--as-of", str(as_of))
        self.assertIn("USD\t20.00\t20.00\t20.00\t20.00\t10.00\t90.00", report)
        self.assertIn("EUR\t189.44\t0.00\t0.00\t0.00\t0.00\t189.44", report)

    def test_aging_uses_only_issued_invoices_and_payments_as_of_the_report(self):
        self.invoke("import-csv", str(SAMPLE))
        self.invoke("pay", "DEMO-001", "139.44", "--date", "2026-01-22")
        self.invoke("pay", "DEMO-002", "100.00", "--date", "2026-01-22")
        self.assertIn("No open invoices", self.invoke("aging", "--as-of", "2026-01-01"))
        self.assertIn("USD\t100.00\t139.44\t0.00\t0.00\t0.00\t239.44", self.invoke("aging", "--as-of", str(LATE)))
        self.assertIn("No open invoices", self.invoke("aging", "--as-of", "2026-01-22"))

    def test_reminder_uses_outstanding_balance_and_rejects_ineligible_invoices(self):
        self.invoke("import-csv", str(SAMPLE))
        self.assertIn("no overdue balance", self.invoke("reminder", "DEMO-001", "--as-of", str(DUE), expected=1))
        draft = self.invoke("reminder", "DEMO-001", "--as-of", str(LATE))
        self.assertIn("Subject: Payment reminder for invoice DEMO-001", draft)
        self.assertIn("Hello Sample Workshop", draft)
        self.assertIn("due on 2026-01-20", draft)
        self.assertIn("received USD 50.00", draft)
        self.assertIn("outstanding balance as of 2026-01-21 is USD 139.44", draft)
        self.invoke("pay", "DEMO-001", "139.44", "--date", str(LATE))
        self.assertIn("no overdue balance", self.invoke("reminder", "DEMO-001", "--as-of", str(LATE), expected=1))
