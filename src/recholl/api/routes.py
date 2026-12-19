"""The `/api` routes. Every one needs a token (`api.web_auth`). The quiz routes only wrap
`recholl.quiz`, so the bot and the web page take the same quiz."""

import datetime as dt
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request

from recholl import daily, quiz
from recholl.ai.adapter import Adapter
from recholl.api.schemas import (
    AnswerIn,
    AnswerOut,
    GradeOut,
    HistoryOut,
    QuizOut,
    ReadOut,
    ResultsOut,
    SettingsOut,
    SettingsPatch,
    StartOut,
    StatsOut,
    SubmitOut,
    TextsOut,
    TodayOut,
)
from recholl.api.views import history_out, quiz_out, results_out
from recholl.api.web_auth import get_store, now, require_token
from recholl.i18n import MESSAGES
from recholl.store.protocol import Store

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api", dependencies=[Depends(require_token)])
AppStore = Annotated[Store, Depends(get_store)]
Now = Annotated[datetime, Depends(now)]
PAGE = "page_"


def adapter(request: Request) -> Adapter | None:
    return request.app.state.adapter


def clock(request: Request) -> Callable[[], datetime]:
    return request.app.state.clock


AppAdapter = Annotated[Adapter | None, Depends(adapter)]
Clock = Annotated[Callable[[], datetime], Depends(clock)]


def _grade_later(
    tasks: BackgroundTasks, store: Store, ai: Adapter | None, quiz_id: int, at: Callable
) -> bool:
    """Grade the open answers after the response, in a worker thread, as the bot does."""
    done = quiz.load(store, quiz_id)
    if ai is None or done is None or not any(i.to_grade for i in done.items):
        return False
    if not quiz.reserve_grading(quiz_id):  # held from now, so the page sees `grading`
        return True  # someone else is grading it already
    tasks.add_task(_grade_reserved, store, ai, quiz_id, at)
    return True


def _grade_reserved(store: Store, ai: Adapter, quiz_id: int, at: Callable) -> None:
    """A background task. One that raises must not stop the next quiz's task; `grade_pending`
    releases the claim. A task that never runs (the client left before the response was sent)
    leaves a claim that expires (`quiz.STALE_AFTER`)."""
    try:
        quiz.grade_pending(store, ai, quiz_id, at, reserved=True)
    except Exception:
        log.exception("grading after a web submit failed")


@router.get("/today")
def today(store: AppStore, at: Now) -> TodayOut:
    return daily.today_out(store, at)


@router.post("/today")
def open_today(store: AppStore, at: Now) -> TodayOut:
    """Store today's cards and quiz, as the reminder does, then show them. The reminder
    later sends the same day."""
    daily.get_or_create_session(store, daily.today(store, at))
    return daily.today_out(store, at)


@router.post("/days/{day}/read")
def read(day: dt.date, store: AppStore, at: Now) -> ReadOut:
    if daily.mark_session_read(store, day, at):
        return ReadOut(status="done")
    return ReadOut(status="already" if store.daily_session(day.isoformat()) else "unknown")


@router.get("/quiz/{quiz_id}")
def get_quiz(quiz_id: int, store: AppStore) -> QuizOut:
    if (out := quiz_out(store, quiz_id)) is None:
        raise HTTPException(404, "no such quiz")
    return out


@router.post("/quiz/{quiz_id}/start")
def start(
    quiz_id: int, store: AppStore, tasks: BackgroundTasks, ai: AppAdapter, at: Clock
) -> StartOut:
    started = quiz.start(store, quiz_id)
    for old in started.closed:
        _grade_later(tasks, store, ai, old, at)
    return StartOut(
        status=started.status, closed=list(started.closed), quiz=quiz_out(store, quiz_id)
    )


@router.post("/quiz/{quiz_id}/answer")
def answer(quiz_id: int, body: AnswerIn, store: AppStore, at: Now) -> AnswerOut:
    result = quiz.answer(store, quiz_id, body.question_id, body.given, at)
    return AnswerOut(result=result, quiz=quiz_out(store, quiz_id))


@router.post("/quiz/{quiz_id}/submit")
def submit(
    quiz_id: int, store: AppStore, tasks: BackgroundTasks, ai: AppAdapter, at: Clock
) -> SubmitOut:
    result = quiz.submit(store, quiz_id)
    grading = result == "submitted" and _grade_later(tasks, store, ai, quiz_id, at)
    return SubmitOut(result=result, grading=grading)


@router.get("/quiz/{quiz_id}/results")
def results(quiz_id: int, store: AppStore, ai: AppAdapter) -> ResultsOut:
    if quiz.load(store, quiz_id) is None:
        raise HTTPException(404, "no such quiz")
    if (out := results_out(store, quiz_id, ai is not None)) is None:
        raise HTTPException(409, "the quiz is not submitted")
    return out


@router.post("/quiz/{quiz_id}/grade")
def grade_again(
    quiz_id: int, store: AppStore, tasks: BackgroundTasks, ai: AppAdapter, at: Clock
) -> GradeOut:
    done = quiz.load(store, quiz_id)
    if done is None or done.row.status != "submitted":
        return GradeOut(status="unknown")
    if ai is None:
        return GradeOut(status="no_ai")
    if quiz.is_grading(quiz_id):
        return GradeOut(status="busy")
    return GradeOut(status="started" if _grade_later(tasks, store, ai, quiz_id, at) else "nothing")


@router.get("/history")
def history(store: AppStore) -> HistoryOut:
    return history_out(store)


@router.get("/texts")
def texts(store: AppStore) -> TextsOut:
    lang = daily.read_settings(store).language
    words = {k.removeprefix(PAGE): v for k, v in MESSAGES[lang].items() if k.startswith(PAGE)}
    return TextsOut(language=lang, texts=words)


@router.get("/settings")
def settings(store: AppStore) -> SettingsOut:
    return daily.read_settings(store)


@router.patch("/settings")
def change_settings(patch: SettingsPatch, store: AppStore, at: Now) -> SettingsOut:
    return daily.update_settings(store, patch, at)


@router.get("/stats")
def stats(store: AppStore, at: Now) -> StatsOut:
    return daily.stats(store, at)
