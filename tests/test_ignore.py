"""Tests for the note ignore matcher (`recholl.notes.ignore.iter_notes`)."""

import os
import unicodedata
from pathlib import Path

import pytest

from recholl.notes.ignore import iter_notes

FIXTURE_NOTES = Path(__file__).parent / "fixtures" / "notes"


def make_tree(root: Path, files: list[str], ignore: str | None = None) -> None:
    for rel in files:
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# note\n", encoding="utf-8")
    if ignore is not None:
        (root / ".recholl-ignore").write_text(ignore, encoding="utf-8")


def notes(root: Path) -> list[str]:
    return [p.relative_to(root).as_posix() for p in iter_notes(root)]


def test_accept_defaults_and_ignore_file(tmp_path: Path) -> None:
    make_tree(
        tmp_path,
        [".obsidian/x.md", "a.pdf", "private/secret.md", "n1.md", "sub/n2.md"],
        ignore="private/\n",
    )
    assert notes(tmp_path) == ["n1.md", "sub/n2.md"]


def test_yields_absolute_paths(tmp_path: Path) -> None:
    make_tree(tmp_path, ["n1.md"])
    (path,) = iter_notes(tmp_path)
    assert path.is_absolute() and path == tmp_path / "n1.md"


def test_always_excluded_at_any_depth(tmp_path: Path) -> None:
    excluded = [f"{d}/x.md" for d in (".obsidian", ".trash", ".git", ".recholl", ".claude")]
    nested = [f"sub/{p}" for p in excluded] + ["a/b/.git/y.md"]
    make_tree(tmp_path, [*excluded, *nested, "ok.md", "sub/ok.md"])
    assert notes(tmp_path) == ["ok.md", "sub/ok.md"]


def test_negation_cannot_reinclude_always_excluded(tmp_path: Path) -> None:
    make_tree(
        tmp_path,
        [".git/x.md", ".obsidian/y.md", ".trash/z.md", "ok.md"],
        ignore="!.git/x.md\n!.obsidian/\n!.trash/\n",
    )
    assert notes(tmp_path) == ["ok.md"]


def test_file_in_excluded_folder_cannot_be_reincluded(tmp_path: Path) -> None:
    make_tree(
        tmp_path, ["private/keep.md", "private/other.md", "ok.md"], "private/\n!private/keep.md\n"
    )
    assert notes(tmp_path) == ["ok.md"]


def test_patterns(tmp_path: Path) -> None:
    make_tree(
        tmp_path,
        [
            "a.draft.md",
            "sub/b.draft.md",
            "top-only.md",
            "sub/top-only.md",
            "tmp/x.md",
            "deep/er/tmp/y.md",
            "tmpfile.md",
            "keep.md",
        ],
        ignore="# a comment\n\n*.draft.md\n   \n/top-only.md\n**/tmp/\n",
    )
    assert notes(tmp_path) == ["keep.md", "sub/top-only.md", "tmpfile.md"]


def test_only_md_files(tmp_path: Path) -> None:
    make_tree(tmp_path, ["a.md", "b.pdf", "c.md.txt", "d.MD", "e.markdown", "md"])
    assert notes(tmp_path) == ["a.md"]


def test_sorted_by_relative_posix_path(tmp_path: Path) -> None:
    files = ["z.md", "b/a.md", "a.md", "b.md", "a/z.md", "B/c.md", "a-b.md"]
    make_tree(tmp_path, files)
    assert notes(tmp_path) == sorted(files)


def test_no_ignore_file_yields_all_md(tmp_path: Path) -> None:
    make_tree(tmp_path, ["a.md", "private/b.md", "x/y/z.md"])
    assert notes(tmp_path) == ["a.md", "private/b.md", "x/y/z.md"]


def test_ignore_file_with_bom(tmp_path: Path) -> None:
    make_tree(tmp_path, ["private/a.md", "ok.md"])
    (tmp_path / ".recholl-ignore").write_bytes(b"\xef\xbb\xbfprivate/\n")
    assert notes(tmp_path) == ["ok.md"]


def test_undecodable_ignore_file_fails_closed(tmp_path: Path) -> None:
    make_tree(tmp_path, ["private/a.md", "ok.md"])
    (tmp_path / ".recholl-ignore").write_bytes(b"\xff\xfeprivate/\n")
    with pytest.raises(ValueError, match="not valid UTF-8"):
        notes(tmp_path)


def test_nested_ignore_file_is_not_read(tmp_path: Path) -> None:
    make_tree(tmp_path, ["sub/a.md"])
    (tmp_path / "sub" / ".recholl-ignore").write_text("a.md\n", encoding="utf-8")
    assert notes(tmp_path) == ["sub/a.md"]


def _symlink_or_skip(target: Path, link: Path, *, is_dir: bool) -> None:
    try:
        os.symlink(target, link, target_is_directory=is_dir)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks unsupported: {exc}")


def test_folder_symlink_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    root = tmp_path / "root"
    make_tree(outside, ["leak.md"])
    make_tree(root, ["ok.md"])
    _symlink_or_skip(outside, root / "linked", is_dir=True)
    _symlink_or_skip(outside, root / "linked.md", is_dir=True)
    assert notes(root) == ["ok.md"]


def test_file_symlink_outside_root_skipped(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    root = tmp_path / "root"
    make_tree(outside, ["leak.md"])
    make_tree(root, ["ok.md"])
    _symlink_or_skip(outside / "leak.md", root / "leak.md", is_dir=False)
    _symlink_or_skip(root / "ok.md", root / "alias.md", is_dir=False)
    _symlink_or_skip(root / "missing.md", root / "broken.md", is_dir=False)
    assert notes(root) == ["alias.md", "ok.md"]


def test_missing_root_raises(tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError, match="missing"):
        list(iter_notes(tmp_path / "missing"))


def test_file_root_raises(tmp_path: Path) -> None:
    make_tree(tmp_path, ["a.md"])
    with pytest.raises(NotADirectoryError):
        list(iter_notes(tmp_path / "a.md"))


def test_fixture_notes() -> None:
    assert notes(FIXTURE_NOTES) == [
        "CS101-Computer_Science/Системи контролю версій.md",
        "CS101-Computer_Science/Системи числення.md",
        "CS201-Programing_Basics/Списки.md",
        "ENG121-English_for_Professional/Present and Past tenses.md",
    ]


def test_nfc_pattern_matches_nfd_file_name(tmp_path: Path) -> None:
    nfd = unicodedata.normalize("NFD", "й.md")
    assert nfd != "й.md"
    (tmp_path / nfd).write_text("# note\n", encoding="utf-8")
    if os.listdir(tmp_path) != [nfd]:
        pytest.skip("file system normalises Unicode file names")
    make_tree(tmp_path, ["ok.md"], ignore=unicodedata.normalize("NFC", "й.md") + "\n")
    assert notes(tmp_path) == ["ok.md"]


def test_symlink_to_ignored_or_excluded_file_skipped(tmp_path: Path) -> None:
    make_tree(tmp_path, [".obsidian/x.md", "private/secret.md", "ok.md"], ignore="private/\n")
    _symlink_or_skip(tmp_path / "private" / "secret.md", tmp_path / "alias.md", is_dir=False)
    _symlink_or_skip(tmp_path / ".obsidian" / "x.md", tmp_path / "alias2.md", is_dir=False)
    _symlink_or_skip(tmp_path / "ok.md", tmp_path / "alias3.md", is_dir=False)
    assert notes(tmp_path) == ["alias3.md", "ok.md"]
