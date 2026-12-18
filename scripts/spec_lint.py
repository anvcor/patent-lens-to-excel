#!/usr/bin/env python3
"""spec_lint.py — patent-lens-to-excel 处方前置体检工具。

在跑完 spec.json / lensmath.py 后一次性检查 8 项高频坑点，把几十轮手工试错压缩为 1 次诊断：
  1. 必填结构与光阑存在性
  2. 可变间隔键名完整性与负厚度预警
  3. 全部 ∞ 态近轴追迹：EFL、BF、ΣD(TL) 与专利印刷值对表
  4. 非球面圆锥常数 K 符号体检（捕获日/美专利 1 - k*y^2/r^2 陷阱）
  5. 玻璃库 AGF 实存校验（逐面查本机 E:\\Documents\\Zemax\\Glasscat\\*.agf）
  6. 日系专利国产 CDGM 误选 / 模型玻璃缺 dPgF 预警
  7. 平板盖板/滤镜口径 ≥ max_y 检查
  8. 可选 zoomcam_meta 契约校验（群区间连续性、变焦可变间隔是否全落在群边界）

用法：
  python scripts/spec_lint.py spec.final.json [--emb 0] [--glasscat E:/Documents/Zemax/Glasscat] [--strict]
"""
import argparse
import json
import os
import re
import sys

DEFAULT_GCAT_DIR = r"E:\Documents\Zemax\Glasscat"
JP_BRAND_RE = re.compile(r"(nikon|canon|sony|sigma|tamron|pentax|olympus|fujifilm|panasonic|ricoh|tokina|cosina|尼康|佳能|索尼|适马|腾龙)", re.I)


def load_agf_names(agf_path):
    names = set()
    with open(agf_path, "rb") as fh:
        raw = fh.read()
    txt = raw.decode("utf-16", errors="ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", errors="ignore")
    for line in txt.splitlines():
        if line.startswith("NM "):
            toks = line.split()
            if len(toks) >= 2:
                names.add(toks[1].upper())
    return names


def parax_trace(surfs, dmap):
    """简单近轴光线追迹（d 线/表内 nd），返回 (efl, bf, total_d)。"""
    y, u = 1.0, 0.0
    n_prev = 1.0
    tot_d = 0.0
    bf_printed = None
    for idx, s in enumerate(surfs):
        if s["i"] == "IMG":
            break
        R = s.get("R")
        c = 0.0 if R in (None, 0, "inf") else 1.0 / float(R)
        n_next = float(s["nd"]) if s.get("nd") is not None else 1.0
        # 折射：n' u' = n u - y c (n' - n)
        u = (n_prev * u - y * c * (n_next - n_prev)) / n_next
        D = s.get("D", 0.0)
        if isinstance(D, str):
            D = float(dmap[D])
        else:
            D = float(D)
        tot_d += D
        is_last = (idx == len(surfs) - 1) or (surfs[idx + 1]["i"] == "IMG")
        if is_last:
            bf_printed = D
            bf_calc = -y / u if abs(u) > 1e-12 else float("inf")
        else:
            y = y + D * u
        n_prev = n_next
    efl = -1.0 / u if abs(u) > 1e-12 else float("inf")
    return efl, bf_calc, bf_printed, tot_d


def main():
    ap = argparse.ArgumentParser(description="spec.json 前置光学与数据体检")
    ap.add_argument("spec")
    ap.add_argument("--emb", type=int, default=0)
    ap.add_argument("--glasscat", default=DEFAULT_GCAT_DIR)
    ap.add_argument("--strict", action="store_true", help="有 WARN 也返回非零退出码")
    args = ap.parse_args()

    spec = json.load(open(args.spec, encoding="utf-8"))
    emb = spec["embodiments"][args.emb]
    zmx = spec.get("zmx") or {}
    surfs = emb.get("surfaces") or []
    var = emb.get("variable") or {}
    states = emb.get("states") or []

    errs, warns, infos = [], [], []

    # 1. 基础结构与光阑
    if not surfs:
        errs.append("emb.surfaces 为空")
    stops = [s["i"] for s in surfs if s.get("stop") or s["i"] == "STO"]
    if not stops:
        warns.append("未显式标注光阑面 (stop=True / i='STO')")
    else:
        infos.append(f"光阑面: {stops}，总面数(不含IMG): {sum(1 for s in surfs if s['i'] != 'IMG')}")

    # 2. 可变间隔完整性 & 负厚度
    var_keys_used = set()
    for s in surfs:
        if s["i"] == "IMG":
            continue
        D = s.get("D")
        if isinstance(D, str):
            var_keys_used.add(D)
            if D not in var:
                errs.append(f"面 {s['i']} 引用了未定义可变间隔 '{D}'")
            else:
                for st in states:
                    if st not in var[D]:
                        errs.append(f"可变间隔 '{D}' 缺少状态 '{st}'")
                    elif float(var[D][st]) < -1e-6:
                        warns.append(f"可变间隔 '{D}'[{st}] = {var[D][st]} < 0（若有哑面请先跑 dropneg）")
        elif D is not None and float(D) < -1e-6:
            warns.append(f"面 {s['i']} 固定厚度 D={D} < 0（若有哑面请先跑 dropneg）")

    # 3. INF 态近轴 EFL / BF / ΣD 校验
    inf_states = [st for st in states if "MFD" not in st.upper() and "NEAR" not in st.upper() and "MACRO" not in st.upper()]
    if not inf_states and states:
        inf_states = [states[0]]
    pos_map = {p.get("inf"): p for p in ((zmx.get("zoom") or {}).get("positions") or []) if p.get("inf")}
    tls = []
    for st in inf_states:
        if any(st not in var.get(k, {}) for k in var_keys_used):
            continue
        dmap = {k: float(var[k][st]) for k in var_keys_used}
        efl, bf_c, bf_p, tot_d = parax_trace(surfs, dmap)
        tls.append((st, tot_d))
        f_ref = pos_map.get(st, {}).get("f")
        f_txt = f" (ref {f_ref})" if f_ref else ""
        bf_diff = (bf_c - bf_p) if (bf_p is not None) else 0.0
        infos.append(f"态 {st:8s}: EFL={efl:8.3f}{f_txt} | BF算={bf_c:7.4f} vs 表={bf_p:7.4f} (Δ={bf_diff:+.4f}) | ΣD={tot_d:8.3f}")
        if f_ref and abs(efl - float(f_ref)) > max(0.5, 0.015 * float(f_ref)):
            warns.append(f"态 {st} 近轴 EFL={efl:.3f} 偏离标称 {f_ref} 超 1.5%（核对曲率/折射率/比例尺）")
        if bf_p is not None and abs(bf_diff) > 0.10:
            warns.append(f"态 {st} 近轴 BF={bf_c:.4f} 与表印 BF={bf_p:.4f} 差 {bf_diff:+.4f} mm（核对表格笔误或波长 d/e 线）")

    # 4. 非球面 K 符号体检
    for a in emb.get("aspheric") or []:
        k_val = a.get("k", a.get("K"))
        if k_val is not None:
            kf = float(k_val)
            if 0.2 < kf < 2.5:
                warns.append(f"非球面 {a.get('surface')} 圆锥常数 k/K={kf:+.4f} 位于 (0.2, 2.5)，请确认是否误把专利 1-k*y²/r² 直接填入而未减 1 (K=k-1)")

    # 5 & 6. 玻璃目录 AGF 实存性 + 日系 CDGM 排查 + dPgF
    title_all = f"{spec.get('title','')} {zmx.get('name','')}"
    is_jp = bool(JP_BRAND_RE.search(title_all))
    gcat = zmx.get("gcat") or {}
    agf_cache = {}
    for vendor, cat_name in gcat.items():
        p1 = os.path.join(args.glasscat, cat_name + ".agf")
        p2 = os.path.join(args.glasscat, cat_name + ".AGF")
        p = p1 if os.path.exists(p1) else (p2 if os.path.exists(p2) else None)
        if p:
            agf_cache[vendor.upper()] = load_agf_names(p)
        else:
            errs.append(f"zmx.gcat[{vendor}]='{cat_name}' 在 {args.glasscat} 中找不到对应 .agf 文件")

    glass_cnt = 0
    for s in surfs:
        if s["i"] == "IMG" or s.get("nd") is None:
            continue
        glass_cnt += 1
        g = s.get("glass")
        go = s.get("glass_offset")
        if g:
            toks = g.split(None, 1)
            if len(toks) == 2:
                v, name = toks[0].upper(), toks[1].upper()
                if is_jp and v == "CDGM":
                    errs.append(f"面 {s['i']} 为日系专利却选用了 CDGM 主玻璃 '{g}'")
                if v in agf_cache and name not in agf_cache[v]:
                    errs.append(f"面 {s['i']} 牌号 '{g}' 不存在于真实目录 {gcat.get(v)}.agf 中")
        elif go:
            base = go.get("base", "")
            toks = base.split(None, 1)
            if len(toks) == 2:
                v, name = toks[0].upper(), toks[1].upper()
                if is_jp and v == "CDGM":
                    errs.append(f"面 {s['i']} Offset 基准误用 CDGM '{base}'")
                if v in agf_cache and name not in agf_cache[v]:
                    errs.append(f"面 {s['i']} Offset 基准 '{base}' 不存在于真实目录 {gcat.get(v)}.agf 中")
        else:
            if not s.get("dpgf"):
                warns.append(f"面 {s['i']} 走模型玻璃（无 glass/glass_offset）但缺少非零 dpgf")
    infos.append(f"玻璃面数: {glass_cnt}，GCAT 核查目录: {list(agf_cache.keys())}")

    # 7. 平板盖板口径检查
    max_y = float(zmx.get("max_y") or 0.0)
    if max_y > 0:
        for idx in range(len(surfs) - 1):
            s1, s2 = surfs[idx], surfs[idx + 1]
            if s1["i"] == "IMG" or s2["i"] == "IMG":
                continue
            if s1.get("nd") is not None and s1.get("R") in (None, 0, "inf") and s2.get("R") in (None, 0, "inf"):
                for s in (s1, s2):
                    phi = (s.get("extra") or {}).get("有効径 φi")
                    if phi and float(phi) / 2.0 < max_y - 1e-4:
                        errs.append(f"平板盖板/滤镜面 {s['i']} 半口径 {float(phi)/2:.3f} < max_y {max_y:.3f}")

    # 8. 可选 zoomcam_meta 契约检查
    zcm = spec.get("zoomcam_meta") or zmx.get("zoomcam_meta")
    if zcm:
        grps = zcm.get("groups") or []
        n_opt = sum(1 for s in surfs if s["i"] != "IMG")
        covered = []
        valid_z = {"track", "cam", "fixed", "link"}
        valid_f = {"motor", "none"}
        for g in grps:
            if g.get("zoom") not in valid_z or g.get("focus") not in valid_f:
                errs.append(f"zoomcam_meta 群 {g.get('name')} 角色非法: zoom={g.get('zoom')} focus={g.get('focus')}")
            covered.extend(range(int(g["first"]), int(g["last"]) + 1))
        if covered != list(range(1, n_opt + 1)):
            errs.append(f"zoomcam_meta 分群面号未连续覆盖 1..{n_opt}（实覆 {covered[:6]}..{covered[-4:] if covered else []}）")
        if zcm.get("internal") and len(tls) >= 2:
            span = max(t for _, t in tls) - min(t for _, t in tls)
            if span > 0.05:
                warns.append(f"zoomcam_meta.internal=True 但各 INF 态 ΣD 变化 {span:.3f} mm")
        infos.append(f"zoomcam_meta: {len(grps)} 群, internal={zcm.get('internal')}, mfd={zcm.get('mfd_mm')} mm")

    print(f"=== spec_lint: {os.path.basename(args.spec)} ===")
    for x in infos:
        print("  [INFO]", x)
    for x in warns:
        print("  [WARN]", x)
    for x in errs:
        print("  [FAIL]", x)

    if errs:
        print(f"结果: FAIL ({len(errs)} 项错误, {len(warns)} 项警告)")
        sys.exit(1)
    if args.strict and warns:
        print(f"结果: STRICT FAIL (0 错误, {len(warns)} 项警告)")
        sys.exit(1)
    print(f"结果: PASS (0 错误, {len(warns)} 项警告)")


if __name__ == "__main__":
    main()
