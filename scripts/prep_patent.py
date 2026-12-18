#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prep_patent.py —— 专利 PDF 零 Token 本地预处理（文字层 / 无文字扫描件通用）。

一次本地运行完成原来需要 8–15 次工具调用与 6–10 次读图的准备工作：
  1. 查本地 p2p_index.json（自动识别对应量产镜头与实施例号）
  2. 检测 PDF 文字层与 MediaBox 尺寸，自动给出安全的 aptrace / layout_check --dpi
     （防止 2560x3300 pt 的 USPTO 位图 PDF 跑 600dpi OOM！）
  3. 有文字层 PDF：PyMuPDF 极速提取全文 (full_text.txt)，索引各实施例与表格/附图页码
  4. 无文字层 PDF：
     - 600px 快速结构扫描区分附图页 / 正文页 / 表格页
     - 低清快扫表格页定位各实施例页码范围
     - 仅对目标实施例页跑 1:1 高清分带 + 自动中缝分栏 RapidOCR (use_cls=False，保负号与全宽非球面表)
     - 自动标记疑似 OCR 瑕疵（指数漏负号、胶合面异号、序号跳号等）→ ocr_tables.txt
  5. 导出目标实施例断面图预览 fig_p<N>.png（并附推荐 --dpi / 候选 --crop），
     及备查表格图 table_p<N>.png（仅在 lensmath 核验不符时再读图，常规 0 读图！）
  6. 生成精简摘要 prep_brief.md（~60 行，供主流程或子代理直接开写 spec.json）

用法：
  E:\\Python\\python.exe scripts/prep_patent.py <in.pdf> -o <workdir> [--patent US20240192475] [--ex 1]
  E:\\Python\\python.exe scripts/prep_patent.py <in.pdf> -o <workdir> --pages 24-25 --fig-page 2
"""
import argparse
import json
import os
import re
import sys
import time
import numpy as np
import pymupdf

HERE = os.path.dirname(os.path.abspath(__file__))
P2P_CACHE = os.path.join(HERE, "p2p_index.json")

ORD_MAP = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
    "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10,
    "eleventh": 11, "twelfth": 12,
    "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5,
    "6th": 6, "7th": 7, "8th": 8, "9th": 9, "10th": 10,
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
    "１": 1, "２": 2, "３": 3, "４": 4, "５": 5, "６": 6, "７": 7, "８": 8, "９": 9,
}


def norm_patent_id(s):
    s = re.sub(r"\.pdf$", "", os.path.basename(s), flags=re.I)
    s = re.sub(r"[^A-Za-z0-9]", "", s).upper()
    # 去掉尾部公开/授权种类码 A, A1, A2, B1, B2, U (保留数字主体)
    m = re.match(r"^([A-Z]{2}\d+)(?:[ABU]\d?)?$", s)
    return m.group(1) if m else s


def lookup_p2p(patent_id):
    if not os.path.exists(P2P_CACHE) or not patent_id:
        return []
    rows = json.load(open(P2P_CACHE, encoding="utf-8"))
    key = norm_patent_id(patent_id)
    hits = []
    for r in rows:
        rk = norm_patent_id(r.get("patent", ""))
        if rk == key:
            hits.append(r)
    return hits


def parse_example_num(ex_str):
    if not ex_str:
        return None
    m = re.search(r"(\d+)", str(ex_str))
    return int(m.group(1)) if m else None


def parse_page_spec(spec_str, npages):
    out = set()
    for part in spec_str.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            for p in range(max(1, int(a)), min(npages, int(b)) + 1):
                out.add(p)
        else:
            p = int(part)
            if 1 <= p <= npages:
                out.add(p)
    return sorted(out)


def render_width_rgb(page, target_w):
    scale = target_w / float(page.rect.width)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csRGB)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()
    return arr, scale


def render_width_gray(page, target_w):
    scale = target_w / float(page.rect.width)
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
    return arr, scale


def recommended_dpis(page_w_pt):
    """返回安全的 (aptrace_dpi, layout_dpi)，兼顾标准 A4/Letter (595~612pt) 与超大 USPTO 位图页 (2560pt)。"""
    if page_w_pt <= 900.0:
        return 600, 300
    # 目标宽度 ~5100 px (等价于 Letter 600dpi)
    ap_dpi = int(round((5100.0 * 72.0 / page_w_pt) / 10.0) * 10)
    ap_dpi = max(72, min(600, ap_dpi))
    lc_dpi = max(72, ap_dpi // 2)
    return ap_dpi, lc_dpi


# ------------------------------------------------------------------ 版面快速结构扫描
def scan_structure(doc):
    rows = []
    for i, page in enumerate(doc):
        arr, _ = render_width_gray(page, 600)
        H, W = arr.shape
        dark = arr < 150
        ink = float(dark.mean())
        hlines = int((dark.mean(axis=1) > 0.28).sum())
        vlines = int((dark.mean(axis=0) > 0.28).sum())
        mid = W // 2
        mid_ink = float(dark[int(H * 0.10):int(H * 0.90), max(0, mid - 4):min(W, mid + 5)].mean())
        # 粗分：页眉以外有效区域
        rows.append({
            "page": i + 1,
            "ink": ink,
            "hlines": hlines,
            "vlines": vlines,
            "mid_ink": mid_ink,
            "text_len": len(page.get_text().strip()),
        })
    return rows


def classify_image_pages(stats):
    """基于墨色、横线密度与中缝墨色自动区分 附图页 / 正文页 / 表格页。"""
    n = len(stats)
    # 找到正文开始页（连续 2 页 ink >= 0.048 且 hlines < 18）
    prose_start = None
    for i in range(1, n - 1):
        if stats[i]["ink"] >= 0.046 and stats[i]["hlines"] < 18 and stats[i + 1]["ink"] >= 0.046:
            prose_start = stats[i]["page"]
            break
    drawings = []
    tables = []
    for r in stats:
        p = r["page"]
        if p == 1:
            continue
        if prose_start is not None and p < prose_start:
            # 附图区（低墨色、带线条）
            if r["ink"] >= 0.004:
                drawings.append(p)
        else:
            # 正文/表格区
            if r["hlines"] >= 16:
                tables.append(p)
            elif r["hlines"] >= 10 and r["ink"] < 0.055:
                tables.append(p)
    # 兜底：若表页太少（无横线表格的专利），取后半段墨色偏低页或 hlines top
    if not tables:
        cands = [r for r in stats if r["page"] >= max(2, prose_start or 2)]
        cands.sort(key=lambda r: (-r["hlines"], r["ink"]))
        tables = sorted(r["page"] for r in cands[:min(10, len(cands))])
    # 区分断面图候选页 vs 像差图页（USPTO 常见偶数页断面图、奇数页像差图，像差图竖线更多）
    cross_cands = []
    if drawings:
        med_v = float(np.median([stats[p - 1]["vlines"] for p in drawings]))
        for p in drawings:
            r = stats[p - 1]
            # 断面图通常 vlines <= med_v (或成对出现时第一页)
            if r["vlines"] <= med_v + 1:
                cross_cands.append(p)
    return {
        "prose_start": prose_start,
        "drawing_pages": drawings,
        "cross_candidates": cross_cands or drawings[:6],
        "table_pages": sorted(set(tables)),
    }


# ------------------------------------------------------------------ 高精度分带 + 自动分栏 OCR
def split_blank_bands(gray, max_h=980, min_blank=6, thr=200):
    """仅在真正空白横行切分垂直带，绝不拦腰截断任何表格行。"""
    H, W = gray.shape
    row_ink = (gray < thr).sum(axis=1)
    is_blank = row_ink <= max(1, int(W * 0.001))
    # 找所有空白段中点
    cuts = [0]
    y = 0
    while y < H:
        if is_blank[y]:
            y0 = y
            while y < H and is_blank[y]:
                y += 1
            if y - y0 >= min_blank:
                cuts.append((y0 + y) // 2)
        else:
            y += 1
    cuts.append(H)
    # 贪心合并为 <= max_h 的带
    bands = []
    cur_start = 0
    last_good = 0
    for c in cuts[1:]:
        if c - cur_start <= max_h:
            last_good = c
        else:
            if last_good > cur_start:
                bands.append((cur_start, last_good))
                cur_start = last_good
                last_good = c
            else:
                # 极端情况：无空白行超过 max_h，选墨迹最少的行切
                seg = row_ink[cur_start + int(max_h * 0.6):min(H, cur_start + max_h)]
                rel = int(np.argmin(seg)) if len(seg) else 0
                cut_y = cur_start + int(max_h * 0.6) + rel
                bands.append((cur_start, cut_y))
                cur_start = cut_y
                last_good = c
    if cur_start < H:
        bands.append((cur_start, H))
    # 过滤纯空白带
    out = []
    for y0, y1 in bands:
        if y1 - y0 >= 12 and (gray[y0:y1] < thr).sum() > 40:
            out.append((y0, y1))
    return out


def detect_band_gutter(gray_band, thr=190):
    """判断单个水平带是否为双栏排版；若是，返回中缝中心 x，否则返回 None（全宽表）。"""
    H, W = gray_band.shape
    if H < 25 or W < 800:
        return None
    col_ink = (gray_band < thr).sum(axis=0)
    lo, hi = int(W * 0.42), int(W * 0.58)
    ink_lim = max(1, int(H * 0.004))
    best_len, best_mid = 0, None
    run, st = 0, lo
    for x in range(lo, hi):
        if col_ink[x] <= ink_lim:
            if run == 0:
                st = x
            run += 1
            if run > best_len:
                best_len = run
                best_mid = st + run // 2
        else:
            run = 0
    if best_len >= max(24, int(W * 0.012)):
        # 确认左右两侧确实都有内容，避免把单栏居右表误判
        left_ink = int((gray_band[:, :best_mid] < thr).sum())
        right_ink = int((gray_band[:, best_mid:] < thr).sum())
        if left_ink > 150 and right_ink > 150:
            return best_mid
    return None


def boxes_to_lines(res):
    if not res:
        return []
    items, hs = [], []
    for box, txt, score in res:
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        hs.append(max(ys) - min(ys))
        items.append((0.5 * (min(ys) + max(ys)), min(xs), txt.strip(), float(score)))
    med_h = float(np.median(hs)) if hs else 16.0
    y_tol = max(6.0, med_h * 0.52)
    items.sort(key=lambda t: t[0])
    rows = []
    for it in items:
        if rows and abs(it[0] - rows[-1][0]) <= y_tol:
            rows[-1][1].append(it)
            rows[-1][0] = sum(z[0] for z in rows[-1][1]) / len(rows[-1][1])
        else:
            rows.append([it[0], [it]])
    lines = []
    for _, r in rows:
        r.sort(key=lambda z: z[1])
        lines.append("  ".join(z[2] for z in r if z[2]))
    return lines


def ocr_page_highres(ocr, page):
    """对单页做 1:1 高清分带 + 自动中缝分栏 OCR，返回对齐文本行列表。"""
    target_w = min(2400, int(page.rect.width)) if page.rect.width > 1200 else 2200
    rgb, _ = render_width_rgb(page, target_w)
    gray = rgb.mean(axis=2).astype(np.uint8)
    H, W = gray.shape
    bands = split_blank_bands(gray, max_h=960)
    # 收集：若整页大多是双栏，按 左栏完整 → 右栏完整 输出（符合专利阅读顺序），遇到全宽表则按自然垂直顺序插入！
    blocks = []  # list of (kind, lines_or_lr)
    for y0, y1 in bands:
        g = detect_band_gutter(gray[y0:y1])
        if g is not None:
            l_res, _ = ocr(rgb[y0:y1, :g])
            r_res, _ = ocr(rgb[y0:y1, g:])
            blocks.append(("2col", boxes_to_lines(l_res), boxes_to_lines(r_res)))
        else:
            f_res, _ = ocr(rgb[y0:y1])
            blocks.append(("full", boxes_to_lines(f_res)))

    # 合并连续的 2col 块，使左栏连贯、右栏连贯；遇到 full 块时先冲刷前面积累的左/右栏
    out_lines = []
    acc_l, acc_r = [], []

    def flush_2col():
        nonlocal acc_l, acc_r
        if acc_l:
            out_lines.append("[LEFT COL]")
            out_lines.extend(acc_l)
            acc_l = []
        if acc_r:
            out_lines.append("[RIGHT COL]")
            out_lines.extend(acc_r)
            acc_r = []

    for b in blocks:
        if b[0] == "2col":
            acc_l.extend(b[1])
            acc_r.extend(b[2])
        else:
            flush_2col()
            if b[1]:
                out_lines.append("[FULL WIDTH]")
                out_lines.extend(b[1])
    flush_2col()
    return out_lines


def ocr_page_fast(ocr, page):
    """低清快扫（~1.5s/页），用于识别每页包含哪些实施例与表头。"""
    rgb, _ = render_width_rgb(page, 1100)
    res, _ = ocr(rgb)
    return boxes_to_lines(res)


# ------------------------------------------------------------------ OCR 瑕疵自动体检
def audit_ocr_lines(lines):
    """对 OCR 输出做轻量光学合理性体检，标记疑似漏负号/指数丢符号/面号跳号。"""
    annotated = []
    warnings = []
    prev_surf = None
    prev_r = None
    prev_d = None
    for idx, ln in enumerate(lines):
        flags = []
        # 1) 非球面科学计数法漏符号: E05 / E06 / E07 / E08 / E10...
        if re.search(r"\d\.\d+E\d{2}\b", ln):
            flags.append("指数缺+/-符号")
        # 2) 解析疑似面数据行: <int>[*|(aperture)]  <r>  <d>  [nd  vd]
        m = re.match(r"^(\d{1,2})\s*(?:[*＊米]|[（(][^）)]{1,18}[）)])?\s+(-?\d+\.\d+|8|0|∞|inf)\s+(-?\d+\.\d+|Variable|BF)", ln, re.I)
        if m:
            s_no = int(m.group(1))
            r_tok = m.group(2)
            d_tok = m.group(3)
            if r_tok in ("8", "0"):
                flags.append(f"r='{r_tok}' 疑似 ∞(平面)")
            r_val = None
            try:
                r_val = float(r_tok) if r_tok not in ("8", "0", "∞", "inf") else None
            except Exception:
                pass
            d_val = None
            try:
                d_val = float(d_tok)
            except Exception:
                pass
            if prev_surf is not None and s_no > prev_surf + 1 and s_no <= prev_surf + 4:
                flags.append(f"面号跳号({prev_surf}→{s_no})")
            # 胶合薄层 (0.005~0.03mm) 前后曲率半径应同号且数值相同
            if prev_d is not None and 0.003 <= prev_d <= 0.03 and prev_r is not None and r_val is not None:
                if abs(abs(prev_r) - abs(r_val)) < 0.05 and (prev_r * r_val < 0):
                    flags.append(f"胶合面异号({prev_r} vs {r_val})")
            prev_surf, prev_r, prev_d = s_no, r_val, d_val
        elif re.match(r"^(TABLE|【表|Surface No|Object surface)", ln, re.I):
            prev_surf = prev_r = prev_d = None
        if flags:
            tag = "  [⚠ OCR核查: " + "; ".join(flags) + "]"
            annotated.append(ln + tag)
            warnings.append((idx + 1, ln, "; ".join(flags)))
        else:
            annotated.append(ln)
    return annotated, warnings


# ------------------------------------------------------------------ 实施例索引解析
def parse_embodiment_markers(page_texts):
    """从每页文本（文字层或快扫 OCR）中提取实施例起止页与一阶参数摘要。"""
    embs = {}  # ex_num -> dict
    cur_ex = None
    pat_en_ord = re.compile(
        r"\b(First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|Ninth|Tenth|"
        r"1st|2nd|3rd|4th|5th|6th|7th|8th|9th|10th)\s+(?:Example|Numerical\s+Example|Embodiment)\b",
        re.I,
    )
    pat_en_num = re.compile(
        r"\b(?:Numerical\s+Example|Example|Embodiment)\s+(\d{1,2})\b", re.I
    )
    pat_jp_cn = re.compile(
        r"(?:数値実施例|実施例|数值实施例|实施例)\s*([0-9０-９一二三四五六七八九十]+)"
    )

    def to_int(tok):
        tl = tok.strip().lower()
        if tl in ORD_MAP:
            return ORD_MAP[tl]
        if tl.isdigit():
            return int(tl)
        return None

    for pno in sorted(page_texts):
        txt = page_texts[pno]
        for ln in txt.splitlines():
            s_ln = ln.strip()
            # 实施例标题应是短行/段落首，避免命中正文综述句中的“実施例1〜4”
            if len(s_ln) <= 75 and not re.search(r"[、，,].*(?:実施例|Example)", s_ln):
                m = pat_en_ord.search(s_ln) or pat_en_num.search(s_ln) or pat_jp_cn.search(s_ln)
                if m:
                    ex = to_int(m.group(1))
                    if ex and 1 <= ex <= 30:
                        cur_ex = ex
                        embs.setdefault(ex, {"pages": [], "f": "", "fno": "", "ih": "", "tl": "", "tables": []})
            if cur_ex is not None:
                rec = embs[cur_ex]
                if pno not in rec["pages"]:
                    rec["pages"].append(pno)
                if re.search(r"\bTABLE\s*\d+|【表[0-9０-９]+】", s_ln, re.I):
                    t = s_ln[:40]
                    if t not in rec["tables"]:
                        rec["tables"].append(t)
                has_num = bool(re.search(r"\d+\.\d+", s_ln))
                if has_num and not rec["f"] and re.search(r"Focal\s*length|焦点距離|^f\s*[=：:\s]+\d", s_ln, re.I):
                    rec["f"] = s_ln[:80]
                if has_num and not rec["fno"] and re.search(r"F\s*number|Fno|Fナンバー|Ｆナンバー", s_ln, re.I):
                    rec["fno"] = s_ln[:80]
                if has_num and not rec["ih"] and re.search(r"Image\s*height|像高|半画角|Angle\s*of\s*view", s_ln, re.I):
                    rec["ih"] = s_ln[:80]
                if has_num and not rec["tl"] and re.search(r"Total\s*(?:lens\s*)?length|全長|レンズ全長", s_ln, re.I):
                    rec["tl"] = s_ln[:80]
    return embs


# ------------------------------------------------------------------ 断面图自动检测裁切建议
def export_figure_preview(doc, pno, out_png, ap_dpi):
    """导出断面图预览 PNG（~2000px 宽），并在 ap_dpi 坐标系下给出内容边界框建议。"""
    from PIL import Image
    page = doc[pno - 1]
    arr, scale = render_width_gray(page, 2000)
    Image.fromarray(arr).save(out_png)
    H, W = arr.shape
    # 计算内容外接框（去掉顶部 8% 页眉）
    y_top = int(H * 0.08)
    dark = arr[y_top:, :] < 180
    ys = np.where(dark.any(axis=1))[0]
    xs = np.where(dark.any(axis=0))[0]
    if len(xs) == 0 or len(ys) == 0:
        return {"page": pno, "preview": out_png, "ap_w": int(page.rect.width * ap_dpi / 72.0),
                "ap_h": int(page.rect.height * ap_dpi / 72.0), "bbox_crop": ""}
    # 转换到 ap_dpi 像素坐标
    ap_scale = (ap_dpi / 72.0) / scale
    x0 = max(0, int((int(xs[0]) - 15) * ap_scale))
    y0 = max(0, int((int(ys[0]) + y_top - 15) * ap_scale))
    x1 = int((int(xs[-1]) + 15) * ap_scale)
    y1 = int((int(ys[-1]) + y_top + 15) * ap_scale)
    # 粗判光轴方向（水平 vs 竖直旋转 90°）
    sub = dark[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]
    sub_h, sub_w = sub.shape
    # 排除外框（边缘 5%），比较内部行/列最大黑点数判断光轴方向
    ih0, ih1 = int(sub_h * 0.06), int(sub_h * 0.94)
    iw0, iw1 = int(sub_w * 0.06), int(sub_w * 0.94)
    inner = sub[ih0:ih1, iw0:iw1] if (ih1 > ih0 + 20 and iw1 > iw0 + 20) else sub
    rmax = int(inner.sum(axis=1).max()) if inner.size else 0
    cmax = int(inner.sum(axis=0).max()) if inner.size else 0
    # 若垂直线显著长于水平线且高宽比偏瘦长，多为日系竖排需 rotate 90
    rot_guess = 90 if (cmax > rmax * 1.35 and sub_h > sub_w * 1.1) else 0
    # 若存在矩形外框（如松下/佳能美专 W/M/T 三态叠图），额外算出「去边框」与「首态(W)子图」候选 crop
    w_panel_crop = ""
    row_cnt = (arr < 170).sum(axis=1)
    col_cnt = (arr < 170).sum(axis=0)
    hb = [y for y in range(int(H * 0.05), H) if row_cnt[y] > W * 0.45]
    vb = [x for x in range(W) if col_cnt[x] > H * 0.45]
    if hb and vb and rot_guess == 0:
        fy0, fy1 = min(hb), max(hb)
        fx0, fx1 = min(vb), max(vb)
        fh, fw = fy1 - fy0, fx1 - fx0
        if fh > fw * 1.05 and fh > 400:
            # 在外框内部 25%~42% 高度处找最干净的空白分界行（W 与 M 之间）
            pad = 16
            inner = (arr[fy0 + pad:fy1 - pad, fx0 + pad:fx1 - pad] < 170).sum(axis=1)
            lo_s, hi_s = int(len(inner) * 0.25), int(len(inner) * 0.42)
            if hi_s > lo_s + 20:
                win = np.convolve(inner.astype(float), np.ones(15) / 15.0, mode="same")
                y_split = fy0 + pad + lo_s + int(np.argmin(win[lo_s:hi_s]))
                wx0 = int(round((fx0 + pad) * ap_scale))
                wy0 = int(round((fy0 + pad) * ap_scale))
                ww = int(round((fx1 - fx0 - 2 * pad) * ap_scale))
                wh = int(round((y_split - (fy0 + pad)) * ap_scale))
                w_panel_crop = f"{ww}x{wh}+{wx0}+{wy0}"
    return {
        "page": pno,
        "preview": out_png,
        "ap_w": int(round(page.rect.width * ap_dpi / 72.0)),
        "ap_h": int(round(page.rect.height * ap_dpi / 72.0)),
        "bbox_crop": f"{x1 - x0}x{y1 - y0}+{x0}+{y0}",
        "w_panel_crop": w_panel_crop,
        "rotate_guess": rot_guess,
    }


def main():
    t_start = time.time()
    ap = argparse.ArgumentParser(description="专利 PDF 零 Token 本地预处理（文字层 / 扫描件通用）")
    ap.add_argument("pdf", help="输入专利 PDF 路径")
    ap.add_argument("-o", "--outdir", required=True, help="输出工作目录")
    ap.add_argument("--patent", default="", help="专利号（默认从文件名提取）")
    ap.add_argument("--ex", type=int, default=0, help="目标实施例号（1起；默认优先用 p2p_index 命中或 Ex1）")
    ap.add_argument("--pages", default="", help="手动指定要高清 OCR 的页码，如 '24-25' 或 '24,25'")
    ap.add_argument("--fig-page", type=int, default=0, help="手动指定断面图页码（1起）")
    ap.add_argument("--all-tables", action="store_true", help="高清 OCR 全部表格页（默认只 OCR 目标实施例页）")
    ap.add_argument("--skip-ocr", action="store_true", help="跳过 OCR（仅结构扫描与导图）")
    ap.add_argument("--no-table-pngs", action="store_true", help="不导出备查表格 PNG")
    a = ap.parse_args()

    os.makedirs(a.outdir, exist_ok=True)
    patent_id = a.patent or norm_patent_id(a.pdf)
    p2p_hits = lookup_p2p(patent_id)

    doc = pymupdf.open(a.pdf)
    npages = len(doc)
    rect0 = doc[0].rect
    ap_dpi, lc_dpi = recommended_dpis(rect0.width)

    # 判定目标实施例号
    target_ex = a.ex
    if not target_ex and len(p2p_hits) == 1:
        target_ex = parse_example_num(p2p_hits[0].get("example"))
    if not target_ex:
        target_ex = 1

    # 检查文字层
    page_texts_raw = {i + 1: doc[i].get_text() for i in range(npages)}
    total_chars = sum(len(t.strip()) for t in page_texts_raw.values())
    has_text = total_chars >= 500

    brief = []
    brief.append(f"# 专利预处理摘要: {patent_id}")
    brief.append("")
    brief.append(f"- **PDF**: `{os.path.abspath(a.pdf)}` ({npages} 页, MediaBox `{rect0.width:.0f}x{rect0.height:.0f} pt`)")
    brief.append(f"- **文字层**: {'有 (' + str(total_chars) + ' 字符)' if has_text else '无 (纯图像扫描/位图 PDF)'}")
    brief.append(f"- **推荐渲染 DPI**: `aptrace --dpi {ap_dpi}` / `layout_check --dpi {lc_dpi}`"
                 + (" *(超大 MediaBox，切勿用 600dpi！)*" if ap_dpi < 600 else ""))
    if p2p_hits:
        brief.append("- **P2P 命中 (仅用于锁定实施例，处方须以专利表为准)**:")
        for h in p2p_hits:
            brief.append(f"  - `{h['patent']}` / **{h['example']}** → {h['product']}")
            brief.append(f"    交叉校验链接: https://www.photonstophotos.net/GeneralTopics/Lenses/OpticalBench/Data/{h['patent']}_{h['example']}.txt")
    else:
        brief.append("- **P2P 命中**: 无（未收录于本地 `p2p_index.json`）")
    brief.append(f"- **目标实施例**: `Ex{target_ex}`")
    brief.append("")

    fig_info = None
    ocr_warn_count = 0
    table_pngs = []

    if has_text:
        # ---- 文字层模式 ----
        full_txt_path = os.path.join(a.outdir, "full_text.txt")
        with open(full_txt_path, "w", encoding="utf-8") as f:
            for pno in range(1, npages + 1):
                f.write(f"\n===== [PAGE {pno}] =====\n")
                f.write(page_texts_raw[pno])
        embs = parse_embodiment_markers(page_texts_raw)
        brief.append("## 实施例索引（文字层提取）")
        if embs:
            for ex, rec in sorted(embs.items()):
                pg_str = f"p{min(rec['pages'])}-p{max(rec['pages'])}" if rec["pages"] else "-"
                brief.append(f"- **Ex{ex}** ({pg_str}): {rec['f'] or '(见全文)'} | {rec['fno']} | {rec['ih']}")
        else:
            brief.append("- 未自动匹配到标准实施例标题，请检索 `full_text.txt`。")
        brief.append("")
        brief.append(f"- 全文输出: `{full_txt_path}`")

        # 查找目标实施例断面图页
        fig_page = a.fig_page
        if not fig_page:
            # 找带【図1】/FIG. 1 的页，或含图片且字数少的页
            fig_num = 2 * target_ex - 1  # Ex1->図1, Ex2->図3(常见), 先找 図1 / 図<ex>
            cand_pats = [
                re.compile(rf"【図\s*[1１]】|FIG\.?\s*1\b", re.I) if target_ex == 1
                else re.compile(rf"【図\s*{fig_num}】|FIG\.?\s*{fig_num}\b|【図\s*{target_ex}】|FIG\.?\s*{target_ex}\b", re.I)
            ]
            img_pages = [i + 1 for i in range(npages) if len(doc[i].get_images()) > 0 and len(page_texts_raw[i + 1].strip()) < 400]
            for pno in img_pages:
                if any(pat.search(page_texts_raw[pno]) for pat in cand_pats):
                    fig_page = pno
                    break
            if not fig_page and img_pages:
                fig_page = img_pages[0]
        if fig_page:
            fig_png = os.path.join(a.outdir, f"fig_p{fig_page:02d}.png")
            fig_info = export_figure_preview(doc, fig_page, fig_png, ap_dpi)
    else:
        # ---- 无文字层模式 ----
        stats = scan_structure(doc)
        cls = classify_image_pages(stats)
        brief.append("## 页面结构扫描")
        brief.append(f"- 附图候选页: `{cls['drawing_pages']}` (断面图候选: `{cls['cross_candidates']}`)")
        brief.append(f"- 正文起始页: `p{cls['prose_start']}` | 表格候选页: `{cls['table_pages']}`")
        brief.append("")

        ocr_pages_hi = []
        embs = {}
        if not a.skip_ocr:
            from rapidocr_onnxruntime import RapidOCR
            ocr_fast = RapidOCR(use_cls=False, det_limit_side_len=1100, box_thresh=0.35)
            ocr_hi = RapidOCR(use_cls=False, det_limit_side_len=1400, box_thresh=0.25, unclip_ratio=2.0)

            if a.pages:
                ocr_pages_hi = parse_page_spec(a.pages, npages)
            else:
                # 快扫所有表格候选页定位各实施例页码
                fast_texts = {}
                for pno in cls["table_pages"]:
                    lines = ocr_page_fast(ocr_fast, doc[pno - 1])
                    fast_texts[pno] = "\n".join(lines)
                embs = parse_embodiment_markers(fast_texts)
                # 确定需要高清 OCR 的页
                if a.all_tables:
                    ocr_pages_hi = cls["table_pages"]
                elif target_ex in embs and embs[target_ex]["pages"]:
                    pmin = min(embs[target_ex]["pages"])
                    pmax = max(embs[target_ex]["pages"])
                    # 稳妥起见把后一页也带上（若刚好表延续到下一页左栏）
                    ocr_pages_hi = [p for p in cls["table_pages"] if pmin <= p <= pmax + 1]
                    # 防止带太多页：若下个实施例从 pmax 已开始则不再扩
                    if (target_ex + 1) in embs and embs[target_ex + 1]["pages"]:
                        next_start = min(embs[target_ex + 1]["pages"])
                        ocr_pages_hi = [p for p in ocr_pages_hi if p <= next_start]
                else:
                    # 兜底：取前 3 个表格页
                    ocr_pages_hi = cls["table_pages"][:min(3, len(cls["table_pages"]))]

            brief.append("## 实施例索引（快扫定位）")
            if embs:
                for ex, rec in sorted(embs.items()):
                    pg_str = f"p{min(rec['pages'])}-p{max(rec['pages'])}"
                    mark = "  ◀ 目标" if ex == target_ex else ""
                    brief.append(f"- **Ex{ex}** ({pg_str}): {rec['f'] or '(见表)'} | {rec['fno']} | {rec['ih']}{mark}")
            else:
                brief.append(f"- 将对页面 `{ocr_pages_hi}` 执行高清 OCR。")
            brief.append("")

            # 高清分带分栏 OCR
            ocr_txt_path = os.path.join(a.outdir, "ocr_tables.txt")
            all_out = []
            all_warns = []
            for pno in ocr_pages_hi:
                lines = ocr_page_highres(ocr_hi, doc[pno - 1])
                ann, warns = audit_ocr_lines(lines)
                all_out.append(f"==================== [PAGE {pno}] ====================")
                all_out.extend(ann)
                all_out.append("")
                for lno, ltxt, reason in warns:
                    all_warns.append((pno, reason, ltxt[:70]))
                if not a.no_table_pngs:
                    from PIL import Image
                    arr_t, _ = render_width_gray(doc[pno - 1], 1800)
                    t_png = os.path.join(a.outdir, f"table_p{pno:02d}.png")
                    Image.fromarray(arr_t).save(t_png)
                    table_pngs.append(t_png)
            with open(ocr_txt_path, "w", encoding="utf-8") as f:
                f.write("\n".join(all_out))
            ocr_warn_count = len(all_warns)
            brief.append(f"## 高清 OCR 表格输出")
            brief.append(f"- 已高清 OCR 页面: `{ocr_pages_hi}` → `{ocr_txt_path}`")
            if table_pngs:
                brief.append(f"- 备查表格图（**无需先读**，仅在 `lensmath.py` 一阶量不符时对照）: "
                             + ", ".join(f"`{os.path.basename(p)}`" for p in table_pngs))
            if all_warns:
                brief.append(f"- ⚠ 自动体检标出 **{len(all_warns)}** 处疑似 OCR 瑕疵（已在 `ocr_tables.txt` 行尾标注，抄表时请留神）：")
                for pno, reason, ltxt in all_warns[:12]:
                    brief.append(f"  - p{pno} [{reason}]: `{ltxt}`")
            else:
                brief.append("- 自动体检: 0 处明显异常（仍以 `lensmath.py` EFL/TL/单镜焦距核验为准）。")
            brief.append("")

        # 导出目标实施例断面图预览
        fig_page = a.fig_page
        if not fig_page:
            # 常见规则：Ex1 -> 第1张断面图(cross_candidates[0]), Ex k -> cross_candidates[k-1]
            cc = cls["cross_candidates"]
            if cc:
                fig_page = cc[min(target_ex - 1, len(cc) - 1)]
        if fig_page:
            fig_png = os.path.join(a.outdir, f"fig_p{fig_page:02d}.png")
            fig_info = export_figure_preview(doc, fig_page, fig_png, ap_dpi)

    if fig_info:
        brief.append("## 断面图预览与 aptrace 参数参考")
        brief.append(f"- 预览图: `{fig_info['preview']}` (PDF 第 `{fig_info['page']}` 页)")
        brief.append(f"- 在 `--dpi {ap_dpi}` 下的整页尺寸: `{fig_info['ap_w']} x {fig_info['ap_h']}` px")
        brief.append(f"- 内容总框参考 (`--dpi {ap_dpi}`): `--crop {fig_info['bbox_crop']}` | 猜测旋转 `--rotate {fig_info['rotate_guess']}`")
        if fig_info.get("w_panel_crop"):
            brief.append(f"- **自动识别首态 (W 端) 候选裁切 (`--dpi {ap_dpi}`)**: `--crop {fig_info['w_panel_crop']} --rotate 0` *(已剔除矩形外框与 M/T 子图，可直接用于 `run_stageA.py`，跑完看一眼 `layout_check.png` 确认！)*")
        else:
            brief.append("  *(若单页含 W/M/T 三态叠图，请看一眼预览图把 `--crop` 收窄到 Wide 态那一栏再进 `run_stageA.py`！)*")
        brief.append("")

    elapsed = time.time() - t_start
    brief.append(f"---")
    brief.append(f"*预处理耗时: {elapsed:.1f}s | 工具: `prep_patent.py`*")

    brief_path = os.path.join(a.outdir, "prep_brief.md")
    with open(brief_path, "w", encoding="utf-8") as f:
        f.write("\n".join(brief) + "\n")

    print(f"[prep_patent] DONE in {elapsed:.1f}s -> {brief_path}")
    print(f"  text_layer={has_text} | target=Ex{target_ex} | rec_dpi={ap_dpi}/{lc_dpi} | ocr_warns={ocr_warn_count}")
    if fig_info:
        print(f"  fig_preview={fig_info['preview']} (p{fig_info['page']}, rot={fig_info['rotate_guess']})")


if __name__ == "__main__":
    main()
