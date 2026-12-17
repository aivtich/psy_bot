# -*- coding: utf-8 -*-
"""handlers/start.py — приветствие + проверка кода + подсказка про /trial."""
from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

import access

router = Router(name="start")

GREETING = (
    "Здравствуйте!\n\n"
    "Я — ассистент для работы с психодиагностическим комплексом "
    "«тревожность — настроение — апатия» у младших подростков.\n\n"
    "Важно: я — инструмент, итоговое заключение всегда за вами.\n\n"
    "Если у вас ещё нет кода — запросите бесплатный пробный период "
    "на 7 дней командой /trial (один раз).\n\n"
    "Или введите код доступа (например, PSY-XXXXXX)."
)


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    with access._conn() as conn:
        info = access.access_info(conn, message.from_user.id)

    if not info["allowed"]:
        if state is not None:
            await state.clear()
        await message.answer(GREETING)
        return

    until = "бессрочно" if info["unlimited"] else f"{info['until']} включительно"
    await message.answer(
        f"Доступ активен: {until}.\n\n"
        "Начните с анкеты: /intro\n"
        "Затем тесты: /cmas, /phillips, /cdi — и отчёт: /report."
    )


@router.message(F.text, lambda m: access.looks_like_code(m.text))
async def on_code(message: Message, state: FSMContext):
    with access._conn() as conn:
        ok, msg, admin_note = access.activate(conn, message.text, message.from_user.id)

    await message.answer(msg)
    if ok:
        await message.answer("Теперь начните с анкеты: /intro")
        if admin_note:
            await access.notify_admin(message.bot, admin_note)