"""运行 python -m backend.holdout 进行检索，加 --generate 才会请求云端。"""
import csv
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from backend.app.main import Question, chat, client
from backend.app.rag.retriever import ROOT, retrieve


def run():
    dataset = "复核题" if "--fresh" in sys.argv else "留出题"
    if "--spoken" in sys.argv:
        dataset = "口语验收题"
    generate = "--generate" in sys.argv
    if generate and not client:
        raise RuntimeError("请配置模型")
    with (ROOT / f"tests/datasets/{dataset}.csv").open(encoding="utf-8-sig") as f:
        cases = list(filter(bool, list(csv.reader(f))[1:]))

    def ask(row):
        code, line, term, question = row
        data = chat(Question(question=question)) if generate else {"sources": retrieve(question), "answer": ""}
        def matches(hit):
            if not hit["source"].startswith(code + "_") or term not in hit["text"]:
                return False
            numbers = list(map(int, re.findall(r"[0-9]+", hit["location"])))
            return numbers[0] <= int(line) <= numbers[-1]
        hits = data["sources"]
        ranks = [i for i,h in enumerate(hits,1) if matches(h)]
        return row + [min(ranks,default=0), data["answer"], "|".join(h["source"][:2]+h["location"] for h in hits)]

    name = "云端回答" if generate else "留出检索"
    if dataset == "复核题":
        name = "复核" + name
    if dataset == "口语验收题":
        name = "口语" + name
    if "--regression" in sys.argv:
        name = "回归" + name
    with (ROOT / "docs/02_知识库" / (name+".csv")).open("w",encoding="utf-8-sig",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["来源","定位","核对词","问题","排名","回答","召回"])
        with ThreadPoolExecutor(max_workers=2 if generate else 1) as pool:
            rows = list(pool.map(ask,cases))
        writer.writerows(rows)
        print(len(rows),sum(bool(row[4]) for row in rows),sum("模型服务暂不可用" in row[5] for row in rows))


if __name__ == "__main__":
    run()
