"""自然语言只提出工具请求。确认、身份、时钟与事务由后端管理。"""

import json
import re
import uuid
from contextlib import closing
from datetime import datetime
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from openai import OpenAIError
from pydantic import BaseModel, ConfigDict, Field

from .business import CST, ResidentTools, connect
from .safety import check_scope


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Measurement(Args):
    kind: Literal["bp", "glucose"] | None = None
    value: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    diastolic: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    unit: Literal["mmHg", "mmol/L"] | None = None
    day: str | None = None
    at: str | None = None
    condition: str | None = Field(default=None, min_length=1, max_length=24)


class History(Args):
    period: str = "近7天"
    kind: Literal["bp", "glucose"] | None = None
    condition: str | None = None
    assess: bool = False


class Slot(Args):
    day: str | None = None
    at: str | None = Field(default=None, pattern=r"^(?:上午|下午|(?:[01]\d|2[0-3]):[0-5]\d)$")


class Visit(Slot):
    change_id: int | None = Field(default=None, gt=0)


class Reminder(Args):
    label: str = Field(min_length=1, max_length=48)
    day: str
    at: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class Empty(Args):
    pass


class Confirmation(Args):
    task: Literal["measurement", "followup", "reminder"]
    token: str = Field(min_length=12, max_length=80)
    slot_id: str | None = None
    cancel: bool = False
    allow_duplicate: bool = False


# 函数名直接对应业务工具，检索由独立的知识问答节点完成。
TOOLS = {
    "search_knowledge": (Empty, "查询公开知识、操作方法和政策，不能查个人档案。"),
    "save_measurement": (
        Measurement,
        "补记或修正一条本人测量草稿。bp的value为高压，diastolic为低压，glucose的condition为测量条件。缺项留空。",
    ),
    "query_measurements": (
        History,
        "查本人记录，period为上周、近7天、近30天或单日。评估记录完整度时assess=true。",
    ),
    "query_followup_slots": (Slot, "仅询问随访空位时查询时段。"),
    "manage_followup": (
        Visit,
        "预约或修改待定随访。改已有申请时传change_id。仅选时段时传at。摘要默认暂缓。",
    ),
    "manage_reminder": (Reminder, "按已有安排建立一次性提醒草稿，需用户给出日期、时间和事项。"),
    "pause_summary": (Empty, "用户要求先不发随访摘要，保留私密草稿。"),
    "smalltalk": (Empty, "打招呼、致谢、询问助手功能。"),
    "clarify": (Empty, "请求含糊、越界或需要用户澄清。"),
}
SPECS = [
    dict(
        type="function",
        function=dict(name=name, description=desc, parameters=schema.model_json_schema()),
    )
    for name, (schema, desc) in TOOLS.items()
]


def plan(client, model, question, now, tasks):
    if client is None:
        return [("search_knowledge", {})]
    instructions = (
        "你为虚构居民选择工具。调用覆盖本轮所有独立意图的函数，每项一次，最多6次。"
        "只提取用户明确给出的信息，不猜日期、读数、时间或身份。日期保留今天、昨天、前天、明天、后天、周五、下周一等相对词或YYYY-MM-DD。"
        "随访说上午、下午时务必原样保存在at；其他明确时刻转换为HH:MM。只有高压和低压时推断bp。仅补参数时结合待办卡。"
        "问社区随访规范属于知识问答。预约、改期直接选manage_followup，后端会查空位。"
        "先不发摘要且要预约时同时调用manage_followup、pause_summary。只含确认词时请用户点卡。"
        "只允许查询本人记录，越权选择clarify。禁止诊断处方。所有写操作先拟草稿。"
    )
    result = client.with_options(timeout=25, max_retries=1).chat.completions.create(
        model=model,
        tools=SPECS,
        tool_choice="required",
        messages=[
            {"role": "system", "content": instructions + f"今天{now:%Y-%m-%d %H:%M}，待办类型{tasks}。"},
            {"role": "user", "content": question},
        ],
    )
    calls = result.choices[0].message.tool_calls or []
    if not 1 <= len(calls) <= 6:
        raise ValueError("工具选择无效")
    # 一条消息只改一笔预约。明确给出的宽时段是硬约束，防止模型遗漏或自行补具体时刻。
    periods = set(re.findall("上午|下午", question))
    only_visit = all(
        c.function.name in {"manage_followup", "query_followup_slots", "pause_summary"} for c in calls
    )
    requests = []
    for call in calls:
        name = call.function.name
        if name not in TOOLS:
            raise ValueError("未知工具")
        args = TOOLS[name][0].model_validate_json(call.function.arguments).model_dump()
        if only_visit and name in ("manage_followup", "query_followup_slots") and len(periods) == 1:
            window = next(iter(periods))
            if args["at"] in (None, "上午", "下午"):
                args["at"] = window
            elif args["at"] not in ("上午", "下午") and (args["at"] < "12:00") != (window == "上午"):
                raise ValueError("时段冲突")
        requests.append((name, args))
    return requests


class Turn(TypedDict):
    question: str
    tools: ResidentTools
    planner: object
    knowledge: object
    confirmation: Confirmation | None
    queue: list
    answers: list
    sources: list
    events: list
    trace: str
    snapshot: list
    cited: dict


def pending_fields(card):
    """只传待办类型和缺失的参数名，不传卡片内容或凭据。"""
    task = card["task"]
    if card["ready"]:
        return task + "（待确认）"
    if task == "followup":
        return task + ("（请改选）" if card.get("day") else "（缺日期）")
    record = card.get("record", {})
    kind = record.get("kind")
    if not kind:
        return task + "（缺类型及读数）"
    fields = ("value", "diastolic" if kind == "bp" else "condition")
    missing = [field for field in fields if record.get(field) is None]
    return f"{task}（{kind}，缺{','.join(missing)}）"


def route(state):
    question = state["question"]
    tools = state["tools"]
    refusal = check_scope(question)
    if refusal:
        return {"answers": [refusal], "events": ["blocked"]}
    if state["confirmation"]:
        return {"queue": [("confirm", state["confirmation"].model_dump())]}
    cards = tools.cards()
    if re.fullmatch(r"确认(?:保存|补记|随访|预约|提醒)?[。！!]?", question):
        return {
            "answers": ["请点击对应卡片确认，避免重复保存或选错时间。"],
            "events": ["confirm_required"],
        }
    try:
        queue = state["planner"](question, tools.now, [pending_fields(c) for c in cards])
    except (OpenAIError, ValueError, IndexError):
        return {
            "answers": ["暂时无法识别操作，请重新描述。也可以点击已有确认卡。"],
            "events": ["planner_error"],
        }
    if not queue or any(name not in TOOLS for name, _ in queue):
        return {"answers": ["请重新说明要办理的操作。"], "events": ["clarify"]}
    if len({name for name, _ in queue}) != len(queue):
        return {"answers": ["同类操作请逐笔办理，请先选择其中一笔。"], "events": ["clarify"]}
    if any(name == "clarify" for name, _ in queue):
        queue = [("clarify", {})]
    return {"queue": queue, "snapshot": cards}


def log_call(state, name, args, result):
    t = state["tools"]
    public = {k: v for k, v in args.items() if k != "token" and v is not None}
    t.db.execute(
        """INSERT INTO tool_log(trace,resident_id,tool,arguments,result,business_time)
                     VALUES (?,?,?,?,?,?)""",
        (
            state["trace"],
            t.person,
            name,
            json.dumps(public, ensure_ascii=False),
            result,
            t.now.isoformat(),
        ),
    )


def prepare(state):
    # 模型和向量计算全部在写锁之外执行。等待期间用户可能在另一标签页改口。
    cited = {}
    if any(name == "search_knowledge" for name, _ in state["queue"]):
        cited = state["knowledge"](state["question"])
    tools = state["tools"]
    tools.db.execute("BEGIN IMMEDIATE")
    if "snapshot" in state and state["snapshot"] != tools.cards():
        return {"queue": [], "answers": ["草稿已更新，请核对当前卡片后再操作。"], "events": ["stale"]}
    return {"cited": cited}


def execute(state):
    name, args = state["queue"][0]
    tools = state["tools"]
    sources = state["sources"]
    events = [name]
    try:
        if name == "search_knowledge":
            result = state["cited"]
            sources = result["sources"]
            answer = result["answer"]
        elif name == "pause_summary":
            answer = "摘要暂缓发送，仅本人可见。"
        elif name == "smalltalk":
            answer = "你好，我可以查慢病资料、补记测量、查历史、约随访或设置提醒。"
        elif name == "clarify":
            answer = "请说明要办理的本人事项，或补充日期、时刻和记录类型。"
        else:
            answer = getattr(tools, name)(**args)
            if isinstance(answer, list):
                answer = (
                    "可选时段：" + "、".join(r["starts_at"] for r in answer)
                    if answer
                    else "暂无可选时段，请换一天。"
                )
    except ValueError as exc:
        answer = "日期或时刻无法识别，请核对后重试。" if "isoformat" in str(exc) else str(exc)
    for slot_args, available in tools.slot_checks:
        log_call(state, "query_followup_slots", slot_args, json.dumps(available))
        events.insert(0, "query_followup_slots")
    tools.slot_checks.clear()
    if name == "search_knowledge":
        evidence = [
            {"source": h["source"], "location": h["location"], "score": h["score"]} for h in sources
        ]
        result_text = json.dumps({"citations": evidence, "answer": answer}, ensure_ascii=False)
    else:
        result_text = answer
    log_call(state, name, args, result_text)
    return {
        "queue": state["queue"][1:],
        "answers": state["answers"] + [answer],
        "events": state["events"] + events,
        "sources": sources,
    }


def next_step(state):
    return "execute" if state["queue"] else END


graph = StateGraph(Turn)
graph.add_node("route", route)
graph.add_node("execute", execute)
graph.add_edge(START, "route")
graph.add_node("prepare", prepare)
graph.add_edge("route", "prepare")
graph.add_conditional_edges("prepare", next_step)
graph.add_conditional_edges("execute", next_step)
agent = graph.compile()


def run_turn(path, resident, session, planner, knowledge, question="", confirmation=None, now=None):
    now = now or datetime.now(CST)
    trace = uuid.uuid4().hex
    with closing(connect(path)) as db, db:
        tools = ResidentTools(db, resident, session, now)
        state = agent.invoke(
            dict(
                question=question,
                tools=tools,
                planner=planner,
                knowledge=knowledge,
                confirmation=confirmation,
                queue=[],
                answers=[],
                sources=[],
                events=[],
                trace=trace,
            )
        )
        if not db.execute("SELECT 1 FROM tool_log WHERE trace=? LIMIT 1", (trace,)).fetchone():
            log_call(state, state["events"][0], {}, state["answers"][0])
        return dict(
            answer="\n".join(state["answers"]),
            sources=state["sources"],
            trace=trace,
            cards=tools.cards(),
            tools=state["events"],
        )
