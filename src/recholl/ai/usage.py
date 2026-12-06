"""AiUsage log and owner notices. `MemoryUsageStore` stands in until SQLite arrives in M4a;
the SQLite store will implement the same `UsageStore` protocol."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class UsageRow:  # design §3 AiUsage
    date: date
    purpose: str
    model: str
    tokens_in: int
    tokens_out: int
    cost: Decimal


@dataclass(frozen=True)
class Notice:
    kind: str
    month: str  # YYYY-MM
    text: str


def month_of(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


class UsageStore(Protocol):
    def add(self, row: UsageRow) -> None: ...

    def spent(self, month: str) -> Decimal: ...

    def add_notice(self, notice: Notice) -> bool:
        """Store the notice unless one of the same kind exists for that month. True if stored."""


class MemoryUsageStore:
    def __init__(self) -> None:
        self.rows: list[UsageRow] = []
        self.notices: list[Notice] = []

    def add(self, row: UsageRow) -> None:
        self.rows.append(row)

    def spent(self, month: str) -> Decimal:
        return sum((r.cost for r in self.rows if month_of(r.date) == month), Decimal(0))

    def add_notice(self, notice: Notice) -> bool:
        if any(n.kind == notice.kind and n.month == notice.month for n in self.notices):
            return False
        self.notices.append(notice)
        return True
