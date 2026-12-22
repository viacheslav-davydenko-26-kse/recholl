"""`recholl export` and `/export`: one .zip with everything a new server needs.

- `.recholl/version`, `cards/`, `questions/`: what is in use now, in the agent's format, so it can
  be committed to a notes repo and passes `recholl validate`
- `progress.json`: every row of the database, except access tokens. Import reads only this file
"""

import io
import json
import zipfile
from datetime import UTC, date, datetime

from recholl import __version__
from recholl.api.agent import TOKEN as AGENT_TOKEN
from recholl.format import layout
from recholl.format.models import FORMAT_VERSION
from recholl.format.validate import card_files
from recholl.notes.model import Card
from recholl.store.protocol import QuestionRow, Store, Tables

PROGRESS = "progress.json"
ARCHIVE_FORMAT = 1
# Parents before children: import inserts in this order and deletes in the opposite one.
TABLES = (
    "note", "card", "review_state", "question", "quiz", "daily_session", "answer", "settings",
    "note_issue", "note_check", "ai_usage", "notice", "sync_state",
)  # fmt: skip
# Access to the old server must not open the new one: send /web and /agent again there.
LEFT_OUT = ("web_token",)


def file_name(day: date) -> str:
    return f"recholl-{day.isoformat()}.zip"


def without_tokens(tables: Tables) -> Tables:
    state = [r for r in tables["sync_state"] if r.get("key") != AGENT_TOKEN]
    return tables | {"sync_state": state}


def build_archive(store: Store, now: datetime) -> bytes:
    with store.transaction():  # one moment, also while the server is running
        tables = without_tokens(store.dump(TABLES))
        files = _content(store)
    progress = {
        "format": ARCHIVE_FORMAT,
        "database_version": store.version,
        "recholl": __version__,
        "created_at": now.astimezone(UTC).isoformat(timespec="seconds"),
        "tables": tables,
    }
    files[PROGRESS] = json.dumps(progress, ensure_ascii=False, indent=1) + "\n"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            info = zipfile.ZipInfo(name, now.timetuple()[:6])  # same content, same bytes
            info.external_attr = 0o600 << 16
            archive.writestr(info, text, zipfile.ZIP_DEFLATED)
    return out.getvalue()


def _content(store: Store) -> dict[str, str]:
    """`.recholl/` files of the active notes. Stale and retired questions are only in
    `progress.json`: `recholl validate` would refuse them here."""
    files = {layout.VERSION_FILE: f"{FORMAT_VERSION}\n"}
    cards = []
    for note in store.notes():
        if note.status != "active":
            continue
        cards += [
            Card(c.id, note.path, c.heading, c.text, c.content_hash, c.words, c.sections)
            for c in store.cards(note.id)
            if c.status == "active"
        ]
        if questions := [_question(q) for q in store.questions(note.id) if q.status == "active"]:
            body = {"note_path": note.path, "questions": questions}
            name = layout.data_path(layout.QUESTIONS, note.path)
            files[name] = json.dumps(body, ensure_ascii=False, indent=2) + "\n"
    return files | card_files(cards)


def _question(q: QuestionRow) -> dict:
    only = (
        {"options": json.loads(q.options)}
        if q.type == "choice"
        else {"rubric": json.loads(q.rubric)}
    )
    return {
        "type": q.type,
        "card_ids": list(q.card_ids),
        "prompt": q.prompt,
        **only,
        "correct": q.correct,
        "explanation": q.explanation,
        "language": q.language,
        "generated_by": q.generated_by,
        "source_commit": q.source_commit,
        "card_hashes": json.loads(q.card_hashes),
    }
