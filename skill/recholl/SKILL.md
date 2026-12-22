---
name: recholl
description: Generate Recholl quiz questions from the Markdown notes in this repo, check the notes for errors, or grade the owner's open answers. Writes only under .recholl/. Use when the owner says "generate with recholl", "generate recholl questions", asks to refresh Recholl questions for some notes, says "check my notes with recholl" or "grade my recholl answers".
---

# Recholl: generate questions from notes

**Asked to check notes for errors?** Follow `check-notes.md` next to this file instead of the
steps below. Never check notes unless the owner asked for it.

**Asked only to grade answers?** Follow `grade-answers.md` next to this file instead.

You write quiz questions for the notes in this git repo. The Recholl server trusts only files
that pass `recholl validate`. Work from the repo root.

## Hard rules
- **Never edit a note.** Write only under `.recholl/` (questions files and card snapshots).
- **Only facts from the card.** Never use outside knowledge to add to or "correct" a note. If a
  card looks wrong, skip that card and tell the owner which `note › heading` and why.
- **Language = the note's language** (`uk` or `en`). Never translate.
- **Keep unchanged questions byte-for-byte.** A question's ID is derived from its card_ids, type
  and prompt; rewriting a valid question loses its progress.
- Push only if the owner asked.

## Steps
1. `recholl --version` must work. If not, stop and tell the owner to run
   `uv tool install <path to their recholl checkout>`.
2. `git status --porcelain .recholl` must be empty and `git diff --cached --quiet` must exit 0
   (nothing staged anywhere). If not, stop and ask the owner to commit or discard those
   changes first.
3. `git pull`, then `git rev-parse HEAD`: this full hash is `source_commit` for every new question.
   Then `recholl agent pull .` asks the server what waits for you. It prints
   `{"answers", "more_answers", "cards", "issues_changed"}`: `cards` are IDs of cards whose
   questions are used up or running out. It also copies the owner's "not an error" decisions
   into `.recholl/reports/`, which step 9 commits. If it fails, go on without it (no `cards`, no
   `answers`) and tell the owner its message in step 11. Never open or print its login file.
   If `git log --oneline @{u}.. -- .recholl/questions` prints commits, ignore `cards`: the server
   hasn't seen those questions yet, so it asks for the same cards again.
4. `recholl cards . --write` refreshes the snapshots in `.recholl/cards/`.
5. `recholl validate . --json` prints on stdout
   `{"problems": [{file, where, message}], "todo": [card ids], "questions": N, "cards": M,
   "languages": {note path: "uk" | "en"},
   "to_check": {note path: hash}, "blocked": [card ids]}` and a summary line on stderr (don't merge the two
   streams when parsing). `todo` lists cards with no fresh question; `languages` is the
   language each note's questions must use. If the owner named notes, write new questions only
   for those (`cards` too). Todo cards alone never make `validate` fail. A note with no cards (empty, tagged
   `todo`, only images or links) is normal: it has no snapshot and needs no questions; mention
   such notes in step 11. `blocked` cards have an open issue in `.recholl/reports/`: they are not
   in `todo` and get no questions. `to_check` is only for `check-notes.md`.
6. `recholl cards . --json` prints every card: `{id, note_path, heading[], text, content_hash,
   words, sections[]}`. Read the `text` of each todo card and of those in `cards` (step 3); it is the only source of facts.
7. For each note with todo cards or cards from `cards`, and each questions file named in `problems`, open `.recholl/questions/<note path without .md>.json`
   (`a/b.md` → `.recholl/questions/a/b.json`) if it exists:
   - keep every question whose cards all exist and whose `card_hashes` equal their current
     `content_hash`; do not touch its text or key order;
   - drop questions whose cards are missing or stale (hash changed), in any note; delete a
     questions file whose note is gone or ignored;
   - add new questions for the todo cards: **2 choice + 1 open** per card under 120 words,
     **3 choice + 1 open** for 120 words or more;
   - for each card in `cards` from step 3 that still exists and isn't in `todo` or `blocked`, add
     as many new ones and keep the old. Ask about ideas or cases its questions don't cover yet. If
     the card has nothing new to ask, skip it and say so in step 11.
8. `recholl validate .` prints `file: where: message` lines, then the summary on stderr. Fix
   every problem and re-run until none is left, except problems in `.recholl/reports/`: leave
   those files alone and tell the owner to say "check my notes with recholl". A schema error
   hides the other checks for that file, so expect a few rounds.
9. `git add .recholl && git commit -m "chore(recholl): generate questions" -- .recholl`, then
   `recholl validate . --commit HEAD` (checks the commit touched only `.recholl/`; on success
   its output looks like plain `validate`, a failure adds `HEAD: <path>: …` lines). If it
   reports paths outside `.recholl/`, stop and tell the owner; never amend, reset or rewrite
   history yourself.
10. If step 3 gave `answers`, grade them now: follow `grade-answers.md` next to this file.
11. Tell the owner: notes done, questions added/kept/dropped, cards skipped and why, blocked cards, answers graded.

## File format
One file per note: `{"note_path": "<path>.md", "questions": [...]}`, UTF-8, 2-space indent,
non-ASCII kept as is. JSON Schemas: `schemas/questions.schema.json` and
`schemas/cards.schema.json` next to this file. Each question:
- `card_ids`: cards it is about, all from this note (usually one).
- `type`: `"choice"` or `"open"`. No `id` field.
- `prompt`: Markdown, in the note's language. Code goes in a fenced block.
- choice: `options` = 3–6 unique strings; `correct` = the exact text of one option.
- open: `correct` = the reference answer; `rubric` = `[{points, criterion}]`, points add to 1
  (± 0.01): use halves and quarters.
- `explanation`: why the answer is right, citing `note › heading` with the heading the fact is
  actually under. A merged card's `heading` is only its first section; read the other `#`
  headings in `text`.
- `language`: the note's value from `languages` in step 5. Never decide it yourself.
- `generated_by`: `"claude-code/<your model id>"`.
- `source_commit`: the full hash from step 3.
- `card_hashes`: `{card_id: content_hash}` for each card in `card_ids`, from step 6.

## Quality bar
- Test understanding or application, not verbatim recall of a line.
- One unambiguous right answer that follows from the card alone.
- Wrong options are typical mistakes, ideally from a «Типові помилки» / "Common mistakes"
  section of the note; never obvious nonsense. Options should be similar in length and style.
- For code, ask "what does this print / which line is wrong" with a fenced code block.
- Words and terms: test them in context, not "translate this word".
- Open questions ask for a reason or a consequence; the rubric says what earns each point and
  that own words are fine.
- Don't repeat a kept question; spread questions over the card's ideas.

## Examples
`question-examples.md` next to this file has one valid question of each type.
