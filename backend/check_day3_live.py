"""显式运行会向项目配置的云端模型发送虚构演示问题和检索片段。"""

from backend.app import main
from backend.app.business import connect
from backend.check_day3 import CLOCK
from tempfile import TemporaryDirectory
from pathlib import Path
from fastapi.testclient import TestClient
from contextlib import closing
import re

if __name__ == "__main__":
    if not main.client:
        raise RuntimeError("请先配置云端模型")
    with TemporaryDirectory() as temp:
        main.app.state.db = Path(temp) / "live.db"
        main.app.state.clock = lambda: CLOCK
        with TestClient(main.app) as user, closing(connect(main.app.state.db)) as db:
            user.get("/api/session").raise_for_status()

            def post(q):
                r = user.post("/api/chat", json={"question": q})
                r.raise_for_status()
                obj = r.json()
                print(q, obj["tools"], obj["answer"][:60], flush=True)
                return obj

            def click(c, **kwargs):
                r = user.post("/api/confirm", json=dict(task=c["task"], token=c["token"], **kwargs))
                r.raise_for_status()
                print(r.json()["answer"][:85], flush=True)
                return r.json()

            result = post("请补记昨天晚上八点的血压123/78，再查上周的血压，帮我约周五随访，摘要先别发。")
            cards = {c["task"]: c for c in result["cards"]}
            assert "measurement" in cards and "followup" in cards
            assert "query_measurements" in result["tools"]
            after = click(cards["measurement"])
            assert len(after["cards"]) == 1
            moved = post("原来的随访改到周一上午，暂时不要发送摘要。")
            current = moved["cards"][0]
            assert current["day"] == "2027-01-04"
            assert len(current["slots"]) == 1
            click(current, slot_id=current["slots"][0]["id"])
            assert db.execute("select count(*) from measurements").fetchone()[0] == 776
            assert (
                db.execute("select count(*) from followups where shared_summary is null").fetchone()[0]
                == 1
            )
            assert user.get("/api/session").json()["visits"][0]["draft"]
            print([r[0] for r in db.execute("select tool from tool_log order by id")], flush=True)
            knowledge = post("社区随访时怎么得到体质指数")
            print(knowledge["answer"][:320], len(knowledge["sources"]), flush=True)
            print([s["location"] for s in knowledge["sources"]])
            assert "search_knowledge" in knowledge["tools"] and knowledge["sources"]
            assert all(
                e in result["tools"]
                for e in ("save_measurement", "query_measurements", "manage_followup")
            )
            assert "09:00" in current["slots"][0]["starts_at"]
            refs = re.findall(r"\[(\d+)\]", knowledge["answer"])
            assert refs and all(1 <= int(n) <= len(knowledge["sources"]) for n in refs)
            assert any(
                h["source"].startswith("17_") and "体重" in h["text"] and f"[{i}]" in knowledge["answer"]
                for i, h in enumerate(knowledge["sources"], 1)
            )
            assert db.execute("SELECT count(*) FROM private_summaries").fetchone()[0] == 1
            assert (
                db.execute("SELECT count(*) FROM tool_log WHERE arguments LIKE '%token%'").fetchone()[0]
                == 0
            )
            print("模型选择、改期、写入、本人摘要、引用与工具日志检查通过")
