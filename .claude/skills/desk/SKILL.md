---
name: desk
description: Keep desk.md, the owner's one page with decisions to make, things to do, changes and how the project works, explained in levels. Use when you need a decision or an action from the owner, when a PR or a plan is ready, when the owner says "готово", "глибше <n>" or "/desk", or when they say they don't understand something or ask what to do next.
---

# desk.md: the owner's desk

`desk.md` is in the project root, git-ignored, and edited by the owner in Neovim or Obsidian. The owner reads this file instead of long chat replies. It is written in **Ukrainian**; code, commits and `docs/` stay in English.

It holds only what matters now. History is in `docs/`.

## Format
Keep these headings and this order. If a section is empty, write `—`.

```markdown
# Стіл: <проєкт>
<дата> · <де ми зараз, одним рядком>

## Вирішити
### 1. <Питання простими словами?>
<Проблема: 1–2 речення. Що буде для мене, якщо обрати не те.>
- [ ] 1. <варіант>: <що він змінює для мене> (раджу: <чому>)
- [ ] 2. <варіант>: <що він змінює для мене>
- [ ] Своє:

Змінити потім: <дешево / дорого, чому> · Без відповіді: <що стоїть, а що йде далі>

### 2. <Питання, де немає готових варіантів?>
<Проблема і що саме мені треба написати.>

Моя відповідь:

## Зробити тобі
- [ ] 3. <дія>: `<команда>` або куди натиснути. Має вийти: <що я побачу>

## Що змінилося
- 4. **<що я тепер можу>.** <Як це працює, одне речення.> → <літера з мапи> (#<PR>)

## Варто знати
- 5. <ризик або обмеження і чим воно мені загрожує>

## Як усе працює
- А. **<частина>**: <що робить і кому передає результат>
```

- **Numbers** run through the whole file, so "глибше 4" is never ambiguous. An item keeps its number until it is removed.
- **Decisions:** 2–4 options, with the recommended one first. Ask only what is expensive to undo or a matter of taste. The rest you decide and log in `docs/decisions.md`.
- **"Як усе працює"** describes the whole project in at most 7 lines. Update it when a PR changes the picture. It is the owner's map: any letter can be opened deeper, and every change points to the letter of the part it touches.
- **Limits:** a change or a risk takes at most 2 lines, with at most 5 items in each of those sections. Keep the most important; the rest is in the milestone report.

## Levels
Each level answers a different question; it is not the same text made longer. The owner can stop at any level, so each must make sense without the next one.

| Level | Question it answers | Where |
|---|---|---|
| 1 | What does it give me? No technical words | `desk.md`, always |
| 2 | How does it work? The steps and who passes what to whom | `desk.md`, always, one sentence |
| 3 | What is it made of and what can break? Parts, commands, settings | only when asked |
| 4 | Where is it in the code? Files, with `file:line` | only when asked |

- **Before saving, reread the text as someone who has never seen the code.** Explain every name and technical word where it first appears, including ones that feel obvious: not "агент" but "твій агент (Claude Code на твоєму комп'ютері)".
- "Глибше 4", or a `?` the owner writes under an item, means **one** level down for **that** item only. Read the code before explaining. Write the answer under the item as `> **Рівень 3.** …`, at most about 10 lines, and end it with what can be opened next.
- If the owner still doesn't understand at the same level, don't repeat the text: use an example with real data from the project.

## When the owner says "готово"
1. Read `desk.md` again.
2. A ticked option or written text is the answer. With no tick, or with two, the question is still open: don't guess, and say which one.
3. Answer every `?` the owner left.
4. Log each decision in `docs/decisions.md` as the owner's, then remove it from the desk. Remove finished actions too.
5. Continue the work that was waiting.

## Rules for writing
- **Read the file right before every change** and edit only the lines you need. The owner may have it open. Never remove or reword their ticks, text or unanswered questions.
- Update the desk when a plan is ready, a decision or an action is needed, or a PR is ready. Not after every message.
- Remove items from "Що змінилося" when the owner starts the next milestone.
- After updating it, the chat reply is at most 3 lines: what is waiting and whether work has stopped. For example: "Оновив desk.md: 1 рішення, 1 дія. Робота стоїть до відповіді на 1."
- If you can't write files (plan mode), put the same "Вирішити" block in the plan or the chat.
- Never put secrets in it.
