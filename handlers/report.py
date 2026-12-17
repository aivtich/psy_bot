# -*- coding: utf-8 -*-
"""handlers/report.py — отчёт (этапы 3–5), динамика и сводка по группе."""
import json
from contextlib import closing

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

import database as db
from config import CHUNK, DB_PATH
from handlers.testing import MENU
from logic.interpretation import build_report
from questions.cmas import age_to_group

router = Router(name="report")

SEX_FULL = {"ж": "девочки", "м": "мальчики"}


def _load_session_results(conn, session_id):
    """Восстанавливает результаты замера из БД (если FSM-память очищена)."""
    rows = conn.execute(
        "SELECT test, raw, wall, level, percent, factors_json, subscales_json, flags_json "
        "FROM results WHERE session_id=? ORDER BY id", (session_id,)).fetchall()
    out = {}
    for r in rows:
        flags = json.loads(r["flags_json"] or "{}")
        raw = r["raw"]
        if raw is not None and float(raw).is_integer():
            raw = int(raw)
        res = {"status": flags.get("status") or "ok", "raw": raw, "wall": r["wall"],
               "level": r["level"], "red_zone": bool(flags.get("red_zone")),
               "suicide_flag": bool(flags.get("suicide_flag")),
               "sd_score": flags.get("sd_score"), "reason": flags.get("reason")}
        if r["percent"] is not None:
            pct = r["percent"]
            res["pct"] = pct
            res["total_percent"] = pct
            res["total_level"] = r["level"]
            # число несовпадений восстанавливается из процента однозначно (58 вопросов)
            res["mismatches"] = int(round(pct * 58 / 100))
            res["total_mismatches"] = res["mismatches"]
        if r["factors_json"]:
            res["factors"] = json.loads(r["factors_json"])
        if r["subscales_json"]:
            res["subscales"] = json.loads(r["subscales_json"])
            res["scales"] = res["subscales"]
        out[r["test"]] = res
    return out


async def _send_long(message, text):
    for i in range(0, len(text), CHUNK):
        await message.answer(text[i:i + CHUNK])


@router.message(Command("report"))
async def cmd_report(message: Message, state: FSMContext):
    data = await state.get_data()
    sid, code = data.get("session_id"), data.get("code")
    if not sid:
        await message.answer("Сначала анкета участника: /intro, затем тесты.", reply_markup=MENU)
        return

    with closing(db.connect(DB_PATH)) as conn:
        stored = _load_session_results(conn, sid)
        p = db.get_participant(conn, code) if code else None
        s = conn.execute("SELECT tested_at, conditions FROM sessions WHERE id=?", (sid,)).fetchone()
        history = db.get_history(conn, code) if code else []

    if not stored and not data.get("results"):
        await message.answer("В этом замере пока нет ни одного теста. Начните: /cmas", reply_markup=MENU)
        return

    results = dict(stored)
    results.update(data.get("results") or {})   # версия в памяти полнее (несовпадения и пр.)

    participant = {
        "code": code,
        "age": p["age"] if p else data.get("age"),
        "sex": p["sex"] if p else data.get("sex"),
        "grade": p["grade"] if p else data.get("grade"),
        "request": p["request"] if p else data.get("request"),
        "tested_at": s["tested_at"] if s else "—",
        "conditions": s["conditions"] if s else "",
    }
    cmas = results.get("cmas") or {"status": "missing"}
    phillips = results.get("phillips") or {"status": "missing"}
    cdi = results.get("cdi") or {"status": "missing"}

    if cmas.get("status") == "ok":
        cmas.setdefault("sex", SEX_FULL.get(str(participant["sex"]).lower(), participant["sex"]))
        try:
            cmas.setdefault("age_group", age_to_group(participant["age"]))
        except (ValueError, TypeError):
            cmas.setdefault("age_group", "—")

    text = build_report(participant, cmas, phillips, cdi, history=history)
    await _send_long(message, text)
    await message.answer("Новый замер — /intro (тот же код участника). Динамика — /history КОД.",
                         reply_markup=MENU)


@router.message(Command("history"))
async def cmd_history(message: Message, state: FSMContext):
    parts = (message.text or "").split(maxsplit=1)
    code = parts[1].strip() if len(parts) > 1 else (await state.get_data()).get("code")
    if not code:
        await message.answer("Использование: /history 5A-01")
        return
    with closing(db.connect(DB_PATH)) as conn:
        hist = db.get_history(conn, code)
    if not hist:
        await message.answer(f"По коду {code} замеров нет.")
        return
    lines = [f"Динамика участника {code}:"]
    for test, raw, tested_at, wall, level, percent in hist:
        if wall:
            val = f"стэн {wall}"
        elif percent is not None:
            val = f"{percent}%"
        else:
            val = f"балл {int(raw) if raw is not None and float(raw).is_integer() else raw}"
        lines.append(f"  {tested_at} | {test}: {val} — {level}")
    await _send_long(message, "\n".join(lines))


@router.message(Command("group"))
async def cmd_group(message: Message):
    with closing(db.connect(DB_PATH)) as conn:
        summary = db.group_summary(conn)
        shares = db.red_zone_share(conn)
    if not summary:
        await message.answer("В базе пока нет результатов.")
        return
    share_by_test = {d["test"]: d for d in shares}
    lines = ["Сводка по всем замерам:"]
    for test, d in summary.items():
        sh = share_by_test.get(test, {})
        lines.append(f"\n{test.upper()}: всего {d['total']}, красная зона {d['red']} "
                     f"({sh.get('share_pct', 0)}%)")
        for level, n in sorted(d["levels"].items(), key=lambda kv: -kv[1]):
            lines.append(f"   {level}: {n}")
    lines.append("\nКрасная зона: CMAS стэн >= 9, Филлипс > 75%, CDI >= 20 или флаг пункта 9.")
    await _send_long(message, "\n".join(lines))


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "Команды:\n"
        "/intro — анкета участника (новый замер)\n"
        "/cmas, /phillips, /cdi — методики\n"
        "/report — отчёт по текущему замеру\n"
        "/history КОД — динамика участника\n"
        "/group — сводка по группе\n"
        "/status — доступ\n"
        "В тесте: /repeat, /back, /cancel", reply_markup=MENU)