#!/usr/bin/env python3
"""init_glasscat.py — 自动扫描本机 Zemax Glasscat 最新四厂目录，准备 PATENT_GLASS_DIR 并输出标准 gcat JSON。

用法：
  python scripts/init_glasscat.py
  python scripts/init_glasscat.py --out E:/Download/patent_specs/_glasscat_latest --json gcat.json
"""
import argparse
import json
import os
import re
import shutil
import sys

DEFAULT_SRC = r"E:\Documents\Zemax\Glasscat"
DEFAULT_OUT = r"E:\Download\patent_specs\_glasscat_latest"

# 每厂匹配规则：优先带日期数字的最新文件，避开 2019/自带裸名 (HOYA.AGF / OHARA.AGF 等) 和 include_obsolete
VENDOR_PATTERNS = {
    "HIKARI": (r"^NIKON-HIKARI(\d{6,8})\.agf$", r"^NIKON-HIKARI\.agf$"),
    "HOYA":   (r"^HOYA(\d{6,8})\.agf$",         r"^HOYA\.agf$"),
    "OHARA":  (r"^OHARA[_-](\d{6,8})(?:_CATALOG)?\.agf$", r"^OHARA\.agf$"),
    "CDGM":   (r"^CDGM(?:[-_]ZEMAX)?(\d{6,8})\.agf$",     r"^CDGM\.agf$"),
}


def pick_latest(src_dir):
    files = os.listdir(src_dir)
    picked = {}
    for vendor, (dated_re, fallback_re) in VENDOR_PATTERNS.items():
        best = None
        for f in files:
            m = re.match(dated_re, f, re.IGNORECASE)
            if m:
                stamp = m.group(1)
                # 6 位 YYMMDD 归一成 YYYYMMDD 便于比较
                norm = ("20" + stamp) if len(stamp) == 6 else stamp
                key = (norm, f.lower())
                if best is None or key > best[0]:
                    best = (key, f)
        if best is None:
            for f in files:
                if re.match(fallback_re, f, re.IGNORECASE):
                    best = (("00000000", f.lower()), f)
                    break
        if best is None:
            raise FileNotFoundError(f"在 {src_dir} 中找不到 {vendor} 目录文件")
        picked[vendor] = best[1]
    return picked


def main():
    ap = argparse.ArgumentParser(description="准备最新四厂玻璃目录并输出 zmx.gcat 映射")
    ap.add_argument("--src", default=DEFAULT_SRC, help=f"Zemax Glasscat 源目录 (默认 {DEFAULT_SRC})")
    ap.add_argument("--out", default=DEFAULT_OUT, help=f"输出暂存目录 (默认 {DEFAULT_OUT})")
    ap.add_argument("--json", default="", help="可选：把 gcat 映射另存为 JSON 文件")
    args = ap.parse_args()

    if not os.path.isdir(args.src):
        sys.exit(f"错误：玻璃库源目录不存在：{args.src}")

    picked = pick_latest(args.src)
    os.makedirs(args.out, exist_ok=True)

    gcat = {}
    copied = []
    for vendor, fname in picked.items():
        src_p = os.path.join(args.src, fname)
        dst_p = os.path.join(args.out, f"{vendor}.AGF")
        gcat[vendor] = os.path.splitext(fname)[0]
        need = True
        if os.path.exists(dst_p):
            st_s, st_d = os.stat(src_p), os.stat(dst_p)
            if st_s.st_size == st_d.st_size and int(st_s.st_mtime) == int(st_d.st_mtime):
                need = False
        if need:
            shutil.copy2(src_p, dst_p)
            copied.append(f"{vendor}.AGF <- {fname}")

    manifest = {
        "source_dir": args.src,
        "staging_dir": args.out,
        "gcat": gcat,
        "files": picked,
    }
    manifest_p = os.path.join(args.out, "gcat_manifest.json")
    with open(manifest_p, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(gcat, fh, ensure_ascii=False, indent=2)

    print(f"PATENT_GLASS_DIR = {args.out}")
    print("zmx.gcat =", json.dumps(gcat, ensure_ascii=False))
    if copied:
        print("已同步：", "; ".join(copied))
    else:
        print("目录已是最新，无需重拷。")


if __name__ == "__main__":
    main()
