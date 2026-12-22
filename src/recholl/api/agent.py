"""`/api/agent`: the owner's local agent fetches open answers to grade, "not an error"
decisions and cards that need more questions, and posts grades.

It has a token of its own (`/agent` in the bot), valid until revoked or replaced. Only the
sha256 is stored. A web token doesn't open these routes, and this token opens no others."""

import hmac
import logging
import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from recholl import daily, quiz
from recholl.ai.usage import Notice, month_of
from recholl.api.web_auth import bearer_token, get_store, now, token_hash
from recholl.check.issues import tell_decisions
from recholl.i18n import t
from recholl.srs.supply import cards_to_ask_about
from recholl.store.protocol import Store

log = logging.getLogger(__name__)
TOKEN = "agent_token"  # sync_state: the hash; empty when revoked
PREFIX = "rcla_"  # so that `ai.redact` knows one it was never told about
PAGE = 50  # answers in one reply; the agent asks again after grading them


def issue(store: Store) -> str:
    """A new token. The one before it stops working."""
    token = PREFIX + secrets.token_urlsafe(32)
    store.set_sync_value(TOKEN, token_hash(token))
    return token


def revoke(store: Store) -> bool:
    """False if there was none."""
    had = bool(store.sync_value(TOKEN))
    store.set_sync_value(TOKEN, "")
    return had


def require_agent(request: Request, response: Response) -> None:
    """A Bearer header only: no cookie, so no other site can use it."""
    response.headers["Cache-Control"] = "no-store"
    token, stored = bearer_token(request), get_store(request).sync_value(TOKEN)
    if not token or not stored or not hmac.compare_digest(token_hash(token), stored):
        raise HTTPException(401, "a valid agent token is required", {"WWW-Authenticate": "Bearer"})


class Criterion(BaseModel):
    points: float
    criterion: str


class PendingAnswer(BaseModel):
    quiz_id: int
    question_id: str
    prompt: str
    reference: str
    rubric: list[Criterion]
    language: str
    given: str  # what the owner typed


class Decision(BaseModel):
    note_path: str
    quote: str
    line: int
    status: Literal["dismissed", "open"]  # open: "not an error" was undone


class PendingOut(BaseModel):
    answers: list[PendingAnswer]
    more_answers: int  # not in this reply
    decisions: list[Decision]
    cards: list[str]  # IDs of cards that need more questions


class GradeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quiz_id: int = Field(ge=1, lt=2**63)
    question_id: str = Field(min_length=1, max_length=200)
    score: float = Field(ge=0, le=1, allow_inf_nan=False, strict=True)
    feedback: str = Field(max_length=2000)


class GradesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    graded_by: str = Field(min_length=1, max_length=100)
    grades: list[GradeIn] = Field(min_length=1, max_length=PAGE)


class GradesOut(BaseModel):
    graded: int
    skipped: list[str]  # question IDs: graded before, or not waiting for a grade


router = APIRouter(prefix="/api/agent", dependencies=[Depends(require_agent)])
AppStore = Annotated[Store, Depends(get_store)]


@router.get("/pending")
def pending(store: AppStore, request: Request, answers_only: bool = False) -> PendingOut:
    """`answers_only`: the caller won't use the rest, so no decision counts as told."""
    waiting = quiz.waiting(store)
    return PendingOut(
        answers=[
            PendingAnswer(
                quiz_id=quiz_id,
                question_id=q.id,
                prompt=q.prompt,
                reference=q.correct,
                rubric=quiz.rubric_of(q),
                language=q.language,
                given=answer.given,
            )
            for quiz_id, q, answer in waiting[:PAGE]
        ],
        more_answers=max(0, len(waiting) - PAGE),
        decisions=[
            Decision(note_path=r.note_path, quote=r.quote, line=r.line or 1, status=r.status)
            for r in ([] if answers_only else tell_decisions(store))
        ],
        cards=[] if answers_only else cards_to_ask_about(store, daily.today(store, now(request))),
    )


@router.post("/grades")
def grades(body: GradesIn, store: AppStore, request: Request) -> GradesOut:
    """Each grade is saved with its review, once. The bot sends one message about them all."""
    at, by, graded, skipped = now(request), body.graded_by, 0, []
    try:
        for g in body.grades:
            grade = (g.score, g.feedback.strip(), by, at)
            if quiz.save_agent_grade(store, g.quiz_id, g.question_id, *grade):
                graded += 1
            else:
                skipped.append(g.question_id)
    finally:  # also if one failed: those before it are saved
        if graded:
            lang = "uk" if store.setting("language") == "uk" else "en"
            text = t(lang, "agent_graded", count=graded)  # no note text: a notice is kept
            kind = f"agent_grades:{at.isoformat()}"
            store.add_notice(Notice(kind, month_of(at.date()), text))
    log.info("the agent graded %d answer(s), %d skipped", graded, len(skipped))
    return GradesOut(graded=graded, skipped=skipped)
