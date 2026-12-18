#!/usr/bin/env python3
"""next_batch.py — 自动联查进度表、lens-bench 库、Len_zmx_collect、p2p_index 与本地 Patent_PDF，输出去重待做派单表 (#7)。

用法示例：
  python scripts/next_batch.py --brand NIKON --type zoom --prio P1
  python scripts/next_batch.py --brand CANON --type zoom --has-pdf --limit 10
  python scripts/next_batch.py --brand SONY --type all --limit 15
"""
import argparse
import glob
import json
import os
import re
import sys

try:
    import openpyxl
except ImportError:
    sys.exit("缺少 openpyxl，请用 E:\\Python\\python.exe 运行")

DOWNLOAD = r"E:\Download"
META_PATH = r"E:\Download\lens-bench\lenses\meta.json"
PDF_ROOT = r"E:\Download\Patent_PDF"
P2P_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "p2p_index.json")

BRAND_SHEETS = {
    "NIKON":  ("尼康镜头", "尼康 Nikon"),
    "CANON":  ("佳能镜头", "佳能 Canon"),
    "SONY":   ("索尼镜头", "索尼 Sony"),
    "SIGMA":  ("适马镜头", "适马 Sigma"),
    "TAMRON": ("腾龙镜头", "腾龙 Tamron"),
    "FUJI":   ("富士镜头", "富士 Fujifilm"),
    "PENTAX": ("宾得镜头", "宾得 Pentax"),
    "LEICA":  ("徕卡镜头", "徕卡 Leica"),
}


def norm_pat(p):
    if not p:
        return ""
    s = str(p).upper().strip()
    s = re.sub(r"[^A-Z0-9]", "", s)
    s = re.sub(r"(A1|A2|B1|B2|A|B)$", "", s)
    # US004806000 -> US4806000（去掉国家代码后多余前导 0，便于对齐 p2p 与本地 PDF）
    s = re.sub(r"^(US|EP|DE)0+", r"\1", s)
    return s


def norm_name(s):
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def latest_excel():
    cands = []
    for p in glob.glob(os.path.join(DOWNLOAD, "镜头仿真进度表(*.xlsx")):
        m = re.search(r"\((\d{8})(?:-\d+)?\)\.xlsx$", p)
        if m:
            cands.append((m.group(1), p))
    if not cands:
        sys.exit(f"在 {DOWNLOAD} 找不到 镜头仿真进度表(YYYYMMDD).xlsx")
    cands.sort()
    return cands[-1][1]


def index_local_pdfs(root):
    idx = {}
    if not os.path.isdir(root):
        return idx
    for dp, _, files in os.walk(root):
        for f in files:
            if f.lower().endswith(".pdf"):
                key = norm_pat(os.path.splitext(f)[0])
                if key:
                    idx.setdefault(key, []).append(os.path.join(dp, f))
    return idx


def load_p2p(path):
    if not os.path.exists(path):
        return {}
    raw = json.load(open(path, encoding="utf-8"))
    out = {}
    items = raw if isinstance(raw, list) else (raw.values() if isinstance(raw, dict) else [])
    for it in items:
        if not isinstance(it, dict):
            continue
        pat = norm_pat(it.get("patent") or it.get("id") or "")
        if pat:
            out.setdefault(pat, []).append(it.get("example") or it.get("title") or it.get("name") or "hit")
    return out


def main():
    ap = argparse.ArgumentParser(description="对账进度表/库/PDF/p2p，生成去重待做派单清单")
    ap.add_argument("--brand", required=True, help="品牌: NIKON / CANON / SONY / SIGMA / TAMRON / FUJI / PENTAX / LEICA")
    ap.add_argument("--type", choices=("zoom", "prime", "all"), default="zoom", help="镜头类型（默认 zoom）")
    ap.add_argument("--prio", default="all", help="优先级筛选：P0 / P1 / P2 / P3 / all（默认 all）")
    ap.add_argument("--has-pdf", action="store_true", help="仅显示本地已找到对应专利 PDF 的条目")
    ap.add_argument("--include-no-patent", action="store_true", help="包含进度表标记「没专利」的条目")
    ap.add_argument("--excel", default="", help="手动指定进度表路径（默认自动取最新日期版）")
    ap.add_argument("--limit", type=int, default=20, help="最多显示条数（默认 20）")
    args = ap.parse_args()

    bkey = args.brand.upper()
    if bkey not in BRAND_SHEETS:
        sys.exit(f"不支持的品牌 {bkey}，可选：{', '.join(BRAND_SHEETS)}")
    sheet_name, meta_brand = BRAND_SHEETS[bkey]

    xlsx = args.excel or latest_excel()
    meta = json.load(open(META_PATH, encoding="utf-8"))["lenses"]
    # 建库内已上线集合（按标准化名 + 专利号双重匹配，自动折叠已完成专利的同光学换代款）
    done_names = set()
    done_slugs = set()
    done_pats = set()
    pat_re = re.compile(r"\b(?:US|JP|WO|EP|CN|DE)\s*[0-9][0-9,\-/ ]{4,16}[A-Z]?\d?\b", re.I)
    for slug, info in meta.items():
        if info.get("brand") == meta_brand or bkey.lower() in slug:
            done_slugs.add(norm_name(slug))
            done_names.add(norm_name(info.get("name", "")))
            done_names.add(norm_name((info.get("spec") or {}).get("fullName", "")))
            for txt in (info.get("originNote") or "", (info.get("spec") or {}).get("patent") or ""):
                for m in pat_re.findall(txt):
                    np_ = norm_pat(m)
                    if len(np_) >= 7:
                        done_pats.add(np_)

    pdf_idx = index_local_pdfs(PDF_ROOT)
    p2p_idx = load_p2p(P2P_PATH)

    wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    ws = wb[sheet_name]
    rows = list(ws.iter_rows(values_only=True))
    hdr = {str(v).strip(): idx for idx, v in enumerate(rows[0]) if v is not None}

    def col(r, name):
        i = hdr.get(name)
        return r[i] if (i is not None and i < len(r)) else None

    type_want = {"zoom": "变焦", "prime": "定焦", "all": None}[args.type]
    prio_want = None if args.prio.lower() == "all" else args.prio.upper()

    pending = []
    seen_pat = {}
    for r in rows[1:]:
        name = col(r, "产品全名")
        if not name:
            continue
        ltype = str(col(r, "类型") or "").strip()
        if type_want and ltype != type_want:
            continue
        prio = str(col(r, "优先级") or "").strip().upper()
        if prio_want and prio != prio_want:
            continue
        online = str(col(r, "是否上线") or "").strip()
        zmx_st = str(col(r, "②提交zmx") or "").strip()
        pat_st = str(col(r, "①找专利") or "").strip()
        if online == "已上线" or zmx_st == "完成":
            continue
        if (not args.include_no_patent) and ("没专利" in pat_st or "无专利" in pat_st):
            continue
        # 二次核对 lens-bench 实时库（补进度表滞后）
        nn = norm_name(name)
        nn_nobrand = norm_name(re.sub(r"^(Nikon|Canon|Sony|Sigma|Tamron)\s+", "", str(name), flags=re.I))
        if nn in done_names or nn_nobrand in done_names or nn in done_slugs:
            continue

        pat_raw = str(col(r, "专利号") or "").strip()
        # 多个专利号取第一个做主键查本地 PDF
        first_pat = re.split(r"[,;/\s]+", pat_raw)[0] if pat_raw else ""
        pk = norm_pat(first_pat)
        if pk and pk in done_pats:
            continue
        pdfs = pdf_idx.get(pk, []) if pk else []
        if not pdfs and pk:
            # 容错前缀匹配（要求两边均 ≥7 字符，杜绝匹配到无关短数字 PDF）
            for k, v in pdf_idx.items():
                if len(pk) >= 7 and len(k) >= 7 and (pk in k or k in pk):
                    pdfs = v; break
        if args.has_pdf and not pdfs:
            continue

        # 同专利去重（光学同源换代款折叠计数）
        if pk and pk in seen_pat:
            seen_pat[pk]["twins"].append(str(name))
            continue

        rec = {
            "prio": prio or "-",
            "name": str(name),
            "mount": str(col(r, "卡口") or "-"),
            "fmt": str(col(r, "画幅") or "-"),
            "type": ltype or "-",
            "eg": str(col(r, "片|组") or "-"),
            "pat": pat_raw or "-",
            "pdf": os.path.basename(pdfs[0]) if pdfs else "-",
            "p2p": "✓" if (pk and pk in p2p_idx) else "-",
            "twins": [],
            "note": str(col(r, "问题说明") or col(r, "备注") or "")[:45],
        }
        if pk:
            seen_pat[pk] = rec
        pending.append(rec)

    prio_rank = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    pending.sort(key=lambda x: (prio_rank.get(x["prio"], 9), 0 if x["pdf"] != "-" else 1, x["name"]))

    print(f"进度表: {os.path.basename(xlsx)} | 品牌: {sheet_name} | 类型: {args.type} | 优先级: {args.prio}")
    print(f"去重后待做共 {len(pending)} 支（其中已有本地 PDF: {sum(1 for x in pending if x['pdf'] != '-')} 支）\n")
    print("| # | 优先级 | 镜头 | 卡口/画幅 | 片\\|组 | 专利号 | 本地 PDF | p2p | 同光学/备注 |")
    print("|---:|---|---|---|---|---|---|---|---|")
    for idx, x in enumerate(pending[:args.limit], 1):
        extra = f"+{len(x['twins'])}同光学" if x["twins"] else ""
        if x["note"]:
            extra = (extra + " " + x["note"]).strip()
        print(f"| {idx} | {x['prio']} | {x['name']} | {x['mount']}/{x['fmt']} | {x['eg']} | {x['pat']} | {x['pdf']} | {x['p2p']} | {extra} |")


if __name__ == "__main__":
    main()
