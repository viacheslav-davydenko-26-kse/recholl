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
    html: str  # `text` as a small, escaped HTML subset (b, i, s, u, code, pre, a, blockquote)
    words: int


class QuestionOut(BaseModel):
    """A question before it is answered: no correct answer, explanation or rubric."""

    id: str
    type: Literal["choice", "open"]
    prompt: str
    prompt_html: str
    options: list[str] | None = None  # choice only, in the order to show them; send one back
    options_html: list[str] | None = None  # the same options, for showing


class TodayOut(BaseModel):
    date: dt.date
    stored: bool  # False: a preview, nothing was sent or saved yet
    read_at: dt.datetime | None = None
    quiz_id: int | None = None  # None in a preview, or on a day without questions
    quiz_status: Literal["new", "in_progress", "submitted"] | None = None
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
    accuracy_percent: int | None  # `accuracy` rounded as the bot shows it


# --- M6: the quiz, history and the web page. Thin views of `recholl.quiz`. ---


class ReadOut(BaseModel):
    status: Literal["done", "already", "unknown"]


class QuizOut(BaseModel):
    """Where a quiz stands. `next` is the question to answer now (None when all are answered
    or the quiz can't be taken); `number` counts from 1 among the questions still in it."""

    id: int
    date: dt.date
    status: Literal["new", "in_progress", "submitted"]
    total: int
    answered: int
    startable: bool  # the newest quiz, not submitted: start/continue works
    next: QuestionOut | None = None
    number: int | None = None


class StartOut(BaseModel):
    status: Literal["open", "submitted", "expired", "empty", "unknown"]
    closed: list[int]  # older unfinished quizzes this start submitted (graded in background)
    quiz: QuizOut | None = None


class AnswerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1, max_length=200)
    given: str = Field(min_length=1, max_length=4000)  # the option's text, or the typed answer

    @field_validator("given")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("an answer can't be empty")
        return value


class SessionIn(BaseModel):
    """The token from the `/login#<token>` link, traded for a cookie."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=200)


class AnswerOut(BaseModel):
    result: Literal["saved", "already", "closed", "changed"]
    quiz: QuizOut | None = None


class SubmitOut(BaseModel):
    result: Literal["submitted", "already", "unfinished", "unknown"]
    grading: bool  # open answers are being graded in the background


class ResultItem(BaseModel):
    number: int
    type: Literal["choice", "open"]
    removed: bool  # its note was ignored since: no texts are shown
    prompt_html: str = ""
    given: str = ""  # open: shown as typed (plain text)
    given_html: str = ""  # choice: the option given, for showing
    score: float | None = None
    mark: Literal["right", "partial", "wrong", "pending"]
    feedback: str | None = None
    correct: str = ""  # choice: the right option; open: the reference answer (Markdown)
    correct_html: str = ""  # `correct`, for showing
    explanation_html: str = ""


class ResultsOut(BaseModel):
    """Only for a submitted quiz: before that the right answers stay hidden (409)."""

    id: int
    date: dt.date
    right: int  # choice questions answered right
    choice_total: int
    items: list[ResultItem]
    grading: bool  # grading runs now; poll again
    can_grade: bool  # some open answers are ungraded and an AI key is set
    failure: Literal["budget", "error"] | None = None  # why the last grading round stopped


class GradeOut(BaseModel):
    status: Literal["started", "busy", "nothing", "no_ai", "unknown"]


class HistoryItem(BaseModel):
    quiz_id: int
    date: dt.date
    status: Literal["new", "in_progress", "submitted"]
    total: int
    answered: int
    right: int  # choice questions right
    choice_total: int
    accuracy: float | None  # mean score of graded answers
    accuracy_percent: int | None  # rounded once here, so the bot and the page agree


class HistoryOut(BaseModel):
    days: list[HistoryItem]  # newest first


class TextsOut(BaseModel):
    language: Language
    texts: dict[str, str]  # the `page_*` texts of `recholl.i18n`, without the prefix
