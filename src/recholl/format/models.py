"""`.recholl/` format v1 as pydantic models. The JSON Schemas in `skill/recholl/schemas/`
are generated from these (`python -m recholl.format.schema --write`)."""

import hashlib
import unicodedata
from collections.abc import Iterable
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

FORMAT_VERSION = 1

CardId = Annotated[str, StringConstraints(pattern=r"^c_[0-9a-f]{16}$")]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Commit = Annotated[str, StringConstraints(pattern=r"^([0-9a-f]{40}|[0-9a-f]{64})$")]
Text = Annotated[str, StringConstraints(pattern=r"\S")]  # at least one non-space character
OneLine = Annotated[str, StringConstraints(pattern=r"^[^\r\n]*\S[^\r\n]*$")]
Language = Literal["uk", "en"]
IssueKind = Literal["fact", "code", "typo", "broken_char"]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CardEntry(_Model):
    """One card, exactly as `recholl cards --json` prints it."""

    id: CardId
    note_path: str
    heading: list[str] = Field(description="Heading path of the card's first section.")
    text: str
    content_hash: Sha256
    words: int = Field(ge=0)
    sections: list[CardId] = Field(
        min_length=1, description="IDs of the sections merged into this card; first is `id`."
    )


class CardsFile(_Model):
    """`.recholl/cards/<note path without .md>.json`: the cards of one note."""

    note_path: str = Field(description="Note path relative to the repo root, POSIX, NFC.")
    cards: list[CardEntry]


class RubricItem(_Model):
    points: float = Field(gt=0, le=1)
    criterion: Text


class _QuestionBase(_Model):
    card_ids: list[CardId] = Field(
        min_length=1, description="Cards this question is about; all from this file's note."
    )
    prompt: Text = Field(description="The question, in the note's language. Markdown.")
    correct: Text = Field(
        description="choice: the exact text of the right option. open: the reference answer."
    )
    explanation: Text = Field(description="Why the answer is right; cites note › heading.")
    language: Language = Field(description="The note's language.")
    generated_by: Text = Field(description="Who wrote it, e.g. claude-code/claude-opus-5-5.")
    source_commit: Commit = Field(description="Notes repo commit the cards were read at.")
    card_hashes: dict[CardId, Sha256] = Field(
        description="`content_hash` of each card in `card_ids` when the question was written."
    )

    @model_validator(mode="after")
    def _cards_match_hashes(self):
        if len(set(self.card_ids)) != len(self.card_ids):
            raise ValueError("card_ids has duplicates")
        if set(self.card_hashes) != set(self.card_ids):
            raise ValueError("card_hashes must have exactly one entry per card in card_ids")
        return self


class ChoiceQuestion(_QuestionBase):
    type: Literal["choice"]
    options: list[Text] = Field(min_length=3, max_length=6)

    @model_validator(mode="after")
    def _correct_is_an_option(self):
        if len(set(self.options)) != len(self.options):
            raise ValueError("options has duplicates")
        if self.correct not in self.options:
            raise ValueError("correct must be the exact text of one of the options")
        return self


class OpenQuestion(_QuestionBase):
    type: Literal["open"]
    rubric: list[RubricItem] = Field(min_length=1)

    @model_validator(mode="after")
    def _rubric_sums_to_one(self):
        total = sum(item.points for item in self.rubric)
        if abs(total - 1) > 0.01:
            raise ValueError(f"rubric points must add up to 1, got {total:g}")
        return self


Question = Annotated[ChoiceQuestion | OpenQuestion, Field(discriminator="type")]


class QuestionsFile(_Model):
    """`.recholl/questions/<note path without .md>.json`: the questions of one note."""

    note_path: str = Field(description="Note path relative to the repo root, POSIX, NFC.")
    questions: list[Question]


class NoteIssue(_Model):
    """One error found in a note. The note itself is never edited."""

    line: int = Field(ge=1, description="1-based line of the note file that holds `quote`.")
    quote: OneLine = Field(
        description="The wrong text, copied exactly from that one line. Short, but long enough "
        "to occur only once in the note (at most the whole line)."
    )
    kind: IssueKind
    suggestion: Text = Field(description="The fix and why, in the note's language.")
    status: Literal["open", "dismissed"] = Field(
        default="open", description="dismissed: the owner said it is not an error."
    )


class CheckedNote(_Model):
    """A note that was checked; no issues means it is clean."""

    note_path: str = Field(description="Note path relative to the repo root, POSIX, NFC.")
    content_hash: Sha256 = Field(description="Hash of the note text that was checked.")
    issues: list[NoteIssue]


class NoteIssuesFile(_Model):
    """`.recholl/reports/note-issues.json`: the errors found in all checked notes."""

    checked_commit: Commit = Field(description="Notes repo commit at the last check.")
    generated_by: Text = Field(description="Who checked, e.g. claude-code/claude-opus-5-5.")
    notes: list[CheckedNote]

    @model_validator(mode="after")
    def _one_entry_per_note(self):
        if len({n.note_path for n in self.notes}) != len(self.notes):
            raise ValueError("notes has two entries for the same note_path")
        return self


def question_id(q: ChoiceQuestion | OpenQuestion) -> str:
    """Derived, never written: an unchanged question keeps its ID across regeneration."""
    return derive_id(q.card_ids, q.type, q.prompt)


def derive_id(card_ids: Iterable[str], kind: str, prompt: str) -> str:
    prompt = unicodedata.normalize("NFC", prompt.strip())
    key = "\x1f".join([*sorted(card_ids), kind, prompt])
    return "q_" + hashlib.sha256(key.encode()).hexdigest()[:16]
