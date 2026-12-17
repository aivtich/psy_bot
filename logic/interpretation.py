# -*- coding: utf-8 -*-
"""logic/interpretation.py — перевод чисел в текст отчёта (8 разделов).
Красный флаг (пункт 9 CDI) всегда выводится ПЕРВОЙ строкой.
Бот — инструмент: формулировки вероятностные, заключение за психологом.
"""
from questions.cdi import CDI_SUBSCALES, CDI_SUBSCALE_TEXT
from questions.phillips import PHILLIPS_FACTOR_TEXT
from logic.scoring import combined_summary

DISCLAIMER = ("Бот — инструмент скрининга. Это не диагноз и не заключение: "
              "итоговое решение принимает психолог с учётом наблюдения и беседы.")


def _sub_level(score, max_score):
    share = score / max_score if max_score else 0
    if share >= 0.6:
        return "выражено"
    if share >= 0.35:
        return "умеренно"
    return "не выражено"


def _flags(cmas, phillips, cdi):
    out = []
    if cdi.get("suicide_flag"):
        out.append("🔴 КРАСНЫЙ ФЛАГ: CDI, пункт 9 — выбраны мысли о самоубийстве. "
                   "Не откладывать: индивидуальная беседа, оценка риска, информирование "
                   "законных представителей, очная консультация специалиста.")
    if cmas.get("status") == "invalid":
        out.append("🔴 CMAS недостоверен: социальная желательность >= 9. "
                   "Показатель тревожности не интерпретировать.")
    if cmas.get("status") == "questionable":
        out.append("🟠 CMAS сомнителен: однотипные ответы. Проверить независимыми методами.")
    if cdi.get("red_zone"):
        out.append("🔴 CDI >= 20 — критический уровень: углублённое изучение ребёнка.")
    if cmas.get("red_zone"):
        out.append("🔴 CMAS стэн >= 9 — группа риска по тревожности.")
    if phillips.get("red_zone"):
        out.append("🔴 Филлипс > 75% несовпадений — высокая школьная тревожность.")
    return out


def build_report(participant, cmas, phillips, cdi, history=None):
    """participant: dict(code, age, sex, grade, request, tested_at, conditions).
    cmas/phillips/cdi: словари от scoring.py либо {"status": "missing"}.
    history: строки db.get_history() — (test, raw, tested_at, wall, level, percent).
    """
    L = []
    flags = _flags(cmas, phillips, cdi)
    if flags:
        L.append("⚠️ СРОЧНОЕ ВНИМАНИЕ")
        L.extend(flags)
        L.append("")
    L.append("ОТЧЁТ: тревожность — настроение — апатия")
    L.append("")

    L.append("1. ПАСПОРТНАЯ ЧАСТЬ")
    L.append(f"Код участника: {participant.get('code', '—')} | класс: {participant.get('grade') or '—'}")
    L.append(f"Возраст: {participant.get('age', '—')} | пол: {participant.get('sex', '—')}")
    L.append(f"Дата замера: {participant.get('tested_at', '—')} | условия: {participant.get('conditions') or '—'}")
    L.append(f"Запрос: {participant.get('request') or '—'}")
    L.append("")

    L.append("2. ДОСТОВЕРНОСТЬ")
    st = cmas.get("status")
    if st == "ok":
        L.append(f"CMAS: контрольная шкала SD = {cmas.get('sd_score')} (критическое 9) — достоверно.")
    elif st == "invalid":
        L.append(f"CMAS: недостоверен (SD = {cmas.get('sd_score')} >= 9).")
    elif st == "questionable":
        L.append("CMAS: сомнителен — однотипные ответы (стереотипия).")
    elif st == "missing":
        L.append("CMAS: не проводился.")
    else:
        L.append(f"CMAS: {st} — {cmas.get('reason', '')}")
    for name, r in (("Филлипс", phillips), ("CDI", cdi)):
        L.append(f"{name}: {'полный протокол' if r.get('status') == 'ok' else ('не проводился' if r.get('status') == 'missing' else r.get('status'))}")
    L.append("")

    L.append("3. CMAS — тревожность как черта")
    if cmas.get("status") == "ok":
        L.append(f"Сырой балл {cmas['raw']}/42 -> стэн {cmas['wall']} "
                 f"(нормы: {cmas.get('age_group', '—')}, {cmas.get('sex', '—')}).")
        L.append(f"Уровень: {cmas['level']}.")
        if cmas.get("note"):
            L.append(cmas["note"])
    else:
        L.append("Результат не интерпретируется (см. раздел достоверности).")
    L.append("")

    L.append("4. ФИЛЛИПС — школьная тревожность")
    if phillips.get("status") == "ok":
        L.append(f"Всего несовпадений: {phillips.get('mismatches', '—')}/58 = "
                 f"{phillips['total_percent']}% — {phillips['total_level']}.")
        L.append("Факторы (несовпадений / пунктов = %):")
        leading = []
        for name, f in phillips.get("factors", {}).items():
            mark = " ⚠️" if f["percent"] > 50 else ""
            L.append(f"  {name}: {f['mismatches']}/{f['n_items']} = {f['percent']}% — {f['level']}{mark}")
            if f["percent"] > 50:
                leading.append(name)
        if leading:
            L.append("Ведущие факторы:")
            for name in leading:
                num = int(name.split(".")[0])
                L.append(f"  • {name} — {PHILLIPS_FACTOR_TEXT.get(num, '')}")
        else:
            L.append("Факторов выше 50% нет.")
    else:
        L.append("Протокол неполный или методика не проводилась.")
    L.append("")

    L.append("5. CDI — настроение и апатия")
    if cdi.get("status") == "ok":
        L.append(f"Суммарный балл {cdi['raw']}/{cdi.get('max', 54)} — {cdi['level']}.")
        L.append("Пункт 9 (суицидальные мысли): " +
                 ("ВЫБРАН НЕ ПЕРВЫЙ ВАРИАНТ" if cdi.get("suicide_flag") else "первый вариант"))
        for name, score in cdi.get("subscales", {}).items():
            mx = 2 * len(CDI_SUBSCALES.get(name, []))
            lvl = _sub_level(score, mx)
            L.append(f"  {name}: {score}/{mx} — {lvl}")
            if lvl == "выражено":
                L.append(f"     ({CDI_SUBSCALE_TEXT.get(name, '')})")
    else:
        L.append("Протокол неполный или методика не проводилась.")
    L.append("")

    L.append("6. СВЯЗКИ ТРЁХ МЕТОДИК")
    s = combined_summary(cmas, phillips, cdi)
    L.append("Красная зона: " + ("; ".join(s["red_zone"]) if s["red_zone"] else "не выявлена"))
    L.append("Ведущий паттерн: " + (s["pattern"] or "однозначного паттерна нет — смотреть факторы и подшкалы"))
    L.append("")

    L.append("7. ДИНАМИКА")
    if history:
        for test, raw, tested_at, wall, level, percent in history:
            if wall:
                val = f"стэн {wall}"
            elif percent is not None:
                val = f"{percent}%"
            else:
                val = f"балл {raw}"
            L.append(f"  {tested_at} | {test}: {val} ({level})")
    else:
        L.append("  Первый замер — сравнивать пока не с чем. Повторный через 4–8 недель.")
    L.append("")

    L.append("8. РЕКОМЕНДАЦИИ ПСИХОЛОГУ")
    if cdi.get("suicide_flag"):
        L.append("  • Первым делом — очная беседа и оценка риска по пункту 9, без откладывания.")
    if cmas.get("status") in ("invalid", "questionable"):
        L.append("  • Повторить CMAS в другой день / проверить наблюдением и беседой.")
    if cmas.get("red_zone") or phillips.get("red_zone"):
        L.append("  • Уточнить ситуации-триггеры: урок, доска, контрольная, учитель, класс.")
    if cdi.get("red_zone") or (cdi.get("status") == "ok" and cdi["raw"] >= 17):
        L.append("  • Оценить сон, аппетит, утомляемость, ангедонию; при подтверждении — клиническая консультация.")
    L.append("  • Обсудить результаты с родителями в объёме, не нарушающем интересы ребёнка.")
    L.append("  • Назначить повторный замер и сравнить динамику по коду участника.")
    L.append("")
    L.append(DISCLAIMER)
    return "\n".join(L)