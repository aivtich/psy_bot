# -*- coding: utf-8 -*-
"""states.py — состояния FSM (этапы диалога)."""
from aiogram.fsm.state import State, StatesGroup


class DiagnosticStates(StatesGroup):
    waiting_intro = State()      # этап 1: анкета участника
    choosing_tests = State()     # этап 2: выбор тестов
    cmas_answers = State()       # ответы CMAS
    phillips_answers = State()   # ответы Филлипса
    cdi_answers = State()        # ответы CDI
    generating_report = State()  # этапы 3-5: отчёт