# -*- coding: utf-8 -*-
"""main.py — запуск бота."""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN
from handlers import start, intro, testing, report
import access
import database as db

logging.basicConfig(level=logging.INFO)


async def main():
    db.init_db()
    conn = db.connect()
    access.init_access(conn)
    conn.close()

    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_routers(start.router, intro.router, testing.router, report.router, access.router)
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())