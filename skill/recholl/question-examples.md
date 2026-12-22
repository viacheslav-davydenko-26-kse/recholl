# Recholl: example questions

## From `CS201-Programing_Basics/Списки.md` and `CS101-Computer_Science/Системи контролю версій.md`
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
