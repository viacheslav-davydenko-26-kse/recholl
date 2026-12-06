"""AiUsage log and owner notices: the `UsageStore` protocol. `store.sqlite.SqliteStore`
implements it, so spending survives a restart."""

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
