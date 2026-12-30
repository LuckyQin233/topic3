"""现场随机抽检。指定 --seed 可复现抽题，不调用云端模型。"""
import argparse
import csv
import hashlib
import random
import re
import secrets

from backend.app.rag.retriever import ROOT, collection, retrieve


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=secrets.randbits(32))
    seed = parser.parse_args().seed
    with (ROOT / "tests/datasets/口语验收题.csv").open(encoding="utf-8-sig") as f:
        cases = list(csv.DictReader(f))
    sample = random.Random(seed).sample(list(enumerate(cases, 1)), 10)
    output = ROOT / f"docs/02_知识库/现场随机抽检_{seed}.csv"
    rows = []
    count = 0
    print("seed", seed, "chunks", collection.count())
    for num, case in sample:
        hits = retrieve(case["问题"])
        matched = False
        for rank, hit in enumerate(hits, 1):
            positions = [int(x) for x in re.findall(r"[0-9]+", hit["location"])]
            ok = (hit["source"].startswith(case["来源"] + "_")
                  and positions[0] <= int(case["定位"]) <= positions[-1]
                  and case["核对词"] in hit["text"])
            matched |= ok
            rows.append([num, *case.values(), rank, hit["title"], hit["location"],
                         hit["score"], "是" if ok else "否", hashlib.sha256(hit["text"][:60].encode()).hexdigest()])
        if not hits:
            rows.append([num, *case.values(), "", "", "", "", "否", "无召回"])
        count += matched
        print(num, case["问题"], matched)
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["原题号", *cases[0], "排名", "资料", "位置", "余弦相似度", "命中", "片段前60字SHA256"])
        writer.writerows(rows)
    print(count, "/10", output)


if __name__ == "__main__":
    main()
