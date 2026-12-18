#!/usr/bin/env python3
"""apcap.py —— 固定口径的干涉体检与自动收口。

背景（用户 2026-09-08 打回）：把 clear semi-dia 按断面图量到的玻璃外径**全部固定**以后，
Zemax 不会再自己发明口径，但也不会再替你检查相邻两面会不会撞上。强弯月/强非球面的
相邻两面在大半径处可能反向弯，空气间隙的**边缘厚度变成负的**，前后透镜互相侵入。
实测 JP2025052870A：面31(R=+37.80) 与面32(R=-124.60,非球面) 轴上隔 7.53mm，
口径给到 19.45/19.55 时在 r≈18.95 处就已经穿插。

用法：  python3 apcap.py <spec.json> [-o out.json] [--ec 0.30] [--et 0.80] [--floor 0.10]
    ec    空气段要求的边缘间隙（自动放宽为 min(ec, 0.5*轴上间隔)，照顾 0.2mm 的设计薄隙）
    et    玻璃段要求的边缘厚度绝对下限
    floor 收口后必须仍比 semi_3d 光束半径大出这么多；顶不住就保留光束+floor 并打★
（CT/ET≤6 的薄厚比只报告、不用来收口 —— 大孔径厚正透镜本来就超，收了会切光束。）
"""
import re
import json, argparse
from math import sqrt

def sag(s, r):
    R = s['R']
    c = 0.0 if R in (None, 0, 'inf') else 1.0/float(R)
    k = s.get('k', 0.0)
    t = 1 - (1+k)*c*c*r*r
    if t <= 0: return None
    z = c*r*r/(1+sqrt(t))
    # 非球面系数：任意整数次（含佳能的奇数次 A3..A15）。r 恒为非负。
    ar = abs(r)
    for key, val in (s.get('asp') or {}).items():
        m = re.fullmatch(r'[Aa]\s*(\d+)', str(key))
        if m and val: z += float(val) * ar ** int(m.group(1))
    return z

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('spec'); ap.add_argument('-o')
    ap.add_argument('--ec', type=float, default=0.30)
    ap.add_argument('--et', type=float, default=0.80)
    ap.add_argument('--floor', type=float, default=0.10)
    ap.add_argument('--trim', type=float, default=0.30,
                    help='把口径收到「实际光束半径 + 这个余量」。断面图量到的是**玻璃外径**'
                         '（含磨边/法兰），当净口径用普遍偏大 0.5~2mm —— 用户 2026-09 打回过。'
                         '收紧只会让口径变小，不会引入新的干涉，也不要在这之后重解渐晕'
                         '（那会越收越小地自激）。给 0 关掉。')
    ap.add_argument('--axm', type=float, default=0.05,
                    help='轴上满光瞳之上再留的余量(mm)。口径切到轴上大光瞳 = 直接把 F 数改大，'
                         '比渐晕严重得多，所以 zmx.axial_3d 是**硬底线**，收紧和收口都不许越过它。')
    ap.add_argument('--back', type=float, default=0.05,
                    help='收口后再退这么多 mm。上限有时正好落在「面不存在」的半球边上（面2 的 |R|=31.105），停在那里面型导数是无穷大，退 0.05 更稳')
    ap.add_argument('--no-fix-all', action='store_true',
                    help='不要重建 fix_semi_surfaces（默认会把所有有口径的面都固定住）')
    a = ap.parse_args()
    spec = json.load(open(a.spec, encoding='utf-8'))
    emb = spec['embodiments'][0]
    asp = {str(x['surface']).replace('面',''): x for x in emb.get('aspheric', [])}
    st = (emb.get('states') or [None])[0]
    S, z = [], 0.0
    # 可变间隔取**全行程里的最小值**（专利各状态 + 已生成的各结构）：变焦/对焦时相邻两面在最近的那一态
    # 才最容易撞（本篇 D13 在 W 端只有 1.000，D18 在 T 端近距只剩 2.164），只看基准态会把口径放得过大。
    # 只用于相邻面干涉；各面 z 坐标本来就只拿来算相邻差。
    cfgs_ = (spec.get('zmx') or {}).get('configs') or []
    try:
        from vignet import cfg_dmap as _cdm      # 补齐 key_after / key_last（结构里只存 key_before）
    except Exception:
        _cdm = None
    _dm = [(_cdm(spec, emb, c) if _cdm else
            {k: v for k, v in c.items() if k in emb['variable'] and not isinstance(v, bool)})
           for c in cfgs_]
    def _dmin(key):
        vs = [float(v) for v in emb['variable'][key].values()]
        vs += [float(d[key]) for d in _dm if key in d]
        return min(vs)
    for q in emb['surfaces']:
        if q['i'] == 'IMG': break
        D = q['D']
        if isinstance(D, str):
            dmin = _dmin(D)
            if abs(dmin - float(emb['variable'][D][st])) > 1e-9:
                print('  面%-3s 可变间隔 %s：基准态 %.3f，全行程最小 %.3f（干涉按最小算）'
                      % (q['i'], D, float(emb['variable'][D][st]), dmin))
            D = dmin
        A = asp.get(str(q['i']))
        S.append({'i': q['i'], 'R': q['R'], 'D': float(D), 'z': z, 'nd': q.get('nd'),
                  'k': (A or {}).get('k', (A or {}).get('K', 0.0)), 'asp': A,
                  'phi': (q.get('extra') or {}).get('有効径 φi')})
        z += float(D)
    beam = (spec.get('zmx') or {}).get('semi_3d') or []
    axl = (spec.get('zmx') or {}).get('axial_3d') or []
    for k, s in enumerate(S):
        s['beam'] = float(beam[k]) if k < len(beam) else 0.0
        s['axial'] = float(axl[k]) if k < len(axl) else 0.0
    if not axl:
        print('  ⚠ spec 里没有 zmx.axial_3d —— 先跑一次新版 vignet.py，否则查不了'
              '「口径有没有切到轴上满光瞳」这条硬底线。')
    # 识别平板滤镜/盖板面（前后均为平面 R=∞/None/0 的玻璃片，或标记 cover=True）：
    # 豁免 --trim 收紧，且口径底线不低于 max_y（防止如 11-27.5 LPF 被裁切小于像高）。
    max_y = float((spec.get('zmx') or {}).get('max_y') or 0.0)
    flat_ids = set()
    for idx in range(len(S) - 1):
        s1, s2 = S[idx], S[idx + 1]
        if s1['nd'] is not None and s1['R'] in (None, 0, 'inf') and s2['R'] in (None, 0, 'inf') and not s1['asp'] and not s2['asp']:
            flat_ids.add(s1['i']); flat_ids.add(s2['i'])
    for q in emb['surfaces']:
        if q.get('cover'):
            flat_ids.add(q['i'])
    if flat_ids:
        print('  平板盖板/滤镜豁免面（不收紧、下限 ≥ max_y=%.2f）：%s' % (max_y, sorted(flat_ids, key=str)))

    def _first_fail(fn, r_max, n_grid=256):
        """在 [0, r_max] 上密集扫描首个不满足 fn(r) 的半径并二分定位；全区间满足返回 None。"""
        if r_max <= 0.0:
            return None
        if not fn(0.0):
            return 0.0
        prev_r = 0.0
        for k in range(1, n_grid + 1):
            r = r_max * k / float(n_grid)
            if not fn(r):
                lo_, hi_ = prev_r, r
                for _ in range(48):
                    m = 0.5 * (lo_ + hi_)
                    if fn(m): lo_ = m
                    else: hi_ = m
                return lo_
            prev_r = r
        return None

    def _domain_limit(s, r_cur):
        """检查单个面自身面型定义域上限（t = 1 - (1+k)c^2 r^2 > 0）；若 r_cur 合法返回 None。"""
        if sag(s, r_cur) is not None:
            return None
        return _first_fail(lambda r: sag(s, r) is not None, r_cur)

    def _cap_surf(s, lim, label_notes):
        if lim < cap[s['i']] - 1e-6:
            v = max(lim - a.back, s['beam'] + a.floor)
            if s['axial']:
                v = max(v, s['axial'] + a.axm)
            if v > lim + 1e-9:
                label_notes.append('★ 上限低于光束+%.2f，保留光束/轴上余量' % a.floor)
            else:
                label_notes.append('← 收口')
            cap[s['i']] = min(cap[s['i']], v)
            return True
        return False

    cap = {s['i']: (s['phi']/2.0 if s['phi'] else None) for s in S}
    print('  段    面        轴上     现口径          上限     光束')
    for x, y in zip(S, S[1:]):
        if cap[x['i']] is None or cap[y['i']] is None: continue
        glass = x['nd'] is not None
        need = a.et if glass else min(a.ec, 0.5*x['D'])
        notes = []

        # 0) 自身面型定义域护栏：任一面都不允许越过自身半球极限 |R|/sqrt(1+k)
        #    单独收该面，不连坐相邻更宽的面（例如深弯负弯月后表面略超 |R2| 时不误压前表面）。
        for s in (x, y):
            r_dom = _domain_limit(s, cap[s['i']])
            if r_dom is not None:
                _cap_surf(s, r_dom, notes)
                notes.append('[面%s超半球限%.2f]' % (s['i'], r_dom))

        if not glass:
            # 1) 空气段：只在两面实际重叠半径 r_ov = min(cap[x], cap[y]) 内查物理干涉！
            #    超过 r_ov 的位置较小镜片已不存在，外推其假想球面会误杀相邻大镜片。
            r_ov = min(cap[x['i']], cap[y['i']])
            def _air_ok(req):
                def _fn(r):
                    zx, zy = sag(x, r), sag(y, r)
                    if zx is None or zy is None: return False
                    return (x['D'] + zy - zx) >= req - 1e-9
                return _fn
            if not _air_ok(need)(0.0):
                print('  空气 面%-3s→%-3s 轴上就不满足（间隔 %.3f < %.3f）' % (x['i'], y['i'], x['D'], need))
                continue
            lo = _first_fail(_air_ok(need), r_ov)
            if lo is None:
                # 重叠区内全程无干涉
                disp_lo = r_ov
                if abs(cap[x['i']] - cap[y['i']]) > 0.5:
                    notes.append('[重叠区r≤%.2f无干涉]' % r_ov)
            else:
                # 紧贴空气双合保护：若默认 --ec 会把上限压到轴上满光瞳以下，放宽至 0.02 mm 重算
                ax_req = max(x['axial'], y['axial']) + a.axm if axl else 0.0
                if ax_req > 0 and (lo - a.back) < ax_req and need > 0.02:
                    lo2 = _first_fail(_air_ok(0.02), r_ov)
                    if lo2 is None or lo2 > lo:
                        notes.append('[紧贴空气隙自动放宽 ec=%.2f→0.02 保轴上光瞳]' % need)
                        lo = lo2
                if lo is not None:
                    disp_lo = lo
                    for s in (x, y):
                        _cap_surf(s, lo, notes)
                else:
                    disp_lo = r_ov
        else:
            # 2) 玻璃段：
            #    (a) 共同弧面区 [0, r_sm]：查真实两弧面间厚度 >= et（捕获正透镜刃口干涉）
            #    (b) 平边法兰区 (r_sm, r_bg]（cap[x] != cap[y]）：深弯负弯月等大口径镜片在较小面
            #        弧面止于 r_sm 之后是一圈平环 z_flange = z_sm + sag(sm, r_sm)，沿平环校验厚度
            #        >= et，避免把强弯月前片误压到后表面的 |R_back| 之下！
            r_sm = min(cap[x['i']], cap[y['i']])
            def _glass_inner_ok(r):
                zx, zy = sag(x, r), sag(y, r)
                if zx is None or zy is None: return False
                return (x['D'] + zy - zx) >= need - 1e-9
            if not _glass_inner_ok(0.0):
                print('  玻璃 面%-3s→%-3s 轴上就不满足（间隔 %.3f < %.3f）' % (x['i'], y['i'], x['D'], need))
                continue
            lo_in = _first_fail(_glass_inner_ok, r_sm)
            if lo_in is not None:
                disp_lo = lo_in
                for s in (x, y):
                    _cap_surf(s, lo_in, notes)
            else:
                disp_lo = max(cap[x['i']], cap[y['i']])
                if abs(cap[x['i']] - cap[y['i']]) > 1e-6:
                    x_wider = cap[x['i']] > cap[y['i']]
                    big, small = (x, y) if x_wider else (y, x)
                    r_fl = cap[small['i']]
                    r_bg = cap[big['i']]
                    s_sm_rim = sag(small, r_fl)
                    def _flange_ok(r):
                        if r <= r_fl:
                            return True
                        zb = sag(big, r)
                        if zb is None: return False
                        if x_wider:
                            return (x['D'] + s_sm_rim - zb) >= need - 1e-9
                        else:
                            return (x['D'] + zb - s_sm_rim) >= need - 1e-9
                    lo_fl = _first_fail(_flange_ok, r_bg)
                    if lo_fl is not None:
                        disp_lo = lo_fl
                        _cap_surf(big, lo_fl, notes)
                        notes.append('[法兰区收口]')
                    else:
                        # 若宽面半径超过了窄面的 |R|，说明正是平边法兰逻辑保住了大口径强弯月片
                        R_sm = small['R']
                        if R_sm not in (None, 0, 'inf') and r_bg > 0.95 * abs(float(R_sm)):
                            et_rim = (x['D'] + s_sm_rim - sag(big, r_bg)) if x_wider else (x['D'] + sag(big, r_bg) - s_sm_rim)
                            notes.append('[平边法兰保护 ET@%.1f=%.2f]' % (r_bg, et_rim))

        # 去重保持顺序
        mark = ('  ' + ' '.join(dict.fromkeys(notes))) if notes else ''
        print('  %s 面%-3s→%-3s %7.3f  %6.3f/%6.3f  %8.3f  %6.2f/%6.2f%s' %
              ('玻璃' if glass else '空气', x['i'], y['i'], x['D'],
               cap[x['i']], cap[y['i']], disp_lo, x['beam'], y['beam'], mark))
    # ---- 按实际光束收紧 ----
    # 断面图画的是玻璃外径，含磨边和法兰；净口径应当只比实际通光光束大一点点。
    # 注意：**收紧之后绝不能再跑一次 vignet** —— 口径是渐晕解的输入，
    # 收小 → 光束变小 → 再收更小，会自激塌缩。收紧只是最后一道整形。
    if a.trim > 0:
        cut = []
        for s in S:
            if cap[s['i']] is None or not s['beam']: continue
            if s['i'] in flat_ids:
                if max_y > 0 and cap[s['i']] < max_y:
                    cap[s['i']] = max_y
                continue
            v = max(s['beam'] + a.trim, s['beam'] + 0.02)
            v = max(v, s['axial'] + a.axm)          # 轴上满光瞳是硬底线，收不到它下面
            if v < cap[s['i']] - 1e-6:
                cut.append((s['i'], cap[s['i']], v, s['beam'])); cap[s['i']] = v
        if cut:
            print('\n按光束收紧（口径 = 光束 + %.2fmm）：' % a.trim)
            for i, old, new, bm in cut:
                print('  面%-4s %6.3f → %6.3f  (光束 %6.3f，缩 %.3f)' % (i, old, new, bm, old-new))
            print('  共收紧 %d 个面；其余各面光束已经贴到玻璃外径，再收就要切光了' % len(cut))
    # ---- 轴上满光瞳硬底线：谁都不许切它，切了就是把相对孔径改掉 ----
    if axl:
        up = []
        for s in S:
            if cap[s['i']] is None or not s['axial']: continue
            need = s['axial'] + a.axm
            if cap[s['i']] < need - 1e-6:
                up.append((s['i'], cap[s['i']], need, s['axial'])); cap[s['i']] = need
        if up:
            print('\n★★ 下列面的口径切到了**轴上满光瞳**（切了 F 数就变大），已放大到需求值：')
            for i, old, new, ax in up:
                print('  面%-4s %6.3f → %6.3f  (轴上需求 %6.3f，原来切掉 %.1f%% 半径)'
                      % (i, old, new, ax, 100*(1-old/ax)))
            print('  注：断面图量到的玻璃外径在这几个面上偏小（图按 ∞ 态画，近距态轴上锥更粗），'
                  '以轴上需求为准；若几何干涉上限也顶不住，那是真冲突，要回去核数据。')
    n = 0
    for q in emb['surfaces']:
        if q['i'] in cap and cap[q['i']]:
            new = round(2*cap[q['i']], 3)
            if abs(new - (q['extra'] or {}).get('有効径 φi', new)) > 1e-6:
                q['extra']['有効径 φi'] = new; n += 1
    print('\n收口 %d 个面' % n)
    # 口径全固定是 apcap 的前提（不然 Zemax 自己算的口径会绕过这里的干涉检查），
    # 所以在这里**重建** fix_semi_surfaces —— vignet.py --write 只并入「渐晕定义面」，
    # 但 clearance/手工改过的口径也要重新列全，apcap 仍排在 vignet 后面。
    if not a.no_fix_all:
        spec.setdefault('zmx', {})['fix_semi_surfaces'] = [
            q['i'] for q in emb['surfaces']
            if isinstance(q['i'], int) and (q.get('extra') or {}).get('有効径 φi')]
        print('已把 %d 个面列入 fix_semi_surfaces（DIAM 固定）'
              % len(spec['zmx']['fix_semi_surfaces']))
    if a.o:
        json.dump(spec, open(a.o, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('已写出', a.o)

if __name__ == '__main__':
    main()
