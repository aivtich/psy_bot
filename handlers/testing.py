# -*- coding: utf-8 -*-
"""handlers/testing.py — проведение трёх методик блоками вопросов."""
from contextlib import closing

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import KeyboardButton, Message, ReplyKeyboardMarkup, ReplyKeyboardRemove

import database as db
from config import CHUNK, DB_PATH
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
             "total": 53, "block": 10, "instruction": CMAS_INSTRUCTION},
    "phillips": {"title": "Филлипс — школьная тревожность", "state": DiagnosticStates.phillips_answers,
                 "total": 58, "block": 10, "instruction": PHILLIPS_INSTRUCTION},
    "cdi": {"title": "CDI — настроение и апатия", "state": DiagnosticStates.cdi_answers,
            "total": 27, "block": 5, "instruction": CDI_INSTRUCTION},
}

YES_CMAS = {"в", "v", "1", "+", "да", "верно", "y", "t"}
NO_CMAS = {"н", "n", "0", "-", "−", "нет", "неверно", "f"}
YES_PH = {"+", "1", "д", "да", "в", "верно", "y", "t"}
NO_PH = {"-", "−", "0", "н", "нет", "n", "f"}

NAV = "Команды: /repeat — повторить блок, /back — вернуться назад, /cancel — прервать тест."


def _hint(test, count):
    if test == "cmas":
        return (f"Пришлите {count} ответов: «в» — верно, «н» — неверно. "
                f"Можно слитно (внввн…) или через пробел. Принимаются также 1/0 и +/−.\n{NAV}")
    if test == "phillips":
        return (f"Пришлите {count} ответов: «+» — да, «−» — нет. "
                f"Можно слитно (+--+-…) или через пробел. Принимаются также 1/0 и д/н.\n{NAV}")
    return f"Пришлите {count} цифр 1–3 (можно слитно: 12312).\n{NAV}"


def _block_text(test, pos, count):
    cfg = TESTS[test]
    lines = [f"{cfg['title']}", f"Вопросы {pos}–{pos + count - 1} из {cfg['total']}", ""]
    for i in range(pos, pos + count):
        if test == "cdi":
            lines.append(f"{i}.")
            for k, variant in enumerate(CDI_QUESTIONS[i], start=1):
                lines.append(f"   {k}) {variant}")
            lines.append("")
        else:
            src = CMAS_QUESTIONS if test == "cmas" else PHILLIPS_QUESTIONS
            lines.append(f"{i}. {src[i - 1]}")
    lines.append("")
    lines.append(_hint(test, count))
    return "\n".join(lines)


def _parse_answers(test, text, count):
    """Возвращает (список значений, None) либо (None, текст ошибки)."""
    raw = (text or "").strip().lower().replace(",", " ").replace(";", " ")
    tokens = raw.split()
    if len(tokens) != count:
        compact = "".join(tokens)
        if len(compact) == count:
            tokens = list(compact)
        else:
            got = len(tokens) if len(tokens) > 1 else len(compact)
            return None, f"Нужно ровно {count} ответов, получено {got}."
    out = []
    for t in tokens:
        if test == "cdi":
            if t not in ("1", "2", "3"):
                return None, f"«{t}» — не 1, не 2 и не 3."
            out.append(int(t))
        else:
            yes, no = (YES_CMAS, NO_CMAS) if test == "cmas" else (YES_PH, NO_PH)
            if t in yes:
                out.append(True)
            elif t in no:
                out.append(False)
            else:
                return None, f"Не понял ответ «{t}»."
    return out, None


async def _send_block(message, test, pos):
    cfg = TESTS[test]
    count = min(cfg["block"], cfg["total"] - pos + 1)
    text = _block_text(test, pos, count)
    for i in range(0, len(text), CHUNK):
        await message.answer(text[i:i + CHUNK])


async def _start(test, message, state):
    data = await state.get_data()
    if not data.get("session_id"):
        await message.answer("Сначала заполните анкету участника: /intro")
        return
    cfg = TESTS[test]
    await state.update_data(current_test=test, answers={}, pos=1)
    await state.set_state(cfg["state"])
    await message.answer(f"{cfg['title']}\n\n{cfg['instruction']}", reply_markup=ReplyKeyboardRemove())
    await _send_block(message, test, 1)


def _summary(test, res):
    st = res.get("status")
    if st != "ok":
        if st == "invalid":
            return (f"⚠️ Результат недостоверен: {res.get('reason', '')} "
                    f"(SD = {res.get('sd_score')}). Повторите методику в другой день.")
        if st == "questionable":
            return "⚠️ Все ответы одинаковы — результат сомнителен. Проверьте наблюдением и беседой."
        return f"⚠️ Протокол не обработан: {st}."
    if test == "cmas":
        txt = (f"CMAS готов: сырой балл {res['raw']}/42 → стэн {res['wall']} "
               f"({res['age_group']}, {res['sex']}).\nУровень: {res['level']}.\n"
               f"SD = {res['sd_score']} (критическое 9).")
        if res["red_zone"]:
            txt += "\n🔴 Стэн >= 9 — группа риска."
        return txt
    if test == "phillips":
        txt = f"Филлипс готов: {res['mismatches']}/58 несовпадений = {res['pct']}% — {res['level']}."
        if res["red_zone"]:
            txt += "\n🔴 Более 75% — высокая школьная тревожность."
        return txt
    txt = f"CDI готов: {res['raw']}/54 — {res['level']}."
    if res.get("suicide_flag"):
        txt += "\n🔴 Пункт 9: выбран не первый вариант. Откройте /report и действуйте без откладывания."
    elif res.get("red_zone"):
        txt += "\n🔴 20 и более — критический уровень."
    return txt


async def _finish(test, answers, message, state):
    data = await state.get_data()
    ans = {int(k): v for k, v in answers.items()}
    if test == "cmas":
        res = score_cmas(ans, data.get("age_group", "10-11"), data.get("sex", "ж"))
    elif test == "phillips":
        res = score_phillips(ans)
    else:
        res = score_cdi(ans)

    sid = data.get("session_id")
    if sid:
        with closing(db.connect(DB_PATH)) as conn:
            db.save_result(conn, sid, test, res)

    results = dict(data.get("results") or {})
    results[test] = res
    await state.update_data(results=results, answers={}, pos=1, current_test=None)
    await state.set_state(DiagnosticStates.choosing_tests)
    await message.answer(_summary(test, res) + "\n\nДальше: /cmas, /phillips, /cdi или отчёт /report.",
                         reply_markup=MENU)


@router.message(Command("cmas"))
async def cmd_cmas(message: Message, state: FSMContext):
    await _start("cmas", message, state)


@router.message(Command("phillips"))
async def cmd_phillips(message: Message, state: FSMContext):
    await _start("phillips", message, state)


@router.message(Command("cdi"))
async def cmd_cdi(message: Message, state: FSMContext):
    await _start("cdi", message, state)


@router.message(Command("repeat"), StateFilter(DiagnosticStates.cmas_answers,
                                               DiagnosticStates.phillips_answers,
                                               DiagnosticStates.cdi_answers))
async def cmd_repeat(message: Message, state: FSMContext):
    data = await state.get_data()
    test = data.get("current_test")
    if test:
        await _send_block(message, test, int(data.get("pos", 1)))


@router.message(Command("back"), StateFilter(DiagnosticStates.cmas_answers,
                                             DiagnosticStates.phillips_answers,
                                             DiagnosticStates.cdi_answers))
async def cmd_back(message: Message, state: FSMContext):
    data = await state.get_data()
    test = data.get("current_test")
    if not test:
        return
    pos = int(data.get("pos", 1))
    if pos <= 1:
        await message.answer("Вы в начале теста — возвращаться некуда.")
        return
    new_pos = max(1, pos - TESTS[test]["block"])
    answers = {k: v for k, v in (data.get("answers") or {}).items() if int(k) < new_pos}
    await state.update_data(answers=answers, pos=new_pos)
    await message.answer("Возвращаемся на блок назад, ответы этого блока сброшены.")
    await _send_block(message, test, new_pos)


@router.message(Command("cancel"), StateFilter(DiagnosticStates.cmas_answers,
                                               DiagnosticStates.phillips_answers,
                                               DiagnosticStates.cdi_answers))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.update_data(answers={}, pos=1, current_test=None)
    await state.set_state(DiagnosticStates.choosing_tests)
    await message.answer("Тест прерван, ответы этого теста не сохранены. Другие результаты на месте.",
                         reply_markup=MENU)


@router.message(StateFilter(DiagnosticStates.cmas_answers, DiagnosticStates.phillips_answers,
                            DiagnosticStates.cdi_answers), F.text, ~F.text.startswith("/"))
async def on_answers(message: Message, state: FSMContext):
    current = await state.get_state()
    test = next((t for t, c in TESTS.items() if c["state"].state == current), None)
    if not test:
        return
    data = await state.get_data()
    cfg = TESTS[test]
    pos = int(data.get("pos", 1))
    count = min(cfg["block"], cfg["total"] - pos + 1)

    values, err = _parse_answers(test, message.text, count)
    if err:
        await message.answer(f"⚠️ {err}\n{_hint(test, count)}")
        return

    answers = dict(data.get("answers") or {})
    for offset, v in enumerate(values):
        answers[str(pos + offset)] = v
    pos += count

    if pos > cfg["total"]:
        await _finish(test, answers, message, state)
        return

    await state.update_data(answers=answers, pos=pos)
    await _send_block(message, test, pos)