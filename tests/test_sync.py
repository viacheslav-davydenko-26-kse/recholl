"""M4a sync: a temp upstream repo, cloned by the server the way it clones the notes repo."""

import json
import shutil
import time
from pathlib import Path

import pytest
from gitrepo import commit_all, git, init

from recholl.cli import main
from recholl.format import layout
from recholl.notes.cards import split_cards
from recholl.notes.parse import parse_note
from recholl.store.protocol import ReviewState
from recholl.store.sqlite import SqliteStore
from recholl.sync import git as wrapper
from recholl.sync.run import SyncConfig, fetch, sync

FIXTURES = Path(__file__).parent / "fixtures" / "notes"
QUESTIONS = Path(__file__).parent / "data" / "m2" / "good" / ".recholl" / "questions"
NOTE = "CS201-Programing_Basics/Списки.md"


def words(n: int, word: str) -> str:
    return " ".join([word] * n)


class Vault:
    """An upstream notes repo plus the server's clone and store."""

    def __init__(self, tmp: Path) -> None:
        (tmp / "upstream").mkdir()
        self.up = init(tmp / "upstream")
        self.cfg = SyncConfig(notes_dir=tmp / "data" / "notes", repo_url=str(self.up))
        self.store = SqliteStore(tmp / "data" / "recholl.sqlite3")

    def write(self, rel: str, text: str) -> None:
        path = self.up / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def sync(self, message: str = "change"):
        if git(self.up, "status", "--porcelain").strip():
            commit_all(self.up, message)
        fetch(self.cfg)
        return sync(self.store, self.cfg.notes_dir)

    def cards(self, path: str, status: str = "active") -> list:
        note = self.store.note_by_path(path)
        return [c for c in self.store.cards(note.id) if c.status == status] if note else []

    def seed(self, card_id: str, reps: int) -> ReviewState:
        state = ReviewState(
            card_id, due="2026-12-20T09:00:00+00:00", stability=4.25, difficulty=5.0, reps=reps
        )
        self.store.save_review_state(state)
        return state


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    v = Vault(tmp_path)
    v.write(NOTE, (FIXTURES / NOTE).read_text(encoding="utf-8"))
    v.write("other.md", f"# Other\n\n{words(100, 'other')}\n")
    return v


def test_accept1_git_mv_keeps_reps_due_and_stability(vault: Vault) -> None:
    vault.sync("root")
    note = vault.store.note_by_path(NOTE)
    first = vault.cards(NOTE)[0]
    state = vault.seed(first.id, reps=3)

    (vault.up / "moved").mkdir()
    git(vault.up, "mv", NOTE, "moved/Списки.md")
    rep = vault.sync("rename")

    assert rep.renamed == 1 and vault.store.note_by_path(NOTE) is None
    moved = vault.store.note_by_path("moved/Списки.md")
    assert moved.id == note.id and moved.status == "active"  # the same note identity
    new = vault.cards("moved/Списки.md")[0]
    assert new.id != first.id and new.content_hash == first.content_hash  # same card
    kept = vault.store.review_state(new.id)
    assert (kept.reps, kept.due, kept.stability) == (3, state.due, 4.25)


def test_rename_with_a_small_edit_and_a_swap(vault: Vault) -> None:
    vault.write("a.md", f"# A\n\n{words(100, 'alpha')}\n")
    vault.write("b.md", f"# B\n\n{words(100, 'beta')}\n")
    vault.sync()
    vault.seed(vault.cards("a.md")[0].id, reps=1)
    vault.seed(vault.cards("b.md")[0].id, reps=2)
    git(vault.up, "mv", "a.md", "tmp.md")
    git(vault.up, "mv", "b.md", "a.md")
    git(vault.up, "mv", "tmp.md", "b.md")
    vault.write("b.md", f"# A\n\n{words(100, 'alpha')} extra\n")  # moved and edited
    rep = vault.sync()
    assert rep.renamed == 2
    assert vault.store.review_state(vault.cards("a.md")[0].id).reps == 2
    assert vault.store.review_state(vault.cards("b.md")[0].id).reps == 1


def test_accept2_delete_keeps_history_and_restore_brings_it_back(vault: Vault) -> None:
    vault.sync("root")
    card = vault.cards(NOTE)[0]
    vault.seed(card.id, reps=5)
    text = (vault.up / NOTE).read_text(encoding="utf-8")

    git(vault.up, "rm", "-q", NOTE)
    rep = vault.sync("delete")
    note = vault.store.note_by_path(NOTE)
    assert note.status == "deleted" and rep.deleted == 1
    assert vault.cards(NOTE) == [] and card.id in {c.id for c in vault.cards(NOTE, "gone")}
    assert vault.store.review_state(card.id).reps == 5  # history kept

    vault.write(NOTE, text)
    vault.sync("restore")
    restored = vault.store.note_by_path(NOTE)
    assert restored.id == note.id and restored.status == "active"
    assert vault.cards(NOTE)[0].id == card.id
    assert vault.store.review_state(card.id).reps == 5


def test_merge_keeps_the_first_sections_progress_and_split_copies(vault: Vault) -> None:
    vault.write("m.md", f"# A\n\n{words(100, 'alpha')}\n\n# B\n\n{words(100, 'beta')}\n")
    vault.sync()
    a, b = vault.cards("m.md")
    vault.seed(b.id, reps=7)  # only B has history

    vault.write("m.md", f"# A\n\n{words(30, 'alpha')}\n\n# B\n\n{words(30, 'beta')}\n")
    vault.sync("merge")
    (merged,) = vault.cards("m.md")
    assert merged.id == a.id and merged.sections == (a.id, b.id)
    assert vault.store.review_state(a.id).reps == 7  # first section with history: B

    vault.store.save_review_state(ReviewState(a.id, reps=9))  # reviewed while merged
    vault.write("m.md", f"# A\n\n{words(100, 'alpha')}\n\n# B\n\n{words(100, 'beta')}\n")
    shutil.rmtree(vault.cfg.notes_dir)  # also: a fresh clone after the DB exists
    vault.sync("split")
    assert [c.id for c in vault.cards("m.md")] == [a.id, b.id]
    # B's own pre-merge state (7) is stale: the split copies the merged card's (owner rule)
    assert vault.store.review_state(b.id).reps == 9


def reps(vault: Vault, path: str) -> list[int]:
    return [vault.store.review_state(c.id).reps for c in vault.cards(path)]


def test_rename_onto_a_deleted_notes_path_brings_its_own_progress(vault: Vault) -> None:
    vault.write("a.md", f"# A\n\n{words(100, 'alpha')}\n")
    vault.write("x.md", f"# A\n\n{words(100, 'xray')}\n")  # same heading: same IDs at a.md
    vault.sync()
    vault.seed(vault.cards("a.md")[0].id, reps=9)
    vault.seed(vault.cards("x.md")[0].id, reps=1)
    git(vault.up, "rm", "-q", "a.md")
    vault.sync("delete a")
    git(vault.up, "mv", "x.md", "a.md")
    vault.sync("x becomes a")
    assert reps(vault, "a.md") == [1]


def test_renamed_note_without_history_does_not_inherit_a_strangers(vault: Vault) -> None:
    vault.write("a.md", f"# A\n\n{words(100, 'alpha')}\n")
    vault.write("x.md", f"# A\n\n{words(100, 'xray')}\n")
    vault.sync()
    vault.seed(vault.cards("a.md")[0].id, reps=9)
    git(vault.up, "rm", "-q", "a.md")
    vault.sync("delete a")
    git(vault.up, "mv", "x.md", "a.md")
    vault.sync("x becomes a")
    assert reps(vault, "a.md") == [0]


def test_rename_back_keeps_the_newest_progress(vault: Vault) -> None:
    vault.write("a.md", f"# A\n\n{words(100, 'alpha')}\n")
    vault.sync()
    vault.seed(vault.cards("a.md")[0].id, reps=1)
    git(vault.up, "mv", "a.md", "b.md")
    vault.sync("a to b")
    vault.seed(vault.cards("b.md")[0].id, reps=6)
    git(vault.up, "mv", "b.md", "a.md")
    vault.sync("b back to a")
    assert reps(vault, "a.md") == [6]


def test_swap_of_notes_with_the_same_headings(vault: Vault) -> None:
    vault.write("a.md", f"## Intro\n\n{words(100, 'alpha')}\n")
    vault.write("b.md", f"## Intro\n\n{words(100, 'beta')}\n")
    vault.sync()
    vault.seed(vault.cards("a.md")[0].id, reps=1)
    vault.seed(vault.cards("b.md")[0].id, reps=2)
    note_a = vault.store.note_by_path("a.md").id
    git(vault.up, "mv", "a.md", "tmp.md")
    git(vault.up, "mv", "b.md", "a.md")
    git(vault.up, "mv", "tmp.md", "b.md")
    assert vault.sync("swap").renamed == 2
    assert reps(vault, "a.md") == [2] and reps(vault, "b.md") == [1]
    assert vault.store.note_by_path("b.md").id == note_a
    assert all(c.note_id == note_a for c in vault.cards("b.md"))


def test_sync_recovers_when_the_last_commit_is_gone(vault: Vault) -> None:
    vault.sync()
    vault.store.set_sync_value("last_commit", "0" * 40)  # e.g. history rewritten, re-cloned
    vault.write("new.md", f"# N\n\n{words(100, 'new')}\n")
    assert vault.sync().active == 3


def test_an_unreadable_note_keeps_no_cards(vault: Vault) -> None:
    vault.sync()
    (vault.up / "other.md").write_bytes(b"# Other\n\n\xff\xfe broken\n")
    vault.sync("break it")
    assert vault.cards("other.md") == []


def test_ssh_url_needs_the_deploy_key(tmp_path: Path) -> None:
    cfg = SyncConfig(tmp_path / "notes", repo_url="git@github.com:me/notes.git")
    with pytest.raises(wrapper.GitError, match="NOTES_DEPLOY_KEY_PATH"):
        fetch(cfg)
    empty = tmp_path / "empty_key"
    empty.write_bytes(b"")
    with pytest.raises(wrapper.GitError, match="missing or empty"):
        fetch(SyncConfig(tmp_path / "notes", "ssh://git@h/n.git", wrapper.Ssh(empty)))


@pytest.mark.parametrize("url", ["git+ssh://git@h/n.git", "SSH://git@h/n.git", "h:n.git"])
def test_every_ssh_form_needs_the_key(tmp_path: Path, url: str) -> None:
    with pytest.raises(wrapper.GitError, match="NOTES_DEPLOY_KEY_PATH"):
        fetch(SyncConfig(tmp_path / "notes", url))


@pytest.mark.parametrize("url", ["https://FAKE@h/n.git", "HTTPS://u:FAKE@h/n.git"])
def test_a_url_with_a_token_is_refused_without_showing_it(tmp_path: Path, url: str) -> None:
    with pytest.raises(wrapper.GitError, match="deploy key") as exc:
        fetch(SyncConfig(tmp_path / "notes", url))
    assert "FAKE" not in str(exc.value)


def test_https_url_needs_no_key(tmp_path: Path, monkeypatch) -> None:
    cloned = []
    monkeypatch.setattr(wrapper, "clone", lambda url, *_: cloned.append(url))
    url = "https://github.com/me/notes.git"
    fetch(SyncConfig(tmp_path / "notes", url, wrapper.Ssh(Path("/dev/null"))))  # as in compose
    assert cloned == [url]


def test_split_part_gets_a_copy(vault: Vault) -> None:
    vault.write("m.md", f"# A\n\n{words(30, 'alpha')}\n\n# B\n\n{words(30, 'beta')}\n")
    vault.sync()
    (merged,) = vault.cards("m.md")
    vault.seed(merged.id, reps=4)
    vault.write("m.md", f"# A\n\n{words(100, 'alpha')}\n\n# B\n\n{words(100, 'beta')}\n")
    vault.sync("split")
    a, b = vault.cards("m.md")
    assert vault.store.review_state(a.id).reps == vault.store.review_state(b.id).reps == 4


def questions_for(path: str, source: str) -> str:
    """The M2 questions of note `source`, re-keyed to the card IDs it gets at `path`."""
    text = (FIXTURES / source).read_text(encoding="utf-8")
    old = split_cards(parse_note(text), source)
    new = split_cards(parse_note(text), path)
    ids = {o.id: n.id for o, n in zip(old, new, strict=True)}
    data = json.loads((QUESTIONS / source).with_suffix(".json").read_text(encoding="utf-8"))
    data["note_path"] = path
    for q in data["questions"]:
        q["card_ids"] = [ids[c] for c in q["card_ids"]]
        q["card_hashes"] = {ids[c]: h for c, h in q["card_hashes"].items()}
    return json.dumps(data, ensure_ascii=False)


def test_accept4_an_ignored_path_imports_no_cards_or_questions(vault: Vault) -> None:
    vault.write(".recholl-ignore", "private/\n")
    vault.write(layout.data_path(layout.QUESTIONS, NOTE), questions_for(NOTE, NOTE))
    first = vault.sync("ignore rules")
    assert first.questions > 0 and first.problems == []
    secret = "private/Списки.md"
    vault.write(secret, (FIXTURES / NOTE).read_text(encoding="utf-8"))
    vault.write(layout.data_path(layout.QUESTIONS, secret), questions_for(secret, NOTE))
    rep = vault.sync("add a private note")
    assert (rep.cards - first.cards, rep.questions - first.questions) == (0, 0)  # 0 imported
    assert vault.store.note_by_path(secret) is None  # not even its path is stored
    assert rep.problems == []  # its questions file is not read at all
    private_ids = {
        c.id for c in split_cards(parse_note(FIXTURES.joinpath(NOTE).read_text()), secret)
    }
    stored = [q for n in vault.store.notes() for q in vault.store.questions(n.id)]
    assert stored and not any(private_ids & set(q.card_ids) for q in stored)


def test_a_deleted_note_whose_path_becomes_ignored_is_wiped(vault: Vault) -> None:
    vault.write(layout.data_path(layout.QUESTIONS, NOTE), questions_for(NOTE, NOTE))
    vault.sync()
    note_id = vault.store.note_by_path(NOTE).id
    text = (vault.up / NOTE).read_text(encoding="utf-8")
    git(vault.up, "rm", "-q", NOTE)
    vault.sync("delete")
    vault.write(".recholl-ignore", "CS201-Programing_Basics/\n")
    vault.write(NOTE, text)  # back, but now under an ignored folder
    vault.sync("re-add as ignored")
    assert all(c.text == "" for c in vault.store.cards(note_id))
    assert all(q.prompt == "" and q.status == "retired" for q in vault.store.questions(note_id))
    assert [n.title for n in vault.store.notes() if n.id == note_id] == [None]


def test_a_note_that_becomes_ignored_loses_its_text(vault: Vault) -> None:
    vault.write(layout.data_path(layout.QUESTIONS, NOTE), questions_for(NOTE, NOTE))
    assert vault.sync().questions > 0
    card = vault.cards(NOTE)[0]
    vault.seed(card.id, reps=2)
    vault.write(".recholl-ignore", "CS201-Programing_Basics/\n")
    rep = vault.sync("ignore it")
    note = vault.store.note_by_path(NOTE)
    assert note.status == "ignored" and rep.ignored == 1 and note.title is None
    assert all(c.text == "" and c.status == "gone" for c in vault.store.cards(note.id))
    qs = vault.store.questions(note.id)
    assert qs and all(q.prompt == q.correct == q.explanation == "" for q in qs)
    assert all(q.status == "retired" and q.options is None for q in qs)
    assert vault.store.review_state(card.id).reps == 2  # progress kept


def test_an_edited_card_makes_its_questions_stale(vault: Vault) -> None:
    vault.write(layout.data_path(layout.QUESTIONS, NOTE), questions_for(NOTE, NOTE))
    first = vault.sync()
    text = (vault.up / NOTE).read_text(encoding="utf-8")
    heading_end = text.index("\n", text.index("\n#") + 1)
    vault.write(NOTE, text[:heading_end] + "\n\nДоданий рядок.\n" + text[heading_end:])
    rep = vault.sync("edit")
    assert rep.stale > 0 and rep.questions == first.questions
    statuses = {q.status for q in vault.store.questions(vault.store.note_by_path(NOTE).id)}
    assert statuses == {"active", "stale"}


def test_questions_follow_their_file_and_their_note(vault: Vault) -> None:
    qfile = layout.data_path(layout.QUESTIONS, NOTE)
    data = json.loads(questions_for(NOTE, NOTE))
    vault.write(qfile, json.dumps(data, ensure_ascii=False))
    total = vault.sync().questions
    note_id = vault.store.note_by_path(NOTE).id

    data["questions"] = data["questions"][1:]  # the agent dropped one
    vault.write(qfile, json.dumps(data, ensure_ascii=False))
    assert vault.sync("drop one").questions == total - 1
    assert [q.status for q in vault.store.questions(note_id)].count("retired") == 1

    git(vault.up, "rm", "-q", NOTE)
    vault.sync("delete the note")
    assert {q.status for q in vault.store.questions(note_id)} == {"retired"}
    vault.write(NOTE, (FIXTURES / NOTE).read_text(encoding="utf-8"))
    assert vault.sync("restore").questions == total - 1
    assert [q.status for q in vault.store.questions(note_id)].count("active") == total - 1


def test_a_rejected_question_reports_its_real_reason_and_duplicates_count_once(
    vault: Vault,
) -> None:
    data = json.loads(questions_for(NOTE, NOTE))
    first = data["questions"][0]
    first["card_ids"].append("c_" + "0" * 16)  # unknown card
    first["card_hashes"]["c_" + "0" * 16] = "0" * 64
    first["card_hashes"][first["card_ids"][0]] = "f" * 64  # and a stale one
    data["questions"].append(data["questions"][1])  # a duplicate
    vault.write(layout.data_path(layout.QUESTIONS, NOTE), json.dumps(data, ensure_ascii=False))
    rep = vault.sync()
    assert any("questions[0]: card c_0000000000000000 no longer exists" in p for p in rep.problems)
    assert not any("questions[0]: stale" in p for p in rep.problems)
    assert any("duplicate" in p for p in rep.problems)
    assert rep.questions == len(data["questions"]) - 2


def test_bad_questions_are_reported_not_imported(vault: Vault) -> None:
    data = json.loads(questions_for(NOTE, NOTE))
    data["questions"][0]["language"] = "en"  # the note is uk
    vault.write(layout.data_path(layout.QUESTIONS, NOTE), json.dumps(data, ensure_ascii=False))
    vault.write(layout.data_path(layout.QUESTIONS, "other.md"), "{not json")
    rep = vault.sync()
    assert rep.questions == len(data["questions"]) - 1
    assert all("questions[0]" in p or "other.json" in p for p in rep.problems)
    assert any("questions[0]: language" in p for p in rep.problems)
    assert any("other.json: can't import" in p for p in rep.problems)


def test_a_failed_pull_leaves_the_store_unchanged(vault: Vault) -> None:
    vault.sync()
    before = vault.store.notes()
    commit_before = vault.store.sync_value("last_commit")
    git(vault.up, "commit", "-q", "--amend", "-m", "rewritten")  # force-push upstream
    with pytest.raises(wrapper.GitError, match="pull failed"):
        vault.sync()
    assert vault.store.notes() == before
    assert vault.store.sync_value("last_commit") == commit_before


def test_ssh_settings_and_key_path_never_in_errors(tmp_path: Path) -> None:
    key = tmp_path / "secret_deploy_key"
    ssh = wrapper.Ssh(key, tmp_path / "known_hosts")
    cmd = ssh.env()["GIT_SSH_COMMAND"]
    assert str(key) in cmd and "IdentitiesOnly=yes" in cmd and "accept-new" in cmd
    with pytest.raises(wrapper.GitError) as err:
        wrapper.clone(f"file://{tmp_path}/{key.name}/nope", tmp_path / "x", ssh)
    assert str(key) not in str(err.value)
    with pytest.raises(wrapper.GitError, match="not allowed|transport"):
        wrapper.clone("ext::sh -c touch% /tmp/pwned", tmp_path / "y", ssh)
    with pytest.raises(wrapper.GitError, match="can't start with"):
        wrapper.clone("--upload-pack=x", tmp_path / "z")


def test_accept5_twenty_note_vault_syncs_in_under_10s(tmp_path: Path) -> None:
    v = Vault(tmp_path)
    sources = sorted(p.relative_to(FIXTURES).as_posix() for p in FIXTURES.rglob("*.md"))
    for i in range(5):
        for src in sources:
            path = f"copy{i}/{src}"
            v.write(path, (FIXTURES / src).read_text(encoding="utf-8"))
            if (QUESTIONS / src).with_suffix(".json").is_file():
                v.write(layout.data_path(layout.QUESTIONS, path), questions_for(path, src))
    commit_all(v.up, "vault")
    start = time.perf_counter()
    fetch(v.cfg)
    rep = sync(v.store, v.cfg.notes_dir)
    elapsed = time.perf_counter() - start
    print(f"\nACCEPT5 20-note vault: clone + sync {elapsed:.2f}s; {rep.summary()}")
    assert rep.active == 20 and rep.cards == 60 and rep.questions == 100 and rep.problems == []
    assert elapsed < 10


def test_cli_sync_prints_counts(
    vault: Vault, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    commit_all(vault.up, "root")
    monkeypatch.setenv("NOTES_REPO_URL", str(vault.up))
    assert main(["sync"]) == 0
    assert "active=2" in capsys.readouterr().out
    assert main(["sync", "--no-pull"]) == 0
