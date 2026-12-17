# -*- coding: utf-8 -*-
"""Тестовые профили: сверка расчётов бота с ручным подсчётом по первоисточникам."""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from logic.scoring import score_cmas, score_phillips, score_cdi
from questions.cmas import CMAS_KEY, CMAS_SD_YES, CMAS_SD_NO
from questions.phillips import PHILLIPS_KEY_PLUS
from questions.cdi import CDI_DIRECT, CDI_INVERSE
import database as db


def cmas_mix(key_true, sd_yes=False, sd_no=False, rest=False):
    a = {q: rest for q in range(1, 54)}
    for q in CMAS_KEY[:key_true]: a[q] = True
    for q in CMAS_SD_YES: a[q] = sd_yes
    for q in CMAS_SD_NO: a[q] = sd_no
    return a


def check(name, got, expect):
    assert got == expect, f"{name}: получено {got}, ожидалось {expect}"


# --- Профиль 1: норма (девочка 10-11) ---
r = score_cmas(cmas_mix(0, sd_yes=True, sd_no=True), "10-11", "ж")
check("норма CMAS raw", r["raw"], 0); check("норма CMAS стены", r["wall"], 1); check("норма SD", r["sd_score"], 6)
r1p = score_phillips({q: (q in PHILLIPS_KEY_PLUS) for q in range(1, 59)})
check("норма Филлипс несовпадений", r1p["mismatches"], 0); check("норма Филлипс %", r1p["pct"], 0.0)
print(f"Профиль 1 (норма): CMAS {r['raw']} -> стены {r['wall']}; Филлипс {r1p['pct']}% ({r1p['level']})")
r1c = score_cdi({**{q: 1 for q in CDI_DIRECT}, **{q: 3 for q in CDI_INVERSE}})
check("норма CDI raw", r1c["raw"], 0); check("норма CDI flag", r1c["suicide_flag"], False)
print(f"Профиль 1 (норма): CDI {r1c['raw']} ({r1c['level']})")

# --- Профиль 2: тревожный с субдепрессией (девочка 10-11) ---
r2 = score_cmas(cmas_mix(42), "10-11", "ж")
check("тревожный CMAS raw", r2["raw"], 42); check("тревожный стены", r2["wall"], 10); check("тревожный SD", r2["sd_score"], 5)
r2p = score_phillips({q: True for q in range(1, 59)})
check("тревожный Филлипс", r2p["mismatches"], 45); check("тревожный Филлипс %", r2p["pct"], round(45/58*100, 1))
sub = {q: 1 for q in range(1, 28)}
for q in CDI_INVERSE: sub[q] = 2
for q in (3, 4, 6, 12, 14): sub[q] = 2
r2c = score_cdi(sub)
check("субдепрессия CDI raw", r2c["raw"], 18); check("субдепрессия flag", r2c["suicide_flag"], False)
print(f"Профиль 2 (тревожный с субдепрессией): CMAS {r2['raw']} -> стены {r2['wall']}; "
      f"Филлипс {r2p['pct']}% ({r2p['level']}); CDI {r2c['raw']} ({r2c['level']})")

# --- Профиль 3: критический CDI (девочка 10-11) ---
r3 = score_cmas(cmas_mix(22), "10-11", "ж"); check("критический CMAS стены", r3["wall"], 7)
r3p = score_phillips({q: False for q in range(1, 59)})
check("критический Филлипс", r3p["mismatches"], 13); check("критический Филлипс %", r3p["pct"], round(13/58*100, 1))
r3c = score_cdi({q: 2 for q in range(1, 28)})
check("критический CDI raw", r3c["raw"], 27); check("критический flag", r3c["suicide_flag"], True)
check("критический red_zone", r3c["red_zone"], True)
check("сумма подшкал = общий балл", sum(r3c["subscales"].values()), r3c["raw"])
print(f"Профиль 3 (критический): CMAS стены {r3['wall']}; Филлипс {r3p['pct']}%; "
      f"CDI {r3c['raw']} + suicide_flag -> приоритетное предупреждение")

# --- БД: динамика и сводка ---
fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
conn = db.init_db(path)
pid = db.add_participant(conn, "5A-01", "10-11", "ж", "5А", "страх отвечать", "тихая")
for raw in (22, 14):
    sid = db.create_session(conn, pid)
    db.save_result(conn, sid, "cdi", {"status": "ok", "raw": raw, "red_zone": raw >= 20, "level": "x"})
db.save_result(conn, db.create_session(conn, pid), "cmas", {"status": "ok", "raw": 40, "red_zone": True, "level": "x"})
hist = db.get_history(conn, "5A-01", "cdi")
check("динамика CDI", [h[1] for h in hist], [22, 14])
check("красная зона CMAS", db.group_summary(conn)["cmas"]["red_zone_share"], 1)
print(f"БД: динамика CDI {hist[0][1]} -> {hist[1][1]}; красная зона: CMAS 100%, CDI 50%")
conn.close(); os.remove(path)
print("ВСЕ ПРОФИЛИ ПРОЙДЕНЫ")