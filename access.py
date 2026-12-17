# -*- coding: utf-8 -*-
"""access.py — доступ по персональным кодам + пробный период 7 дней.

Таблицы: access_codes, trial_used.
Пользователь: /trial (один раз, 7 дней), /status, ввод кода PSY-XXXXXX.
Админ: /newcode, /mycodes, /revoke, /grant.
AccessMiddleware — закрывает все остальные команды тем, у кого нет действующего доступа.
Цен и тарифов в коде нет: срок задаётся числом дней при выдаче кода.
"""
import datetime
import html
import logging
import secrets
import sqlite3
from contextlib import contextmanager

from aiogram import BaseMiddleware, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import database as db
from config import ADMIN_ID, CHUNK, DB_PATH

log = logging.getLogger(__name__)
router = Router(name="access")

TRIAL_DAYS = 7            # пробный период
REMIND_DAYS = 5           # напоминание о конце обычного кода
TRIAL_REMIND_DAYS = 2     # напоминание о конце пробного
DEFAULT_DAYS = 30
MAX_DAYS = 3650
CODE_PREFIX = "PSY"

SCHEMA = """
CREATE TABLE IF NOT EXISTS access_codes (
    code                TEXT PRIMARY KEY,
    telegram_id         INTEGER,
    expires_at          TEXT,
    is_active           INTEGER NOT NULL DEFAULT 1,
    note                TEXT,
    issued_at           TEXT,
    used_at             TEXT,
    reminded_at         TEXT,
    expired_notified_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_access_tg ON access_codes(telegram_id);

CREATE TABLE IF NOT EXISTS trial_used (
    telegram_id  INTEGER PRIMARY KEY,
    used_at      TEXT
);
"""

# колонки, которых может не быть в базе от предыдущей сборки
_EXTRA_COLUMNS = {"reminded_at": "TEXT", "expired_notified_at": "TEXT"}


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def _today():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def _date_in(days):
    return (datetime.datetime.now() + datetime.timedelta(days=days)).strftime("%Y-%m-%d")


def init_access(conn):
    """Создаёт таблицы доступа и домигрирует старые базы."""
    conn.executescript(SCHEMA)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(access_codes)")}
    for col, typ in _EXTRA_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE access_codes ADD COLUMN {col} {typ}")
    conn.commit()


@contextmanager
def _conn():
    conn = db.connect(DB_PATH)
    try:
        init_access(conn)
        yield conn
    finally:
        conn.close()


def _gen_code(prefix=CODE_PREFIX):
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # без похожих 0/O, 1/I
    body = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"{prefix}-{body}"


def _norm_code(raw):
    """PSY-abc123 / psy abc123 / «PSY-ABC123» -> PSY-ABC123."""
    s = "".join(str(raw).split()).upper().strip("«»\"'`.,")
    if "-" not in s and s.startswith(CODE_PREFIX) and len(s) > len(CODE_PREFIX):
        s = CODE_PREFIX + "-" + s[len(CODE_PREFIX):]
    return s


def looks_like_code(text):
    s = _norm_code(text or "")
    return s.startswith(CODE_PREFIX + "-") and 8 <= len(s) <= 24


def create_code(conn, note="", days=DEFAULT_DAYS, prefix=CODE_PREFIX):
    """Создаёт код. days=None -> бессрочно. Возвращает (code, expires_at|None)."""
    if days is not None:
        days = int(days)
        if not 1 <= days <= MAX_DAYS:
            raise ValueError(f"Срок: от 1 до {MAX_DAYS} дней или 'inf'")
    expires = _date_in(days) if days is not None else None
    for _ in range(200):
        code = _gen_code(prefix)
        try:
            conn.execute(
                "INSERT INTO access_codes (code, telegram_id, expires_at, is_active, note, issued_at) "
                "VALUES (?, NULL, ?, 1, ?, ?)",
                (code, expires, note, _now()))
            conn.commit()
            return code, expires
        except sqlite3.IntegrityError:
            continue
    raise RuntimeError("Не удалось сгенерировать уникальный код")


def activate(conn, code, telegram_id):
    """Активирует код. Возвращает (ok, message, admin_note|None)."""
    code = _norm_code(code)
    row = conn.execute("SELECT * FROM access_codes WHERE code=?", (code,)).fetchone()
    if not row:
        return False, "Код не найден. Проверьте написание или напишите администратору.", None
    if not row["is_active"]:
        return False, "Код деактивирован. Напишите администратору.", None
    if row["expires_at"] and _today() > row["expires_at"]:
        return False, f"Срок действия кода истёк ({row['expires_at']}). Напишите администратору.", None

    if row["telegram_id"] is None:
        conn.execute("UPDATE access_codes SET telegram_id=?, used_at=? WHERE code=?",
                     (telegram_id, _now(), code))
        conn.commit()
        admin_note = (f"Новая активация: код {code}, tg:{telegram_id}, "
                      f"до {row['expires_at'] or 'бессрочно'}, заметка: {row['note'] or '—'}")
        return True, f"Доступ открыт. Действует до: {row['expires_at'] or 'бессрочно'}.", admin_note

    if row["telegram_id"] == telegram_id:
        return True, f"Доступ уже активен. Действует до: {row['expires_at'] or 'бессрочно'}.", None

    return False, ("Этот код уже активирован другим пользователем. "
                   "Для нового доступа напишите администратору."), None


def access_info(conn, telegram_id):
    """Лучший действующий код пользователя: {allowed, until, unlimited, code}."""
    row = conn.execute(
        "SELECT code, expires_at FROM access_codes "
        "WHERE telegram_id=? AND is_active=1 AND (expires_at IS NULL OR expires_at >= ?) "
        "ORDER BY (expires_at IS NULL) DESC, expires_at DESC LIMIT 1",
        (telegram_id, _today())).fetchone()
    if not row:
        return {"allowed": False, "until": None, "unlimited": False, "code": None}
    return {"allowed": True, "until": row["expires_at"],
            "unlimited": row["expires_at"] is None, "code": row["code"]}


def is_allowed(conn, telegram_id):
    """Доступ есть, если есть ХОТЯ БЫ ОДИН активный неистёкший код."""
    return access_info(conn, telegram_id)["allowed"]


def trial_available(conn, telegram_id):
    return conn.execute("SELECT 1 FROM trial_used WHERE telegram_id=?",
                        (telegram_id,)).fetchone() is None


def start_trial(conn, telegram_id, days=TRIAL_DAYS):
    """Бесплатный пробный код на days дней. Один раз на telegram_id."""
    info = access_info(conn, telegram_id)
    if info["allowed"]:
        until = info["until"] or "бессрочно"
        return None, (f"У вас уже есть доступ (до {until}). "
                      f"Пробный период не израсходован — он останется на потом.")
    if not trial_available(conn, telegram_id):
        return None, "Пробный период уже использован. Напишите администратору для продления."
    code, expires = create_code(conn, note=f"trial tg:{telegram_id}", days=days)
    conn.execute("UPDATE access_codes SET telegram_id=?, used_at=? WHERE code=?",
                 (telegram_id, _now(), code))
    conn.execute("INSERT INTO trial_used (telegram_id, used_at) VALUES (?, ?)",
                 (telegram_id, _now()))
    conn.commit()
    return code, f"Пробный доступ на {days} дней активирован. Действует до {expires} включительно."


def grant(conn, code, days):
    """Продлевает код: от текущей даты окончания (если она в будущем) или от сегодня."""
    code = _norm_code(code)
    row = conn.execute("SELECT expires_at FROM access_codes WHERE code=?", (code,)).fetchone()
    if not row:
        return False, f"Код {code} не найден."
    if days is None:
        expires = None
    else:
        days = int(days)
        if not 1 <= days <= MAX_DAYS:
            return False, f"Срок: от 1 до {MAX_DAYS} дней или 'inf'."
        base = row["expires_at"] if (row["expires_at"] and row["expires_at"] > _today()) else _today()
        expires = (datetime.datetime.strptime(base, "%Y-%m-%d") +
                   datetime.timedelta(days=days)).strftime("%Y-%m-%d")
    conn.execute("UPDATE access_codes SET expires_at=?, is_active=1, reminded_at=NULL, "
                 "expired_notified_at=NULL WHERE code=?", (expires, code))
    conn.commit()
    return True, f"Код {code} продлён до {expires or 'бессрочно'}."


def revoke(conn, code):
    code = _norm_code(code)
    cur = conn.execute("UPDATE access_codes SET is_active=0 WHERE code=?", (code,))
    conn.commit()
    return cur.rowcount


async def notify_admin(bot, text: str):
    if not ADMIN_ID:
        return
    try:
        await bot.send_message(ADMIN_ID, text)
    except Exception as e:
        log.warning("Не удалось уведомить админа %s: %s", ADMIN_ID, e)


def _parse_days(token):
    """'30' -> 30; 'inf'/'бессрочно' -> None; иначе ValueError."""
    t = str(token).strip().lower()
    if t in ("inf", "infinite", "бессрочно", "вечно", "∞"):
        return None
    days = int(t)
    if not 1 <= days <= MAX_DAYS:
        raise ValueError("days out of range")
    return days


def _clean_note(s):
    return str(s).strip().strip("«»\"'").strip()


def _is_admin(message: Message) -> bool:
    return bool(ADMIN_ID) and message.from_user is not None and message.from_user.id == ADMIN_ID


# ---------------- команды пользователя ----------------

@router.message(Command("trial"))
async def cmd_trial(message: Message):
    with _conn() as conn:
        code, msg = start_trial(conn, message.from_user.id, days=TRIAL_DAYS)
    await message.answer(msg)
    if code:
        await notify_admin(message.bot,
                           f"Пробный период: tg:{message.from_user.id} "
                           f"(@{message.from_user.username or '—'}), код {code}, {TRIAL_DAYS} дней")
        await message.answer("Начните с анкеты: /intro")


@router.message(Command("status"))
async def cmd_status(message: Message):
    with _conn() as conn:
        info = access_info(conn, message.from_user.id)
        can_trial = trial_available(conn, message.from_user.id)
    if info["allowed"]:
        until = "бессрочно" if info["unlimited"] else f"{info['until']} включительно"
        await message.answer(f"Доступ активен: {until}.\nКод: {info['code']}\n"
                             f"Начать работу: /intro")
    elif can_trial:
        await message.answer("Доступа пока нет. Возьмите пробный период: /trial (7 дней, один раз).")
    else:
        await message.answer("Доступ не активен. Введите новый код PSY-XXXXXX "
                             "или напишите администратору.")


# ---------------- команды администратора ----------------

@router.message(Command("newcode"))
async def cmd_newcode(message: Message):
    if not _is_admin(message):
        await message.answer("Команда доступна только администратору.")
        return
    parts = (message.text or "").split(maxsplit=2)
    days, note = DEFAULT_DAYS, ""
    if len(parts) >= 2:
        try:
            days = _parse_days(parts[1])
        except ValueError:
            note = parts[1]
    if len(parts) >= 3:
        note = (note + " " + parts[2]).strip() if note else parts[2]
    note = _clean_note(note)
    try:
        with _conn() as conn:
            code, expires = create_code(conn, note=note, days=days)
    except ValueError as e:
        await message.answer(f"Не поняла срок: {e}\nПример: /newcode 90 Иванова")
        return
    await message.answer(
        f"Код создан:\n<code>{code}</code>\nСрок: {expires or 'бессрочно'}\n"
        f"Заметка: {html.escape(note) if note else '—'}\n\n"
        f"Передайте код психологу. При /start он введёт его и получит доступ.",
        parse_mode="HTML")


@router.message(Command("mycodes"))
async def cmd_mycodes(message: Message):
    if not _is_admin(message):
        return
    with _conn() as conn:
        rows = conn.execute(
            "SELECT code, telegram_id, expires_at, is_active, note FROM access_codes "
            "ORDER BY issued_at DESC").fetchall()
    if not rows:
        await message.answer("Кодов пока нет. Создайте: /newcode 30 кому выдан")
        return
    lines = ["Коды доступа:"]
    today = _today()
    for r in rows:
        if not r["is_active"]:
            status = "отозван"
        elif r["expires_at"] and r["expires_at"] < today:
            status = "истёк"
        else:
            status = "активен"
        who = f"tg:{r['telegram_id']}" if r["telegram_id"] else "не активирован"
        lines.append(f"— {r['code']} | {who} | до {r['expires_at'] or '∞'} | {status} | {r['note'] or ''}")
    text = "\n".join(lines)
    for i in range(0, len(text), CHUNK):
        await message.answer(text[i:i + CHUNK])


@router.message(Command("revoke"))
async def cmd_revoke(message: Message):
    if not _is_admin(message):
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Использование: /revoke КОД")
        return
    with _conn() as conn:
        changed = revoke(conn, parts[1])
    code = _norm_code(parts[1])
    await message.answer(f"Код {code} деактивирован." if changed else f"Код {code} не найден.")


@router.message(Command("grant"))
async def cmd_grant(message: Message):
    if not _is_admin(message):
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await message.answer("Использование: /grant КОД [дней|inf]\n"
                             "Дни прибавляются к текущему сроку (если он ещё не истёк).")
        return
    days = DEFAULT_DAYS
    if len(parts) >= 3:
        try:
            days = _parse_days(parts[2])
        except ValueError:
            await message.answer("Срок: число дней (1–3650) или inf. Пример: /grant PSY-ABC123 30")
            return
    with _conn() as conn:
        ok, msg = grant(conn, parts[1], days)
    await message.answer(msg)


# ---------------- напоминания (раз в сутки из main.py) ----------------

async def _send_reminders(bot, rows, user_text, admin_text, mark_column):
    if not rows:
        return 0
    with _conn() as conn:
        for r in rows:
            try:
                await bot.send_message(r["telegram_id"], user_text(r))
            except Exception as e:
                log.warning("Напоминание tg:%s не доставлено: %s", r["telegram_id"], e)
            await notify_admin(bot, admin_text(r))
            conn.execute(f"UPDATE access_codes SET {mark_column}=? WHERE code=?",
                         (_today(), r["code"]))
        conn.commit()
    return len(rows)


async def check_expiring(bot):
    """Обычные (не пробные) коды: за REMIND_DAYS дней до конца, один раз."""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT code, telegram_id, expires_at, note FROM access_codes "
            "WHERE is_active=1 AND telegram_id IS NOT NULL AND expires_at IS NOT NULL "
            "AND expires_at >= ? AND expires_at <= ? "
            "AND (note IS NULL OR note NOT LIKE 'trial%') AND reminded_at IS NULL",
            (_today(), _date_in(REMIND_DAYS))).fetchall()
    return await _send_reminders(
        bot, rows,
        lambda r: (f"Напоминание: доступ по коду {r['code']} действует до {r['expires_at']} включительно. "
                   f"Для продления напишите администратору."),
        lambda r: (f"Истекает код {r['code']} (tg:{r['telegram_id']}) до {r['expires_at']}, "
                   f"заметка: {r['note'] or '—'}"),
        "reminded_at")


async def check_trial_reminder(bot):
    """Пробные коды: за TRIAL_REMIND_DAYS дня до конца, один раз."""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT code, telegram_id, expires_at, note FROM access_codes "
            "WHERE is_active=1 AND telegram_id IS NOT NULL AND expires_at IS NOT NULL "
            "AND expires_at >= ? AND expires_at <= ? AND note LIKE 'trial%' "
            "AND reminded_at IS NULL",
            (_today(), _date_in(TRIAL_REMIND_DAYS))).fetchall()
    return await _send_reminders(
        bot, rows,
        lambda r: (f"Пробный период по коду {r['code']} заканчивается {r['expires_at']}. "
                   f"Чтобы продолжить работу без перерыва, напишите администратору."),
        lambda r: f"Пробный истекает: {r['code']} (tg:{r['telegram_id']}) до {r['expires_at']}",
        "reminded_at")


async def check_expired(bot):
    """В день после окончания — один раз сообщить, что доступ закрыт."""
    with _conn() as conn:
        rows = conn.execute(
            "SELECT code, telegram_id, expires_at, note FROM access_codes "
            "WHERE is_active=1 AND telegram_id IS NOT NULL AND expires_at IS NOT NULL "
            "AND expires_at < ? AND expired_notified_at IS NULL",
            (_today(),)).fetchall()
    return await _send_reminders(
        bot, rows,
        lambda r: (f"Срок доступа по коду {r['code']} истёк {r['expires_at']}. "
                   f"Данные сохранены. Чтобы продолжить, напишите администратору."),
        lambda r: f"Доступ закрыт: {r['code']} (tg:{r['telegram_id']}) истёк {r['expires_at']}",
        "expired_notified_at")


# ---------------- шлюз доступа ----------------

FREE_COMMANDS = {"start", "trial", "status", "help"}
ADMIN_COMMANDS = {"newcode", "mycodes", "revoke", "grant"}

DENY_TEXT = (
    "Доступ не активен или срок истёк.\n\n"
    "• Введите код доступа (например, PSY-XXXXXX).\n"
    "• Нет кода? Пробный период на 7 дней: /trial (один раз).\n"
    "• Проверить статус: /status"
)


def _command_of(text):
    if not text or not text.startswith("/"):
        return None
    return text[1:].split()[0].split("@")[0].lower() if len(text) > 1 else None


class AccessMiddleware(BaseMiddleware):
    """Пропускает только команды доступа и пользователей с действующим кодом.
    Ставится на dp.message.outer_middleware и dp.callback_query.outer_middleware —
    поэтому handlers/intro.py, testing.py, report.py менять не нужно.
    """

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)
        if ADMIN_ID and user.id == ADMIN_ID:
            return await handler(event, data)

        text = event.text if isinstance(event, Message) else getattr(event, "data", None)
        cmd = _command_of(text)
        if cmd in FREE_COMMANDS or cmd in ADMIN_COMMANDS or looks_like_code(text):
            return await handler(event, data)

        try:
            with _conn() as conn:
                allowed = is_allowed(conn, user.id)
        except sqlite3.Error as e:
            log.error("access: ошибка БД %s", e)
            allowed = False

        if allowed:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            try:
                await event.answer("Доступ не активен. Напишите /start", show_alert=True)
            except Exception:
                pass
        else:
            state = data.get("state")
            if state is not None:
                try:
                    await state.clear()
                except Exception:
                    pass
            await event.answer(DENY_TEXT)
        return None