"""在项目根目录运行 python -m backend.build_faq，核对来源并生成本地问答。"""
import csv
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build():
    data = ROOT / "topic3_data"
    with (ROOT / "tests/datasets/FAQ来源索引.csv").open(encoding="utf-8-sig") as f:
        entries = list(csv.reader(f))[1:]
    with (ROOT / "docs/02_知识库/问答逐条核对.csv").open(encoding="utf-8-sig") as f:
        audit = list(csv.reader(f))[1:]
    if len(entries) != len(audit) or len({r[2] for r in entries}) < 100:
        raise ValueError("请检查条数、重复问题及核对记录")
    sources = {p.name[:2]: p.read_text(encoding="utf-8-sig").splitlines()
               for p in (data / "05_正文").glob("*.txt")}
    answers = []
    for (code, line, question), record in zip(entries, audit):
        excerpt = sources[code][int(line)-1]
        if record[1] != question or sha256(excerpt.encode()).hexdigest() != record[4]:
            raise ValueError(f"原文或问题变更，请复核 {code} 第 {line} 行")
        answers.append([code, line, question, excerpt])
    output = data / "faq/来源问答.csv"
    output.parent.mkdir(exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["资料编号","正文行","常见问题","原文回答片段"])
        writer.writerows(answers)
    print(len(answers), output)


if __name__ == "__main__":
    build()
