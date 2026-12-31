"""生成独立的课堂演示数据库，重复运行保留已有数据。"""

import sqlite3
from contextlib import closing
from pathlib import Path
from datetime import date, timedelta

root = Path(__file__).resolve().parents[1]


def seed(db):
    db.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executescript(
            Path(__file__).with_name("app").joinpath("schema.sql").read_text(encoding="utf-8-sig")
        )
        conn.execute("INSERT OR IGNORE INTO users VALUES ('doctor01','clinician','模拟医护')")
        for i in range(1, 21):
            user = f"demo-{i:02d}"
            conn.execute(
                "INSERT OR IGNORE INTO users VALUES (?, 'patient', ?)", (user, f"演示居民{i:02d}")
            )
            conn.execute("INSERT OR IGNORE INTO residents VALUES (?, 'doctor01')", (user,))
            for day in range(30):
                if i % 4 == 0 and day not in [3, 17]:
                    continue
                when = (date(2026, 12, 1) + timedelta(days=day)).isoformat()
                actor = "doctor01" if i % 4 == 0 else user
                for kind in ["bp", "glucose"]:
                    if kind == "glucose" and day % 7 in (1, 3):
                        continue
                    if kind == "bp":
                        values = (120 + day % 8, 79 + i % 5, "mmHg", None)
                    else:
                        values = (round(5.1 + i % 5 / 10, 1), None, "mmol/L", "空腹")
                    conn.execute(
                        """INSERT INTO measurements
                        (resident_id, entered_by, measured_date, measured_time, kind, value,
                         diastolic, unit, condition, confirmation_id)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(confirmation_id) DO NOTHING""",
                        (user, actor, when, "08:00", kind, *values, f"{user}-{when}-{kind}"),
                    )
        print(
            conn.execute("SELECT count(*) FROM measurements WHERE resident_id LIKE 'demo-%'").fetchone()
        )
        print(conn.execute("PRAGMA integrity_check").fetchone())


if __name__ == "__main__":
    seed(root / "runtime" / "day2_demo.db")
