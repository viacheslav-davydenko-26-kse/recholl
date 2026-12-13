"""Interface texts in Ukrainian and English. Every key is in both (tests/test_i18n.py)."""

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "welcome": "Hi! I send you a few cards from your notes every day. Three questions first.",
        "ask_time": "What time should the cards arrive? Tap one or type it as HH:MM.",
        "ask_timezone": "Which time zone? Tap one or type its name, like Europe/Kyiv.",
        "ask_language": "Which language should I speak?",
        "ask_cards": "How many cards a day?",
        "ask_questions": "How many quiz questions a day? Tap one or type a number from 0 to 50.",
        "bad_time": "I need a time like 09:00.",
        "bad_timezone": "I don't know that time zone. Use a name like Europe/Kyiv.",
        "bad_language": "Please pick a language with the buttons.",
        "bad_cards": "Pick 1, 2 or 3.",
        "bad_questions": "I need a number from 0 to 50.",
        "setup_done": "All set.",
        "saved": "Saved.",
        "summary": "Time: {time}\nTime zone: {timezone}\nCards a day: {cards}\n"
        "Questions a day: {questions}\nLanguage: {language}",
        "not_set": "not set",
        "language_name": "English",
        "change": "What would you like to change?",
        "button_time": "Time",
        "button_timezone": "Time zone",
        "button_language": "Language",
        "button_cards": "Cards",
        "button_questions": "Questions",
        "help": "/start: set up the daily cards\n/settings: see or change settings",
        "start_again": "That setup has expired. Send /start again.",
        "read_button": "Read it ✓",
        "no_cards": "No new cards to read today.",
        "read_done": "Marked as read.",
        "read_already": "This day is already counted.",
        "read_unknown": "I have no record of that day.",
    },
    "uk": {
        "welcome": "Привіт! Щодня я надсилаю кілька карток із твоїх нотаток. Спершу три питання.",
        "ask_time": "О котрій надсилати картки? Натисни кнопку або напиши час як ГГ:ХХ.",
        "ask_timezone": "Який часовий пояс? Натисни кнопку або напиши назву, як-от Europe/Kyiv.",
        "ask_language": "Якою мовою мені писати?",
        "ask_cards": "Скільки карток на день?",
        "ask_questions": "Скільки питань у тесті на день? "
        "Натисни кнопку або напиши число від 0 до 50.",
        "bad_time": "Потрібен час на зразок 09:00.",
        "bad_timezone": "Не знаю такого часового поясу. Напиши назву, як-от Europe/Kyiv.",
        "bad_language": "Обери мову кнопкою.",
        "bad_cards": "Обери 1, 2 або 3.",
        "bad_questions": "Потрібне число від 0 до 50.",
        "setup_done": "Готово.",
        "saved": "Збережено.",
        "summary": "Час: {time}\nЧасовий пояс: {timezone}\nКарток на день: {cards}\n"
        "Питань на день: {questions}\nМова: {language}",
        "not_set": "не задано",
        "language_name": "Українська",
        "change": "Що змінити?",
        "button_time": "Час",
        "button_timezone": "Часовий пояс",
        "button_language": "Мова",
        "button_cards": "Картки",
        "button_questions": "Питання",
        "help": "/start: налаштувати щоденні картки\n"
        "/settings: переглянути або змінити налаштування",
        "start_again": "Це налаштування вже неактуальне. Надішли /start ще раз.",
        "read_button": "Прочитано ✓",
        "no_cards": "Сьогодні нових карток для читання немає.",
        "read_done": "Позначено як прочитане.",
        "read_already": "Цей день уже враховано.",
        "read_unknown": "У мене немає запису про цей день.",
    },
}


def t(lang: str, key: str, **values: object) -> str:
    return MESSAGES[lang][key].format(**values)
