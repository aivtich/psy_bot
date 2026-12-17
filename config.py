# -*- coding: utf-8 -*-
"""config.py — настройки бота."""
import os

BOT_TOKEN = os.getenv("BOT_TOKEN", "ВСТАВЬТЕ_ТОКЕН_ОТ_BOTFATHER")

# Ваш Telegram ID (узнать: @userinfobot). Нужен для админ-команд и уведомлений.
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or "0")

DB_PATH = os.getenv("PSY_BOT_DB", "psy_bot.db")
CHUNK = 3900