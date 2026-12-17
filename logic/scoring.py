# -*- coding: utf-8 -*-
"""logic/scoring.py — подсчёт результатов по трём методикам комплекса.

Форматы ответов:
  CMAS:     dict[int, str|bool] — «верно»/«неверно» (или bool)
  Phillips: dict[int, str|bool] — «да»/«нет» (или bool)
  CDI:      dict[int, int]      — 1/2/3 (номер выбранного высказывания)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import questions.cdi as _cdi
import questions.cmas as _cmas
from questions.cdi import (CDI_QUESTIONS, CDI_DIRECT, CDI_INVERSE, CDI_SUBSCALES,
                           CDI_RISK_ITEM, CDI_LEVELS)
from questions.cmas import (CMAS_KEY, CMAS_SD_YES, CMAS_SD_NO, CMAS_SD_CRITICAL,
                            CMAS_WALLS, CMAS_WALL_LEVELS, CMAS_AGE_GROUPS)
from questions.phillips import (PHILLIPS_QUESTIONS, PHILLIPS_KEY_PLUS,
                                PHILLIPS_FACTORS, PHILLIPS_THRESHOLDS)

CDI_CRITICAL = getattr(_cdi, "CDI_CRITICAL", 20)
CDI_MAX = getattr(_cdi, "CDI_MAX", 54)
CMAS_WALL_NOTES = getattr(_cmas, "CMAS_WALL_NOTES", {})

_SEX_NORM = {
    "девочки": "девочки", "ж": "девочки", "жен": "девочки", "д": "девочки",
    "девочка": "девочки", "f": "девочки", "female": "девочки",
    "мальчики": "мальчики", "м": "мальчики", "муж": "мальчики",
    "мальчик": "мальчики", "m": "мальчики", "male": "мальчики",
}


def _norm_sex(sex):
    s = str(sex).strip().lower()
    if s in _SEX_NORM:
        return _SEX_NORM[s]
    raise ValueError("Пол: 'девочки'/'мальчики' (принимается также 'ж'/'м'), получено: %r" % sex)


def _as_bool(v):
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("верно", "да", "yes", "true", "1", "+"):
        return True
    if s in ("неверно", "нет", "no", "false", "0", "-", "−"):
        return False
    raise ValueError(f"Неизвестный формат ответа: {v!r}")


# ---------------- CMAS ----------------
def score_cmas(answers, age_group, sex):
    """age_group: '7' | '8-9' | '10-11' | '12'; sex: 'девочки'/'мальчики' (или 'ж'/'м')."""
    missing = [i for i in range(1, 54) if i not in answers]
    if missing:
        return {"status": "incomplete", "missing": missing}
    sex = _norm_sex(sex)
    vals = {i: _as_bool(v) for i, v in answers.items()}

    # 1. Стереотипия: все ответы одинаковы -> результат сомнительный
    if all(vals.values()) or not any(vals.values()):
        return {"status": "questionable",
                "reason": "однотипные ответы (все верно или все неверно)",
                "recommendation": "проверить независимыми методами"}

    # 2. Контрольная субшкала социальной желательности
    sd = sum(1 for i in CMAS_SD_YES if vals[i]) + sum(1 for i in CMAS_SD_NO if not vals[i])
    if sd >= CMAS_SD_CRITICAL:
        return {"status": "invalid", "reason": "социальная желательность",
                "sd_score": sd, "sd_critical": CMAS_SD_CRITICAL}

    # 3. Сырой балл
    raw = sum(1 for i in CMAS_KEY if vals[i])

    # 4. Перевод в стены
    key = (str(age_group).strip(), sex)
    if key not in CMAS_WALLS:
        raise ValueError(f"Нет норм для {key}; доступно: {CMAS_AGE_GROUPS}")
    wall = None
    for w, (lo, hi) in CMAS_WALLS[key]:
        if raw >= lo and (hi is None or raw <= hi):
            wall = w
            break
    if wall is None:
        return {"status": "invalid", "reason": f"сырой балл вне таблицы стенов: {raw}",
                "raw": raw, "sd_score": sd}

    # 5. Уровень
    level = next(txt for (lo, hi), txt in CMAS_WALL_LEVELS.items() if lo <= wall <= hi)
    note = next((txt for (lo, hi), txt in CMAS_WALL_NOTES.items() if lo <= wall <= hi), "")
    return {"status": "ok", "raw": raw, "wall": wall, "level": level, "note": note,
            "sd_score": sd, "red_zone": wall >= 9, "age_group": key[0], "sex": sex}


# ---------------- Phillips ----------------
def score_phillips(answers):
    missing = [i for i in range(1, 59) if i not in answers]
    if missing:
        return {"status": "incomplete", "missing": missing}
    vals = {i: _as_bool(v) for i, v in answers.items()}

    # несовпадение с ключом = проявление тревожности
    mismatch = {i: (vals[i] != (i in PHILLIPS_KEY_PLUS)) for i in range(1, 59)}
    total_mm = sum(mismatch.values())
    total_pct = round(100.0 * total_mm / 58, 1)

    def lvl(p):
        if p > PHILLIPS_THRESHOLDS["high"]:
            return "высокая (критическая)"
        if p > PHILLIPS_THRESHOLDS["normal"]:
            return "повышенная"
        return "норма"

    factors = {}
    for name, items in PHILLIPS_FACTORS.items():
        mm = sum(mismatch[i] for i in items)
        pct = round(100.0 * mm / len(items), 1)
        factors[name] = {"items": items, "mismatches": mm,
                         "n_items": len(items), "percent": pct, "level": lvl(pct)}

    return {"status": "ok",
            # новые и старые имена ключей — чтобы не ломать report.py и interpretation.py
            "mismatches": total_mm, "pct": total_pct, "level": lvl(total_pct),
            "total_mismatches": total_mm, "total_percent": total_pct,
            "total_level": lvl(total_pct),
            "factors": factors, "red_zone": total_pct > PHILLIPS_THRESHOLDS["high"]}


# ---------------- CDI ----------------
def score_cdi(answers):
    missing = [i for i in range(1, 28) if i not in answers]
    if missing:
        return {"status": "incomplete", "missing": missing}
    bad = [i for i, c in answers.items() if c not in (1, 2, 3)]
    if bad:
        return {"status": "invalid", "reason": f"некорректные выборы в пунктах {bad}"}

    def points(i, c):
        return (c - 1) if i in CDI_DIRECT else (3 - c)

    raw = sum(points(i, c) for i, c in answers.items())
    subscales = {name: sum(points(i, answers[i]) for i in items)
                 for name, items in CDI_SUBSCALES.items()}
    level = next(txt for lo, hi, txt in CDI_LEVELS if lo <= raw <= hi)
    result = {"status": "ok", "raw": raw, "max": CDI_MAX, "level": level,
              "subscales": subscales, "scales": subscales,   # алиас: и то и то имя
              "suicide_flag": answers[CDI_RISK_ITEM] in (2, 3),
              "red_zone": raw >= CDI_CRITICAL}
    if result["suicide_flag"]:
        result["alert"] = ("ВНИМАНИЕ: пункт 9 (мысли о самоубийстве) выбран не первым. "
                           "Показать результаты в первую очередь, рекомендовать очную "
                           "консультацию специалиста без откладывания.")
    return result


# ---------------- Сводка ----------------
def combined_summary(cmas, phillips, cdi):
    """Связки профилей трёх тестов (см. РОЛЬ.txt, раздел ПОРЯДОК ИНТЕРПРЕТАЦИИ)."""
    red = []
    if cmas.get("status") == "ok" and cmas["wall"] >= 9:
        red.append("CMAS: стэн >= 9 (группа риска)")
    if phillips.get("status") == "ok" and phillips["total_percent"] > 75:
        red.append("Филлипс: >75% несовпадений")
    if cdi.get("status") == "ok" and cdi["raw"] >= CDI_CRITICAL:
        red.append(f"CDI: >= {CDI_CRITICAL} (критический уровень)")

    pattern = None
    if all(r.get("status") == "ok" for r in (cmas, phillips, cdi)):
        cma_high = cmas["wall"] >= 7
        ph_high = phillips["total_percent"] > 50
        cd_high = cdi["raw"] >= 17
        if cma_high and ph_high and not cd_high:
            pattern = ("Тревожность как черта при сохранном настроении: "
                       "приоритет — работа с тревогой.")
        elif cd_high and not cma_high:
            pattern = ("Ведущее — снижение настроения/апатия (CDI): приоритет — "
                       "эмоциональное состояние, ангедония.")
        elif cma_high and ph_high and cd_high:
            pattern = ("Высокие показатели по всем трём методикам: общий риск, "
                       "углублённая диагностика, возможна клиническая консультация.")
        elif not cma_high and ph_high:
            pattern = ("Тревожность ситуативная (школьная среда): искать источник "
                       "в учебной ситуации.")
    return {"red_zone": red, "pattern": pattern}