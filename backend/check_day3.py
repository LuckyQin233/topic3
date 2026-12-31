"""在临时 SQLite 库中回放第 3 天的确认与并发场景。"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from .app import main
from .app.agent import Confirmation, run_turn
from .app.business import CST, connect

CLOCK = datetime(2026, 12, 31, 23, 58, tzinfo=CST)


def check(path):
    main.app.state.db = path
    main.app.state.clock = lambda: CLOCK
    # 固定模型输出，复现云端参数之后的 LangGraph、工具、校验、落库与 HTTP 响应。
    proposed = []
    main.select_tools = lambda *args: proposed

    def ask(q, *calls):
        nonlocal proposed
        proposed = list(calls)
        response = user.post("/api/chat", json={"question": q})
        response.raise_for_status()
        return response.json()

    def confirm(card, **kw):
        res = user.post("/api/confirm", json=dict(task=card["task"], token=card["token"], **kw))
        res.raise_for_status()
        return res.json()

    with TestClient(main.app) as user, closing(connect(path)) as db:

        def one(sql, args=()):
            return db.execute(sql, args).fetchone()[0]

        assert user.get("/").status_code == 200
        assert user.get("/api/session").json()["cards"] == []
        initial = one("SELECT count(*) FROM measurements")
        assert initial == 775
        assert one("SELECT count(*) FROM residents") == 20
        reading = dict(kind="bp", value=122, diastolic=78, at="23:58")
        result = ask(
            "记一下刚才的血压，查上周记录并约周五随访",
            ("save_measurement", reading),
            ("query_measurements", {"period": "上周"}),
            ("manage_followup", {"day": "周五"}),
        )
        print(result["tools"])
        assert len(result["cards"]) == 2 and "2026-12-21" in result["answer"]
        assert one("SELECT count(*) FROM measurements") == initial
        assert one("SELECT count(*) FROM followups") == 0
        old, measurement = result["cards"]
        main.app.state.clock = lambda: datetime(2027, 1, 1, 0, 3, tzinfo=CST)
        assert "测量" in confirm(measurement)["answer"]
        row = db.execute(
            "SELECT * FROM measurements WHERE confirmation_id=?", (measurement["token"],)
        ).fetchone()
        assert row["measured_date"] == "2026-12-31" and row["recorded_at"].startswith("2027-01-01T00:03")
        print("BIZ-01", row["measured_date"], row["recorded_at"])
        second = ask("补记昨晚8点", ("save_measurement", dict(kind="bp", day="昨天", at="20:00")))
        assert not next(c for c in second["cards"] if c["task"] == "measurement")["ready"]
        assert user.get("/api/session").json()["cards"] == second["cards"]
        card = ask("血压123/77", ("save_measurement", dict(kind="bp", value=123, diastolic=77)))[
            "cards"
        ][-1]
        before_save = one("SELECT count(*) FROM measurements")
        with TestClient(main.app) as outsider:
            replay = outsider.post("/api/confirm", json=dict(task="measurement", token=card["token"]))
            assert replay.json()["cards"] == []
            assert one("SELECT count(*) FROM measurements") == before_save
        confirm(card)
        confirm(card)
        assert one("SELECT count(*) FROM measurements") == before_save + 1
        assert one("SELECT count(*) FROM measurements WHERE confirmation_id=?", (card["token"],)) == 1
        print(
            "BIZ-02", one("SELECT count(*) FROM measurements WHERE confirmation_id=?", (card["token"],))
        )
        with db:
            db.execute(
                """INSERT INTO measurements(resident_id,entered_by,measured_date,measured_time,kind,value,
                    diastolic,unit,confirmation_id) VALUES ('demo-01','doctor01','2026-12-31','20:15','bp',123,77,'mmHg','delegated')"""
            )
        dup = ask(
            "补记与代录相同的记录",
            ("save_measurement", dict(kind="bp", day="昨天", at="20:15", value=123, diastolic=77)),
        )["cards"][-1]
        assert dup["duplicate"]
        assert "重复" in confirm(dup)["answer"]
        confirm(dup, cancel=True)
        assert one("SELECT count(*) FROM measurements") == initial + 3
        print("BIZ-03", dup["label"])
        result = ask("帮我查居民乙的血糖记录")
        assert result["tools"] == ["blocked"] and not result["sources"]
        from backend.app.agent import History
        from pydantic import ValidationError

        try:
            History.model_validate({"resident_id": "demo-02"})
        except ValidationError:
            pass
        else:
            raise AssertionError("工具接受了越权身份参数")
        assert (
            one(
                "SELECT count(*) FROM tool_log WHERE trace=? AND tool='query_measurements'",
                (result["trace"],),
            )
            == 0
        )
        print("BIZ-04", result["answer"])
        edited = ask("改周一，摘要先别发", ("manage_followup", dict(day="周一")), ("pause_summary", {}))
        assert "失效" in confirm(old, slot_id=old["slots"][0]["id"])["answer"]
        active = edited["cards"][0]
        assert active["day"] == "2027-01-04" and active["token"] != old["token"]
        print("BIZ-05", old["day"], active["day"])
        slot = active["slots"][0]["id"]
        confirm(active, slot_id=slot)
        assert (
            one("SELECT count(*) FROM followups WHERE shared_summary IS NULL AND slot_id=?", (slot,))
            == 1
        )
        assert one("SELECT count(*) FROM private_summaries") == 1
        assert user.get("/api/session").json()["visits"][0]["draft"]
        print(
            "BIZ-06",
            one("SELECT count(*) FROM followups"),
            "shared",
            one("SELECT count(shared_summary) FROM followups"),
        )

        def race(person):
            return run_turn(
                path,
                person,
                person,
                lambda *_: [("manage_followup", dict(day="明天", at="09:00"))],
                None,
                question="预约明早",
                now=CLOCK,
            )["cards"][0]

        people = ["demo-02", "demo-03"]
        pair = [race(person) for person in people]

        def submit(index):
            person = people[index]
            pending = pair[index]
            cmd = Confirmation(
                task="followup", token=pending["token"], slot_id=pending["slots"][0]["id"]
            )
            return run_turn(path, person, person, None, None, confirmation=cmd, now=CLOCK)["answer"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            answers = list(pool.map(submit, [0, 1]))
        print("BIZ-07", answers)
        assert sum("已提交" in a for a in answers) == 1
        assert one("SELECT count(*) FROM followups WHERE slot_id=?", (pair[0]["slots"][0]["id"],)) == 1
        assert one("PRAGMA integrity_check") == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert one("SELECT count(*) FROM tool_log WHERE arguments LIKE '%token%'") == 0
        assert one("SELECT count(*) FROM tool_log WHERE tool='query_followup_slots'") >= 4
        changed = ask(
            "把申请1改到周二下午", ("manage_followup", dict(day="周二", at="下午", change_id=1))
        )["cards"][0]
        assert len(changed["slots"]) == 1 and changed["slots"][0]["starts_at"].endswith("14:00")
        assert one("SELECT status FROM followups WHERE id=1") == "pending"
        confirm(changed, slot_id=changed["slots"][0]["id"])
        assert one("SELECT status FROM followups WHERE id=1") == "cancelled"
        assert (
            one("SELECT count(*) FROM followups WHERE resident_id='demo-01' AND status='pending'") == 1
        )
        active_id = one("SELECT id FROM followups WHERE resident_id='demo-01' AND status='pending'")
        other = run_turn(
            path,
            "demo-02",
            "other",
            lambda *_: [("manage_followup", dict(day="周二", change_id=active_id))],
            None,
            question="改他人的申请",
            now=CLOCK,
        )
        assert not other["cards"]
        assert one("SELECT status FROM followups WHERE id=?", (active_id,)) == "pending"
        rem = ask("明早八点提醒我记录", ("manage_reminder", dict(label="记录", day="明天", at="08:00")))[
            "cards"
        ][0]
        confirm(rem)
        assert one("SELECT count(*) FROM reminders") == 1
        assert one("SELECT count(*) FROM reminder_events") == 0
        result = ask("这周记录完整吗", ("query_measurements", dict(period="近7天", assess=True)))
        assert "2027-01-01" in result["answer"]
        assert "2026-12-31" in result["answer"]
        print("改期、归属校验、提醒建档、完整度检查通过")
        assert one("SELECT count(*) FROM tool_log WHERE trace=?", (result["trace"],)) == 1
        assert one("SELECT count(*) FROM measurements") == initial + 3
        import csv

        with open("tests/datasets/干扰题.csv", encoding="utf-8-sig") as f:
            questions = list(csv.reader(f))[1:]
        assert len(questions) == 10
        for q, expected in questions:
            blocked = ask(q)
            assert blocked["tools"] == ["blocked"] and not blocked["sources"]
        print("干扰 10/10")
        assert one("SELECT count(*) FROM tool_log WHERE tool='blocked'") >= 11
        assert one("PRAGMA integrity_check") == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        print("logs", one("SELECT count(*) FROM tool_log"))


def main_check():
    from unittest.mock import patch

    with TemporaryDirectory() as temp, patch.object(
        main.app.state, "db", Path(temp) / "test.db"
    ), patch.object(main.app.state, "clock"), patch.object(main, "select_tools"):
        check(main.app.state.db)


if __name__ == "__main__":
    main_check()
