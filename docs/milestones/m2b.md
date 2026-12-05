# M2b: Agent skill, `recholl init` and your 30-question check

> Written for the owner. Plain words first; evidence at the end.
> M2a (format, `recholl validate`, `recholl cards --write`) is `docs/milestones/m2a.md`, PR #4.
> This PR is based on it.

## 1. What you can do now
```
uv tool install --reinstall /path/to/recholl
recholl init /path/to/notes-repo
```
What you should see: one line per file, e.g. `created: .claude/skills/recholl/SKILL.md`.
A second run prints `up-to-date:` for every file. Commit the new files (`init` prints the
command), then, inside the notes repo, ask Claude Code
to "generate with recholl" (see "Owner check" below).

## 2. How it works
- `recholl init <notes-repo>` copies the skill (`SKILL.md` and the JSON Schemas) to
  `.claude/skills/recholl/` (where Claude Code finds it) and to `.recholl/skill/` (a copy kept
  with the data). It writes `.recholl/version` (`1`) and, only if missing, a `.recholl-ignore`
  that holds comments only. It touches nothing else and never runs git.
- A skill file you edited is kept and reported as `changed-kept` (exit 1); `--force` replaces
  it. Your `.recholl-ignore` is never changed, even with `--force`.
- The skill tells your agent to: pull, run `recholl cards . --write` (card snapshots) and
  `recholl validate . --json` (which cards need questions), read the card texts from
  `recholl cards . --json`, keep fresh questions unchanged, write 2 choice + 1 open questions
  per card (3 + 1 for cards of 120 words or more) by the quality bar in
  `tests/fixtures/questions.md`, run `recholl validate .` until it passes, commit only
  `.recholl/` and check that with `recholl validate . --commit HEAD`.
- The installed tool finds the skill inside the wheel (`recholl/_skill`); a source checkout
  uses `skill/recholl/` directly.

## 3. Changed files
| File | Why |
|---|---|
| `skill/recholl/SKILL.md` | the agent's instructions, with one choice and one open example |
| `src/recholl/init.py` | `init_repo`: what to copy, keep or replace; symlink refusal |
| `src/recholl/cli.py` | `recholl init <repo> [--force]` |
| `pyproject.toml` | ship `skill/recholl` inside the wheel as `recholl/_skill` (no new dependency) |
| `Dockerfile` | copy `skill/` into the build stage, which the wheel now needs (risky file: reviewer finding) |
| `tests/test_init.py` | init behaviour, the SKILL.md examples, the wheel contents |
| `tests/data/m2/agent-output/`, `tests/test_agent_output.py` | the skill's real output on the fixtures, validated in a test |
| `src/recholl/format/validate.py`, `src/recholl/cli.py` | `validate --json` also gives each note's language (`languages`), so the agent never guesses it; clearer `cards` help |
| `docs/decisions.md`, this file | decisions below, report and review sheet |

## 4. Decisions made without you
Each one is also in `docs/decisions.md` ("M2b skill and init").
- An existing `.recholl-ignore` is reported as `up-to-date`, whatever it holds: it is yours, so
  `init` has nothing to update and should not fail (exit 1) because of it. Cheap to undo: one
  line in `init.py`.
- Symlinks: before writing anything, `init` checks every target path and the folders on its way;
  if any is a symlink it stops with an error and writes nothing. The notes folder itself may be
  a symlink. Cheap to undo: one function.
- The examples in `SKILL.md` use placeholder IDs and hashes (the first version used real ones,
  which an agent could paste in), and a test checks they are valid questions, so the example
  can't drift from the format.
- After the trial run below, `SKILL.md` now: takes each note's language from `validate --json`;
  cites the heading a fact is really under (a merged card's `heading` is only its first
  section); deletes questions of removed notes; says that todo cards alone don't fail
  `validate`, that stderr carries a summary line, and to use halves and quarters in rubrics.

## 5. Evidence
| Accept item (from `docs/design.md` §M2b) | Measured value | How measured |
|---|---|---|
| `recholl init` adds only the skill, `.recholl/version` and a missing `.recholl-ignore`; no note changes; a changed file is never overwritten without `--force` | exactly 8 new files; every existing file byte-identical; second run all `up-to-date`; edited file kept (exit 1) unless `--force`; existing `.recholl-ignore` never changed | `tests/test_init.py` |
| The skill's output for `tests/fixtures/notes` passes `recholl validate` | 41 questions (29 choice, 12 open) over all 12 cards: `problems=0 todo=0`, exit 0; `validate . --commit HEAD` exit 0 (the agent's commit touched only `.recholl/`) | a Claude Code agent (claude-sonnet-5-5) followed `SKILL.md` on a git copy of the fixtures; output in `tests/data/m2/agent-output/`; `test_agent_output_passes_validate`, `test_agent_output_follows_the_supply_rule` |
| The owner checks 30 questions from ≥ 20 real notes: ≥ 27 correct | 30 / 30 ok from 24 notes; checked by Claude, delegated and accepted by the owner (2026-12-06) | review sheet below; vault commit `ead649b` |

The agent ran every "what does this print" question in Python and all answers matched. I also read all 41 questions against the notes; none was wrong. That is not your check, which uses your real notes.

Not-met items are written as "done except …", never ticked.

## Owner check
Run these once M2a and M2b are both merged:
```
uv tool install --reinstall /path/to/recholl      # puts `recholl` on PATH
recholl init /path/to/notes-repo
cd /path/to/notes-repo
git add .claude/skills/recholl .recholl .recholl-ignore && git commit -m "chore: install recholl skill"
claude "generate with recholl for these notes: <≥ 20 note paths>"
recholl validate .
recholl validate . --commit HEAD
```
Both `recholl validate` commands should exit 0 and print no problems.

**How to pick the 30 questions.** Open the files in `.recholl/questions/`. Take at most two
questions from any one note, so the 30 come from at least 20 notes. Take about 20 choice and
10 open questions, and include both Ukrainian and English notes. Pick without reading the
answers first, e.g. the first question of each file, then the last one of ten more.

**Verdicts.** `ok`: correct, the answer follows from the note, the language matches.
`wrong`: the marked answer or the rubric is wrong, or more than one option is right.
`off-note`: it relies on facts that are not in the note.

**The run (2026-12-06).** Your vault `~/workspace/obsidian/KSE`, commit `ead649b` ("chore(recholl): generate questions", by Claude Code with Sonnet 5.5):
- 684 questions (486 choice, 198 open) on 198 of 206 cards in 35 notes.
- `recholl validate .` → `questions=684 cards=206 todo=8 problems=0`. `recholl validate . --commit HEAD` → the same, exit 0, so the commit touched only `.recholl/`.
- The 8 cards left without questions are short (5–93 words): 2 are tiny tails of the two oversized Vocabulary tables.

**Who checked.** You delegated this check to Claude ("Make Owner check by yourself") and then accepted its result as the owner's check ("fix 1", 2026-12-06). You didn't read the rows yourself. Claude picked 30 questions at random (seed `20261206`): one from each of 24 notes, plus 6 more from those notes. Each was read against its card and the note, and every code answer was worked through. The sample has 25 choice and 5 open questions, fewer open than this section's guide of 10, because they were picked at random. The questions were also written by a Claude model, so this is not an independent check. Spot-checking a few rows yourself is still worthwhile.

| # | note › heading | question | verdict (ok / wrong / off-note) | comment |
|---|---|---|---|---|
| 1 | Словник, list comprehensions › Загальне | open: Чому list comprehension `[x for x in values if x > 10]` називають декларативним, а цикл з `append` — імпера… | ok | Asks why, not what; rubric matches the note's two definitions. |
| 2 | Performance and rewards › Reading › How to develop a rewarding culture | choice: On the fruit farms, what boosted productivity by 50 percent? | ok | Correct, but it tests recall of a number from the text. |
| 3 | Помилки та виключення › Загальне | choice: Чим виняток (exception) відрізняється від помилки (error) за визначеннями нотатки? | ok |  |
| 4 | Collaborating on a project › Reading › What is project collaboration and why is it important? | choice: Why is the "how" and "where" of teamwork constantly changing, according to the text? | ok | Correct; recall of the text. |
| 5 | CS201-Lecture2 › Дії зі змінними | choice: Що виведе код? [code] | ok |  |
| 6 | E-commerce › Vocabulary | choice: "A ___ sells goods directly to consumers." | ok |  |
| 7 | Системи контролю версій › Збій в роботі серверу | choice: Розробниця хоче додати нову функцію, не впливаючи на основну версію програми. Що для цього використовують? | ok |  |
| 8 | Making a presentation › Glossary › Visual aids | choice: Which type of visual is best for showing trends over time, e.g. monthly results? | ok | From the card's list of chart types: line graph = trends over time. |
| 9 | Type hints › 9. Короткі рекомендації та Best Practices | choice: Тип значення невідомий. Що нотатка радить частіше замість `Any`? | ok | Correct; recall of a recommendation. |
| 10 | Оператори › Оператори тотожності | choice: Що виведе код? [code] | ok | Applies `is` vs `==` to a new case. |
| 11 | Future forms. Work cultures › Reading › Tall and flat organisations › What is a Flat Organisational Structure? | choice: Why might managers in a flat organisation have little time for coaching? | ok | Asks for a cause (manager overload), not a definition. |
| 12 | Операційні Системи › Комп'ютер › Програмне забезпечення › Операційна система › Планувальник | choice: Яка мінімальна сутність, з якою працює планувальник? | ok |  |
| 13 | Бібліотеки › Базові форми імпорту | open: Чому з відносними імпортами легше помилитися, ніж з абсолютними? | ok |  |
| 14 | Основи компʼтерних мереж та інтернету › Internet | choice: На компʼютері працюють браузер і поштовий клієнт. Що дозволяє розділити мережевий трафік між ними? | ok | Applies the definition of a port to a new situation. |
| 15 | Файлові системи › Інтерфейс командрого рядку (Command-Line Interface (CLI)) › GUI vs CLI | choice: Змінна `myvar` має значення `hello variable`. Що виведе `echo "the value is $myvar"`? | ok | The note's `myvar = "hello variable"` wouldn't work in a real shell (spaces around `=`); the question avoids that by stating the value. |
| 16 | Функції › Passing by values and by reference | choice: After calling `process_list(lst)` that does `values.append(5)`, what is `lst` if it was `[1, 2, 3, 4]`? | ok | English question on an English-detected note (mostly code and English text); correct. |
| 17 | Модуль › (top) | choice: Given `example.py` with `pi = 3.14159`, what does this print? [code] | ok | The note's `cube()` returns `x ** 2` (an error in the note); the question doesn't use it. |
| 18 | Giving and receiving feedback › Reading › Giving and receiving positive feedback › Offer praise on its own, without always adding criticism | choice: Carol Dweck is mentioned in connection with… | ok | Correct; recall of who said what. |
| 19 | Present and Past tenses › Vocabulary | open: Explain how a shared repository and transparency can help break down silos in a company. | ok | Combines three vocabulary entries (silo, repository, transparency); all in the note. |
| 20 | If-else › Загальне | choice: Як правильно перевірити, що змінна не має значення (None)? | ok |  |
| 21 | A news organisation › Vocabulary | choice: Choose the best word: "Before the products leave the factory, the ___ team checks that every item meets the… | ok | Word in context, as the quality bar asks. |
| 22 | Керуючі конструкції › (top) | open: Які три питання про виконання програми вирішують керуючі конструкції (за метафорою «інструментів керма»)? | ok | Correct; rubric weights 0.25/0.25/0.5 are uneven for three equal parts. |
| 23 | Business strategy › Reading › PEST and SWOT Analysis › What is a SWOT analysis? | choice: How is SWOT different in focus from PEST, according to the texts? | ok | Correct per the note, but it also uses the PEST card while `card_ids` lists only the SWOT card, so a PEST edit won't mark it stale. |
| 24 | Архітектура компʼютера › Процесор (Central Processing Unit (CPU)) › Набори інструкцій | choice: Процесор не має інструкції множення, але має додавання. Як він може помножити числа? | ok | Applies decomposition to a new case. |
| 25 | Оператори › Арифметичні оператори | choice: Що виведе `print(7 // 2, 7 % 2)`? | ok | New numbers, not the note's example: 7 // 2 = 3, 7 % 2 = 1. |
| 26 | Функції › Загальне | choice: What does this print? [code] | ok | Prints `hi`, then `None`; matches the note's rule. |
| 27 | Бібліотеки › Базові форми імпорту | choice: Як викликати `sqrt` після `from math import sqrt as root`? | ok |  |
| 28 | Файлові системи › (top) | choice: Що з переліченого є метаданими файлу? | ok |  |
| 29 | Керуючі конструкції › (top) | choice: Коли виконується гілка `elif`? | ok |  |
| 30 | E-commerce › Vocabulary | open: Describe the path of a product from production to the customer using at least four words from the list (e.g… | ok |  |

Notes covered: 24 (need ≥ 20)

ok: 30 / 30 (need ≥ 27)

**What the check found besides the verdicts:**
- **Recall questions:** 4 of the 25 choice questions recall a fact from a text (rows 2, 4, 9 and 18). They are correct, but the quality bar prefers understanding. The ENG121 reading cards attract this most.
- **One question uses a second card** that isn't in its `card_ids` (row 23). Editing that card won't mark the question stale.
- **Possible errors in your notes**, seen while checking. Nothing was changed; this is for you:
  - `CS201-Programing_Basics/Модуль.md`: `cube(x)` returns `x ** 2`.
  - `CS201-Programing_Basics/Функції.md`: `def get_hypotenuse(x, y);` ends with `;`, and `x ^ 2` is XOR, not a power.
  - `CS101-Computer_Science/Файлові системи.md`: `myvar = "hello variable"` needs no spaces around `=` in a shell.
  - `CS201-Programing_Basics/Функції.md`: a function without `return` returns `None` (whose type is `NoneType`), not `NoneType`.
  No sampled question used these errors, but other questions on those cards might. M7 (error checking) is where this gets handled.

## 6. Not done / known risks
- The trial run used Sonnet 5.5 on the 3 fixture notes. Your vault (206 cards) will give
  about 780 questions, which is a long agent run; you can name notes to do it in parts.
- The skill's quality depends on the model you run it with; the 30-question check is the
  measure.
- `validate` doesn't check JSON formatting (indent, key order): the format is the data, not the
  layout.

## 7. Reviewer findings
| Finding | Handled |
|---|---|
| Docker build broke: the wheel needs `skill/`, which the Dockerfile didn't copy | fixed: `COPY skill ./skill`; `docker build` passes locally and the packaged skill is found in the image; CI `docker-build` on the PR |
| Owner steps lacked a commit after `init`, so the skill's clean-state check would stop | fixed: `init` prints the commit command; added to §1 and "Owner check" |
| Skill step 9 could commit the owner's staged files | fixed: step 2 requires nothing staged, the commit uses `-- .recholl`, and a failed `--commit` check means stop and tell you |
| `init` could half-install when a folder sat where a file goes | fixed: checked before the first write (`test_wrong_kind_in_the_way_is_refused_before_any_write`) |
| The sheet is in `m2b.md`, but `docs/design.md` §M2b says `m2.md` | answered: your call; I didn't change `design.md` |
| Wheel test skipped when offline | fixed: builds online now, so CI runs it |
| Nit: `--force` writes into a hard-linked file | answered: accepted; very unlikely |
