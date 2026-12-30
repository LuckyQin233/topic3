"""在项目根目录执行 python -m backend.evaluate_retrieval。"""
import csv
import re
from pathlib import Path

from backend.app.rag.retriever import ROOT, DATA, collection, retrieve


def evaluate():
    output = ROOT / "docs/02_知识库/混合检索复测.csv"
    labels = ROOT / "tests/datasets/检索标注初稿.csv"
    lines = {p.name[:2]: p.read_text(encoding="utf-8-sig").splitlines()
             for p in (DATA / "05_正文").glob("*.txt")}
    with labels.open(encoding="utf-8-sig") as f:
        cases = list(csv.reader(f))[1:]
    results = []
    for number, question, code, line in filter(bool, cases):
        evidence = lines[code][int(line)-1].strip()
        if not evidence:
            raise ValueError(number)
        hits = retrieve(question)
        ranks = [i for i, hit in enumerate(hits, 1)
                 if hit["source"].startswith(code + "_") and evidence in hit["text"]]
        results.append([number, question, code, line, evidence, min(ranks, default=0),
                        " | ".join(h["source"][:2]+h["location"]+" "+str(h["score"]) for h in hits)])
    with output.open("w", encoding="utf-8-sig",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["题号","问题","资料","行","预期原文","命中排名","返回位置及分数"])
        writer.writerows(results)
    print("hits", sum(bool(r[5]) for r in results), len(results))
    print("miss", [r[0] for r in results if not r[5]])
    docs = collection.get(include=["documents"])["documents"]
    print("indexed",len(docs),"Chinese characters with overlap",sum(len(re.findall("[一-龥]",s)) for s in docs))


if __name__ == "__main__":
    evaluate()
