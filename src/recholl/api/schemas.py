"""What the API takes and returns. The bot validates settings with `SettingsPatch` too."""

import datetime as dt
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator

Language = Literal["uk", "en"]


class CardOut(BaseModel):
    id: str
    note_path: str
    heading: list[str]
    text: str
    words: int


class QuestionOut(BaseModel):
    """A question before it is answered: no correct answer, explanation or rubric."""

    id: str
    type: Literal["choice", "open"]
    prompt: str
    options: list[str] | None = None  # choice only


class TodayOut(BaseModel):
    date: dt.date
    stored: bool  # False: a preview, nothing was sent or saved yet
    read_at: dt.datetime | None = None
    cards: list[CardOut]
    quiz: list[QuestionOut]


class SettingsOut(BaseModel):
    notify_time: str | None  # HH:MM in `timezone`; None until set up
    timezone: str
    cards_per_day: int
    questions_per_day: int
    language: Language


class SettingsPatch(BaseModel):
    """Only the fields sent are changed; `null` is refused."""

    model_config = ConfigDict(extra="forbid")

    notify_time: str = Field(default=None, pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")
    timezone: str = None
    cards_per_day: int = Field(default=None, ge=1, le=3, strict=True)
    questions_per_day: int = Field(default=None, ge=0, le=50, strict=True)
    language: Language = None

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            raise ValueError("unknown time zone; use a name like Europe/Kyiv") from None
        return value


class StatsOut(BaseModel):
    cards_total: int  # cards that can be shown
    cards_learned: int  # read at least once
    due_today: int
    answers_total: int
    accuracy: float | None  # mean score of graded answers; None before the first
