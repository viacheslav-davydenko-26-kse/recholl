"""The only place in `src/` that runs git. Read-only: an allowlist of commands that never
change a repo's history or working tree (fetch/pull only update it from the remote).

M4a adds GIT_SSH_COMMAND (the read-only deploy key) and the sync functions.
"""

import os
import subprocess
import unicodedata
from pathlib import Path

ALLOWED = {"clone", "fetch", "pull", "diff", "log", "rev-parse", "show", "ls-files"}
FORBIDDEN_PREFIXES = ("-c", "--exec-path", "--git-dir", "--work-tree", "-C")
# Options of allowed commands that write files or run programs.
FORBIDDEN_OPTIONS = (
    "--output",
    "--upload-pack",
    "-u",
    "--config",
    "--exec",
    "--ext-diff",
    "--textconv",
    "--receive-pack",
    "--template",
    "--separate-git-dir",
)
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


class GitError(Exception):
    """A git command was refused or failed."""


def run(repo: Path, *args: str) -> str:
    """`git -C repo <args>` for an allowed command; its stdout. Raises GitError."""
    if not args or args[0] not in ALLOWED:
        cmd = args[0] if args else "(none)"
        if cmd.startswith(FORBIDDEN_PREFIXES):
            raise GitError(f"git option not allowed before the command: {cmd}")
        raise GitError(f"git command not allowed: {cmd}")
    if bad := [a for a in args[1:] if a.split("=")[0] in FORBIDDEN_OPTIONS]:
        raise GitError(f"git option not allowed: {bad[0]}")
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
    env |= {"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1"}
    argv = ["git", "-C", str(repo), "-c", "core.quotepath=off", *args]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, env=env, check=False)
    except OSError as exc:
        raise GitError(f"can't run git: {exc}") from exc
    if proc.returncode != 0:
        lines = proc.stderr.strip().splitlines()
        raise GitError(f"git {args[0]} failed: {lines[0] if lines else f'exit {proc.returncode}'}")
    return proc.stdout


def changed_paths(repo: Path, rev: str) -> list[str]:
    """Paths a commit changes against its first parent (or the empty tree for a root
    commit). Renames count as delete + add, so both paths are listed. NFC, POSIX, relative
    to the repo's top folder, which must be `repo` itself (so paths compare with it).
    SHA-1 repos only: EMPTY_TREE is the SHA-1 empty tree."""
    top = run(repo, "rev-parse", "--show-toplevel").strip()
    if Path(top).resolve() != Path(repo).resolve():
        raise GitError(f"{repo} is not the top folder of its git repo ({top})")
    sha = run(repo, "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}").strip()
    try:
        parent = run(repo, "rev-parse", "--verify", "--quiet", f"{sha}^1").strip()
    except GitError:
        parent = EMPTY_TREE
    out = run(repo, "diff", "--name-only", "--no-renames", "-z", parent, sha, "--")
    return [unicodedata.normalize("NFC", p) for p in out.split("\0") if p]
