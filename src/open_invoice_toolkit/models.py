"""Invoice validation, decimal calculations, and payment status."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
MAX_TOTAL = 999_999_999_999_999


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def parse_decimal(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"invalid decimal number {value!r}") from exc


def decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f")


def number(value: Decimal, label: str, places: int, maximum: int | Decimal) -> Decimal:
    if not value.is_finite() or not 0 <= value <= maximum:
        raise ValueError(f"{label} must be between 0 and {maximum}")
    rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    if value != rounded:
        raise ValueError(f"{label} allows up to {places} decimal places")
    return abs(rounded)


def iso_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"invalid date {value!r}, expected YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError(f"invalid date {value!r}, expected YYYY-MM-DD")
    return parsed


def clean_text(value: str, label: str, limit: int) -> str:
    value = value.strip()
    if not value or len(value) > limit or not value.isprintable():
        raise ValueError(f"{label} must contain 1 to {limit} printable characters")
    return value


@dataclass(frozen=True)
class Item:
    description: str
    quantity: Decimal
    unit_price: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "description", clean_text(self.description, "description", 500))
        quantity = number(self.quantity, "quantity", 3, Decimal("999999.999"))
        if not quantity:
            raise ValueError("quantity must be greater than zero")
        object.__setattr__(self, "quantity", quantity)
        object.__setattr__(self, "unit_price", number(self.unit_price, "unit price", 2, 999_999))

    @property
    def total(self) -> Decimal:
        return money(self.quantity * self.unit_price)


@dataclass(frozen=True)
class Payment:
    on: date
    amount: Decimal

    def __post_init__(self) -> None:
        amount = number(self.amount, "payment amount", 2, MAX_TOTAL)
        if not amount:
            raise ValueError("payment amount must be greater than zero")
        object.__setattr__(self, "amount", amount)


@dataclass(frozen=True)
class Invoice:
    number: str
    seller: str
    customer: str
    issued: date
    due: date
    currency: str
    tax_rate: Decimal
    items: tuple[Item, ...]
    payments: tuple[Payment, ...] = ()

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}", self.number):
            raise ValueError(
                "invoice number must be 1 to 40 letters, digits, dots, underscores or dashes "
                "and start with a letter or digit"
            )
        object.__setattr__(self, "seller", clean_text(self.seller, "seller", 160))
        object.__setattr__(self, "customer", clean_text(self.customer, "customer", 160))
        if self.due < self.issued:
            raise ValueError("due date cannot precede the issue date")
        if not re.fullmatch(r"[A-Za-z]{3}", self.currency):
            raise ValueError("currency must be a three-letter code")
        object.__setattr__(self, "currency", self.currency.upper())
        object.__setattr__(self, "tax_rate", number(self.tax_rate, "tax rate", 4, 100))
        if not self.items:
            raise ValueError("invoice must contain at least one item")
        if self.total > MAX_TOTAL:
            raise ValueError("invoice total exceeds the supported amount")
        if any(payment.on < self.issued for payment in self.payments):
            raise ValueError("payment date cannot precede the issue date")
        if sum((payment.amount for payment in self.payments), ZERO) > self.total:
            raise ValueError("payments exceed the invoice total")

    @property
    def subtotal(self) -> Decimal:
        return sum((item.total for item in self.items), ZERO)

    @property
    def tax(self) -> Decimal:
        return money(self.subtotal * self.tax_rate / 100)

    @property
    def total(self) -> Decimal:
        return self.subtotal + self.tax

    def paid(self, as_of: date) -> Decimal:
        return sum((payment.amount for payment in self.payments if payment.on <= as_of), ZERO)

    def balance(self, as_of: date) -> Decimal:
        return self.total - self.paid(as_of)

    def is_overdue(self, as_of: date) -> bool:
        return as_of > self.due and self.balance(as_of) > ZERO

    def status(self, as_of: date) -> str:
        if self.balance(as_of) == ZERO:
            return "paid"
        return "partial" if self.paid(as_of) else "unpaid"
