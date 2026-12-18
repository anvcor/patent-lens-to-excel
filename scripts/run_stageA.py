#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run_stageA.py — patent-lens-to-excel 一键 Stage A 确定性流水线（v2 静默摘要版）。

把原需 12–40 步手工调用的后半段收编成一条确定性命令，严格遵守硬光学顺序（收紧后绝不重跑 vignet）：
  1. init_glasscat.py（确保最新四厂目录就绪）
  2. dropneg.py（如存在负厚度哑面则自动折叠）
  3. lensmath.py --write（四厂匹配 + 一阶量 + 近距解）
  4. spec_lint.py（前置 8 项体检，硬错误提前中断）
  5. [可选] aptrace.py --side both --deskew（如传入 --pdf 与 --page）
  6. apcap.py --trim 0（渐晕前几何干涉预收口）
  7. vignet.py --write（算 axial_3d / semi_3d / 渐晕；若切轴上满光瞳则自动抬升重跑一次）
  8. clearance.py（边厚/空气隙体检并写 semi_diameters）
  9. apcap.py --trim <trim>（最终按光束收紧并固定 fix_semi_surfaces；此后绝不重跑 vignet）
 10. make_zmx.py + make_seq.py（含 Offset 解时 .seq 默认走 --glass exact 保 EFL 一致）
 11. [可选] layout_check.py（自动继承 aptrace 的 DPI/旋转/标定，生成叠图核验 PNG）
 12. [可选 --zos] zapi_vigfit.ps1（内置跨进程 Mutex 锁）→ vigfit_merge.py → 重出 .zmx/.seq → CheckOnly

默认开启 --quiet：全部详细输出写入 <workdir>/stageA.log，终端仅打印约 25–40 行结构化 PASS/FAIL 摘要；
传 --verbose 可实时打印每步完整输出。任一步骤报错时自动吐出该步最后 45 行日志并中断。

用法示例：
  E:\\Python\\python.exe scripts/run_stageA.py spec.raw.json -o E:/Download/US20240192475_Ex01_LumixS14-28 \\
      --pdf "E:/Download/Patent_PDF/.../US20240192475.pdf" --page 2 --dpi 140 --crop 3500x1500+700+800 --rotate 0 \\
      --vendors HIKARI HOYA OHARA CDGM --alt-only CDGM --allow-legacy --zos
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
POPPLER_BIN = r"E:\Download\Workbuddy_Cache\tools\poppler\Library\bin"


def scale_crop_str(crop, ratio):
    if not crop or abs(ratio - 1.0) < 1e-6:
        return crop
    wh, _, off = crop.partition("+")
    w, h = (int(v) for v in wh.split("x"))
    x, y = (int(v) for v in off.split("+"))
    return f"{max(1, int(round(w * ratio)))}x{max(1, int(round(h * ratio)))}+{int(round(x * ratio))}+{int(round(y * ratio))}"


def auto_safe_dpi(pdf_path, page_num):
    try:
        import pymupdf
        doc = pymupdf.open(pdf_path)
        w = float(doc[page_num - 1].rect.width)
        doc.close()
        if w > 900.0:
            return max(72, min(600, int(round((5100.0 * 72.0 / w) / 10.0) * 10)))
    except Exception:
        pass
    return 600


def summarize_step(label, stdout, stderr):
    """为 quiet 模式提炼每步 1–4 行最核心数值摘要。"""
    text = (stdout or "") + ("\n" + stderr if stderr else "")
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    picks = []
    if label.startswith("1/"):
        for ln in lines:
            if any(k in ln for k in ("就绪", "AGF", "已准备", "目录", "files")):
                picks.append(ln)
    elif label.startswith("2/"):
        picks = [ln for ln in lines if any(k in ln for k in ("折叠", "合并", "写出", "负"))]
    elif label.startswith("3/"):
        for ln in lines:
            if any(k in ln for k in ("EFL", "Fno", "BF", "TL", "总长", "匹配", "Offset", "偏离", "⚠", "★", "误差", "W:", "T:", "近距")):
                picks.append(ln)
        if len(picks) > 12:
            # 优先保留汇总行、警示行和焦距行
            keep = [ln for ln in picks if any(k in ln for k in ("EFL", "Fno", "BF", "TL", "总长", "Offset", "⚠", "★", "汇总", "匹配"))]
            picks = keep[:12] if keep else picks[:10]
    elif label.startswith("4/"):
        picks = [ln for ln in lines if any(k in ln for k in ("PASS", "FAIL", "WARN", "错误", "警告", "通过", "体检", "⚠", "✗", "✓"))]
    elif label.startswith("5/"):
        picks = [ln for ln in lines if any(k in ln for k in ("标定", "deskew", "双侧融合", "没扫到", "★", "⚠", "已写出"))]
    elif label.startswith("6/") or label.startswith("9/"):
        picks = [ln for ln in lines if any(k in ln for k in ("收口", "收紧", "★", "⚠", "法兰", "轴上满光瞳", "fix_semi", "可变间隔"))]
        if len(picks) > 10:
            picks = picks[:6] + picks[-4:]
    elif label.startswith("7"):
        picks = [ln for ln in lines if any(k in ln for k in ("渐晕", "VCX", "VCY", "切到", "光瞳", "轴上", "FOV", "写回", "⚠", "★", "通过", "✓"))]
        if len(picks) > 8:
            picks = picks[-8:]
    elif label.startswith("8/"):
        picks = [ln for ln in lines if any(k in ln for k in ("碰撞", "干涉", "穿插", "负", "最小", "通过", "OK", "✓", "⚠", "★", "已写"))]
        if len(picks) > 8:
            picks = picks[-8:]
    elif label.startswith("10") or label.startswith("12c") or label.startswith("12d"):
        picks = [ln for ln in lines if any(k in ln for k in ("已写", "写出", "自检", "EFL", "FAIL", "PASS", "⚠", "★", "Offset", "exact", "catalog", ".zmx", ".seq"))]
    elif label.startswith("11/"):
        picks = [ln for ln in lines if any(k in ln for k in ("标定", "重合度", "已写出", "可疑"))]
    elif label.startswith("12"):
        picks = [ln for ln in lines if any(k in ln for k in ("Config", "Cfg", "PASS", "FAIL", "max_diff", "最大差", "写入", "合并", "跳过", "⚠", "✓", "✗", "EFL", "FNO", "VIG"))]
        if len(picks) > 14:
            picks = picks[-14:]
    if not picks and lines:
        picks = lines[-2:]
    return picks[:14]


def run_step(cmd, env, label, log_fh, quiet=True):
    t0 = time.time()
    cmd_str = " ".join(cmd)
    if log_fh is not None:
        log_fh.write(f"\n==================== [{label}] ====================\nCMD: {cmd_str}\n")
        log_fh.flush()
    if not quiet:
        print(f"\n>>> [{label}] {cmd_str}", flush=True)
        r = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, encoding="utf-8", errors="replace")
        out = r.stdout or ""
        if out:
            print(out, end="" if out.endswith("\n") else "\n", flush=True)
        if log_fh is not None:
            log_fh.write(out + ("\n" if not out.endswith("\n") else ""))
            log_fh.flush()
        if r.returncode != 0:
            sys.exit(f"步骤失败 [{label}] (exit={r.returncode})")
        return out

    # quiet 模式：抓全量日志入 stageA.log，终端只打印精简摘要
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    dt = time.time() - t0
    if log_fh is not None:
        if r.stdout:
            log_fh.write(r.stdout + ("\n" if not r.stdout.endswith("\n") else ""))
        if r.stderr:
            log_fh.write("--- STDERR ---\n" + r.stderr + ("\n" if not r.stderr.endswith("\n") else ""))
        log_fh.write(f"[exit={r.returncode}, {dt:.1f}s]\n")
        log_fh.flush()

    if r.returncode != 0:
        print(f"\n[FAIL] {label} (exit={r.returncode}, {dt:.1f}s)", flush=True)
        tail = ((r.stdout or "") + "\n" + (r.stderr or "")).strip().splitlines()[-45:]
        for ln in tail:
            print("  " + ln, flush=True)
        sys.exit(f"步骤失败 [{label}] (完整日志见 stageA.log)")

    picks = summarize_step(label, r.stdout, r.stderr)
    print(f"[OK] {label:<16s} ({dt:4.1f}s)" + (f" | {picks[0]}" if len(picks) == 1 else ""), flush=True)
    if len(picks) > 1:
        for ln in picks:
            print(f"     {ln}", flush=True)
    return r.stdout or ""


def has_neg_d(spec_path, emb_idx=0):
    spec = json.load(open(spec_path, encoding="utf-8"))
    emb = spec["embodiments"][emb_idx]
    var = emb.get("variable") or {}
    for s in emb.get("surfaces") or []:
        if s["i"] == "IMG":
            continue
        D = s.get("D")
        if isinstance(D, str):
            if any(float(v) < -1e-6 for v in (var.get(D) or {}).values()):
                return True
        elif D is not None and float(D) < -1e-6:
            return True
    return False


def has_offset_glass(spec_path, emb_idx=0):
    spec = json.load(open(spec_path, encoding="utf-8"))
    return any(s.get("glass_offset") for s in spec["embodiments"][emb_idx].get("surfaces") or [])


def raise_axial_clipped(spec_path, emb_idx=0, axm=0.05):
    """检查是否有面口径小于 axial_3d + axm；有则原地抬升并返回抬升面数。"""
    spec = json.load(open(spec_path, encoding="utf-8"))
    emb = spec["embodiments"][emb_idx]
    axl = (spec.get("zmx") or {}).get("axial_3d") or []
    if not axl:
        return 0
    raised = 0
    surfs = [s for s in emb["surfaces"] if s["i"] != "IMG"]
    for idx, s in enumerate(surfs):
        if idx >= len(axl) or not axl[idx]:
            continue
        extra = s.get("extra") or {}
        phi = extra.get("有効径 φi")
        if phi is None:
            continue
        need = float(axl[idx]) + axm
        if float(phi) / 2.0 < need - 1e-4:
            extra["有効径 φi"] = round(2.0 * need, 3)
            s["extra"] = extra
            raised += 1
            print(f"  [自动抬口径] 面 {s['i']}: r={float(phi)/2:.3f} → {need:.3f} (axial_3d={axl[idx]:.3f})")
    if raised:
        json.dump(spec, open(spec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return raised


def parse_aptrace_cal(ap_stdout):
    """从 aptrace.py 输出解析 (pxmm, x0, axis, deskewed)。"""
    deskewed = ("自动去斜" in ap_stdout or "[deskew]" in ap_stdout) and ("无需旋转" not in ap_stdout)
    m = re.search(r"([0-9.]+)\s*px/mm\s+面1顶点\s*x=([0-9.-]+)\s+光轴行\s*y=(\d+)", ap_stdout)
    if m:
        return float(m.group(1)), float(m.group(2)), int(m.group(3)), deskewed
    return None, None, None, deskewed


def sync_semi_diameters_from_phi(spec_path, emb_idx=0):
    """把最终 apcap 收紧后的 有効径/2 同步到 zmx.semi_diameters，使 layout_check 红点与最终 .zmx 完全一致。"""
    spec = json.load(open(spec_path, encoding="utf-8"))
    emb = spec["embodiments"][emb_idx]
    sd = spec.setdefault("zmx", {}).setdefault("semi_diameters", {})
    for s in emb.get("surfaces") or []:
        if s["i"] == "IMG":
            continue
        phi = (s.get("extra") or {}).get("有効径 φi")
        if phi:
            sd[str(s["i"])] = round(float(phi) / 2.0, 3)
    json.dump(spec, open(spec_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def main():
    t_all = time.time()
    ap = argparse.ArgumentParser(description="patent-lens-to-excel 一键 Stage A 确定性流水线")
    ap.add_argument("spec", help="输入 spec.json（已完成抄表，可选已含口径）")
    ap.add_argument("-o", "--out-prefix", required=True, help="输出前缀（不含 _catalog.zmx / .seq）")
    ap.add_argument("--workdir", default="", help="中间文件目录（默认 spec 所在目录）")
    ap.add_argument("--emb", type=int, default=0)
    ap.add_argument("--vendors", nargs="+", default=["HIKARI", "HOYA", "OHARA", "CDGM"])
    ap.add_argument("--alt-only", nargs="*", default=["CDGM"])
    ap.add_argument("--allow-legacy", action="store_true")
    ap.add_argument("--glass-dir", default=r"E:\Download\patent_specs\_glasscat_latest")
    ap.add_argument("--ec", type=float, default=0.30)
    ap.add_argument("--trim", type=float, default=0.30)
    ap.add_argument("--seq-glass", choices=("auto", "exact", "catalog"), default="auto")
    ap.add_argument("--skip-lensmath", action="store_true", help="spec 已跑过 lensmath，直接从 lint/aptrace 继续")
    ap.add_argument("--pdf", default="", help="可选：专利 PDF 路径（触发 aptrace 与 layout_check）")
    ap.add_argument("--page", type=int, default=0, help="断面图页码（1 起）")
    ap.add_argument("--dpi", type=int, default=0, help="aptrace 渲染 DPI（0=按页面 MediaBox 自动选安全值）")
    ap.add_argument("--crop", default="", help="aptrace 裁切区 WxH+X+Y（按 --dpi 像素坐标）")
    ap.add_argument("--rotate", type=float, default=0.0)
    ap.add_argument("--side", choices=("both", "lower", "upper"), default="both", help="aptrace 扫描侧（默认 both）")
    ap.add_argument("--clip", default="", help="aptrace 分区截断底边，如 '1010:735,999999:606'")
    ap.add_argument("--rmax", type=float, default=60.0, help="aptrace 最大扫描半径(mm)")
    ap.add_argument("--rad", type=int, default=4, help="aptrace 墨迹窗口半径(px)")
    ap.add_argument("--thr", type=int, default=170, help="aptrace 灰度阈值")
    ap.add_argument("--deskew", action="store_true", default=False,
                    help="老扫描件自动亚度去斜（默认关闭，仅用于 1990s–2000s 歪斜老专利，避免误倾现代数字图）")
    ap.add_argument("--no-deskew", dest="deskew", action="store_false")
    ap.add_argument("--zos", action="store_true", help="串行调用 OpticStudio zapi_vigfit + merge + CheckOnly")
    ap.add_argument("--quiet", action="store_true", default=True, help="精简终端摘要，完整日志写入 stageA.log（默认开启）")
    ap.add_argument("--verbose", dest="quiet", action="store_false", help="关闭静默模式，打印全部子步骤输出")
    args = ap.parse_args()

    wd = args.workdir or os.path.dirname(os.path.abspath(args.spec))
    os.makedirs(wd, exist_ok=True)
    log_path = os.path.join(wd, "stageA.log")

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    if os.path.isdir(POPPLER_BIN) and POPPLER_BIN.lower() not in env.get("PATH", "").lower():
        env["PATH"] = POPPLER_BIN + os.pathsep + env.get("PATH", "")

    ap_dpi = args.dpi
    if args.pdf and args.page > 0 and ap_dpi <= 0:
        ap_dpi = auto_safe_dpi(args.pdf, args.page)

    with open(log_path, "w", encoding="utf-8") as log_fh:
        # 1. init_glasscat
        run_step([PY, os.path.join(SCRIPTS, "init_glasscat.py"), "--out", args.glass_dir],
                 env, "1/init_glasscat", log_fh, args.quiet)
        env["PATENT_GLASS_DIR"] = args.glass_dir

        cur = os.path.abspath(args.spec)

        # 2. dropneg (only if needed)
        if has_neg_d(cur, args.emb):
            dn = os.path.join(wd, "spec.dropneg.json")
            run_step([PY, os.path.join(SCRIPTS, "dropneg.py"), cur, "-o", dn],
                     env, "2/dropneg", log_fh, args.quiet)
            cur = dn

        # 3. lensmath
        if not args.skip_lensmath:
            matched = os.path.join(wd, "spec.matched.json")
            cmd = [PY, os.path.join(SCRIPTS, "lensmath.py"), cur, "--write", matched, "--vendors", *args.vendors]
            if args.alt_only:
                cmd += ["--alt-only", *args.alt_only]
            if args.allow_legacy:
                cmd += ["--allow-legacy"]
            run_step(cmd, env, "3/lensmath", log_fh, args.quiet)
            cur = matched

        # 4. spec_lint
        run_step([PY, os.path.join(SCRIPTS, "spec_lint.py"), cur, "--emb", str(args.emb)],
                 env, "4/spec_lint", log_fh, args.quiet)

        # 5. optional aptrace
        ap_cal = (None, None, None, False)
        if args.pdf and args.page > 0:
            fig_out = os.path.join(wd, "spec.fig.json")
            cmd = [PY, os.path.join(SCRIPTS, "aptrace.py"), args.pdf, str(args.page), cur,
                   "-o", fig_out, "--emb", str(args.emb),
                   "--dpi", str(ap_dpi), "--side", args.side,
                   "--rmax", str(args.rmax), "--rad", str(args.rad), "--thr", str(args.thr)]
            if args.crop:
                cmd += ["--crop", args.crop]
            if args.rotate:
                cmd += ["--rotate", str(args.rotate)]
            if args.clip:
                cmd += ["--clip", args.clip]
            if args.deskew:
                cmd += ["--deskew"]
            ap_out = run_step(cmd, env, "5/aptrace", log_fh, args.quiet)
            ap_cal = parse_aptrace_cal(ap_out)
            cur = fig_out
            # 硬检查：绝不允许非光阑面漏口径（否则 apcap 会跳过该间隙导致相邻面穿模打架）
            _sp = json.load(open(cur, encoding="utf-8"))
            _miss = [s["i"] for s in _sp["embodiments"][args.emb]["surfaces"]
                     if s["i"] != "IMG" and not s.get("stop") and s["i"] != "STO"
                     and not (s.get("extra") or {}).get("有効径 φi")]
            if _miss:
                sys.exit(f"步骤中断 [5/aptrace]: 以下非光阑面未扫到口径 {_miss}，请调大 --rad 或手工补齐后再跑 apcap（防相邻面穿模）")

        # 6. apcap --trim 0 (geometric pre-cap before vignet)
        final_spec = os.path.join(wd, "spec.final.json")
        run_step([PY, os.path.join(SCRIPTS, "apcap.py"), cur, "-o", final_spec,
                  "--ec", str(args.ec), "--trim", "0"],
                 env, "6/apcap_pre", log_fh, args.quiet)

        # 7. vignet (with 1 auto-retry if axial full pupil was clipped)
        run_step([PY, os.path.join(SCRIPTS, "vignet.py"), final_spec, "--write", final_spec],
                 env, "7a/vignet", log_fh, args.quiet)
        if raise_axial_clipped(final_spec, args.emb) > 0:
            run_step([PY, os.path.join(SCRIPTS, "vignet.py"), final_spec, "--write", final_spec],
                     env, "7b/vignet_retry", log_fh, args.quiet)

        # 8. clearance (--write 写入 zmx.semi_diameters 供 layout_check 使用)
        run_step([PY, os.path.join(SCRIPTS, "clearance.py"), final_spec, "--write", final_spec],
                 env, "8/clearance", log_fh, args.quiet)

        # 9. final apcap --trim (NEVER re-run vignet after this!)
        run_step([PY, os.path.join(SCRIPTS, "apcap.py"), final_spec, "-o", final_spec,
                  "--ec", str(args.ec), "--trim", str(args.trim)],
                 env, "9/apcap_final", log_fh, args.quiet)
        sync_semi_diameters_from_phi(final_spec, args.emb)

        # 10. make_zmx + make_seq
        pref = args.out_prefix
        zmx_out = pref + "_catalog.zmx"
        seq_out = pref + ".seq"
        seq_glass = ("exact" if has_offset_glass(final_spec, args.emb) else "catalog") if args.seq_glass == "auto" else args.seq_glass
        run_step([PY, os.path.join(SCRIPTS, "make_zmx.py"), final_spec, "-o", pref, "--emb", str(args.emb)],
                 env, "10a/make_zmx", log_fh, args.quiet)
        run_step([PY, os.path.join(SCRIPTS, "make_seq.py"), final_spec, "-o", seq_out,
                  "--emb", str(args.emb), "--glass", seq_glass],
                 env, "10b/make_seq", log_fh, args.quiet)

        # 11. optional layout_check (显式传 --rotate 与同步缩放的 --dpi/--crop/--pxmm/--x0/--axis)
        lc_png = ""
        if args.pdf and args.page > 0:
            lc_png = os.path.join(wd, "layout_check.png")
            lc_dpi = max(72, ap_dpi // 2) if ap_dpi >= 140 else ap_dpi
            ratio = float(lc_dpi) / float(ap_dpi)
            cmd = [PY, os.path.join(SCRIPTS, "layout_check.py"), args.pdf, str(args.page),
                   final_spec, "-o", lc_png, "--emb", str(args.emb),
                   "--dpi", str(lc_dpi), "--rotate", str(int(round(args.rotate)))]
            if args.crop:
                cmd += ["--crop", scale_crop_str(args.crop, ratio)]
            pxmm, x0, axis, deskewed = ap_cal
            if pxmm is not None and not deskewed:
                cmd += ["--pxmm", f"{pxmm * ratio:.4f}",
                        "--x0", f"{x0 * ratio:.2f}",
                        "--axis", str(int(round(axis * ratio)))]
            run_step(cmd, env, "11/layout_check", log_fh, args.quiet)

        # 12. optional OpticStudio ZOS-API vigfit + merge + re-export + CheckOnly
        if args.zos:
            vig_json = os.path.join(wd, "vigfit.json")
            run_step(["powershell", "-ExecutionPolicy", "Bypass", "-File",
                      os.path.join(SCRIPTS, "zapi_vigfit.ps1"), "-File", zmx_out, "-Out", vig_json],
                     env, "12a/zapi_vigfit", log_fh, args.quiet)
            run_step([PY, os.path.join(SCRIPTS, "vigfit_merge.py"), final_spec, vig_json],
                     env, "12b/vigfit_merge", log_fh, args.quiet)
            run_step([PY, os.path.join(SCRIPTS, "make_zmx.py"), final_spec, "-o", pref, "--emb", str(args.emb)],
                     env, "12c/make_zmx_re", log_fh, args.quiet)
            run_step([PY, os.path.join(SCRIPTS, "make_seq.py"), final_spec, "-o", seq_out,
                      "--emb", str(args.emb), "--glass", seq_glass],
                     env, "12d/make_seq_re", log_fh, args.quiet)
            run_step(["powershell", "-ExecutionPolicy", "Bypass", "-File",
                      os.path.join(SCRIPTS, "zapi_vigfit.ps1"), "-File", zmx_out, "-CheckOnly"],
                     env, "12e/zapi_checkonly", log_fh, args.quiet)

    elapsed = time.time() - t_all
    print(f"\n=== Stage A 完成 ({elapsed:.1f}s) ===")
    print(f"  spec : {final_spec}")
    print(f"  zmx  : {zmx_out}")
    print(f"  seq  : {seq_out}")
    if lc_png:
        print(f"  check: {lc_png}")
    print(f"  log  : {log_path}")


if __name__ == "__main__":
    main()
