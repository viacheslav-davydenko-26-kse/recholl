"""Temp git repos for tests. Tests are exempt from "only sync/git.py runs git": they need
to make commits, which the read-only wrapper refuses by design."""

import subprocess
from pathlib import Path


def git(repo: Path, *args: str) -> str:
    env_args = ["-c", "user.name=Test", "-c", "user.email=test@example.com"]
    argv = ["git", "-C", str(repo), *env_args, "-c", "commit.gpgsign=false", *args]
    return subprocess.run(argv, check=True, capture_output=True, text=True).stdout


def commit_all(repo: Path, message: str = "change") -> str:
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD").strip()


def init(repo: Path) -> Path:
    git(repo, "init", "-q", "-b", "main")
    return repo
