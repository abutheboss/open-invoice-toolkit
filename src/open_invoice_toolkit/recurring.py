"""Monthly invoice schedules and their billing dates."""

import re
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date, timedelta

from .models import Invoice


@dataclass(frozen=True)
class MonthlySchedule:
    name: str
    source_number: str
    starts_on: date
    terms_days: int

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,23}", self.name):
            raise ValueError(
                "schedule name must be 1 to 24 letters, digits, dots, underscores or dashes "
                "and start with a letter or digit"
            )
        if self.terms_days < 0:
            raise ValueError("payment terms must be zero days or more")

    def make_invoice(self, source: Invoice, issued: date) -> Invoice:
        try:
            due = issued + timedelta(days=self.terms_days)
        except OverflowError as exc:
            raise ValueError(f"payment terms place the due date outside the supported calendar for {self.name!r}") from exc
        return replace(source, number=f"{self.name}-{issued.isoformat()[:7]}", issued=issued, due=due, payments=())

    def next_after(self, issued: date) -> date | None:
        if issued.year == 9999 and issued.month == 12:
            return None
        year = issued.year + (issued.month == 12)
        month = issued.month % 12 + 1
        return date(year, month, min(self.starts_on.day, monthrange(year, month)[1]))
