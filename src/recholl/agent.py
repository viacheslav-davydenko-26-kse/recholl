"""`recholl agent …`: the owner's side of `/api/agent`. Runs where the notes and the agent are.

The token is typed once by the owner and kept outside the notes repo in a file only they can
read. It is never printed, so the agent that runs these commands doesn't see it."""

import json
import os
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx2

from recholl.ai.redact import register_secret
from recholl.check.locate import locate
from recholl.check.report import load_report, write_report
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


def call(login: Login, method: str, path: str, body: dict | None = None, client=None) -> dict:
    """Redirects are not followed, so the token goes to this one server only."""
    headers = {"Authorization": f"Bearer {login.token}"}
    try:
        with client or httpx2.Client(timeout=30.0) as http:
            resp = http.request(method, f"{login.url}/api/agent{path}", headers=headers, json=body)
        status = resp.status_code
        data = resp.json() if status == 200 else None
    except httpx2.HTTPError as exc:  # exc.request holds the token: don't keep exc
        problem = type(exc).__name__
        raise AgentError(f"can't reach the server at {login.url} ({problem})") from None
    except ValueError:
        data = None
    if status == 401:
        raise AgentError("the server refused the token; send /agent to the bot, then log in again")
    if status == 422:
        raise AgentError("the server refused the grades: a field is missing or out of range")
    if not isinstance(data, dict):
        raise AgentError(f"unexpected reply (HTTP {status}); is this address Recholl, up to date?")
    return data


def apply_decisions(root: Path, decisions: list[dict]) -> int:
    """Copy the owner's decisions from the bot into `note-issues.json`; how many issues changed.
    An issue is found by its place in the note, because the server may word its quote longer."""
    report = load_report(root)
    if report is None:
        return 0
    root = Path(root).absolute()
    paths = {
        unicodedata.normalize("NFC", p.relative_to(root).as_posix()): p for p in iter_notes(root)
    }
    by_note: dict[str, list[dict]] = {}
    for d in decisions:
        by_note.setdefault(d["note_path"], []).append(d)
    changed, notes = 0, []
    for note in report.notes:
        wanted = by_note.get(note.note_path, [])
        text = read_note(paths[note.note_path]) if wanted and note.note_path in paths else None
        issues = []
        for issue in note.issues:
            status = _decided(issue, wanted, text) if text is not None else None
            if status and status != issue.status:
                issue = issue.model_copy(update=dict(status=status))
                changed += 1
            issues.append(issue)
        notes.append(note.model_copy(update=dict(issues=issues)))
    if changed:
        write_report(root, report.model_copy(update=dict(notes=notes)))
    return changed


def _decided(issue, wanted: list[dict], text: str) -> str | None:
    if (place := locate(text, issue.quote, issue.line)) is None:
        return None
    fits: list[Callable] = [
        lambda d, other: d["quote"] == issue.quote and other.line == place.line,
        lambda d, other: place.overlaps(other),
    ]
    places = [(d, p) for d in wanted if (p := locate(text, d["quote"], d["line"]))]
    for fit in fits:
        if found := next((d for d, p in places if fit(d, p)), None):
            return found["status"]
    return None
