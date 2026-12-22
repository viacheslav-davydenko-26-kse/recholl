"""`recholl agent …`: the owner's side of `/api/agent`. Runs where the notes and the agent are.

The token is typed once by the owner and kept outside the notes repo in a file only they can
read. It is never printed, so the agent that runs these commands doesn't see it."""

import json
import os
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
from pydantic import BaseModel, ValidationError

from recholl.ai.redact import register_secret
from recholl.api.agent import Decision, GradesIn
from recholl.check.locate import locate
from recholl.check.report import load_report, write_report
from recholl.format.models import NoteIssue
from recholl.notes.cards import read_note
from recholl.notes.ignore import iter_notes

LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


class AgentError(Exception):
    """The message is for the owner and never holds the token."""


@dataclass(frozen=True)
class Login:
    url: str
    token: str = field(repr=False)


def config_file() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "recholl" / "agent.json"


def make_login(url: str, token: str) -> Login:
    url, token = url.strip().rstrip("/"), token.strip()
    try:
        parts = urlsplit(url)
        bad = parts.scheme not in ("http", "https") or not parts.hostname or parts.username
        parts.port  # noqa: B018 - raises on a port that isn't a number
    except ValueError:
        bad = True
    if bad or parts.query or parts.fragment:
        raise AgentError("the address must be like http://host:8000")
    if not token or not token.isascii() or any(c.isspace() for c in token):
        raise AgentError("that doesn't look like a token; send /agent to the bot for one")
    register_secret(token)
    return Login(url, token)


def is_private(login: Login) -> bool:
    """Whether nobody on the way can read the token: https, or this same computer."""
    parts = urlsplit(login.url)
    return parts.scheme == "https" or parts.hostname in LOCAL_HOSTS


def save_login(login: Login) -> Path:
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f".{path.name}.tmp")
    new.unlink(missing_ok=True)
    # Readable by the owner only from the first byte on.
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump({"url": login.url, "token": login.token}, f)
    os.replace(new, path)
    return path


def load_login() -> Login:
    try:
        data = json.loads(config_file().read_text(encoding="utf-8"))
        return make_login(data["url"], data["token"])
    except FileNotFoundError:
        raise AgentError("not logged in: the owner runs `recholl agent login` once") from None
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        raise AgentError("can't read the saved login; run `recholl agent login` again") from None


def call[Reply: BaseModel](
    login: Login, method: str, path: str, reply: type[Reply], body: BaseModel | None = None
) -> Reply:
    """Redirects are not followed and plain http takes no proxy, so the token goes to this one
    server only (through a proxy https stays encrypted)."""
    local = urlsplit(login.url).hostname in LOCAL_HOSTS
    proxies = login.url.startswith("https://") and not local
    options = dict(timeout=30.0, follow_redirects=False, trust_env=proxies)
    headers = {"Authorization": f"Bearer {login.token}"}
    data = body.model_dump(mode="json") if body else None
    try:
        with httpx2.Client(**options) as http:
            resp = http.request(method, f"{login.url}/api/agent{path}", headers=headers, json=data)
    except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as exc:
        problem = type(exc).__name__  # exc.request holds the token: don't keep exc
        raise AgentError(f"can't reach the server at {login.url} ({problem})") from None
    if resp.status_code == 401:
        raise AgentError("the server refused the token; send /agent to the bot, then log in again")
    try:
        if resp.status_code == 200:
            return reply.model_validate(resp.json())
    except ValueError:  # not JSON, or not what this version expects
        pass
    code = resp.status_code
    raise AgentError(f"unexpected reply (HTTP {code}); is this address Recholl, up to date?")


def read_grades(text: str, by: str) -> GradesIn:
    try:
        return GradesIn.model_validate({"graded_by": by, "grades": json.loads(text)})
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(map(str, first["loc"]))
        raise AgentError(f"nothing was sent: {where}: {first['msg']}") from None
    except ValueError as exc:
        raise AgentError(f"nothing was sent: the grades are not valid JSON: {exc}") from None


def apply_decisions(root: Path, decisions: list[Decision]) -> int:
    """Copy the owner's decisions from the bot into `note-issues.json`; how many issues changed.
    An issue is found by its place in the note, because the server may word its quote longer."""
    report = load_report(root)
    if report is None:
        return 0
    root = Path(root).absolute()
    paths = {
        unicodedata.normalize("NFC", p.relative_to(root).as_posix()): p for p in iter_notes(root)
    }
    by_note: dict[str, list[Decision]] = {}
    for d in decisions:
        by_note.setdefault(d.note_path, []).append(d)
    changed, notes = 0, []
    for note in report.notes:
        wanted = by_note.get(note.note_path, [])
        text = read_note(paths[note.note_path]) if wanted and note.note_path in paths else None
        issues = list(note.issues)
        for n, status in enumerate(_decided(issues, wanted, text) if text is not None else []):
            if status != issues[n].status:
                issues[n] = issues[n].model_copy(update=dict(status=status))
                changed += 1
        notes.append(note.model_copy(update=dict(issues=issues)))
    if changed:
        write_report(root, report.model_copy(update=dict(notes=notes)))
    return changed


def _decided(issues: list[NoteIssue], wanted: list[Decision], text: str) -> list[str]:
    """Each issue's status now. One decision is for one issue: first those with the same quote
    in the same place, then those that overlap."""
    status = [i.status for i in issues]
    left = {n: p for n, i in enumerate(issues) if (p := locate(text, i.quote, i.line))}
    places = [(d, p) for d in wanted if (p := locate(text, d.quote, d.line))]
    for exact in (True, False):
        for d, place in list(places):
            for n, mine in left.items():
                same = d.quote == issues[n].quote and place.line == mine.line
                if same if exact else place.overlaps(mine):
                    status[n] = d.status
                    del left[n]
                    places.remove((d, place))
                    break
    return status
