"""课堂模拟居民的业务工具。所有方法共用当前请求的 SQLite 事务。"""

import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))
DB = Path(__file__).resolve().parents[2] / "runtime/day2_demo.db"
SCHEMA = Path(__file__).with_name("schema.sql")
LABELS = {"bp": "血压", "glucose": "血糖"}


def connect(path):
    db = sqlite3.connect(path, timeout=8)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize(path=DB):
    from backend.seed_demo import seed

    if not path.exists():
        seed(path)
    with closing(connect(path)) as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8-sig"))


def day_of(value, today):
    if value in ("今天", "昨天", "前天", "明天", "后天"):
        return today + timedelta(days=("前天", "昨天", "今天", "明天", "后天").index(value) - 2)
    weekday = re.fullmatch(r"(下|本)?(?:周|星期)([一二三四五六日天])", value)
    if weekday:
        gap = "一二三四五六日".index(weekday[2].replace("天", "日")) - today.weekday()
        if weekday[1] == "下" or (not weekday[1] and gap < 0):
            gap += 7
        return today + timedelta(days=gap)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("请填写具体日期，如 2027-01-04。")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError("该日期不存在，请重新核对。") from None


def reading(row):
    value = f"{row['value']:g}"
    if row["kind"] == "bp":
        value += f"/{row['diastolic']:g}"
    return f"{row['measured_date']} {row['measured_time'] or '时刻未填'} {row['condition'] or ''}{LABELS[row['kind']]} {value} {row['unit']}"


class ResidentTools:
    def __init__(self, db, resident, session, now):
        self.db = db
        self.person = resident
        self.session = session
        self.now = now
        self.slot_checks = []
        self.today = now.date()
        self.params = (session, resident)
        self.doctor = db.execute(
            "SELECT clinician_id FROM residents WHERE id=?", (resident,)
        ).fetchone()[0]

    def cards(self):
        rows = self.db.execute(
            "SELECT * FROM drafts WHERE session=? AND resident_id=? ORDER BY task", self.params
        )
        return [dict(task=r["task"], token=r["token"], **json.loads(r["payload"])) for r in rows]

    def draft(self, task):
        return next((c for c in self.cards() if c["task"] == task), {})

    def stage(self, task, **data):
        self.db.execute(
            """INSERT INTO drafts VALUES (?,?,?,?,?)
            ON CONFLICT(session,resident_id,task) DO UPDATE SET token=excluded.token,payload=excluded.payload""",
            (*self.params, task, secrets.token_urlsafe(20), json.dumps(data, ensure_ascii=False)),
        )

    def clear(self, task):
        self.db.execute(
            "DELETE FROM drafts WHERE session=? AND resident_id=? AND task=?", (*self.params, task)
        )

    def save_measurement(
        self, kind=None, value=None, diastolic=None, day=None, at=None, condition=None, unit=None
    ):
        prior = self.draft("measurement").get("record", {})
        # 本轮修改即作废旧凭据，校验失败时不能再确认旧数值。
        if prior:
            self.clear("measurement")
        if kind and prior.get("kind") and kind != prior["kind"]:
            prior = {}
        kind = kind or prior.get("kind")
        when = (
            day_of(day, self.today)
            if day
            else date.fromisoformat(prior.get("measured_date", str(self.today)))
        )
        at = at or prior.get("measured_time")
        if at and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", at):
            raise ValueError("请用 24 小时制填写时刻，例如 08:30。")
        if when > self.today or (
            at and datetime.combine(when, time.fromisoformat(at)) > self.now.replace(tzinfo=None)
        ):
            raise ValueError("测量时间晚于当前时间，请重新核对。")
        if not kind:
            # 类型不明时仅保留已核对的时间信息，等居民明确说明读数含义及单位。
            known = {"measured_date": str(when), "measured_time": at}
            label = f"{when} {at or ''} · 待补充测量类型和读数"
            self.stage("measurement", record=known, label=label, ready=False)
            return "请说明测量类型，并补充血压或血糖读数。"
        expected = "mmHg" if kind == "bp" else "mmol/L"
        if unit and unit != expected:
            raise ValueError(f"请核实单位，本演示按 {expected} 录入。")
        record = dict(
            kind=kind,
            value=value if value is not None else prior.get("value"),
            diastolic=diastolic if diastolic is not None else prior.get("diastolic"),
            measured_date=str(when),
            measured_time=at,
            unit=expected,
            condition=condition or prior.get("condition"),
        )
        missing = [
            label
            for field, label in (
                ("value", "高压" if kind == "bp" else "血糖值"),
                ("diastolic", "低压") if kind == "bp" else ("condition", "测量条件（如空腹、餐后）"),
            )
            if record[field] is None
        ]
        if kind == "glucose" and record["diastolic"] is not None:
            raise ValueError("血糖只填一个读数，请重新核对。")
        if missing:
            msg = "请补充" + "、".join(missing) + "。"
            self.stage("measurement", record=record, label=msg, ready=False)
            return msg
        repeat = self.find_duplicate(record)
        label = reading(record)
        if repeat:
            label += (
                " · 疑似重复（已有" + ("本人记录" if repeat[0] == self.person else "社区代录") + "）"
            )
        self.stage("measurement", record=record, label=label, ready=True, duplicate=bool(repeat))
        return "请核对测量卡。" if not repeat else "找到相同读数，请选择取消或仍然保存。"

    def find_duplicate(self, record):
        return self.db.execute(
            """SELECT entered_by FROM measurements WHERE resident_id=? AND kind=?
            AND measured_date=? AND measured_time IS ? AND value=? AND diastolic IS ? AND condition IS ?""",
            (
                self.person,
                record["kind"],
                record["measured_date"],
                record["measured_time"],
                record["value"],
                record["diastolic"],
                record["condition"],
            ),
        ).fetchone()

    def query_measurements(self, period="近7天", kind=None, condition=None, assess=False):
        end = self.today
        if period == "上周":
            end -= timedelta(days=end.weekday() + 1)
            start = end - timedelta(days=6)
        elif period in ("近7天", "近30天"):
            start = end - timedelta(days=6 if period == "近7天" else 29)
        else:
            start = end = day_of(period, self.today)
        rows = self.db.execute(
            """SELECT * FROM measurements WHERE resident_id=? AND measured_date BETWEEN ? AND ?
            AND (? IS NULL OR kind=?) AND (? IS NULL OR condition=?)
            ORDER BY measured_date DESC, measured_time DESC, id DESC""",
            (self.person, str(start), str(end), kind, kind, condition, condition),
        ).fetchall()
        days = {r["measured_date"] for r in rows}
        gaps = [
            str(start + timedelta(days=i))
            for i in range((end - start).days + 1)
            if str(start + timedelta(days=i)) not in days
        ]
        heading = f"{start} 至 {end}，共 {len(rows)} 条，覆盖 {len(days)} 天。"
        if assess or gaps:
            heading += "缺记录日期：" + ("、".join(gaps) or "无") + "。"
        return "\n".join(
            [heading]
            + [
                reading(r) + (" · 本人" if r["entered_by"] == self.person else " · 社区代录")
                for r in rows
            ]
        )

    def query_followup_slots(self, day=None, at=None):
        if not day:
            return "想约哪一天随访？"
        when = day_of(day, self.today)
        if not self.today <= when <= self.today + timedelta(days=14):
            raise ValueError("演示可选今天起 15 天内的时段，请换个日期。")
        for clock in ("09:00", "14:00"):
            starts = f"{when} {clock}"
            self.db.execute(
                "INSERT OR IGNORE INTO slots VALUES (?,?,?)",
                (self.doctor + "-" + starts, self.doctor, starts),
            )
        available = self.db.execute(
            """SELECT id, starts_at FROM slots WHERE clinician_id=?
            AND date(starts_at)=? AND starts_at>? AND NOT EXISTS
            (SELECT 1 FROM followups WHERE slot_id=slots.id AND status!='cancelled') ORDER BY starts_at""",
            (self.doctor, str(when), self.now.strftime("%Y-%m-%d %H:%M")),
        ).fetchall()
        if at in ("上午", "下午"):
            return [dict(r) for r in available if (r["starts_at"][-5:] < "12:00") == (at == "上午")]
        return [dict(r) for r in available if not at or r["starts_at"].endswith(at)]

    def manage_followup(self, day=None, at=None, change_id=None):
        old = self.draft("followup")
        if change_id is None:
            change_id = old.get("change_id")
        if (
            change_id
            and not self.db.execute(
                """SELECT id FROM followups WHERE resident_id=? AND id=?
                AND status='pending'""",
                (self.person, change_id),
            ).fetchone()
        ):
            self.clear("followup")
            return "只能改期本人待确认的随访，请核对申请号和状态。"
        at = at or old.get("at")
        day = day or old.get("day")
        if not day:
            label = "待补充随访日期" + (f" · {at}" if at else "")
            self.stage("followup", change_id=change_id, at=at, label=label, ready=False)
            return "请告诉我随访日期，例如周五。"
        try:
            when = str(day_of(day, self.today))
            slots = self.query_followup_slots(when, at)
        except ValueError:
            # 改口即使指向无效日期，也必须作废旧确认凭据。
            self.stage("followup", change_id=change_id, at=at, label="请重新填写随访日期", ready=False)
            raise
        self.slot_checks.append(({"day": when, "at": at}, slots))
        if not slots:
            self.stage("followup", day=when, at=at, change_id=change_id, label=f"{when} · 待改选", ready=False)
            return f"{when} 该时段暂无空位，请改选日期或时间。"
        label = ("改期申请" + str(change_id) if change_id else "申请随访") + " · " + when
        self.stage(
            "followup", day=when, at=at, slots=slots, label=label, change_id=change_id, ready=True
        )
        return (
            label
            + "，可选 "
            + "、".join(s["starts_at"][-5:] for s in slots)
            + "。请点选确认，摘要保留在本人草稿。"
        )

    def manage_reminder(self, label, day, at):
        self.clear("reminder")
        when = datetime.combine(day_of(day, self.today), time.fromisoformat(at), tzinfo=CST)
        if when <= self.now:
            raise ValueError("请提供未来的提醒日期和时刻。")
        self.stage(
            "reminder",
            label=f"{when:%Y-%m-%d %H:%M} {label}",
            content=label,
            due=when.isoformat(),
            ready=True,
        )
        return "已生成一次性站内提醒草稿，请核对。"

    def confirm(self, task, token, slot_id=None, cancel=False, allow_duplicate=False):
        card = self.draft(task)
        if not card or card["token"] != token:
            return "该确认卡已处理或已失效，请核对最新记录。"
        if cancel:
            self.clear(task)
            return "已取消这张草稿。"
        if not card["ready"]:
            return "请先补齐信息。"
        if task == "measurement":
            record = card["record"]
            if card["duplicate"] and not allow_duplicate:
                return "疑似重复，请明确选择是否仍然保存。"
            if not card["duplicate"] and self.find_duplicate(record):
                self.stage(
                    task,
                    record=record,
                    label=reading(record) + " · 疑似重复",
                    ready=True,
                    duplicate=True,
                )
                return "刚发现相同记录，请重新核对。"
            cursor = self.db.execute(
                """INSERT INTO measurements
                (resident_id,entered_by,measured_date,measured_time,recorded_at,kind,value,diastolic,unit,condition,confirmation_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    self.person,
                    self.person,
                    record["measured_date"],
                    record["measured_time"],
                    self.now.isoformat(),
                    record["kind"],
                    record["value"],
                    record["diastolic"],
                    record["unit"],
                    record["condition"],
                    token,
                ),
            )
            message = f"已保存测量记录 #{cursor.lastrowid}，{reading(record)}。"
        elif task == "followup":
            selected = next((s for s in card["slots"] if s["id"] == slot_id), None)
            if not selected:
                raise ValueError("请选择当前确认卡上的时段。")
            slots = []
            if day_of(card["day"], self.today) >= self.today:
                slots = self.query_followup_slots(card["day"])
                self.slot_checks.append(({"day": card["day"]}, slots))
            if selected not in slots:
                # 保留改期目标，不让下一轮补充日期变成新预约。
                self.stage(
                    task, change_id=card["change_id"], at=card.get("at"),
                    label="请重新选择随访日期和时段", ready=False,
                )
                return "该时段已满或已过期，请重新选择日期和时段。"
            if card["change_id"]:
                changed = self.db.execute(
                    """UPDATE followups SET status='cancelled'
                    WHERE id=? AND resident_id=? AND status='pending'""",
                    (card["change_id"], self.person),
                )
                if not changed.rowcount:
                    self.clear(task)
                    return "原申请状态已变化，请重新核对。"
            cursor = self.db.execute(
                """INSERT INTO followups(resident_id,slot_id,status,confirmation_id)
                VALUES (?,?,'pending',?)""",
                (self.person, slot_id, token),
            )
            records = self.query_measurements("近7天")
            self.db.execute(
                "INSERT INTO private_summaries(followup_id,resident_id,content) VALUES (?,?,?)",
                (cursor.lastrowid, self.person, records),
            )
            message = f"已提交随访申请 #{cursor.lastrowid}，{selected['starts_at']}，等待医护确认。摘要未发送。"
        else:
            if datetime.fromisoformat(card["due"]) <= self.now:
                self.clear(task)
                return "提醒时间已过，请重新设置。"
            cursor = self.db.execute(
                "INSERT INTO reminders(resident_id,label,due_at) VALUES (?,?,?)",
                (self.person, card["content"], card["due"]),
            )
            message = f"已保存站内提醒 #{cursor.lastrowid}，{card['label']}。"
        self.clear(task)
        return message
