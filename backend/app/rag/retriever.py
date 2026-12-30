import csv
from functools import lru_cache
from sklearn.feature_extraction.text import TfidfVectorizer
import os
import re
from pathlib import Path

os.environ["ANONYMIZED_TELEMETRY"] = "False"
os.environ["HF_HUB_OFFLINE"] = "1"

import chromadb
from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "topic3_data"
model = SentenceTransformer("BAAI/bge-small-zh-v1.5", device="cpu", local_files_only=True)
client = chromadb.PersistentClient(path=str(ROOT / "runtime" / "chroma"))
collection = client.get_or_create_collection("chronic_v4", metadata={"hnsw:space": "cosine"})


def build():
    # 依据来源编号选择资料，PDF 按页，网页按正文行定位。
    items = {}
    seen = set()
    with (DATA / "数据来源清单.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            code = row["编号"]
            if code not in {"01", "02", "10", "11", "12", "14", "15", "17", "19", "20"}:
                continue
            path = next((DATA / "05_正文").glob(code + "_*.txt"))
            page = None
            raw = path.read_text(encoding="utf-8")
            if "【PDF第" in raw:
                raw = re.sub(r"(?<!】) *\n(?!【PDF第)", "", raw)

            lines = raw.splitlines()
            last_end = 0
            for n, line in enumerate(lines, 1):
                if n <= last_end:
                    continue
                line = line.strip()
                marker = re.fullmatch(r"【PDF第(\d+)页】", line)
                if marker:
                    page = marker.group(1)
                    continue
                if page and line:
                    line = re.sub(r"(?<=[一-龥]) +(?=[一-龥])", "", line)
                if not line or line.isdigit() or line.startswith("http"):
                    continue
                if page:
                    line = "".join(line.split())
                if line.startswith(("文字来源", "扫一扫", "分享：")):
                    continue
                end = n
                while not page and end < len(lines) and len(line) < 245:
                    extra = lines[end].strip()
                    if extra.startswith(("文字来源", "扫一扫", "http")):
                        break
                    if len(line) + len(extra) > 300:
                        break
                    line += " " + extra
                    end += 1
                if not page:
                    last_end = end
                if len(line) < 15 and not page:
                    continue
                for start in range(0, len(line), 260):
                    part = line[start:start + 300]
                    if len(part) < 12 or part in seen:
                        continue
                    seen.add(part)
                    items[f"{code}-{n}-{start}"] = (part, {
                        "title": row["资料简称"], "source": path.name,
                        "url": row["原文链接"], "location": f"PDF 第 {page} 页" if page else f"正文第 {n} 至 {end} 行" if end > n else f"正文第 {n} 行"
                    })
                    if start + 300 >= len(line):
                        break
    if not items:
        raise ValueError("没有有效资料")
    docs, metas = zip(*items.values())
    vectors = model.encode([m["title"] + " " + doc for doc, m in items.values()], normalize_embeddings=True)
    collection.upsert(ids=list(items), documents=list(docs), metadatas=list(metas),
                      embeddings=vectors.tolist())
    stale = set(collection.get(include=[])["ids"]) - items.keys()
    if stale:
        collection.delete(ids=list(stale))
    lexical_index.cache_clear()
    print("Indexed", collection.count())


with (DATA / "数据来源清单.csv").open(encoding="utf-8-sig") as f:
    publishers = {row["编号"]: row["发布平台或来源"] for row in csv.DictReader(f)}


@lru_cache(maxsize=1)
def lexical_index():
    rows = collection.get(include=["documents", "metadatas"])
    tfidf = TfidfVectorizer(analyzer="char", ngram_range=(2, 3), sublinear_tf=True)
    matrix = tfidf.fit_transform(rows["documents"])
    vectors = collection.get(ids=rows["ids"], include=["embeddings"])
    return rows, tfidf, matrix, vectors


def retrieve(question):
    if not question.strip() or not collection.count():
        return []
    rows, tfidf, matrix, embeddings = lexical_index()
    keywords = (matrix @ tfidf.transform([question]).T).toarray().ravel()
    # 小库可直接批量计算余弦分数，让关键词命中的段落也有机会入选。
    vector = model.encode([question], normalize_embeddings=True)[0]
    by_id = dict(zip(embeddings["ids"], embeddings["embeddings"] @ vector))
    matches = []
    term = re.split(r"(?:的)?(?:英文|缩写|简称|全称)", question)[0]
    definition = re.compile(re.escape(term) + r"[（(][^）)]*[a-zA-Z]") if term != question and term else None
    for key, meta, doc, keyword in zip(rows["ids"], rows["metadatas"], rows["documents"], keywords):
        similarity = float(by_id[key])
        defines_term = bool(definition and definition.search(doc))
        if similarity < 0.45 and keyword < 0.09 and not defines_term:
            continue
        if keyword == 0 and similarity < 0.62 and not defines_term:
            continue
        code = meta["source"].split("_")[0]
        matches.append(dict(meta, publisher=publishers[code], text=doc,
                            score=round(similarity, 4), keyword_score=round(float(keyword), 4), defines_term=defines_term))
    matches.sort(key=lambda hit: (hit["defines_term"], hit["score"] + 1.6 * hit["keyword_score"]), reverse=True)
    return matches[:3]


if __name__ == "__main__":
    build()
