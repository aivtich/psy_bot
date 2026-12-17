# -*- coding: utf-8 -*-
"""handlers/intro.py — анкета участника (этап 1) и открытие замера."""
import re
from contextlib import closing

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, ReplyKeyboardRemove

import database as db
from config import DB_PATH
from handlers.testing import MENU
from questions.cmas import age_to_group
from states import DiagnosticStates

router = Router(name="intro")

STEPS = ("code", "age", "sex", "grade", "request")
PROMPTS = {
    "code": "1/5. Код участника (без ФИО), например 5A-01:",
    "age": "2/5. Возраст, полных лет (7–17):",
    "sex": "3/5. Пол: ж или м:",
    "grade": "4/5. Класс (например 5А). Если не нужно — поставьте «-»:",
    "request": "5/5. Запрос: что беспокоит, кратко. Если нет — «-»:",
}
SEX_WORDS = {"ж": "ж", "ж.": "ж", "жен": "ж", "д": "ж", "девочка": "ж", "девочки": "ж", "f": "ж",
             "м": "м", "м.": "м", "муж": "м", "мальчик": "м", "мальчики": "м", "m": "м"}


@router.message(Command("intro"))
async def cmd_intro(message: Message, state: FSMContext):
    await state.clear()
    await state.set_state(DiagnosticStates.waiting_intro)
    await state.update_data(step="code", intro={})
    await message.answer(
        "Анкета участника. Данные обезличены: пишем код, а не ФИО.\n"
        "Каждый вызов /intro — новый замер. Для динамики используйте тот же код участника.\n\n"
        + PROMPTS["code"], reply_markup=ReplyKeyboardRemove())


@router.message(DiagnosticStates.waiting_intro, F.text, ~F.text.startswith("/"))
async def on_intro(message: Message, state: FSMContext):
    data = await state.get_data()
    step = data.get("step", "code")
    intro = dict(data.get("intro") or {})
    text = (message.text or "").strip()

    if step == "code":
        if not re.fullmatch(r"[A-Za-zА-Яа-яЁё0-9\-]{2,24}", text):
            await message.answer("Код: 2–24 символа, буквы/цифры/дефис, без пробелов. Пример: 5A-01")
            return
        intro["code"] = text
    elif step == "age":
        if not text.isdigit() or not 7 <= int(text) <= 17:
            await message.answer("Возраст — число от 7 до 17. Например: 11")
            return
        intro["age"] = int(text)
    elif step == "sex":
        s = SEX_WORDS.get(text.lower())
        if not s:
            await message.answer("Пол: «ж» или «м».")
            return
        intro["sex"] = s
    elif step == "grade":
        intro["grade"] = "" if text == "-" else text[:16]
    else:
        intro["request"] = "" if text == "-" else text[:300]

    idx = STEPS.index(step) + 1
    if idx < len(STEPS):
        await state.update_data(intro=intro, step=STEPS[idx])
        await message.answer(PROMPTS[STEPS[idx]])
        return

    age = intro["age"]
    group = age_to_group(age)
    with closing(db.connect(DB_PATH)) as conn:
        pid = db.add_participant(conn, intro["code"], age, intro["sex"],
                                 intro.get("grade", ""), intro.get("request", ""))
        sid = db.create_session(conn, pid)

    await state.update_data(participant_id=pid, session_id=sid, code=intro["code"],
                            age=age, sex=intro["sex"], age_group=group,
                            grade=intro.get("grade", ""), request=intro.get("request", ""),
                            results={}, answers={}, pos=1)
    await state.set_state(DiagnosticStates.choosing_tests)

    warn = ""
    if age > 12:
        warn = ("\n⚠️ Возраст выше 12: нормы CMAS берём по группе 12 лет — ориентировочно, "
                "отметьте это в заключении.")
    await message.answer(
        f"Участник {intro['code']} записан, замер #{sid} открыт.\n"
        f"Возраст {age} (группа {group}), пол {intro['sex']}.{warn}\n\n"
        "Выберите методику. Рекомендуемый порядок: CMAS → Филлипс → CDI.",
        reply_markup=MENU)