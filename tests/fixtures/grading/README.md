# Grading sample: 10 open answers

Fill your grade (0, 0.5 or 1) for each answer in `owner-grades.json`: replace `null` with the number. Judge the *answer*, using the rubric as the guide. Do not look at the AI's grade first.

Grade 1 = the answer meets the rubric; 0.5 = it meets part; 0 = it does not (or says something wrong).

## 1. `vcs-decentralized` (uk)
*Source: CS101-Computer_Science/Системи контролю версій.md › Збій в роботі серверу*

**Question:** Чому Git називають децентралізованою системою контролю версій і що це дає, якщо центральний сервер зламався?

**Reference:** У Git кожен користувач має повну копію репозиторію з усією історією, а не лише останню версію файлів. Тому якщо центральний сервер зламався, історію можна відновити з будь-якої локальної копії.

**Rubric:**
- 0.5: Кожен учасник має повну копію репозиторію з усією історією.
- 0.5: Наслідок: історію можна відновити з будь-якої локальної копії. Не знімати бал за відсутність термінів, якщо суть передана.

**Answer to grade:** Тому що в кожного розробника на комп'ютері є повна копія репозиторію з усією історією, а не тільки останні файли. Якщо сервер впаде, можна взяти будь-яку локальну копію і відновити з неї все.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 2. `list-slice` (uk)
*Source: CS201-Programing_Basics/Списки.md › Зрізи та індекси*

**Question:** Поясніть, які елементи потрапляють у зріз `lst[start:stop]`, і що поверне `lst[2:5]` для списку `lst = [0, 1, 2, 3, 4, 5, 6]`.

**Reference:** У зріз потрапляють елементи від індексу start (включно) до stop (не включно). Тому `lst[2:5]` поверне `[2, 3, 4]`.

**Rubric:**
- 0.5: Початковий індекс включається, кінцевий — ні.
- 0.5: Правильний результат: [2, 3, 4].

**Answer to grade:** Беруться елементи від start до stop. lst[2:5] поверне [2, 3, 4].

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 3. `list-shallow-copy` (uk)
*Source: CS201-Programing_Basics/Списки.md › Копіювання*

**Question:** Для `a = [1, [2, 3]]` виконали `b = a[:]`, а потім `b[1].append(4)`. Що тепер буде в `a` і чому?

**Reference:** `a` стане `[1, [2, 3, 4]]`. Зріз `a[:]` робить поверхневу (shallow) копію: копіюється лише верхній рівень, а вкладений список спільний для `a` і `b`.

**Rubric:**
- 0.5: Правильний результат: a == [1, [2, 3, 4]].
- 0.5: Пояснення: поверхнева копія, внутрішній список спільний.

**Answer to grade:** a залишиться [1, [2, 3]], бо b — це окрема копія списку, тому зміна b не торкається a.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 4. `list-sort-vs-sorted` (uk)
*Source: CS201-Programing_Basics/Списки.md › Реверс та сортування*

**Question:** Чим відрізняються `lst.sort()` і `sorted(lst)`? Коли який варто використати?

**Reference:** `lst.sort()` сортує сам список на місці і повертає `None`. `sorted(lst)` повертає новий відсортований список і не змінює початковий. Якщо оригінал потрібен незмінним, беруть `sorted`.

**Rubric:**
- 0.5: sort() змінює список на місці і повертає None.
- 0.5: sorted() повертає новий список, а початковий не чіпає.

**Answer to grade:** sort() відсортує сам список, а sorted() створює новий відсортований. Якщо треба зберегти старий порядок, то краще sorted.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 5. `eng-stakeholder` (en)
*Source: ENG121-English_for_Professional/Present and Past tenses.md › Vocabulary*

**Question:** What is a stakeholder? Name two stakeholders of a software project and explain why each of them is one.

**Reference:** A stakeholder is a person, group or organisation that is affected by or has an interest in a project or decision. For example, the customers who will use the software (they are affected by it) and the company's management (they pay for it and care about its result).

**Rubric:**
- 0.4: Definition: someone affected by or interested in the project.
- 0.6: Two fitting stakeholders, each with a reason linked to the definition.

**Answer to grade:** A stakeholder is anyone who is affected by a project or has an interest in how it ends. In a software project the users are stakeholders because they will use the product, and the client is one because they pay for it and want it to succeed.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 6. `list-append-extend` (uk)
*Source: CS201-Programing_Basics/Списки.md › Додавання та вставка*

**Question:** Чим відрізняються `append` і `extend`? Який вигляд матиме `lst`, якщо для `lst = [1, 2]` виконати `lst.append([3, 4])`?

**Reference:** `append` додає свій аргумент як один елемент, тому `lst` стане `[1, 2, [3, 4]]`. `extend` розгортає послідовність і додає кожен її елемент окремо: `lst.extend([3, 4])` дало б `[1, 2, 3, 4]`.

**Rubric:**
- 0.5: append додає аргумент як один елемент (результат [1, 2, [3, 4]]).
- 0.5: extend додає елементи послідовності по одному.

**Answer to grade:** append додає те, що ми передали, як один елемент, тому в lst буде [1, 2, [3, 4]]. А extend додає кожен елемент окремо, тоді вийшло б [1, 2, 3, 4].

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 7. `vcs-branches` (uk)
*Source: CS101-Computer_Science/Системи контролю версій.md › Паралельна розробка*

**Question:** Навіщо в системі контролю версій створюють гілки під час розробки нового функціоналу?

**Reference:** Гілка — окрема ізольована лінія розробки: зміни нового функціоналу не впливають на основну версію програми. Коли функціонал готовий, гілку можна злити в основну.

**Rubric:**
- 0.5: Гілка ізолює зміни, тож вони не впливають на основну версію.
- 0.5: Пізніше гілку можна злити (merge) в основну програму.

**Answer to grade:** Гілки потрібні, щоб зберігати резервні копії проєкту на випадок, якщо сервер зламається.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 8. `vcs-snapshot-vs-diff` (uk)
*Source: CS101-Computer_Science/Системи контролю версій.md › Загальне*

**Question:** Чим відрізняється VCS на снапшотах від VCS на дифах? До якого типу належить Git і чому в ньому швидко переключатися між версіями?

**Reference:** VCS на дифах зберігає зміни між версіями (дельти), а VCS на снапшотах — знімок усього дерева файлів у кожному коміті (незмінені файли — посиланням). Git належить до снапшотів, тому стан кожної версії зберігається напряму і його не треба відновлювати застосуванням ланцюга дифів.

**Rubric:**
- 0.4: Диф-VCS зберігає зміни між версіями, снапшот-VCS — повний знімок проєкту.
- 0.2: Git — на снапшотах.
- 0.4: Швидке переключення: стан зберігається напряму, не треба застосовувати ланцюг дифів.

**Answer to grade:** VCS на дифах зберігає тільки зміни між версіями, а на снапшотах — повний знімок проєкту в кожному коміті. Git працює на снапшотах.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 9. `eng-asynchronous` (en)
*Source: ENG121-English_for_Professional/Present and Past tenses.md › Vocabulary*

**Question:** What does asynchronous mean when we talk about teamwork? Give one example of asynchronous communication at work.

**Reference:** Asynchronous means that things happen at different times, so people do not have to communicate or work at the same time. An example is an email or a message in a team chat that the colleague answers later.

**Rubric:**
- 0.5: Definition: happening at different times, not requiring people to be online together.
- 0.5: A fitting example (email, recorded video, message answered later).

**Answer to grade:** Asynchronous means something that happens automatically in the background without the user doing anything. For example, a program that updates itself.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`

## 10. `eng-silo` (en)
*Source: ENG121-English_for_Professional/Present and Past tenses.md › Vocabulary*

**Question:** Explain what a silo is in a company and name one word from the vocabulary that describes the opposite practice.

**Reference:** A silo is a situation in which a department, team or group keeps information separate and does not share it with others. The opposite practice is transparency: being open about information, decisions and processes.

**Rubric:**
- 0.5: A silo: a team keeps information to itself and does not share it.
- 0.5: The opposite: transparency (openness about information).

**Answer to grade:** A silo is when a team works alone and keeps its data separate from other teams, so teams often repeat each other's work.

**Your grade (0 / 0.5 / 1):** in `owner-grades.json`
