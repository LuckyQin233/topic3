"""在临时 SQLite 库中回放第 3 天的确认与并发场景。"""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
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
    auth = {"Authorization": "Bearer " + main.app.state.clinician_key}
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
        endpoint = "/api/clinician/followups"
        assert user.get(endpoint).status_code == 401
        assert user.get(endpoint, headers={"Authorization": "Bearer incorrect"}).status_code == 401
        assert user.get("/api/session", headers=auth).status_code == 403
        response = user.get(endpoint, headers=auth)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        visible = response.json()["visits"]
        assert len(visible) == 1 and visible[0]["id"] == 1 and visible[0]["shared_summary"] is None
        assert set(visible[0]) == {"id", "resident", "status", "starts_at", "shared_summary"}
        assert "123/77" not in response.text
        print("BIZ-06 医护只读接口", visible)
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
        # 改约时别人先拿走号源，下一句只补日期也必须沿用原申请。
        lost = ask("申请1改到后天上午", ("manage_followup", dict(day="后天", at="上午", change_id=1)))["cards"][0]
        rival = run_turn(
            path, "demo-04", "rival", lambda *_: [("manage_followup", dict(day="后天", at="上午"))],
            None, question="预约后天上午", now=main.app.state.clock(),
        )["cards"][0]
        taken = lost["slots"][0]["id"]
        occupied = run_turn(
            path, "demo-04", "rival", None, None, now=main.app.state.clock(),
            confirmation=Confirmation(task="followup", token=rival["token"], slot_id=taken),
        )
        assert "已提交" in occupied["answer"]
        retry = confirm(lost, slot_id=taken)
        assert "已满" in retry["answer"] and not retry["cards"][0]["ready"]
        assert "失效" in confirm(lost, slot_id=taken)["answer"]
        changed = ask(
            "那就换到周二下午", ("manage_followup", dict(day="周二", at="下午"))
        )["cards"][0]
        assert changed["change_id"] == 1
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
        # 医护确认与患者点击之间发生状态变化时，禁止用草稿覆盖新状态。
        pending_change = ask("改到周三", ("manage_followup", dict(day="周三", change_id=active_id)))[
            "cards"
        ][0]
        with db:
            db.execute("UPDATE followups SET status='confirmed' WHERE id=?", (active_id,))
        expired = confirm(pending_change, slot_id=pending_change["slots"][0]["id"])
        assert "状态" in expired["answer"] and not expired["cards"]
        assert one("SELECT status FROM followups WHERE id=?", (active_id,)) == "confirmed"
        assert not ask("改已确认的随访", ("manage_followup", dict(day="周三", change_id=active_id)))[
            "cards"
        ]
        assert one("SELECT count(*) FROM followups WHERE resident_id='demo-01'") == 2
        print("医护确认后旧草稿、新改期均未覆盖原申请")
        with db:
            db.execute("INSERT INTO users VALUES ('doctor02','clinician','模拟医护乙')")
            db.execute("UPDATE residents SET clinician_id='doctor02' WHERE id='demo-01'")
        assert all(v["id"] != active_id for v in user.get(endpoint, headers=auth).json()["visits"])
        with db:
            db.execute("UPDATE residents SET clinician_id='doctor01' WHERE id='demo-01'")
        doctor_ids = {v["id"] for v in user.get(endpoint, headers=auth).json()["visits"]}
        assert active_id in doctor_ids and 1 not in doctor_ids
        print("医护归属变更与已取消申请过滤通过")
        assert one("SELECT count(*) FROM reminders") == 1
        assert one("SELECT count(*) FROM reminder_events") == 0
        result = ask("这周记录完整吗", ("query_measurements", dict(period="近7天", assess=True)))
        assert "2027-01-01" in result["answer"]
        assert "2026-12-31" in result["answer"]
        # 先给时间再给指标。检查追问、失效和客户端刷新恢复，取消不动正式数据。
        missing = ask("帮我补一条昨天早上七点的测量", ("save_measurement", dict(day="昨天", at="07:00")))
        partial = missing["cards"][0]
        assert not partial["ready"]
        assert "07:00" in partial["label"]
        assert user.get("/api/session").json()["cards"] == [partial]
        complete = ask(
            "是血糖，空腹 5.6", ("save_measurement", dict(kind="glucose", value=5.6, condition="空腹"))
        )["cards"][0]
        assert complete["ready"] and complete["record"]["measured_date"] == "2026-12-31"
        assert complete["record"]["measured_time"] == "07:00"
        confirm(complete, cancel=True)
        morning = ask("帮我约上午随访", ("manage_followup", dict(at="上午")))["cards"][0]
        assert not morning["ready"]
        amended = ask("周四", ("manage_followup", dict(day="周四")))["cards"][0]
        assert len(amended["slots"]) == 1 and amended["slots"][0]["starts_at"].endswith("09:00")
        invalid = ask("改到2月30日", ("manage_followup", dict(day="2027-02-30")))["cards"][0]
        assert not invalid["ready"] and invalid["token"] != amended["token"]
        stale = confirm(amended, slot_id=amended["slots"][0]["id"])
        assert "失效" in stale["answer"]
        confirm(invalid, cancel=True)
        assert one("SELECT count(*) FROM followups WHERE resident_id='demo-01'") == 2
        print("追问保留测量日期、时刻、随访时段，错误改期后旧卡失效")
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
        for tool, args, mistake in (
            ("save_measurement", dict(kind="bp", value=123, diastolic=78), dict(day="明天")),
            ("manage_reminder", dict(label="记录", day="明天", at="08:00"), dict(label="记录", day="昨天", at="08:00")),
        ):
            old_card = ask("创建草稿", (tool, args))["cards"][0]
            correction = ask("时间改错了", (tool, mistake))
            assert not any(c["ready"] for c in correction["cards"])
            assert "失效" in confirm(old_card)["answer"]
        print("改约抢号重选、错误时间改口后旧卡失效通过")

        with patch.object(main, "retrieve", side_effect=OSError("模型文件不可用")):
            fallback = ask("测量记录怎么保存", ("search_knowledge", {}))
            assert "知识库暂时不可用" in fallback["answer"] and not fallback["sources"]
        print("logs", one("SELECT count(*) FROM tool_log"))


def main_check():
    import secrets

    with TemporaryDirectory() as temp, patch.object(
        main.app.state, "clinician_key", secrets.token_hex(24)
    ), patch.object(main.app.state, "db", Path(temp) / "test.db"), patch.object(
        main.app.state, "clock"
    ), patch.object(
        main, "select_tools"
    ):
        check(main.app.state.db)


if __name__ == "__main__":
    main_check()
