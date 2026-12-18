# -*- coding: utf-8 -*-
"""handlers/testing.py — проведение трёх методик с inline-кнопками.
Текстовый ввод сохранён как альтернативный режим (одиночный и пакетный).
"""
from contextlib import closing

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

YES_CMAS = {"в", "v", "1", "+", "да", "верно", "y", "t"}
NO_CMAS = {"н", "n", "0", "-", "−", "нет", "неверно", "f"}
YES_PH = {"+", "1", "д", "да", "в", "верно", "y", "t"}
NO_PH = {"-", "−", "0", "н", "нет", "n", "f"}

NAV = "Команды: /repeat — повторить вопрос, /back — вернуться назад, /cancel — прервать тест."


def _estimate_time(remaining, test_type):
    """Примерное оставшееся время в минутах."""
    if test_type == "triad":
        return
