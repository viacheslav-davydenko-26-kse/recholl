---
name: recholl
description: Generate Recholl quiz questions from the Markdown notes in this repo and write them under .recholl/. Use when the owner says "generate with recholl", "generate recholl questions" or asks to refresh Recholl questions for some notes.
---

# Recholl: generate questions from notes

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
4. `recholl cards . --write` refreshes the snapshots in `.recholl/cards/`.
5. `recholl validate . --json` prints on stdout
   `{"problems": [{file, where, message}], "todo": [card ids], "questions": N, "cards": M,
   "languages": {note path: "uk" | "en"}}` and a summary line on stderr (don't merge the two
   streams when parsing). `todo` lists cards with no fresh question; `languages` is the
   language each note's questions must use. If the owner named notes, write new questions only
   for those. Todo cards alone never make `validate` fail. A note with no cards (empty, tagged
   `todo`, only images or links) is normal: it has no snapshot and needs no questions; mention
   such notes in step 10.
6. `recholl cards . --json` prints every card: `{id, note_path, heading[], text, content_hash,
   words, sections[]}`. Read the `text` of each todo card; it is the only source of facts.
7. For each note with todo cards, and each questions file named in `problems`, open `.recholl/questions/<note path without .md>.json`
   (`a/b.md` → `.recholl/questions/a/b.json`) if it exists:
   - keep every question whose cards all exist and whose `card_hashes` equal their current
     `content_hash`; do not touch its text or key order;
   - drop questions whose cards are missing or stale (hash changed), in any note; delete a
     questions file whose note is gone or ignored;
   - add new questions for the todo cards: **2 choice + 1 open** per card under 120 words,
     **3 choice + 1 open** for 120 words or more.
8. `recholl validate .` prints `file: where: message` lines, then the summary on stderr. Fix
   every problem and re-run until it exits 0. A schema error hides the other checks for that
   file, so expect a few rounds.
9. `git add .recholl && git commit -m "chore(recholl): generate questions" -- .recholl`, then
   `recholl validate . --commit HEAD` (checks the commit touched only `.recholl/`; on success
   its output looks like plain `validate`, a failure adds `HEAD: <path>: …` lines). If it
   reports paths outside `.recholl/`, stop and tell the owner; never amend, reset or rewrite
   history yourself.
10. Tell the owner: notes done, questions added/kept/dropped, cards skipped and why.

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

## Example (from `CS201-Programing_Basics/Списки.md` and `CS101-Computer_Science/Системи контролю версій.md`)
Each question lives in its own note's file. The IDs, hashes and `source_commit` below are
placeholders, and these are the quality-bar questions themselves: never copy them into a file.
```json
{
  "card_ids": ["c_0000000000000001"],
  "type": "choice",
  "prompt": "Що виведе цей код?\n\n```python\nlst = [1, 2, 3]\nlst.append([4, 5])\nprint(len(lst))\n```",
  "options": ["5", "4", "3", "TypeError"],
  "correct": "4",
  "explanation": "`append` додає один елемент у кінець — тут це список `[4, 5]`, тому `lst = [1, 2, 3, [4, 5]]` і довжина 4. Поелементно додає `extend` (було б 5). Списки.md › Вбудовані методи списку › Додавання та вставка",
  "language": "uk",
  "generated_by": "claude-code/<model id>",
  "source_commit": "0123456789abcdef0123456789abcdef01234567",
  "card_hashes": {
    "c_0000000000000001": "1111111111111111111111111111111111111111111111111111111111111111"
  }
}
```
```json
{
  "card_ids": ["c_0000000000000002"],
  "type": "open",
  "prompt": "Чому Git називають децентралізованою системою контролю версій і що це дає, якщо центральний сервер зламався?",
  "correct": "У Git кожен користувач має повну копію репозиторію з усією історією, а не лише останню версію файлів. Тому якщо центральний сервер зламався, історію можна відновити з будь-якої локальної копії.",
  "rubric": [
    {"points": 0.5, "criterion": "Кожен учасник має повну копію з усією історією. Терміни не обовʼязкові, якщо суть передана своїми словами."},
    {"points": 0.5, "criterion": "Наслідок: історію можна відновити з будь-якої локальної копії."}
  ],
  "explanation": "Кожен користувач має повну копію всієї системи, всю історію, тому її можна відновити з будь-якого локального репозиторію. Системи контролю версій.md › Збій в роботі серверу",
  "language": "uk",
  "generated_by": "claude-code/<model id>",
  "source_commit": "0123456789abcdef0123456789abcdef01234567",
  "card_hashes": {
    "c_0000000000000002": "2222222222222222222222222222222222222222222222222222222222222222"
  }
}
```
