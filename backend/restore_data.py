"""从已获准使用的本地 topic3_data 目录校验并导入资料。"""
import argparse
import csv
import hashlib
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from backend.build_faq import ROOT, build


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def restore(source):
    target = ROOT / "topic3_data"
    with (target / "本地资料校验.csv").open(encoding="utf-8-sig") as f:
        entries = list(csv.reader(f))[1:]
    if len(entries) != 20 or len({r[2] for r in entries}) != 20:
        raise ValueError("清单应有十份原件和十份对应正文")
    with TemporaryDirectory(dir=target) as tmp:
        pending = []
        for code, _, name, checksum in entries:
            src = (source / name).resolve()
            dest = (target / name).resolve()
            if not src.is_relative_to(source) or not dest.is_relative_to(target):
                raise ValueError(f"路径超出资料目录 {name}")
            if dest.exists():
                if digest(dest) != checksum:
                    raise ValueError(f"本地版本不匹配，请核对 {name}")
                continue
            if not src.is_file():
                raise FileNotFoundError(f"缺少 {name}，请检查本地资料目录")
            staged = Path(tmp) / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            copyfile(src, staged)
            if digest(staged) != checksum:
                raise ValueError(f"{code} 校验失败 {name}")
            pending.append((staged, dest))
        for staged, dest in pending:
            dest.parent.mkdir(exist_ok=True)
            staged.rename(dest)
    print(f"校验通过 {len(entries)} 个文件，本次导入 {len(pending)} 个")
    build()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=ROOT / "topic3_data")
    restore(parser.parse_args().source.resolve())
