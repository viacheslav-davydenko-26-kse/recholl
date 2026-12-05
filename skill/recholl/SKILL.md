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
2. `git status --porcelain .recholl` must be empty. If not, stop and ask the owner to commit or
   discard those changes first.
3. `git pull`, then `git rev-parse HEAD`: this full hash is `source_commit` for every new question.
4. `recholl cards . --write` refreshes the snapshots in `.recholl/cards/`.
5. `recholl validate . --json` prints
   `{"problems": [{file, where, message}], "todo": [card ids], "questions": N, "cards": M}`.
   `todo` lists cards with no fresh question. If the owner named notes, do only those.
6. `recholl cards . --json` prints every card: `{id, note_path, heading[], text, content_hash,
   words, sections[]}`. Read the `text` of each todo card; it is the only source of facts.
7. For each note with todo cards, open `.recholl/questions/<note path without .md>.json`
   (`a/b.md` → `.recholl/questions/a/b.json`) if it exists:
   - keep every question whose cards all exist and whose `card_hashes` equal their current
     `content_hash`; do not touch its text or key order;
   - drop questions whose cards are missing or stale (hash changed);
   - add new questions for the todo cards: **2 choice + 1 open** per card under 120 words,
     **3 choice + 1 open** for 120 words or more.
8. `recholl validate .` prints `file: where: message` lines. Fix every problem and re-run until
   it exits 0.
9. `git add .recholl && git commit -m "chore(recholl): generate questions"`, then
   `recholl validate . --commit HEAD` (checks the commit touched only `.recholl/`).
10. Tell the owner: notes done, questions added/kept/dropped, cards skipped and why.

## File format
One file per note: `{"note_path": "<path>.md", "questions": [...]}`, UTF-8, 2-space indent,
non-ASCII kept as is. JSON Schemas: `schemas/questions.schema.json` and
`schemas/cards.schema.json` next to this file. Each question:
- `card_ids`: cards it is about, all from this note (usually one).
- `type`: `"choice"` or `"open"`. No `id` field.
- `prompt`: Markdown, in the note's language. Code goes in a fenced block.
- choice: `options` = 3–6 unique strings; `correct` = the exact text of one option.
- open: `correct` = the reference answer; `rubric` = `[{points, criterion}]`, points add to 1.
- `explanation`: why the answer is right, citing `note › heading`.
- `language`: `"uk"` if Cyrillic letters are at least half of the letters outside code,
  else `"en"`. It must match the note and the prompt.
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
Each question lives in its own note's file; `source_commit` below is a placeholder.
```json
{
  "card_ids": ["c_5c74cf6667c01e8d"],
  "type": "choice",
  "prompt": "Що виведе цей код?\n\n```python\nlst = [1, 2, 3]\nlst.append([4, 5])\nprint(len(lst))\n```",
  "options": ["5", "4", "3", "TypeError"],
  "correct": "4",
  "explanation": "`append` додає один елемент у кінець — тут це список `[4, 5]`, тому `lst = [1, 2, 3, [4, 5]]` і довжина 4. Поелементно додає `extend` (було б 5). Списки.md › Вбудовані методи списку › Додавання та вставка",
  "language": "uk",
  "generated_by": "claude-code/claude-opus-5-5",
  "source_commit": "0123456789abcdef0123456789abcdef01234567",
  "card_hashes": {
    "c_5c74cf6667c01e8d": "ea17572a61f55545b47bf686b86f86e1f710ffcd17917a352b63059e92f6fe8c"
  }
}
```
```json
{
  "card_ids": ["c_9b21bdb347ff44b4"],
  "type": "open",
  "prompt": "Чому Git називають децентралізованою системою контролю версій і що це дає, якщо центральний сервер зламався?",
  "correct": "У Git кожен користувач має повну копію репозиторію з усією історією, а не лише останню версію файлів. Тому якщо центральний сервер зламався, історію можна відновити з будь-якої локальної копії.",
  "rubric": [
    {"points": 0.5, "criterion": "Кожен учасник має повну копію з усією історією. Терміни не обовʼязкові, якщо суть передана своїми словами."},
    {"points": 0.5, "criterion": "Наслідок: історію можна відновити з будь-якої локальної копії."}
  ],
  "explanation": "Кожен користувач має повну копію всієї системи, всю історію, тому її можна відновити з будь-якого локального репозиторію. Системи контролю версій.md › Збій в роботі серверу",
  "language": "uk",
  "generated_by": "claude-code/claude-opus-5-5",
  "source_commit": "0123456789abcdef0123456789abcdef01234567",
  "card_hashes": {
    "c_9b21bdb347ff44b4": "a2f117840d816616c21db307bb0f12ad5a316711671c078a4dd320a6e7e91bab"
  }
}
```
