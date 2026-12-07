"""Outstanding balances and customer-facing reminder drafts."""

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

from .models import ZERO, Invoice

AGING_COLUMNS = ("Current", "1-30 days", "31-60 days", "61-90 days", "91+ days")
AGING_CUTOFFS = (0, 30, 60, 90)


def aging_balances(invoices: Iterable[Invoice], as_of: date) -> dict[str, list[Decimal]]:
    totals = defaultdict(lambda: [ZERO] * len(AGING_COLUMNS))
    for invoice in invoices:
        if invoice.issued > as_of:
            continue
        balance = invoice.balance(as_of)
        if balance == ZERO:
            continue
        bucket = bisect_left(AGING_CUTOFFS, (as_of - invoice.due).days)
        totals[invoice.currency][bucket] += balance
    return dict(totals)


def reminder_draft(invoice: Invoice, as_of: date) -> str:
    if not invoice.is_overdue(as_of):
        raise ValueError(f"invoice {invoice.number!r} has no overdue balance as of {as_of}")

    return (
        f"Subject: Payment reminder for invoice {invoice.number}\n\n"
        f"Hello {invoice.customer},\n\n"
        f"Invoice {invoice.number} was due on {invoice.due}. "
        f"The original total was {invoice.currency} {invoice.total:.2f}, "
        f"and we have received {invoice.currency} {invoice.paid(as_of):.2f}. "
        f"The outstanding balance as of {as_of} is {invoice.currency} {invoice.balance(as_of):.2f}.\n\n"
        "Please arrange payment when you can. If you have already paid or have a question, please let us know.\n\n"
        f"Thank you,\n{invoice.seller}"
    )
