# -*- coding: utf-8 -*-
"""database.py — SQLite: участники, сессии (замеры), результаты, динамика.
Все данные обезличены: храните код участника, а не ФИО.
"""
import sqlite3, json, datetime

SCHEMA = """
CREATE TABLE IF NOT EXISTS participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, age INTEGER,
    sex TEXT, grade TEXT, request TEXT, notes TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    participant_id INTEGER NOT NULL REFERENCES participants(id),
    tested_at TEXT, conditions TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    test TEXT NOT NULL CHECK (test IN ('cmas','phillips','cdi')),
    raw REAL, wall INTEGER, level TEXT, percent REAL,
    factors_json TEXT, subscales_json TEXT, flags_json TEXT, created_at TEXT);
CREATE INDEX IF NOT EXISTS idx_results_session ON results(session_id);
CREATE INDEX IF NOT EXISTS idx_results_test ON results(test);
"""

TESTS = ("cmas", "phillips", "cdi")


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def connect(path="psy_bot.db"):
    conn = sqlite3.connect(path); conn.row_factory = sqlite3.Row; return conn


def init_db(path="psy_bot.db"):
    conn = connect(path); conn.executescript(SCHEMA); conn.commit(); return conn


def add_participant(conn, code, age=None, sex=None, grade=None, request="", notes=""):
    """Добавляет участника; при повторном коде обновляет данные (upsert)."""
    conn.execute("INSERT INTO participants (code, age, sex, grade, request, notes, created_at) "
                 "VALUES (?,?,?,?,?,?,?) ON CONFLICT(code) DO UPDATE SET age=excluded.age, "
                 "sex=excluded.sex, grade=excluded.grade, request=excluded.request, notes=excluded.notes",
                 (code, age, sex, grade, request, notes, _now()))
    conn.commit()
    return conn.execute("SELECT id FROM participants WHERE code=?", (code,)).fetchone()["id"]


def get_participant(conn, code):
    return conn.execute("SELECT * FROM participants WHERE code=?", (code,)).fetchone()


def create_session(conn, participant_id, tested_at=None, conditions=""):
    cur = conn.execute("INSERT INTO sessions (participant_id, tested_at, conditions, created_at) "
                       "VALUES (?,?,?,?)", (participant_id, tested_at or _now(), conditions, _now()))
    conn.commit(); return cur.lastrowid


def save_result(conn, session_id, test, result):
    """Понимает и старые, и новые ключи scoring.py (pct/total_percent, scales/subscales)."""
    test = str(test).lower()
    if test not in TESTS: raise ValueError("test должен быть одним из %s" % (TESTS,))
    if not isinstance(result, dict): raise TypeError("result должен быть dict от score_*")
    raw, wall = result.get("raw"), result.get("wall")
    level = result.get("level") or result.get("total_level")
    percent = result.get("total_percent")
    if percent is None: percent = result.get("pct")
    factors = result.get("factors")
    subscales = result.get("subscales")
    if subscales is None: subscales = result.get("scales")
    flags = {"status": result.get("status")}
    if result.get("suicide_flag"): flags["suicide_flag"] = True
    if result.get("sd_score") is not None: flags["sd_score"] = result["sd_score"]
    if result.get("reason"): flags["reason"] = result["reason"]
    if result.get("red_zone") is not None: flags["red_zone"] = bool(result["red_zone"])
    cur = conn.execute("INSERT INTO results (session_id, test, raw, wall, level, percent, "
                       "factors_json, subscales_json, flags_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (session_id, test, raw, wall, level, percent,
                        json.dumps(factors, ensure_ascii=False) if factors else None,
                        json.dumps(subscales, ensure_ascii=False) if subscales else None,
                        json.dumps(flags, ensure_ascii=False), _now()))
    conn.commit(); return cur.lastrowid


def get_history(conn, code, test=None):
    """Замеры участника по датам: (test, raw, tested_at, wall, level, percent)."""
    q = ("SELECT r.test, r.raw, s.tested_at, r.wall, r.level, r.percent FROM participants p "
         "JOIN sessions s ON s.participant_id = p.id JOIN results r ON r.session_id = s.id "
         "WHERE p.code = ?")
    args = [code]
    if test: q += " AND r.test = ?"; args.append(str(test).lower())
    q += " ORDER BY s.tested_at, r.test, r.id"
    return [tuple(r) for r in conn.execute(q, args).fetchall()]


def _is_red(test, raw, wall, level, flags_json):
    try: f = json.loads(flags_json or "{}")
    except (ValueError, TypeError): f = {}
    if f.get("red_zone"): return True
    if test == "cmas": return (wall or 0) >= 9 or "очень высок" in (level or "")
    if test == "phillips": return (raw or 0) > 75 or "критическ" in (level or "")
    if test == "cdi": return (raw or 0) >= 20 or "критическ" in (level or "")
    return False


def group_summary(conn, test=None):
    """{test: {levels: {уровень: n}, total: n, red: n, red_zone_share: 0..1}}."""
    q = "SELECT r.test, r.raw, r.wall, r.level, r.flags_json FROM results r "; args = []
    if test: q += "WHERE r.test = ? "; args.append(str(test).lower())
    q += "ORDER BY r.test"; out = {}
    for row in conn.execute(q, args):
        t = row["test"]; d = out.setdefault(t, {"levels": {}, "total": 0, "red": 0})
        d["total"] += 1
        d["levels"][row["level"] or "—"] = d["levels"].get(row["level"] or "—", 0) + 1
        if _is_red(t, row["raw"], row["wall"], row["level"], row["flags_json"]): d["red"] += 1
    for t, d in out.items():
        d["red_zone_share"] = round(d["red"] / d["total"], 3) if d["total"] else 0.0
    return out


def red_zone_share(conn, test=None):
    return [{"test": t, "total": d["total"], "red": d["red"],
             "share_pct": round(100.0 * d["red_zone_share"], 1)}
            for t, d in group_summary(conn, test).items()]