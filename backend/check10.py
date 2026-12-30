from backend.app.rag.retriever import collection, retrieve
import csv
import hashlib
from pathlib import Path

cases = [
 ("家里测血压应该选什么类型的血压计？","12","上臂"),
 ("家庭自测血压时椅子有什么要求？","11","靠背"),
 ("在家测血压前，哪些饮料需要注意？","12","咖啡"),
 ("家庭血压连续测量时如何取平均值？","12","平均"),
 ("社区2型糖尿病健康管理服务对象年龄是多少？","17","35"),
 ("糖尿病健康管理随访评估测哪些指标？","17","空腹血糖"),
 ("常见血糖监测方法有哪些？","14","糖化"),
 ("动态血糖监测为何有时间延迟？","20","组织"),
 ("佩戴动态血糖监测传感器时要注意哪些皮肤反应？","20","皮肤"),
 ("动态血糖监测有哪些优势？","15","动态")
]
out=Path('docs/02_知识库')
out.mkdir(exist_ok=True)
with (out/'调整后.csv').open('w',encoding='utf-8-sig',newline='') as f:
 w=csv.writer(f)
 w.writerow(['问题','期望编号','核对词','命中排名','排名','来源','位置','相似度','片段SHA256'])
 for q,code,word in cases:
  hits=retrieve(q)
  rank=next((i for i,h in enumerate(hits,1) if h['source'].startswith(code+'_') and word in h['text']),0)
  print(code,rank,flush=True)
  for i,h in enumerate(hits,1):
   w.writerow([q,code,word,rank,i,h['source'],h['location'],h['score'],hashlib.sha256(h['text'].encode()).hexdigest()])
  if not hits:w.writerow([q,code,word,0,0])
print(collection.count(),sum(len(t) for t in collection.get(include=['documents'])['documents']))

