# -*- coding: utf-8 -*-
"""handlers/testing.py — проведение трёх методик с inline-кнопками.
Текстовый ввод сохранён как альтернативный режим (одиночный и пакетный).
"""
import math

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import (CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove)

import database as db
from config import DB_PATH
from logic.scoring import score_cdi, score_cmas, score_phillips
from questions.cdi import CDI_INSTRUCTION, CDI_QUESTIONS
from questions.cmas import CMAS_INSTRUCTION, CMAS_QUESTIONS
from questions.phillips import PHILLIPS_INSTRUCTION, PHILLIPS_QUESTIONS
from states import DiagnosticStates

router = Router(name="testing")

MENU = ReplyKeyboardMarkup(
    keyboard=[[KeyboardButton(text="/cmas"), KeyboardButton(text="/phillips"), KeyboardButton(text="/cdi")],
              [KeyboardButton(text="/report"), KeyboardButton(text="/intro")]],
    resize_keyboard=True)

TESTS = {
    "cmas": {"title": "CMAS — тревожность как черта", "state": DiagnosticStates.cmas_answers,
             "total": 53, "instruction": CMAS_INSTRUCTION,
             "questions": CMAS_QUESTIONS, "type": "yesno"},
    "phillips": {"title": "Филлипс — школьная тревожность", "state": DiagnosticStates.phillips_answers,
                 "total": 58, "instruction": PHILLIPS_INSTRUCTION,
                 "questions": PHILLIPS_QUESTIONS, "type": "yesno"},
    "cdi": {"title": "CDI — настроение и апатия", "state": DiagnosticStates.cdi_answers,
            "total": 27, "instruction": CDI_INSTRUCTION,
            "questions": CDI_QUESTIONS, "type": "triad"},
}

SCORERS = {"cdi": score_cdi, "cmas": score_cmas, "phillips": score_phillips}

YES_CMAS = {"в", "v", "1", "+", "да", "верно", "y", "t"}
NO_CMAS = {"н", "n", "0", "-", "−", "нет", "неверно", "f"}
YES_PH = {"+", "1", "д", "да", "в", "верно", "y", "t"}
NO_PH = {"-", "−", "0", "н", "нет", "n", "f"}

STATE_KEYS = (DiagnosticStates.cmas_answers, DiagnosticStates.phillips_answers, DiagnosticStates.cdi_answers)

NAV = "Команды: /repeat — повторить вопрос, /back — вернуться назад, /cancel — прервать тест."


def _estimate_time(remaining, test_type):
    """Примерное оставшееся время в минутах."""
    seconds = remaining * (15 if test_type == "triad" else 6)
    return max(1, math.ceil(seconds / 60))


def _keyboard(test_key, index):
    t = TESTS[test_key]
    if t["type"] == "triad":
        rows = [[InlineKeyboardButton(text="1", callback_data=f"ans:{test_key}:{index}:1"),
                 InlineKeyboardButton(text="2", callback_data=f"ans:{test_key}:{index}:2"),
                 InlineKeyboardButton(text="3", callback_data=f"ans:{test_key}:{index}:3")]]
    else:
        rows = [[InlineKeyboardButton(text="✓ Верно", callback_data=f"ans:{test_key}:{index}:1"),
                 InlineKeyboardButton(text="✗ Неверно", callback_data=f"ans:{test_key}:{index}:0")]]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _parse_batch(text, test_key):
    """Разбор текстового ответа: одиночного или пакетного. Возвращает список 0/1 (или 1/2/3)."""
    t = TESTS[test_key]
    raw = text.strip().lower().replace(",", " ")
    if t["type"] == "triad":
        compact = raw.replace(" ", "")
        if compact and all(ch in "123" for ch in compact):
            return [int(ch) for ch in compact]
        return [int(p) for p in raw.split() if p in ("1", "2", "3")]
    yes, no = (YES_CMAS, NO_CMAS) if test_key == "cmas" else (YES_PH, NO_PH)
    parts = raw.split()
    if len(parts) > 1:
        return [1 if p in yes else 0 for p in parts if p in yes or p in no]
    compact = raw.replace(" ", "")
    if compact and all(ch in "вн10+-−" for ch in compact):
        return [1 if ch in "в1+" else 0 for ch in compact]
    if compact in yes:
        return [1]
    if compact in no:
        return [0]
    return []


def _human_score(score):
    """Красивый текст для предварительного результата."""
    if isinstance(score, dict):
        raw = score.get("raw")
        level = score.get("level") or score.get("total_level")
        parts = []
        if raw is not None:
            parts.append(f"сырой балл: {raw}")
        if level:
            parts.append(f"уровень: {level}")
        return ", ".join(parts) if parts else "результат готов"
    return str(score)


async def _send_question(message, state, index):
    data = await state.get_data()
    key = data["test"]
    t = TESTS[key]
    total = t["total"]
    remaining = total - index
    est = _estimate_time(remaining, t["type"])
    text = (f"Вопрос {index + 1} из {total}\n\n"
            f"{t['questions'][index]}\n\n"
            f"⏱ Осталось примерно {est} мин.\n{NAV}")
    await message.answer(text, reply_markup=_keyboard(key, index))


async def _start(message, state, test_key):
    t = TESTS[test_key]
    await state.set_state(t["state"])
    await state.update_data(test=test_key, index=0, answers=[])
    await message.answer(t["title"])
    await message.answer(t["instruction"])
    await _send_question(message, state, 0)


async def _record(message, state, value):
    data = await state.get_data()
    key = data["test"]
    answers = data.get("answers", [])
    index = data.get("index", 0)
    total = TESTS[key]["total"]
    answers.append(value)
    new_index = index + 1
    await state.update_data(answers=answers, index=new_index)
    if new_index >= total:
        await _finish(message, state, key, answers)
    else:
        await _send_question(message, state, new_index)


async def _finish(message, state, test_key, answers):
    await state.clear()
    try:
        score = SCORERS[test_key](answers)
    except Exception as e:
        await message.answer("⚠️ Тест пройден, но балл посчитать не удалось "
                             f"({type(e).__name__}: {e}). Пришли этот текст разработчику.",
                             reply_markup=MENU)
        return
    try:
        conn = db.connect(DB_PATH)
        try:
            conn.executescript(db.SCHEMA)  # на всякий случай: таблицы обязаны существовать
            participant_id = db.add_participant(conn, code=str(message.from_user.id))
            session_id = db.create_session(conn, participant_id)
            db.save_result(conn, session_id, test_key, score)
        finally:
            conn.close()
        tail = "\n\n💾 Результат сохранён.\nПодробный отчёт: /report"
    except Exception as e:
        tail = (f"\n\n⚠️ Балл посчитан, но сохранить в базу не удалось "
                f"({type(e).__name__}: {e}). Пришли этот текст разработчику.")
    await message.answer(f"✅ Тест завершён, спасибо за ответы!\n\n{_human_score(score)}" + tail,
                         reply_markup=MENU)


@router.callback_query(F.data.startswith("ans:"))
async def on_answer(callback: CallbackQuery, state: FSMContext):
    if callback.message is None:
        await callback.answer()
        return
    _, test_key, idx_str, val_str = callback.data.split(":")
    data = await state.get_data()
    if data.get("test") != test_key:
        await callback.answer("Тест не активен. Начните заново командой.", show_alert=True)
        return
    idx, val = int(idx_str), int(val_str)
    current = data.get("index", 0)
    if idx < current:
        await callback.answer("Этот вопрос уже пройден", show_alert=True)
        return
    if idx > current:
        await callback.answer("Сначала ответьте на текущий вопрос", show_alert=True)
        return
    await callback.answer()
    await _record(callback.message, state, val)


@router.message(Command("cmas"))
async def cmd_cmas(message: Message, state: FSMContext):
    await _start(message, state, "cmas")


@router.message(Command("phillips"))
async def cmd_phillips(message: Message, state: FSMContext):
    await _start(message, state, "phillips")


@router.message(Command("cdi"))
async def cmd_cdi(message: Message, state: FSMContext):
    await _start(message, state, "cdi")


@router.message(Command("repeat"), StateFilter(*STATE_KEYS))
async def cmd_repeat(message: Message, state: FSMContext):
    data = await state.get_data()
    await _send_question(message, state, data.get("index", 0))


@router.message(Command("back"), StateFilter(*STATE_KEYS))
async def cmd_back(message: Message, state: FSMContext):
    data = await state.get_data()
    index = data.get("index", 0)
    if index == 0:
        await message.answer("Вы и так на первом вопросе.")
        await _send_question(message, state, 0)
        return
    answers = data.get("answers", [])
    if answers:
        answers.pop()
    await state.update_data(index=index - 1, answers=answers)
    await message.answer("Возвращаюсь на один вопрос назад.")
    await _send_question(message, state, index - 1)


@router.message(Command("cancel"), StateFilter(*STATE_KEYS))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Тест прерван. Ответы не сохранены. Можете начать заново в любой момент.",
                         reply_markup=MENU)


@router.message(StateFilter(*STATE_KEYS), F.text)
async def on_text(message: Message, state: FSMContext):
    data = await state.get_data()
    key = data.get("test")
    if key is None:
        await state.clear()
        await message.answer("Тест не активен. Выберите тест в меню.", reply_markup=MENU)
        return
    values = _parse_batch(message.text, key)
    if not values:
        t = TESTS[key]
        if t["type"] == "triad":
            hint = "Пришлите цифру 1, 2 или 3 (можно несколько слитно: 123)."
        else:
            hint = "Пришлите «в» (верно) или «н» (неверно), можно слитно: внвнвн. Принимаются также да/нет и 1/0."
        await message.answer(f"Не поняла ответ.\n{hint}\n{NAV}")
        return
    current = data.get("index", 0)
    total = TESTS[key]["total"]
    values = values[:total - current]
    answers = data.get("answers", [])
    answers.extend(values)
    new_index = current + len(values)
    await state.update_data(answers=answers, index=new_index)
    if new_index >= total:
        await _finish(message, state, key, answers)
    else:
        await _send_question(message, state, new_index)
