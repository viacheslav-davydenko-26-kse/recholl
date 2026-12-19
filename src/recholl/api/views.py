"""The quiz as the web page sees it: views of `recholl.quiz`, which decides everything. Nothing
here scores, orders or closes a quiz."""

from recholl import quiz
from recholl.api.schemas import HistoryItem, HistoryOut, QuizOut, ResultItem, ResultsOut
from recholl.bot.cards import markdown_html
from recholl.daily import question_out
from recholl.srs.review import GOOD_AT, HARD_AT
from recholl.store.protocol import Store


def quiz_out(store: Store, quiz_id: int) -> QuizOut | None:
    done = quiz.load(store, quiz_id)
    if done is None:
        return None
    row = done.row
    newest = store.quizzes()[-1].id == quiz_id
    step = done.next if row.status != "submitted" else None
    return QuizOut(
        id=quiz_id,
        date=row.date,
        status=row.status,
        total=len(done.items),
        answered=done.answered,
        startable=row.status != "submitted" and (row.status == "in_progress" or newest),
        next=question_out(row.date, step.question) if step else None,
        number=done.answered + 1 if step else None,
    )


def _mark(score: float | None) -> str:
    if score is None:
        return "pending"
    return "right" if score >= GOOD_AT else "partial" if score >= HARD_AT else "wrong"


def results_out(store: Store, quiz_id: int, can_grade_ai: bool) -> ResultsOut | None:
    """None unless the quiz is submitted: the right answers stay hidden until then."""
    done = quiz.load(store, quiz_id)
    if done is None or done.row.status != "submitted":
        return None
    answered = [i for i in done.items if i.answer is not None]
    choice = [i for i in answered if i.question.type == "choice"]
    items = []
    for number, item in enumerate(answered, 1):
        question, answer = item.question, item.answer
        if not question.prompt:  # its note is ignored now and the text was wiped
            items.append(
                ResultItem(number=number, type=question.type, removed=True, mark="pending")
            )
            continue
        is_open = question.type == "open"
        items.append(
            ResultItem(
                number=number,
                type=question.type,
                removed=False,
                prompt_html=markdown_html(question.prompt),
                given=answer.given,
                score=answer.score,
                mark=_mark(answer.score),
                feedback=answer.feedback if is_open else None,
                correct=question.correct,
                given_html="" if is_open else markdown_html(answer.given),
                correct_html=markdown_html(question.correct),
                explanation_html=markdown_html(question.explanation),
            )
        )
    grading = quiz.is_grading(quiz_id)
    return ResultsOut(
        id=quiz_id,
        date=done.row.date,
        right=sum(i.answer.score == 1 for i in choice),
        choice_total=len(choice),
        items=items,
        grading=grading,
        can_grade=can_grade_ai and not grading and any(i.to_grade for i in done.items),
    )


def history_out(store: Store, limit: int = 60) -> HistoryOut:
    days = []
    for row in reversed(store.quizzes()[-limit:]):
        done = quiz.load(store, row.id)
        if done is None:
            continue
        answers = [i for i in done.items if i.answer is not None]
        choice = [i for i in answers if i.question.type == "choice"]
        scores = [i.answer.score for i in answers if i.answer.score is not None]
        days.append(
            HistoryItem(
                quiz_id=row.id,
                date=row.date,
                status=row.status,
                total=len(done.items),
                answered=len(answers),
                right=sum(i.answer.score == 1 for i in choice),
                choice_total=len(choice),
                accuracy=sum(scores) / len(scores) if scores else None,
            )
        )
    return HistoryOut(days=days)
