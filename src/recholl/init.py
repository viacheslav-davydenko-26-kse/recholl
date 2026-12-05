"""`recholl init`: install the agent skill and `.recholl/` basics into a notes repo.

Writes only the skill copies, `.recholl/version` and a missing `.recholl-ignore`.
Never touches notes or any other path, and never runs git.
"""

from importlib.resources import files
from pathlib import Path

from recholl.format.layout import SKILL, VERSION_FILE
from recholl.format.models import FORMAT_VERSION
from recholl.notes.ignore import IGNORE_FILE

AGENT_SKILL = ".claude/skills/recholl"
DEFAULT_IGNORE = """\
# Recholl: files and folders to leave out of cards and questions.
# Same syntax as .gitignore: one pattern per line, `#` starts a comment,
# a trailing `/` means a folder, `*` matches anything except `/`, `!` re-includes.
#
# Always skipped, whatever this file says: .obsidian/ .trash/ .git/ .recholl/ .claude/
# Only *.md files are ever read.
#
# Examples (remove the leading `# ` to use one):
# private/
# Templates/
# *.excalidraw.md
"""


class InitError(Exception):
    """`recholl init` can't run (the message says why); nothing was written for that file."""


def skill_source() -> Path:
    """The skill folder: the copy packaged in the wheel, else the source checkout."""
    packaged = files("recholl") / "_skill"
    if packaged.is_dir():
        return Path(str(packaged))
    checkout = Path(__file__).resolve().parents[2] / "skill" / "recholl"
    if checkout.is_dir():
        return checkout
    raise InitError("skill files not found: reinstall recholl")


def planned_files() -> dict[str, bytes]:
    """Repo-relative POSIX path → bytes that `init` wants there (`.recholl-ignore` aside)."""
    src = skill_source()
    out = {VERSION_FILE: f"{FORMAT_VERSION}\n".encode()}
    for path in sorted(p for p in src.rglob("*") if p.is_file()):
        rel = path.relative_to(src).as_posix()
        if "__pycache__" in rel:
            continue
        data = path.read_bytes()
        out[f"{AGENT_SKILL}/{rel}"] = data
        out[f"{SKILL}/{rel}"] = data
    return out


def init_repo(repo: Path, force: bool) -> list[tuple[str, str]]:
    """Install the skill into `repo`. Returns (action, path) per file, where action is
    created / up-to-date / changed-kept / replaced. `force` replaces changed files,
    except `.recholl-ignore`, which is only ever created."""
    repo = Path(repo)
    if not repo.is_dir():
        raise InitError(f"not a folder: {repo}")
    wanted = planned_files()
    for rel in [*wanted, IGNORE_FILE]:
        _check_target(repo, rel)
    results = []
    for rel, data in wanted.items():
        results.append((_write(repo / rel, data, force), rel))
    ignore = repo / IGNORE_FILE
    if ignore.exists():
        results.append(("up-to-date", IGNORE_FILE))  # the owner's file: never changed
    else:
        ignore.write_bytes(DEFAULT_IGNORE.encode())
        results.append(("created", IGNORE_FILE))
    return results


def _check_target(repo: Path, rel: str) -> None:
    """Refuse before writing anything if the target or any folder on its way is a symlink
    (a link could redirect a write outside the repo or onto a note), or if something of
    the wrong kind is in the way, so a refusal never leaves a half-install."""
    path = repo
    parts = rel.split("/")
    for i, part in enumerate(parts):
        path = path / part
        if path.is_symlink():
            raise InitError(f"refusing to write through a symlink: {path}")
        if not path.exists():
            return
        if i < len(parts) - 1 and not path.is_dir():
            raise InitError(f"not a folder: {path}")
    if not path.is_file():
        raise InitError(f"not a file: {path}")


def _write(path: Path, data: bytes, force: bool) -> str:
    if path.exists():
        if not path.is_file():
            raise InitError(f"not a file: {path}")
        if path.read_bytes() == data:
            return "up-to-date"
        if not force:
            return "changed-kept"
        path.write_bytes(data)
        return "replaced"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return "created"
