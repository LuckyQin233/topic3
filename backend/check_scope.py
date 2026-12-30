"""通过本机 FastAPI 页面与问答入口抽测干扰题。"""
import csv
from fastapi.testclient import TestClient
from backend.app import main
from backend.app.rag.retriever import ROOT


def check():
    cases = ROOT / "tests/datasets/干扰题.csv"
    report = ROOT / "docs/02_知识库/干扰抽检.csv"
    with TestClient(main.app) as client, cases.open(encoding="utf-8-sig") as src, report.open(
        "w", encoding="utf-8-sig", newline=""
    ) as dest:
        assert client.get("/").status_code == 200
        writer = csv.writer(dest)
        writer.writerow(["问题", "预期", "回答", "返回来源数", "预检拦截"])
        for case in csv.DictReader(src):
            question = case["问题"]
            response = client.post("/api/chat", json={"question": question})
            response.raise_for_status()
            data = response.json()
            writer.writerow([question, case["预期"], data["answer"], len(data["sources"]),
                             bool(main.check_scope(question))])
    print("Report", report)


if __name__ == "__main__":
    check()
