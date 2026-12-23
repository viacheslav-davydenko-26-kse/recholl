"""The only place in `src/` that runs git. Read-only: an allowlist of commands that never
change a repo's history or working tree (fetch/pull only update it from the remote).

Remote access uses the read-only deploy key through GIT_SSH_COMMAND. The key file is only
passed to ssh by path: its contents are never read, logged or put in an error.
"""

import os
import re
import shlex
import signal
import subprocess
import unicodedata
from contextlib import suppress
from dataclasses import dataclass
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
# Remote URL schemes git may use: no `ext::` (runs a program) or other helpers.
ALLOWED_PROTOCOLS = "ssh:https:file"
# Seconds. A hung command must not hold up the daily reminder; a first clone may be slow.
TIMEOUTS = {"clone": 300.0, "pull": 30.0, "fetch": 30.0}
DEFAULT_TIMEOUT = 60.0
# `user:password@` or `token@` in a URL: git repeats it in some errors.
_USERINFO = re.compile(r"://[^/\s@]+@")


@dataclass(frozen=True)
class Ssh:
    """How to reach the notes remote: the deploy key and where ssh keeps host keys."""

    key: Path | None = None
    known_hosts: Path | None = None

    def env(self) -> dict[str, str]:
        if self.key is None:
            return {}
        cmd = ["ssh", "-i", str(self.key), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes"]
        if self.known_hosts is not None:
            # First contact records the host key; a changed key later is refused.
            cmd += ["-o", "StrictHostKeyChecking=accept-new"]
            cmd += ["-o", f"UserKnownHostsFile={self.known_hosts}"]
        return {"GIT_SSH_COMMAND": shlex.join(cmd)}


class GitError(Exception):
    """A git command was refused or failed."""


def run(repo: Path, *args: str, ssh: Ssh | None = None) -> str:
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
    env |= {"GIT_ALLOW_PROTOCOL": ALLOWED_PROTOCOLS} | (ssh.env() if ssh else {})
    argv = ["git", "-C", str(repo), "-c", "core.quotepath=off", *args]
    try:
        proc = _run_limited(argv, env, TIMEOUTS.get(args[0], DEFAULT_TIMEOUT))
    except subprocess.TimeoutExpired as exc:  # its text holds the command line: don't keep it
        raise GitError(f"git {args[0]} timed out after {exc.timeout:g} s") from None
    except OSError as exc:
        raise GitError(f"can't run git: {exc}") from exc
    if proc.returncode != 0:
        # On first contact ssh reports the new host key before the real reason.
        lines = [
            line
            for line in proc.stderr.strip().splitlines()
            if not line.startswith("Warning: Permanently added")
        ]
        first = lines[0] if lines else f"exit {proc.returncode}"
        if ssh and ssh.key:
            first = first.replace(str(ssh.key), "<deploy key>")
        first = _USERINFO.sub("://***@", first)
        raise GitError(f"git {args[0]} failed: {first}")
    return proc.stdout


_running: set[subprocess.Popen] = set()


def _signal(proc: subprocess.Popen, sig: int) -> None:
    with suppress(ProcessLookupError):  # already gone
        os.killpg(proc.pid, sig)


def stop_all() -> None:
    """End every git command now running (server shutdown): its caller gets a GitError."""
    for proc in list(_running):
        _signal(proc, signal.SIGTERM)


def _run_limited(argv: list[str], env: dict[str, str], timeout: float):
    """`subprocess.run` with a time limit that also ends git's children (ssh), which would
    otherwise keep the output pipes open. SIGTERM first, so clone removes its half-made copy."""
    with subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,  # its own process group
    ) as proc:
        _running.add(proc)
        try:
            out, err = proc.communicate(timeout=timeout)
        except BaseException:
            _signal(proc, signal.SIGTERM)
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                _signal(proc, signal.SIGKILL)
            raise
        finally:
            _running.discard(proc)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def clone(url: str, dest: Path, ssh: Ssh | None = None) -> None:
    """Clone `url` into the new folder `dest` (its parent must exist)."""
    if url.startswith("-"):
        raise GitError("the repo URL can't start with '-'")
    run(dest.parent, "clone", "--quiet", "--", url, str(dest), ssh=ssh)


def pull(repo: Path, ssh: Ssh | None = None) -> None:
    """Fast-forward only: if the remote history was rewritten, fail instead of resetting."""
    run(repo, "pull", "--quiet", "--ff-only", "--no-rebase", ssh=ssh)


def has_commit(repo: Path, rev: str) -> bool:
    try:
        run(repo, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{rev}^{{commit}}")
    except GitError:
        return False
    return True


def head(repo: Path) -> str:
    return run(repo, "rev-parse", "--verify", "HEAD^{commit}").strip()


def renames(repo: Path, old: str, new: str) -> dict[str, str]:
    """`{old_path: new_path}` for files git sees as renamed between two commits (NFC).
    `--break-rewrites` lets a path whose content moved elsewhere count too (a swap)."""
    out = run(
        repo, "diff", "--name-status", "-z", "--break-rewrites", "--find-renames", old, new, "--"
    )
    parts = out.split("\0")
    found: dict[str, str] = {}
    i = 0
    while i < len(parts) and parts[i]:
        status = parts[i]
        if status[0] in "RC":
            if status[0] == "R":
                found[_nfc(parts[i + 1])] = _nfc(parts[i + 2])
            i += 3
        else:
            i += 2
    return found


def tracked_blobs(repo: Path) -> dict[str, str]:
    """Tracked path (NFC) → blob hash, for the checked-out commit."""
    out = run(repo, "ls-files", "--stage", "-z")
    blobs = {}
    for entry in filter(None, out.split("\0")):
        meta, path = entry.split("\t", 1)
        blobs[_nfc(path)] = meta.split()[1]
    return blobs


def _nfc(path: str) -> str:
    return unicodedata.normalize("NFC", path)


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
