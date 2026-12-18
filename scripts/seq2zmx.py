#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
seq2zmx.py —— CODE V 序列文件 .seq  →  Zemax .zmx（与 make_seq.py 相反的方向）

    python3 seq2zmx.py A2628.seq -o A2628.zmx \
        [--gcat "CDGM=CDGM-ZEMAX202609,HOYA=HOYA20260707"] [--glassdir DIR] \
        [--reverse-fields] [--raim 2] [--no-clap]

对照表见 references/codev-seq.md（那份是 zmx→seq，反过来读即可）。几条要点：

* 渐晕要反算，不是照抄：VCY=(VUY+VLY)/2、**VDY=(VLY−VUY)/2（带负号）**、VCX=VUX(=VLX)。
  CODE V 自带的「导出 Zemax」把 VDY 写成了 +(VUY−VLY)/2，符号是反的。
* CODE V 的 `FNO` = **所用共轭下的近轴工作 F 数**（LensSystemSetupRM p.27-29），
  正好就是 Zemax 的 **Paraxial Working F/#**（`FNUM <v> 1`）。所以头部写 `FNUM <FNO> 1`，
  `ZOO FNO` 逐结构原样铺成 `APER` —— 两边定义完全相同，CODE V 在每个结构算出的入瞳 Zemax 会原样复现。
  （旧版写 `FNUM <v> 0` = Image Space F/#，那是按 ∞ 共轭 EFL/EPD 定义的，内对焦镜头近距会把光阑缩掉，错。）
* CODE V 的 `CIR` 是**挡光的实口径** → `DIAM <v> 1`（固定）+ `CLAP 0 <v> 0`；没写 CIR 的面留自动。
* 玻璃名反查：`DQK3L_CDGM` → 去掉厂家后缀，按「去掉所有非字母数字」与目录牌号比对 → `D-QK3L`。
  查不到就报错退出，**不要**默默退化成模型玻璃（CODE V 自带导出就是全退成 nd=1.5/vd=0 的废文件）。
* 视场顺序默认**原样保留**（CODE V 轴上在前），这样两边逐项对得上；要 Zemax 习惯用 --reverse-fields。
* CCY/THC 变量标记、PIK 拾取解、CMP/DSX/DSY/BTX/BTY 公差数据**不转**，会在结束时逐条列出来。
"""
import re, os, sys, math, argparse

# ---------------- 玻璃目录 ----------------
def load_cat(path):
    b = open(path, 'rb').read()
    if b[:2] in (b'\xff\xfe', b'\xfe\xff'):
        txt = b.decode('utf-16')
    else:
        try:    txt = b.decode('utf-8')
        except UnicodeDecodeError: txt = b.decode('latin-1')
    out = {}
    if path.lower().endswith('.csv'):
        for ln in txt.splitlines()[1:]:
            f = ln.split(',')
            if len(f) >= 3:
                try: out[f[0].strip()] = (float(f[1]), float(f[2]))
                except ValueError: pass
        return out
    for ln in txt.splitlines():
        if ln.startswith('NM '):
            f = ln.split()
            try: out[f[1]] = (float(f[4]), float(f[5]))
            except (IndexError, ValueError): pass
    return out

def cat_dirs(extra):
    d = []
    if extra: d.append(extra)
    if os.environ.get('PATENT_GLASS_DIR'): d.append(os.environ['PATENT_GLASS_DIR'])
    d.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'assets', 'glass'))
    return d

ZEMAX_GLASSCAT = [r'E:\Documents\Zemax\Glasscat', os.path.expanduser(r'~\Documents\Zemax\Glasscat')]
def alt_cats(vend, extra):
    seen, out = set(), []
    for d in cat_dirs(extra) + ZEMAX_GLASSCAT:
        if not os.path.isdir(d): continue
        for fn in sorted(os.listdir(d), reverse=True):          # 新版本在前
            stem, ext = os.path.splitext(fn)
            if ext.lower() == '.agf' and stem.upper().startswith(vend) and stem.upper() not in seen:
                seen.add(stem.upper()); out.append((os.path.join(d, fn), stem))
    return out

CATS = {}
def vendor_cat(vend, extra):
    if vend in CATS: return CATS[vend]
    for d in cat_dirs(extra):
        if not os.path.isdir(d): continue
        for fn in sorted(os.listdir(d)):
            stem, ext = os.path.splitext(fn)
            if ext.lower() not in ('.agf', '.csv'): continue
            if stem.upper() == vend or stem.upper().startswith(vend):
                CATS[vend] = (load_cat(os.path.join(d, fn)), stem)
                return CATS[vend]
    CATS[vend] = ({}, None)
    return CATS[vend]

def key(s): return re.sub(r'[^A-Z0-9]', '', s.upper())


def model_glass_token(g):
    """CODE V 模型玻璃的两种合法单词写法 → (nd, vd)；不是模型玻璃返回 None。
        nd:νd     1.86321:41.27
        xxx.yyy   .xxx = nd−1、.yyy = νd/100，如 863210.4127、517.642（Lens System Setup RM p.525）
    以前只认「nd vd」两个词，这两种会落到牌号分支、在 rsplit('_') 上崩掉。"""
    num_re = r'[-+]?(\d+\.?\d*|\.\d+)'
    m = re.match(r'^(%s):(%s)$' % (num_re, num_re), g)
    if m:
        return (float(m.group(1)), float(m.group(3)))
    m = re.match(r'^(\d+)\.(\d+)$', g)
    if m:
        return (1.0 + float('0.' + m.group(1)), float('0.' + m.group(2)) * 100.0)
    return None

# ---------------- 读 .seq ----------------
def read_seq(path):
    raw = open(path, encoding='latin-1').read().replace('\r\n', '\n')
    lines = []
    for ln in raw.split('\n'):
        if lines and lines[-1].endswith('&'):
            lines[-1] = lines[-1][:-1] + ' ' + ln.strip()
        else:
            lines.append(ln.rstrip())
    return [l for l in lines if l.strip()]

def parse(lines):
    hdr, surfs, zoo, extras = {}, [], {}, []
    nz, cur = 1, None
    for ln in lines:
        t = ln.strip()
        if not ln.startswith(' '):                       # 顶格命令
            m = re.match(r'^(S|SO|SI)\s+(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)(.*)$', ln)
            if m:
                rest = m.group(4).split()
                s = {'kind': m.group(1), 'rdy': float(m.group(2)), 'thi': float(m.group(3)),
                     'glass': None, 'model': None, 'asp': None, 'cir': None,
                     'sto': False, 'oal': None, 'doe': None, 'sps': None}
                if len(rest) >= 2 and not rest[1].startswith('!'):
                    # 旧版 make_seq 的「nd vd」空格写法（CODE V 自己会读错成 n=1.1，但本意清楚，照本意读）
                    try:    s['model'] = (float(rest[0]), float(rest[1]))
                    except ValueError: s['glass'] = rest[0]
                elif rest and not rest[0].startswith('!'):
                    g = rest[0]
                    mg = model_glass_token(g)
                    if mg: s['model'] = mg
                    else:  s['glass'] = g
                surfs.append(s); cur = s; continue
            m = re.match(r'^TIT\s+Z(\d+)\s+(.*)$', t)
            if m:
                zoo.setdefault('TITLES', {})[int(m.group(1))] = m.group(2).strip().strip('"').strip("'").strip('"')
                continue
            if t.startswith('ZOO '):
                p = t.split()
                if len(p) == 2 and p[1].isdigit(): nz = int(p[1]); continue
                if p[1] == 'TIT': continue
                if p[1] in ('THI', 'THC', 'VUY', 'VLY', 'VUX', 'VLX', 'WTF', 'YAN', 'XAN', 'YRI', 'XRI'):
                    zoo[' '.join(p[1:3])] = p[3:]
                else:
                    zoo[p[1]] = p[2:]
                continue
            m = re.match(r'^THI\s+S(\d+)\s+OAL\s+S(\d+)\.\.(\d+)\s+(-?[\d.eE+-]+)', t)
            if m:
                surfs[int(m.group(1))]['oal'] = (int(m.group(2)), float(m.group(4))); continue
            if t.split()[0] in ('PIK', 'CMP', 'DSX', 'DSY', 'BTX', 'BTY', 'DER', 'CLS', 'UID', 'RDM;LEN', 'GO', 'INI'):
                if t.split()[0] not in ('UID', 'DER', 'RDM;LEN', 'GO', 'INI'): extras.append(t)
                continue
            k = t.split()[0]
            if k in ('FNO','EPD','DIM','WL','REF','WTW','XRI','YRI','XAN','YAN','WTF','VUX','VLX','VUY','VLY','TITLE','DOR'):
                hdr[k] = t[len(k):].strip()
            continue
        if cur is None: continue                          # 面属性
        # 衍射面 DIF DOE：HWL 基准波长(nm)、HCO Cj = r^(2j) 的 OPD 系数(mm)（与 make_seq 同义）
        if t.startswith('DIF') and 'DOE' in t.upper():
            cur['doe'] = {'wl_nm': 587.56, 'C': {}}; continue
        if cur['doe'] is not None and re.match(r'^(HOR|HWL|HCT|HCO|HCC|BLT|BLD)\b', t):
            for part in t.split(';'):
                q = part.split()
                if not q: continue
                if q[0] == 'HWL': cur['doe']['wl_nm'] = float(q[1])
                elif q[0] == 'HCO' and len(q) >= 3 and q[1].upper().startswith('C'):
                    cur['doe']['C'][int(q[1][1:])] = float(q[2])
            continue
        # SPS ODD（CODE V 奇偶全有的多项式非球面，Lens System Setup RM p.352）：第 3 个参数 = NRADIUS（0 = 1.0）；
        # SCO C1 / K = 圆锥常数，SCO C(n+1) / ARn = r^n 的系数，SCO NRADIUS 也可以单写。
        # CODE V 自带的 ZEMAXOS_TO_CV 宏把 Zemax 的 Extended Asphere（XASPHERE）转成它，写的是 C5 = r^4、C7 = r^6……
        # 以前这里不认 SPS，这种面整个掉成球面（索尼 16-35 GM II 面 29/30，OpticStudio 里 MTF 全空）。
        m = re.match(r'^SPS\s+(\w+)\s*(-?[\d.eE+-]+)?', t)
        if m:
            if m.group(1).upper() != 'ODD':
                sys.exit('!! 面%d 是 SPS %s，seq2zmx 还不支持（只认 SPS ODD）' % (len(surfs) - 1, m.group(1)))
            nr = float(m.group(2)) if m.group(2) else 0.0
            cur['sps'] = {'K': 0.0, 'nr': nr or 1.0, 'C': {}}
            continue
        if cur['sps'] is not None and re.match(r'^(SCO|SCC)\b', t):
            for part in t.split(';'):
                q = part.split()
                if len(q) < 3 or q[0] != 'SCO':
                    continue                              # SCC = 变量控制码，转换用不到
                nm, v = q[1].upper(), float(q[2])
                mc, ma = re.match(r'^C(\d+)$', nm), re.match(r'^AR(\d+)$', nm)
                if nm == 'K' or (mc and int(mc.group(1)) == 1):
                    cur['sps']['K'] = v
                elif nm == 'NRADIUS':
                    cur['sps']['nr'] = v or 1.0
                elif mc:
                    cur['sps']['C'][int(mc.group(1)) - 1] = v
                elif ma:
                    cur['sps']['C'][int(ma.group(1))] = v
            continue
        if   t.startswith('CIR'): cur['cir'] = float(t.split()[1])
        elif t == 'STO':          cur['sto'] = True
        elif t == 'ASP':          cur['asp'] = {'K': 0.0, 'c': [0.0]*9}
        elif t.startswith('K ') and cur['asp'] is not None:
            cur['asp']['K'] = float(t.split(';')[0].split()[1])
        elif cur['asp'] is not None:
            for part in t.split(';'):
                m = re.match(r'^\s*([A-HJ])\s+(-?[\d.]+(?:[eE]-?\d+)?)\s*$', part)
                if m:
                    k_ = m.group(1); i = 'ABCDEFGH'.find(k_)
                    cur['asp']['c'][i if i >= 0 else 8] = float(m.group(2))
    return hdr, surfs, zoo, nz, extras

# ---------------- 写 .zmx ----------------
def num(x, f='%.15G'): return f % x

def build(seq, args):
    hdr, S, zoo, nz, extras = parse(read_seq(seq))
    # 视场：YRI 实际像高 → FTYP 3；YAN 物方角度(度) → FTYP 0（2026-11-18 加，超广角凸轮用角度视场）
    fkey = 'YRI' if 'YRI' in hdr else ('YAN' if 'YAN' in hdr else None)
    if fkey is None: sys.exit('!! .seq 视场既不是 YRI 也不是 YAN（YOB/YIM 等暂不支持）')
    ftyp = 3 if fkey == 'YRI' else 0
    yfl = [float(x) for x in hdr[fkey].split()]
    yri_cfg = {}
    if fkey == 'YAN' and args.yri:
        # --yri：角度视场导出成实像高视场（lens-bench / catalog 口径）。CODE V 侧的 YAN 是按这些像高换算的，
        # 同一根主光线，渐晕系数原样沿用；ZOO YAN 逐结构角度不再写（像高各结构相同）。
        if args.yri.lower().endswith('.zmx'):
            # --yri <catalog.zmx>：照该 zmx 自己的视场像高（专利 Y′，不一定是 21.64），按大小顺序对上 seq 的视场
            zt = open(args.yri, encoding='latin-1', errors='ignore').read().splitlines()
            ft = [l for l in zt if l.startswith('FTYP')][0].split()
            if ft[1] != '3': sys.exit('!! %s 不是实像高视场（FTYP %s）' % (args.yri, ft[1]))
            nfz = int(ft[3]); zv = [float(x) for x in [l for l in zt if l.startswith('YFLN')][0].split()[1:1+nfz]]
            if nfz != len(yfl): sys.exit('!! %s 有 %d 个视场，seq 有 %d 个' % (args.yri, nfz, len(yfl)))
            rk = sorted(range(len(yfl)), key=lambda k: abs(yfl[k])); zs = sorted(zv, key=abs)
            hv = [0.0]*len(yfl)
            for r, k in enumerate(rk): hv[k] = zs[r]
            # catalog 的 MCE YFIE（像高随组态变化，如 RF 24-240 W 端 Y′ 19.00）→ 按同样的大小顺序映射到 seq 视场
            crk = sorted(range(nfz), key=lambda q: abs(zv[q]))           # catalog 视场按 |像高| 排名
            c2s = {crk[r] + 1: rk[r] for r in range(nfz)}                  # catalog 视场号(1起) → seq 视场下标
            for l in zt:
                if l.startswith('YFIE'):
                    q = l.split(); fi, cf, val = int(q[1]), int(q[2]), float(q[3])
                    yri_cfg.setdefault(c2s[fi], {})[cf] = val
        else:
            hv = [float(x) for x in args.yri.split(',')]
        if len(hv) == 1:
            hv = [hv[0] * k / (len(yfl) - 1) for k in range(len(yfl))]
        if len(hv) != len(yfl): sys.exit('!! --yri 给了 %d 个像高，seq 有 %d 个视场' % (len(hv), len(yfl)))
        yfl, fkey, ftyp = hv, 'YRI', 3
    wtf = [float(x) for x in hdr.get('WTF', ' '.join(['1']*len(yfl))).split()]
    wl  = [float(x) for x in hdr['WL'].split()]
    wtw = [float(x) for x in hdr.get('WTW', ' '.join(['1']*len(wl))).split()]
    ref = int(float(hdr.get('REF', 1)))
    nf  = len(yfl)
    order = list(range(nf))[::-1] if args.reverse_fields else list(range(nf))

    def vg(cfg, j):   # j = CODE V 视场下标(0起)
        def g(tag):
            k = '%s F%d' % (tag, j+1)
            if k in zoo: return float(zoo[k][cfg-1])
            v = hdr.get(tag)
            return float(v.split()[j]) if v else 0.0
        z = lambda x: 0.0 if abs(x) < 1e-7 else x
        vuy, vly, vux = z(g('VUY')), z(g('VLY')), z(g('VUX'))
        return ((vly-vuy)/2.0, (vuy+vly)/2.0, vux)        # VDY, VCY, VCX

    gmap = dict(p.split('=') for p in args.gcat.split(',')) if args.gcat else {}
    gcat, notes, used = [], [], {}
    def zglass(s):
        cv = s['glass']; nm, vend = cv.rsplit('_', 1)
        cat, stem = vendor_cat(vend.upper(), args.glassdir)
        for k, v in cat.items():
            if key(k) == key(nm):
                name = gmap.get(vend.upper(), stem)
                if name and name not in gcat: gcat.append(name)
                used[cv] = (k, v[0], v[1])
                return k, v[0], v[1]
        # 主目录里没有（如 OHARA 现行目录已删的 S-LAM52）→ 依次找同厂家的其它 .AGF（含 Zemax Glasscat 里的 OHARA_240131 等旧版）
        for altp, astem in alt_cats(vend.upper(), args.glassdir):
            acat = load_cat(altp)
            for k, v in acat.items():
                if key(k) == key(nm):
                    if astem not in gcat: gcat.append(astem)
                    used[cv] = (k, v[0], v[1])
                    notes.append('%s 不在主目录，取自 %s（GCAT 已加）' % (k, astem))
                    return k, v[0], v[1]
        sys.exit('!! %s 目录里找不到牌号 %s（先把该厂家的 .AGF 放进 assets/glass 或 PATENT_GLASS_DIR）' % (vend, nm))

    L = []; a = L.append
    a('VERS 240529 1 1 L000001')
    a('MODE SEQ')
    a('NAME %s' % (args.name or os.path.splitext(os.path.basename(seq))[0]))
    a('NOTE 0 Converted from CODE V sequence file %s by seq2zmx.py' % os.path.basename(seq))
    a('NOTE 1 ""')
    a('PFIL 0 0 0'); a('LANG 0'); a('UNIT MM X W X CM MR CPMM')
    # FNO（CODE V）= 近轴工作 F 数 = Zemax Paraxial Working F/#（FNUM 第 2 字段 1）；EPD → ENPD
    # --satp：多结构时 ∞ 组态写 SATP=1（Image Space F/#）、有限物距组态写 SATP=4（Paraxial Working F/#）
    s0_list = [float(x) for x in zoo['THI S0']] if 'THI S0' in zoo else [S[0]['thi']]*nz
    use_satp = bool(getattr(args, 'satp', False) and nz > 1 and 'FNO' in hdr)
    satp_vals = [1 if s0_list[c-1] > 1e9 else 4 for c in range(1, nz+1)] if use_satp else None
    if 'FNO' in hdr:
        fnum_flag = 0 if (satp_vals and satp_vals[0] == 1) else 1
        a('FNUM %s %d' % (num(float(hdr['FNO'])), fnum_flag))
    elif 'EPD' in hdr:
        a('ENPD %s' % num(float(hdr['EPD'])))
    else:
        sys.exit('!! .seq 里既没有 FNO 也没有 EPD（NA/NAO 口径暂不支持），请先在 CODE V 里换成 FNO 或 EPD')
    a('ENVD 20 1 0'); a('GFAC 0 0')
    for s in S:
        if s['glass']: zglass(s)
    a('GCAT ' + ' '.join(gcat))
    a('RAIM 0 %d 1 1 0 0 0 0 0 1' % args.raim)
    a('PUSH 0 0 0 0 0 0'); a('SDMA 0 1 0'); a('OMMA 1 1')
    a('FTYP %d 0 %d %d 0 0 0 %d' % (ftyp, nf, len(wl), nf))
    pad = lambda v, m=12: list(v) + [0.0]*(m-len(v))
    a('XFLN ' + ' '.join(num(x) for x in pad([0.0]*nf)))
    a('YFLN ' + ' '.join(num(yfl[i]) for i in order) + ' 0 0')
    a('FWGN ' + ' '.join(num(wtf[i]) for i in order) + ' 0 0')
    v1 = [vg(1, i) for i in order]
    a('VDXN ' + ' '.join(num(x) for x in pad([0.0]*nf)))
    a('VDYN ' + ' '.join(num(x[0]) for x in v1) + ' 0 0')
    a('VCXN ' + ' '.join(num(x[2]) for x in v1) + ' 0 0')
    a('VCYN ' + ' '.join(num(x[1]) for x in v1) + ' 0 0')
    a('VANN ' + ' '.join(num(x) for x in pad([0.0]*nf)))
    for i, (lam, w) in enumerate(zip(wl, wtw), 1):
        a('WAVM %d %s %s' % (i, num(lam/1000.0), num(w)))
    for i in range(len(wl)+1, 25): a('WAVM %d 0.55 0' % i)
    a('PWAV %d' % ref)
    a('POLS 1 0 1 0 0 1 0'); a('GLRS 1 0')
    a('GSTD 0 100.000 100.000 100.000 100.000 100.000 100.000 0 1 1 0 0 1 1 1 1 1 1')
    a('NSCD 100 500 0 0.001 10 9.9999999999999995e-07 0 0 0 0 0 0 1000000 0 2')
    a('COFN QF "COATING.DAT" "SCATTER_PROFILE.DAT" "ABG_DATA.DAT" "PROFILE.GRD"')
    a('COFN COATING.DAT SCATTER_PROFILE.DAT ABG_DATA.DAT PROFILE.GRD')

    for idx, s in enumerate(S):
        a('SURF %d' % idx)
        if s['sto']: a('  STOP')
        # CODE V 的 ASP 带到 r^20（A..D / E..H / J）。Zemax 的 Even Asphere 只到 r^16，
        # 所以 H(r^18)/J(r^20) 一旦非零就必须换 Extended Asphere（TYPE XASPHERE），
        # 系数改放 Extra Data：XDAT 1=项数(10)、2=归一化半径(1.0)、3=r^2(留 0)、4..12=r^4..r^20。
        # 格式实证自用户机器上 5 个真文件与 cv2zmx 宏，见 references/zmx-format.md。
        hi = bool(s['asp']) and (s['asp']['c'][7] or s['asp']['c'][8])
        ztyp = 'STANDARD' if not s['asp'] else ('XASPHERE' if hi else 'EVENASPH')
        if s.get('doe'):
            if s['asp']: raise SystemExit('面%d 同时有 ASP 与 DOE，未支持' % idx)
            ztyp = 'BINARY_2'
        if s.get('sps'):
            if s['asp'] or s.get('doe'): raise SystemExit('面%d 同时有 SPS ODD 与 ASP/DOE，未支持' % idx)
            # 只有偶数次 → Extended Asphere（XASPHERE，XDAT 2+i = ρ^(2i)）；有奇数次 → Extended Odd Asphere
            # （XOSPHERE，XDAT 2+k = ρ^k）。两者 XDAT 1 = 项数、XDAT 2 = 归一化半径，和 CODE V 的 NRADIUS 同义
            pw = sorted(k for k, v in s['sps']['C'].items() if v)
            ztyp = 'XOSPHERE' if any(k % 2 for k in pw) else 'XASPHERE'
        a('  TYPE ' + ztyp)
        a('  CURV %s 0 0 0 0 ""' % num(0.0 if s['rdy'] == 0 else 1.0/s['rdy'], '%.16G'))
        a('  HIDE 0 0 0 0 0 0 0 0 0 0 0 0'); a('  MIRR 2 0'); a('  SLAB %d' % (idx+1))
        if ztyp == 'BINARY_2':
            # 与 make_zmx 相同：PARM 0 = 级次；XDAT1 = 项数、XDAT2 = Rn(1)、XDAT 2+j = 2π/λ0[mm]·Cj
            a('  PARM 0 1')
            for p in range(1, 9): a('  PARM %d 0' % p)
            C = s['doe']['C']; nmax = max(C) if C else 0
            lam = s['doe']['wl_nm'] * 1e-6
            xd = '  XDAT %d %.12E 0 0 0.000000000000E+00 0.000000000000E+00 0 ""'
            a(xd % (1, float(nmax))); a(xd % (2, 1.0))
            for j in range(1, nmax + 1):
                a(xd % (j + 2, 2 * math.pi / lam * C.get(j, 0.0)))
        elif ztyp == 'EVENASPH':
            a('  PARM 1 0')
            for p in range(2, 9): a('  PARM %d %s' % (p, num(s['asp']['c'][p-2])))
        elif s.get('sps'):
            xd = '  XDAT %d %.12E 0 0 1.000000000000E+00 0.000000000000E+00 0 ""'
            C = s['sps']['C']; pmax = max([k for k, v in C.items() if v] or [2])
            if ztyp == 'XASPHERE':
                n = (pmax + 1) // 2
                a(xd % (1, float(n))); a(xd % (2, s['sps']['nr']))
                for i in range(1, n + 1): a(xd % (i + 2, float(C.get(2 * i, 0.0))))
            else:
                a(xd % (1, float(pmax))); a(xd % (2, s['sps']['nr']))
                for k in range(1, pmax + 1): a(xd % (k + 2, float(C.get(k, 0.0))))
            notes.append('面%d 是 CODE V 的 SPS ODD → %s（系数在 Extra Data Editor 里）'
                         % (idx, 'Extended Asphere' if ztyp == 'XASPHERE' else 'Extended Odd Asphere'))
        elif ztyp == 'XASPHERE':
            xd = '  XDAT %d %.12E 0 0 1.000000000000E+00 0.000000000000E+00 0 ""'
            a(xd % (1, 10.0)); a(xd % (2, 1.0)); a(xd % (3, 0.0))
            for j in range(9): a(xd % (j + 4, float(s['asp']['c'][j])))
            notes.append('面%d 的 H(r^18)/J(r^20) 非零 → 已写成 Extended Asphere（XASPHERE），'
                         '系数在 Extra Data Editor 里' % idx)
        a('  DISZ ' + ('INFINITY' if s['kind'] == 'SO' and s['thi'] > 1e9 else
                       ('0' if s['kind'] == 'SI' else num(s['thi']))))
        if s['oal']:
            a('  TOLE %d %s' % (s['oal'][0], num(s['oal'][1])))
        if s['glass']:
            gn, nd, vd = zglass(s)
            a('  GLAS %s 0 0 %s %s 0 0 0 0 0 0' % (gn, num(nd), num(vd)))
        elif s['model']:
            a('  GLAS ___BLANK 1 0 %s %s 0 0 0 0 0 0' % (num(s['model'][0]), num(s['model'][1])))
            notes.append('面%d 是 CODE V 模型玻璃 → zmx 模型玻璃，dPgF 留 0（二级光谱不准，建议配真实牌号）' % idx)
        if s['asp']: a('  CONI %s' % num(s['asp']['K']))
        elif s.get('sps'): a('  CONI %s' % num(s['sps']['K']))
        if s['cir'] is not None:
            a('  DIAM %s 1 0 0 1 ""' % num(s['cir'])); a('  MEMA %s 0 0 0 1 ""' % num(s['cir']))
        else:
            a('  DIAM 0 0 0 0 1 ""'); a('  MEMA 0 0 0 0 1 ""')
        a('  POPS 0 0 0 0 0 0 0 0 1 1 1 1 0 0 0 0')
        if s['cir'] is not None and s['kind'] == 'S' and not args.no_clap:
            a('  CLAP 0 %s 0' % num(s['cir']))

    if nz > 1:
        ml = lambda op, sn, cf, v: ('%-4s %3d %3d %.12E 0 0 0 1 1 1.000000000000E+00'
                                    ' 0.000000000000E+00 0 "" 0' % (op, sn, cf, v))
        a('TOL TOFF   0   0 0.0000000000000000E+00 0.0000000000000000E+00   0 0 0 0 0')
        a('MNUM %d 1' % nz)
        tit = zoo.get('TITLES', {})
        for c in range(1, nz+1):
            a('LTTL   0 %3d "%s" 0 0 0 1 1 0 0.0 "" 0' % (c, tit.get(c, 'CFG%d' % c)))
        for k in sorted([x for x in zoo if x.startswith('THI S')], key=lambda x: int(x[5:])):
            sn = int(k[5:])
            if S[sn].get('oal'):
                notes.append('面%d 带 OAL/位置解，已跳过它的 ZOO THI（解与逐结构定值不能同时写）' % sn)
                continue
            for c in range(1, nz+1):
                v = float(zoo[k][c-1])
                a(ml('THIC', sn, c, 1e10 if (sn == 0 and v > 1e9) else v))
        for n_, j in enumerate(order, 1):
            if j in yri_cfg:                       # --yri <catalog.zmx> 带来的逐结构像高
                for c in range(1, nz+1): a(ml('YFIE', n_, c, yri_cfg[j].get(c, yfl[j])))
                continue_field = True
            else:
                continue_field = False
            zk = '%s F%d' % (fkey, j+1)            # ZOO YAN/YRI F<j>：逐结构视场值 → MCE YFIE
            if zk in zoo and not continue_field:
                fv = [float(x) for x in zoo[zk]]
                if any(abs(x - fv[0]) > 1e-12 for x in fv) or abs(fv[0] - yfl[j]) > 1e-12:
                    for c in range(1, nz+1): a(ml('YFIE', n_, c, fv[c-1]))
            for op, ix in (('FVDY', 0), ('FVCY', 1), ('FVCX', 2)):
                vals = [vg(c, j)[ix] for c in range(1, nz+1)]
                if all(abs(x) < 1e-12 for x in vals): continue
                for c in range(1, nz+1): a(ml(op, n_, c, vals[c-1]))
        if 'FNO' in hdr:
            if satp_vals:
                for c in range(1, nz+1):
                    a(ml('SATP', 0, c, float(satp_vals[c-1])))
            # 两边都是「所用共轭下的近轴工作 F 数」，逐结构搬（下面再做 sin/tan 换算）。
            # 没有 ZOO FNO = 每个位置工作 F 数都等于头部 FNO，也要逐结构铺 —— 否则近距结构没法单独换算
            fz = zoo.get('FNO') or [hdr['FNO']]*nz
            for c in range(1, nz+1):
                a(ml('APER', 0, c, float(fz[c-1])))
        elif 'EPD' in hdr and 'EPD' in zoo:
            for c in range(1, nz+1):
                a(ml('APER', 0, c, float(zoo['EPD'][c-1])))
        if fkey == 'YAN' and any(float(v) < 1e9 for v in zoo.get('THI S0', [])):
            notes.append('角度视场 + 有限物距结构：Zemax 的角度按近轴入瞳定物点，CODE V 按实际主光线角度，'
                         '超广角近距结构像高会对不上（11-24 W 0.06x：Zemax 20.52 vs CODE V 21.64）。要精确就改用 YRI/像高视场。')
        # 末尾不写 `CONF 1`：.zmx 里 CONF 行是评价函数操作数，写在这会变成 MFE 里多出来的一个 CONF

    out = args.out or os.path.splitext(seq)[0] + '.zmx'
    open(out, 'w', newline='\r\n', encoding='latin-1').write('\n'.join(L) + '\n')
    # ★ CODE V 的 FNO 在有限共轭下用物方 sin（NAO = sin(atan(EPD/2L))），Zemax 的 Paraxial Working F/# 用 tan。
    #   同一个入瞳：PWFN = √(FNO_CV² − (β/2)²)。β 由写出来的 .zmx 逐结构近轴追迹得到，再把 FNUM/APER 改回去。
    try:
        from make_zmx import cfg_paraxial
        rows = cfg_paraxial(out)
        txt = open(out, encoding='latin-1', newline='').read()   # newline='' 保住 CRLF
        def fix(fno, b):
            return (max(fno*fno - (b/2.0)**2, 1e-12)) ** 0.5
        def aper_sub(m):
            ci = int(m.group(1)); v = float(m.group(2))
            b = rows[ci-1]['beta'] if ci-1 < len(rows) else 0.0
            return 'APER %3d %3d %.12E' % (0, ci, fix(v, b))
        txt2 = re.sub(r'APER +0 +(\d+) +([-+0-9.Ee]+)', aper_sub, txt) if 'FNO' in hdr else txt
        if rows and rows[0]['beta'] > 0 and 'FNO' in hdr:
            txt2 = re.sub(r'^FNUM ([-+0-9.Ee]+) 1', lambda m: 'FNUM %s 1' % num(fix(float(m.group(1)), rows[0]['beta'])),
                          txt2, count=1, flags=re.M)
        if txt2 != txt:
            open(out, 'w', encoding='latin-1', newline='').write(txt2)
            notes.append('CODE V FNO → Zemax Paraxial Working F/#：按 √(FNO²−(β/2)²) 换算（β 逐结构近轴追迹：%s）'
                         % ', '.join('%.4f' % r['beta'] for r in rows))
    except Exception as e:      # 换算失败不影响主流程，但要说出来
        notes.append('★ FNO→PWFN 的 sin/tan 换算没做成（%s），APER 仍是 CODE V 原值，高倍率微距会差 ~0.5%%' % e)
    print('写出 %s：%d 面, %d 结构, %d 视场, %d 波长, GCAT %s'
          % (out, len(S)-2, nz, nf, len(wl), ' '.join(gcat)))
    for cv, (k, nd, vd) in used.items():
        print('   玻璃 %-16s -> %-12s nd=%.5f vd=%.2f' % (cv, k, nd, vd))
    tol = [e for e in extras if e.split()[0] in ('CMP', 'DSX', 'DSY', 'BTX', 'BTY')]
    if tol:
        notes.append('未转换：%d 条公差/补偿记录（CMP/DSX/DSY/BTX/BTY）—— Zemax 用自己的公差编辑器' % len(tol))
    for e in extras:
        if e.split()[0] == 'PIK':
            notes.append('未转换的拾取解（数值已经是当前值，改上游不会跟随）：%s' % e)
    for n_ in dict.fromkeys(notes): print('   ★ ' + n_)
    return out

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('seq'); ap.add_argument('-o', '--out')
    ap.add_argument('--name'); ap.add_argument('--glassdir')
    ap.add_argument('--gcat', help='厂家=目录文件名，逗号分隔，如 "CDGM=CDGM-ZEMAX202609,HOYA=HOYA20260707"')
    ap.add_argument('--reverse-fields', action='store_true', help='视场倒成 Zemax 习惯（最大视场在前）')
    ap.add_argument('--raim', type=int, default=2, help='Ray Aiming 0=Off 1=Paraxial 2=Real（默认 2）')
    ap.add_argument('--no-clap', action='store_true', help='CIR 只写 DIAM，不写挡光的 CLAP')
    ap.add_argument('--satp', action='store_true', help='多结构写 MCE SATP（∞ 组态 1=Image Space F/#，有限物距组态 4=Paraxial Working F/#）')
    ap.add_argument('--yri', help='seq 是角度视场 YAN 时，导出成实像高视场 FTYP 3：给原 catalog.zmx 路径（推荐，照它的'
                    '专利 Y′ 视场），或最大像高（按像高等分），或逗号分隔的每个视场像高。lens-bench 用像高口径（2026-11-18）')
    args = ap.parse_args()
    build(args.seq, args)
