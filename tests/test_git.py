import os
import re
import subprocess
import threading
import time
from pathlib import Path

import pytest
from gitrepo import commit_all, init

from recholl.format.validate import check_commit
from recholl.sync import git

SRC = Path(__file__).parents[1] / "src" / "recholl"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    init(tmp_path)
    (tmp_path / "Нотатка.md").write_text("# A\n\ntext\n", encoding="utf-8")
    commit_all(tmp_path, "root")
    return tmp_path


def test_root_commit_is_handled(repo: Path) -> None:
    assert git.changed_paths(repo, "HEAD") == ["Нотатка.md"]  # not quoted or escaped
    assert [p.where for p in check_commit(repo, "HEAD")] == ["Нотатка.md"]


def test_commit_touching_only_recholl_passes(repo: Path) -> None:
    (repo / ".recholl" / "questions").mkdir(parents=True)
    (repo / ".recholl" / "questions" / "Нотатка.json").write_text("{}", encoding="utf-8")
    sha = commit_all(repo)
    assert check_commit(repo, sha) == []


def test_commit_editing_a_note_is_reported(repo: Path) -> None:
    (repo / ".recholl").mkdir()
    (repo / ".recholl" / "version").write_text("1\n", encoding="utf-8")
    (repo / "Нотатка.md").write_text("# A\n\nedited\n", encoding="utf-8")
    problems = check_commit(repo, commit_all(repo))
    assert [p.where for p in problems] == ["Нотатка.md"]
    assert "outside .recholl/" in str(problems[0])


def test_moving_a_note_into_recholl_is_caught(repo: Path) -> None:
    (repo / ".recholl").mkdir()
    (repo / "Нотатка.md").rename(repo / ".recholl" / "Нотатка.md")
    problems = check_commit(repo, commit_all(repo))
    assert [p.where for p in problems] == ["Нотатка.md"]


def test_bad_rev_is_one_problem(repo: Path) -> None:
    problems = check_commit(repo, "no-such-rev")
    assert len(problems) == 1 and "rev-parse failed" in problems[0].message
    assert len(check_commit(repo, "--output=/tmp/x")) == 1  # an option is not a rev


@pytest.mark.parametrize(
    "args",
    [
        ("push",),
        ("commit", "-m", "x"),
        ("reset", "--hard"),
        ("-c", "core.pager=evil", "log"),
        ("--git-dir=/elsewhere", "log"),
        ("-C", "/elsewhere", "log"),
        (),
    ],
)
def test_wrapper_refuses(repo: Path, args: tuple[str, ...]) -> None:
    with pytest.raises(git.GitError, match="not allowed"):
        git.run(repo, *args)


def test_failure_carries_stderr(tmp_path: Path) -> None:
    with pytest.raises(git.GitError, match="git log failed: fatal: "):
        git.run(tmp_path, "log")


def test_failure_skips_the_new_host_key_line(repo: Path, monkeypatch) -> None:
    said = "Warning: Permanently added 'github.com' (ED25519) to the list.\nPermission denied\n"
    failed = subprocess.CompletedProcess([], 128, "", said)
    monkeypatch.setattr(git, "_run_limited", lambda *_: failed)
    with pytest.raises(git.GitError, match="git pull failed: Permission denied"):
        git.pull(repo)


def test_failure_masks_a_token_in_the_url(repo: Path, monkeypatch) -> None:
    said = "fatal: could not read Password for 'https://FAKETOKEN@github.com': no prompts\n"
    failed = subprocess.CompletedProcess([], 128, "", said)
    monkeypatch.setattr(git, "_run_limited", lambda *_: failed)
    with pytest.raises(git.GitError, match="github.com") as exc:
        git.pull(repo)
    assert "FAKETOKEN" not in str(exc.value)


def test_only_sync_git_runs_subprocesses() -> None:
    runs = re.compile(r"\bsubprocess\b|\bos\.(system|popen|exec\w*|spawn\w*)\b")
    offenders = [
        p.relative_to(SRC).as_posix()
        for p in SRC.rglob("*.py")
        if runs.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == ["sync/git.py"]


@pytest.mark.parametrize(
    "args",
    [
        ("diff", "--output=/tmp/x"),
        ("fetch", "--upload-pack=touch /tmp/x"),
        ("pull", "-u", "x"),
        ("clone", "--config", "core.x=y", "a", "b"),
        ("diff", "--ext-diff"),
    ],
)
def test_wrapper_refuses_writing_or_running_options(repo: Path, args: tuple[str, ...]) -> None:
    with pytest.raises(git.GitError, match="not allowed"):
        git.run(repo, *args)


def test_notes_root_below_the_repo_top_is_refused(tmp_path: Path) -> None:
    init(tmp_path)
    notes = tmp_path / "notes"
    (notes / ".recholl").mkdir(parents=True)
    (notes / ".recholl" / "q").write_text("x", encoding="utf-8")
    sha = commit_all(tmp_path)
    (problem,) = check_commit(notes, sha)
    assert "not the top folder of its git repo" in problem.message


def test_a_hung_git_is_stopped_with_its_children(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\nsleep 60 &\nwait\n")  # the child holds the output pipes
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    monkeypatch.setitem(git.TIMEOUTS, "pull", 0.5)
    start = time.monotonic()
    with pytest.raises(git.GitError, match="git pull timed out after 0.5 s"):
        git.pull(tmp_path)
    assert time.monotonic() - start < 10


def test_stop_all_ends_a_running_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\nsleep 60\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}:{os.environ['PATH']}")
    threading.Timer(0.5, git.stop_all).start()
    start = time.monotonic()
    with pytest.raises(git.GitError, match="git pull failed"):
        git.pull(tmp_path)
    assert time.monotonic() - start < 10
