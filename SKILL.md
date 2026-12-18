---
name: patent-lens-to-excel
description: "把光学镜头专利 PDF（日本特开 JP-A、中国 CN-A、美国 US、WO 等）里的透镜面数据表提取成 Excel 并反查 OHARA / HOYA / CDGM / HIKARI 玻璃牌号，也可直接输出带多重结构与对焦位置解的 Zemax .zmx（定焦 INF/0.02x/0.06x/MFD 四结构；变焦 W/M/T 各 ∞ + 0.06x 六结构；自带评价函数与对焦变量）和 CODE V .seq。凡是用户提到\"专利数据整理\"\"提取专利镜片数据\"\"专利转 excel / 转 zmx\"\"查玻璃/牌号/nd vd 对应\"\"实施例数据\"\"面数据/レンズデータ/透镜表面\"，或者丢过来一个带镜头设计表的专利 PDF 并想要表格化结果时，都要用这个 skill。即使用户只说\"整理一下这个专利\"也应当触发。此外，用户手上已有的 CODE V 序列文件（.seq）要转成 Zemax .zmx、或反过来要 .seq 时，也用这个 skill（seq2zmx.py / make_seq.py）。"
---

# 光学专利 PDF → 镜片数据 Excel（+ Zemax .zmx）

把专利里的 R / D / Nd / Vd 表格搬进一张可直接复制到 CODE V、Zemax 的 Excel，
顺带把每个 Nd/Vd 反查回真实玻璃牌号；需要时再直接吐一个能打开就用的 .zmx。

产出一个工作簿，固定四类工作表：

| 工作表 | 内容 |
|---|---|
| `镜片数据_全实施例` | 主表。所有实施例竖排在一张表里，面数据 + 各厂牌号 + Δnd/Δvd + 评级 + 备选 + 原设计推定，全在同一行 |
| `各种数据` | 规格参数（f、Fno、半画角、BF…）按实施例并列 + 可变间隔表 + 非球面系数表 |
| `玻璃汇总` | 全部材料去重，标注使用位置，便于集中采购/替换决策 |
| `粘贴用_<实施例>` | 每个实施例一张纯数据表，无格式、可变间隔已展开成数值，框选即可粘贴 |

## 不可协商的红线（用户反复打回过的）

1. **日系专利不许出现国产玻璃当首选。** 索尼/尼康/佳能/腾龙/适马基本不用 CDGM 等国产料。
   命令行固定 `--vendors HOYA OHARA CDGM --alt-only CDGM`；
   **尼康专利把 HIKARI 放第一**：`--vendors HIKARI HOYA OHARA CDGM --alt-only CDGM`；
   **佳能专利把 OHARA 放第一**：`--vendors OHARA HOYA CDGM --alt-only CDGM`（用户 2026-09 明确）。
   **厂家优先是硬约束，不是打分项，不能被「精确命中」推翻** —— 见「玻璃匹配」一节的反例。
   **同一家目录内部还要挑现行牌号**：HIKARI 的 E-/P-/无前缀都停产了，新镜头用 J-（研磨）/ Q-（模压）；
   **OHARA 只许用 S- / L- 开头的无铅牌号**，见下一条。
2. **2000 年以后的镜头不许出现含铅玻璃。** OHARA 目录里 `PBM* / PBH* / PBL* / BPH* / BAL* / BAM* /
   BSL* / BSM* / TIM* / TIH* / LAL* / LAH* / NSL* / FSL*`（凡是不以 `S-` 或 `L-` 开头的）都是
   2000 年环保化之前的**含铅**老系列，只有老镜头（EF 时代）才会用。用户 2026-09 当场打回过
   `PBM2Y / PBH21 / BPH5`。**光看 AGF 的 Obsolete 位挡不住** —— PBM2Y、BSL7Y、PBL1Y 这一票
   `-Y` 后缀的含铅款在目录里仍标着 Preferred。`lensmath.py` 现在默认开 eco 过滤
   （`CURRENT['OHARA'] = ^(S-|L-)` + AGF `status==2` 一律不参与），**老专利（2000 年前）才加 `--allow-legacy`**。
3. **渐晕三条一起犯错才算过关**（见「口径与渐晕」）：
   **VCX 不许留 0** —— 只解子午面会让 Zemax 按全宽 X 光瞳追迹，光阑后各面自动口径被撑大；
   **对焦镜头的渐晕必须逐结构进 MCE** —— VDX/VDY/VCX/VCY 是全局量，不写 FVDY/FVCY/FVCX
   操作数就等于所有结构共用一套，近距结构的光瞳会被整片切掉；
   **Py=±1 必须真过得去** —— Layout 画的就是这两条，卡在口径上就等着被打回。
4. **牌号必须在用户机器的目录里真实存在**。**无等效牌号的面不要退化成模型玻璃** ——
   用「贴合实物的基准玻璃 + Zemax 官方 Offset 玻璃解」补 Nd/Vd 偏移（见「无等效牌号」一节）；
   万不得已用模型玻璃时**必须带 dPgF**、不能留 0。
5. **口径要逐面给，不是逐元件给。** 同一元件前后两面差好几 mm 是正常的（前面画到玻璃外径带法兰，
   后面的弧止于一圈平环）。按元件给一个值，会把强弯月片的深弯那一面推到半球边上，
   出**物理上不存在的锋利刃口**（实测面2 R=31.105 被给成半径 30.48，r/|R|=0.98，用户当场打回）。
6. **口径绝不许切到轴上满光瞳。** 切了不是「少一点渐晕」，是把**相对孔径**改掉 ——
   F 数直接变大。实测 JP2025052870A：面21/22/23 的玻璃外径比轴上锥需求小 1.0~1.3%，
   等效 F 数从 1.23 变成 **1.247**，用户当场打回。`vignet.py` 现在会算 `zmx.axial_3d`
   （逐面**不加渐晕、不受口径阻挡**的轴上满光瞳需求半径）并逐面体检，`apcap.py` 拿它当硬底线。
6. **非球面阶数超过 r¹⁶ 就必须换面型，不许丢项、不许"拟合近似"。**
   Zemax 的 Even Asphere 只有 8 个 PARM（r²~r¹⁶）。专利给到 A18/A20 时，
   丢掉高次项是**毁灭性**的 —— 这类强非球面各阶在边缘是巨额相消，实测 JP2023-183894A 面7
   的 A18·r¹⁸ 在净口径处就有 **2.1mm**，丢掉后轴上 TA-RMS 从 0.0028mm 崩到 **0.94mm**。
   正确做法是换 **Extended Asphere（`TYPE XASPHERE`）**，见「高阶非球面」一节。
   （曾经交付过"把 9 项重拟合进 7 项"的版本，残差压到 24nm 也还是被用户打回：
   **能精确表达就不要近似**。`--asph-type even` 那条回退路只在别的工具读不了 XASPHERE 时才用。）

7. **把口径全部固定以后，必须再跑 `apcap.py`。** 固定住 Zemax 就不再替你查相邻面撞不撞，
   强弯月/强非球面的相邻两面在大半径处会反向弯，**空气间隙的边缘厚度变成负的、前后透镜互相侵入**。

8. **孔径类型一律 Paraxial Working F/#（`FNUM <v> 1`），逐结构 `APER`；CODE V 侧 `FNO` + `ZOO FNO` 写同一组值。**
   **不许再写 Image Space F/#（`FNUM <v> 0`）。** 它按**该结构自己**的 ∞ 共轭 EFL / 入瞳直径定义，
   内对焦 / 浮动对焦镜头近距 EFL 大幅缩短时光阑会被跟着缩小 —— 用户 2026-09 打回：
   JP2021-047297A（RF100 F2.8L 微距）1.00x 结构 ENPD 只剩 15.73、状态栏 **WFNO 9.149**（说明书实效 F5.7）。
   逐结构的值由 `vignet.py` 的 `aperture_cfg()` 给：**专利印了近距各态 F 数就用它**（`zmx.fno_patent`），
   否则按**物理光阑固定**反算。旧 `.seq` 把 ∞ 的 F 数原样铺满 `ZOO FNO` 也是错的（CODE V 会反过来把近距入瞳**放大**）。
   见「孔径：Paraxial Working F/#」一节。

## 成本模型：要省的是往返次数，不是 CPU

全部计算加起来就 15 秒，但一篇专利容易花掉十几分钟 —— 全在工具调用次数上。
**唯一值得优化的是调用次数**，目标 13~15 次。

四次复盘的销量排名（写在这里就是为了下次不重踩）：

| 销量 | 根因 | 已经做掉的修正 |
|---|---|---|
| ~8 次 | **断面图标定 + 量口径反复试**：标定循环论证偏 1.4%，自动抠轮廓被标注/箭头骗了三轮 | `figmeas.py`：一条命令做完标定 + 量口径 + 写回有効径 |
| ~6 次 | **脚本被冲掉了**。用户保存 SKILL.md 提案时，synced 目录整个被替换，放在 `scripts/` 里的新脚本全没 | 脚本随 .skill 包一起上传；改 SKILL.md 也走打包，别走 propose_skills，见下一节 |
| ~6 次 | **表格定位拆得太碎**（pdftotext / 找页眉 / 切页 / 渲染 / 扫列墨色 / 扫行墨色 / 裁图） | `find_tables.py --locate`：一条命令从表格标题算到裁图参数 |
| ~5 次 | **交付后被打回重做**：选了国产玻璃、渐晕不对、光阑后口径偏大 | 见「三条红线」与「口径与渐晕」，交付前自查 |
| ~4 次 | **脚本 bug 现场调试**（见「已修的坑」，都改掉了） | 每次修完立刻 commit 回本地 |
| ~4 次 | **猜 .zmx 的字段含义**（Offset 解的偏移量位置猜错，白跑一轮） | 先去用户机器的 `Samples` 里找一个真用了该功能的文件，grep 出来照抄；找不到就**明说是推断**，让用户开文件时核一眼 |

### 脚本的家与文件放哪（2026-09-17 起只有一个开发目录）

**本机唯一的开发目录：`E:\Download\patent-lens-to-excel\`** —— 同时是 git 仓库
（`github.com/anvcor/patent-lens-to-excel`），布局与 .skill 包一致：
`SKILL.md` / `scripts/` / `references/` / `assets/glass/`，另有 `DEVELOPMENT.md`（开发说明）、
`tools/`（打包、推 GitHub）、`docs/`。以前的 `patent-lens-to-excel_新脚本` / `_repo` 两份已合并进来，不再存在。

**这个目录里只放 skill 本身，不放任何交付物和中间件**（用户 2026-09-17 明确）：

| 东西 | 放哪 |
|---|---|
| 交付的 `.zmx` / `.seq` / `.xlsx` | **`E:\Download\`** 根目录 |
| 各专利的 `spec_*.json` 及 `.matched/.vig/.final` 中间件、一次性辅助脚本 | `E:\Download\patent_specs\` |
| 临时对照、回归、调试输出 | 会话 scratchpad |
| 打包出来的 `.skill` | `E:\Download\`（`python tools/build_skill.py` 默认就写这里） |

命令里 `-o` / `--write` 一律给到上面这些位置，别省略成相对路径写进脚本目录。

**开工先看 skill 目录的 `scripts/` 齐不齐**（应有 **20** 个 .py + **2** 个 ps1（`zapi_vigfit.ps1` / `zapi_refocus.ps1`） + `p2p_index.json`，见「脚本一览」；2026-09 新增 `aptrace.py` / `apcap.py` / `make_seq.py` / `seq2zmx.py`，2026-09-17 新增 `vigfit_merge.py` / `zapi_vigfit.ps1`，并把 `which_example.py` 收进来）。齐就直接用：

```bash
cp "$(dirname "$0")"/../scripts/*.py /tmp/sc     # 或直接用 skill 里的绝对路径
```

缺文件时（见下面那条警告）再去 `device_stage_files` 把
`E:\Download\patent-lens-to-excel\scripts\` 拿回来补齐。

**改了脚本要写回 `E:\Download\patent-lens-to-excel\`**（本机 Claude Code 直接改；容器里走 `device_commit_files`），
git 提交后**重新打包 .skill 上传一次**（`python tools/build_skill.py`），脚本才会同步到其他设备。
开发流程、回归方法、已知问题见仓库里的 `DEVELOPMENT.md`。

> ⚠️ **`propose_skills` 只能带 SKILL.md，带不了脚本文件**，而且用户保存提案时
> synced 目录会被整个替换 —— **`scripts/` 与 `assets/` 会被冲掉**。
> 所以顺序必须是：先改 SKILL.md → 把改好的 SKILL.md **一起打进 .skill 包**上传，
> **不要**再走 propose_skills。真的走了 propose_skills，事后必须再上传一次 .skill 包补回脚本。
> 打包方法：`python tools/build_skill.py`（顶层同名文件夹、正斜杠路径；**别用 Compress-Archive**，它写反斜杠），
> 然后在 Claude 的 Skills 设置里 Add → Upload skill 替换同名 skill。

### 玻璃目录：用用户自己 OpticStudio 的目录，不要用 skill 自带的

`assets/glass/` 那四本是**兜底**。真正该用的是用户机器上的
`E:\Documents\Zemax\Glasscat\`（本机「文档」重定向到 E:，**不是** `C:\Users\T1791\Documents`；已授权），第一步就一并 stage 回来：

```bash
# 挑各厂最新的一本，改名成 <厂家>.AGF 放进 scratchpad/gc（2026-09-30 核对的现有最新版）
HOYA20260707.agf        → HOYA.AGF     OHARA_260529_CATALOG.AGF  → OHARA.AGF   ← 本机没有 260701，用户确认用 260529
CDGM-ZEMAX202609.AGF    → CDGM.AGF     NIKON-HIKARI20220701.agf  → HIKARI.AGF
export PATENT_GLASS_DIR='C:\…\scratchpad\gc'     # 必须写 Windows 路径
```
开工先 `ls E:/Documents/Zemax/Glasscat` 核一眼 —— 用户会下新版目录，文件名随之变。

**注意编码**：OHARA / CDGM 的 `.AGF` 是 **UTF-16**（带 BOM），HOYA 的是 latin-1。
自己写牌号核查脚本时必须按 BOM 判断编码，否则会把整本读成空、误报「牌号缺失」。

**为什么必须这样**：OpticStudio 自带的 `HOYA.AGF` / `OHARA.AGF` 是好几年前的版本（2019）。
拿更新的目录匹配出来的牌号在用户机器上根本不存在，文件一打开就报错。
实测 JPWO2017138250A1 面7：新版 OHARA 叫 **S-LAL18N**，用户机器上只有 **S-LAL18** ——
用户直接反馈「这个玻璃找不到」。改用用户自己的目录后选到 HOYA TAC8P，问题消失。

同时 **spec 里要写 `zmx.gcat`**，`make_zmx.py` 用它写 GCAT 行：

```json
"gcat": {"HOYA":"HOYA20260707","OHARA":"OHARA_260529_CATALOG","CDGM":"CDGM-ZEMAX202609","HIKARI":"NIKON-HIKARI20220701"}
```

### 标准快路径（目标 13~15 次调用）

```
1  device_stage_files  E:\Download\patent-lens-to-excel\scripts\* + 用户 Glasscat 的四本 AGF → /tmp/sc, /tmp/gc
     （本机 Claude Code：直接用该目录的 scripts\，spec 写 E:\Download\patent_specs\）
2  device_stage_files  专利 PDF（先在本地找，常已经下好了）
3  pdfinfo + pdffonts + pdftotext -layout                  # 判断有无文字层
4  find_tables.py in.pdf --locate "TABLE 1\s*$"            # 直接得到裁图命令
     全图 PDF 时改用「联系表」定位，见 §2
5  按上一步输出的 convert 命令裁出 1~2 张表格图
6~7 Read t1.png / t2.png                                   # 录入数值
8  写 spec.json（Write 工具，含 zmx.gcat；双浮动对焦时含 zmx.focus2；**变焦镜头写 zmx.zoom、不写 focus**（见「变焦镜头」）；
     专利印了近距各态 F 数时含 zmx.fno_patent = {结构名: F}）
9  lensmath.py --vendors <厂家序> --alt-only CDGM --write \
     && covercheck.py --write                              # 串同一个 bash
10 aptrace.py in.pdf <断面图页> --crop … --rotate 0/90 --dpi 600
                                  # **逐面**沿面型曲线量口径（首选；figmeas 是逐元件的老路）
10b apcap.py --trim 0                     # **先**按几何干涉收口（相接的空气透镜会让 aptrace 读过头）
11 vignet.py --write                     # 开头先印「孔径」表（逐结构工作 F 数与来源），再逐结构解渐晕
     → 有「★★ 切到轴上光瞳」就 apcap 抬口径后**再跑一次 vignet**（轴上视场不能留 VCY≈0.01 的假渐晕）
12 clearance.py --write && **apcap.py**  # apcap 必跑：相邻面干涉收口 + 重建 fix_semi_surfaces
13 layout_check.py 出叠加图 → Read ov.png                  # 交付第三道卡
14 build_workbook.py && make_zmx.py [&& make_seq.py] && 牌号存在性核查
14a （定焦，本机有 OpticStudio 时必做，**先于 14b**）zapi_refocus.ps1 -File X_catalog.zmx -Out X.refocus.json
     → refocus_merge.py spec.final.json X.refocus.json → 重出 make_zmx + make_seq      # 轴上离焦 MTF 峰值居中
14b （本机有 OpticStudio 时必做）zapi_vigfit.ps1 -File X_catalog.zmx -Out X.vigfit.json   # 默认先 Set Vignetting 再收
     → vigfit_merge.py spec.final.json X.vigfit.json → 重出 make_zmx + make_seq
     → zapi_vigfit.ps1 -CheckOnly：逐结构 PWFN=APER、PMAG、TOTR、Py/Px=±1 四条全过
15 交付物写到 E:\Download\ → SendUserFile；改过的脚本写回 E:\Download\patent-lens-to-excel\ 并 git 提交
```

**先看看用户本地有没有现成的逆向文件。** Bill Claff（PhotonsToPhotos Optical Bench）做过很多
专利的 zmx，文件名形如 `WO2019-073744_Example01P.zmx`。**不要拿它当数据源**（他用模型玻璃、
口径是他自己算的），但拿来**交叉校验 R / d / 非球面系数极好用**。

**少走回头路的一条总则**：一件事连着两次没成，就不要试第三次同类办法 ——
换一个**确定性**的路子。断面图量口径就是典型：三种像素滤法都失败，换成
「从算出的面型曲线播种 + 连通域」一次就对了。

## 流程

### 1. 拿到 PDF

先在已连接的文件夹里找，文件名常见形态：`JPA 2025108279-000000.pdf`、`CN122331094A.PDF`、
`JPWO2019073744A1.pdf`、`US20150092100A1.pdf`、`WO2019187633-PAMPH-20191003-0751.pdf`。
**目录列表会过期** —— 用户随时在下新的，上一轮存下来的 JSON 里没有不等于真没有，
**直接 `device_stage_files` 试一下最快**，失败再重新列目录。
目录输出超限时把存下来的 JSON 用 python 过滤，不要硬读。

**用户的浏览器标签页也是线索**：`tabs_context` 里如果出现 `file:///E:/Download/xxx.pdf`，
说明他已经下好了，直接 stage 那个路径 —— 比列目录快，也比自己去下载快。

**容器往往没有外网**（curl 会 403/407）。这时用浏览器取：Google Patents 页面
`https://patents.google.com/patent/<号>/en` 的 HTML 里正则 `https://patentimages[^"']+\.pdf` 能拿到直链，
导航过去点下载，再 `device_stage_files` 取回。不要试 fetch+blob，patentimages 没开 CORS。

### 2. 判断表格是文字还是图片

```bash
pdfinfo in.pdf | head -3; pdffonts in.pdf | head -3; pdftotext -layout in.pdf p.txt && wc -c p.txt
```

- **日文专利抽不出字**：`apt-get install -y poppler-data` 补 CJK CMap。
- **正文抽得出、表格位置是空白** → 表格是图片。CN-A 几乎总是；JP-A 两种都有；
  日本的 WO 国内公表（JPWO…A1）正文有字层、表格是图。
- **`pdffonts` 一行都没有、Producer 写着 OpenPDF、`pdftotext` 出来才几十字节** →
  **整本都是图**。PatentScope 下载的 WO 小册子（`…-PAMPH-….pdf`）就是这样，一本 90 页全图。
  这时 `find_tables.py` 的横线密度排名也会失灵。最快的定位办法是**做联系表**：
  ```bash
  pdftoppm -r 72 -gray in.pdf pg -png
  montage $(ls pg-*.png | sort) -tile 6x -geometry 230x+2+2 -label '%f' sheet.png
  ```
  3 张缩略图 Read 一眼就能分出哪几页是表、哪几页是图、哪几页是正文。
  **缩略图只用来定位**，数值一律回到 150~300dpi 单页去读。
- **`pdffonts` 只列出 Courier 之类不嵌入字体、Producer 写着 ImageMagick** →
  **整本是扫描件 + OCR 文字层**。美国公开常常如此（US20150092100A1 就是）。
  **OCR 出来的数字全错**（`∞`→`ce`、`0.40`→`O40`、`1.58144`→`158144`），
  但 **OCR 层对看「结构」仍然有用**：几行、几列、哪些面带玻璃、非球面有几个。
  先读一遍 OCR 搞清楚结构再去裁图，比直接看图省一轮。

- **`pdffonts` 报一堆 `Unknown font tag` / `No font in show`、渲染出来的正文页全白** →
  **字体没内嵌**，`pdftoppm` 抽不出字形（图页照样正常，口径还是能量）。这时
  `pdftotext` 不但日文乱码，**还会静默丢数字**（实测 JP2023-183894A 的 νd "52.32" 只抽出 "5"），
  `-table` 也救不了。**别跟它较劲，直接上 `pypdf`**：
  ```python
  from pypdf import PdfReader
  items=[]
  def vis(text, cm, tm, fd, fs):
      if text.strip(): items.append((round(tm[5],1), round(tm[4],1), text))
  PdfReader(pdf).pages[pg].extract_text(visitor_text=vis)      # tm[4]=x, tm[5]=y
  ```
  按 y 分行、按 x 排列，面数据表/非球面表/各种数据表都能**无损**重建，日文也是对的。
  一次性把正文页也抽出来，能白捡「几群几枚」「哪几个 d 在变」这些描述（见下）。
  **结论：表格数值走 pypdf，断面图走 pdftoppm 600dpi。**

日系专利的正文还能白捡三样东西，**顺手一起读掉**：
**对焦时哪几个 D 变**（直接给出对焦组，也是判断有没有双浮动对焦群的入口）、
**断面图（レンズ断面図 / FIG.1）在第几页**、以及
**「本技術によれば…焦点距離◯◯mm程度を有し」**这类句子 —— 它是判定该专利对应哪支产品的直接证据
（WO2019187633 [0135] 白纸黑字写「３５ｍｍ版のイメージセンサーに対応した焦点距離１３５ｍｍ程度」）。

### 3. 定位并裁出表格

```bash
python3 scripts/find_tables.py in.pdf --locate "TABLE 1\s*$"   # 或 "【表１】"
```

一条命令跑完四件事：从 `pdftotext` 找到标题所在页 → 渲染 → **自动分栏**（美国专利双栏、
日系单栏）→ 每栏内按行墨色密度找内容带，直接打印可粘贴的 `convert -crop` 命令。
内容带超过 1900px 会自动切两段并留 80px 重叠（Read 不降采样的上限约 1500×2000，
接缝没重叠会撑碎一行）。

没有文字层时回退到横线密度排名：`find_tables.py in.pdf` / `--figures`；全图 PDF 用联系表法。
**日系单栏表在 150dpi 就已经完全可读**（A4→1240×1755，`-trim` 后约 950 宽），
一页一次 Read 就够，不必都上 300dpi。
**裁出来的图宽度 ≤ 1500 就不要再缩放**。宽了就先 `-trim` 去白边，别整体缩小。
**缩略图上读到的数字一律不可信。**

版式差异、字段含义、常见陷阱见 `references/extraction.md` —— **开始录入前先读它**。

有「有効径 / Effective diameter」列就**一定要录**（写进 `extra` 的「有効径 φi」）。

### 4. 写成 spec.json

字段定义见 `references/spec-schema.md`。**按专利印刷原样写**：nd 列照抄印刷值，
e 线判定交给 `lensmath.py`。`vendors` 按厂商国别填，顺序即优先级（见「玻璃匹配」）。

```json
"zmx": {"name": "…", "fno": 1.854, "max_y": 21.633,
        "gcat": {"HOYA":"HOYA20260707","OHARA":"OHARA_260529_CATALOG","CDGM":"CDGM-ZEMAX202609"},
        "focus":  {"var_before": 10, "var_after": 15, "sum": 20.0880,
                   "key_before": "D10", "key_after": "D15"},
        "focus2": {"var_before": 16, "var_after": 19, "sum": 24.6554,
                   "key_before": "D16", "key_after": "D19"}}
```

`focus2` 只在**双浮动对焦群**时写，见专门一节。
**专利的各種データ给了近距各态的 F 数**（佳能 JP 的微距常见：RF100 印 2.92 / 4.49 / 6.64）就写
`"fno_patent": {"INF": 2.92, "0.50x": 4.49, "MFD(1.40x)": 6.64}`（键 = lensmath 生成的结构名）；
逐结构硬指定用 `"wfno_override": {"1.00x": 5.7}`。见「孔径：Paraxial Working F/#」。
光谱、视场、口径、光线瞄准都有固定约定（下几节），**默认不需要写进 spec**；只需给 `max_y`。
`vignetting` / `semi_3d` / `fix_semi_surfaces` / `semi_diameters` / `ray_aiming` 由 `vignet.py` 或
`clearance.py --write` 自动填；`有効径` 由 `figmeas.py` 填。
某个状态专利给了物距就写 `"d0": {"MFD(191mm)": 99.55}`。

### 5. 一条命令算完

```bash
python3 scripts/lensmath.py spec.json --vendors HOYA OHARA CDGM --alt-only CDGM \
        --betas 0.02 0.06 --write
```

1. **d/e 线自动判定**，必要时把 nd 换成对应牌号的 d 线目录值，印刷值转存 `extra`。
2. **玻璃匹配**（厂家优先硬约束 + `--alt-only` + `--match-tol` 闸），每面给首选 + 另两家对等品 + Δ，并算 **dPgF**。
3. **近轴校验**：ΣD vs 专利 L、EFL/BF vs 专利 f。
4. **对焦位置解**（单组或双浮动组）。**专利印的 β 对得上，就证明对焦组和可变间隔都录对了。**

扫描范围按**机械行程**而不是专利记载的 ∞↔近距区间 —— 有的专利记载得很浅
（US20150092100 的近距态只到 **0.033x**），只扫记载范围会把 0.06x 误判成「超出对焦行程」。
解在记载范围外的会标 `★外推` —— **机械上走得到，但专利没保证那里的像差校正，回话要说。**

**MFD 怎么定**：专利的近距态**不一定**就是产品的 MFD。先看它的 β：
像 20/1.8G（−0.172）、24GM（−0.24）、135GM（−0.25）、50/1.4ZA（−0.15）那样已经是最至近，
就**直接用专利那一态的可变间隔**（比自己解出来的更可信）；像 55ZA 只到 −0.033
就要按产品标称 MFD 反算（物距 + ΣD = MFD，55ZA：420.46 + 79.35 = 499.8mm ≈ 0.5m，对应 β=−0.134）。
**验算**：物距 + ΣD 应等于产品标称 MFD（50/1.4ZA 实测 335.68+118.70=454mm ≈ 0.45m；
WO2019187633 Ex1 实测 559.63+145.00=704.6mm ≈ 0.7m，正是 SEL135F18GM 的 MFD）。

**专利表头的「撮影倍率 −0.03 / −0.25」是两位小数的四舍五入标签，不是精确值。**
实测 WO2019187633 Ex1 自解出 −0.0333 / −0.2451，各自四舍五入正好回到印刷值 —— 对上了就算通过，
不要为了凑成 −0.2500 去改数据。

`--write` 写到 `<spec>.matched.json`，**不覆盖原 spec**。

### 6. 生成并交付

```bash
python3 scripts/covercheck.py spec.matched.json --force-add --write   # 见「盖板」一节
python3 scripts/figmeas.py in.pdf <断面图页> spec.matched.cg.json \
        -o spec.fig.json --crop 900x1310+1215+1735 --rotate 90       # 没有効径列时
python3 scripts/vignet.py    spec.fig.json --write
python3 scripts/clearance.py spec.fig.vig.json --write spec.final.json
python3 scripts/build_workbook.py spec.final.json -o "XXX_专利数据整理.xlsx" \
  && python3 scripts/make_zmx.py spec.final.json -o XXX_Ex01
```

`make_zmx.py` 默认**只出目录玻璃版** `<o>_catalog.zmx`（模型玻璃版要的时候加 `--modelglass`），
自带**配套评价函数 + 对焦间隔变量**（见「配套评价函数」一节），生成后自动反解析自校验，
EFL 对不上专利 f 就不要交付。

### 交付约定（用户 2026-09 定的，下次不用再问）

| 镜头 | 多重结构（顺序即 MCE 结构号） | 交付文件 |
|---|---|---|
| **定焦** | **INF / 0.02x / 0.06x / MFD**（4 个） | `E:\Download\<专利号>_Ex<nn>_<镜头>_catalog.zmx` + `.seq` |
| **变焦** | **W∞ / M∞ / T∞ / W 0.06x / M 0.06x / T 0.06x**（6 个；W/M/T = 专利可变间隔表的広角端/中間/望遠端） | 同上 |

- **只出一个 catalog `.zmx` + 一个 `.seq`**。模型玻璃版、Excel 用户点名要才出。
- 两个文件都要**打开就能优化**：`.zmx` 带评价函数且对焦间隔逐结构设为变量；`.seq` 对焦间隔 `ZOO THC 0`。
- 定焦的 MFD：专利印了最短撮影距離态就用它（`lensmath` 自动收进 configs）；没印就在 spec 写
  `zmx.mfd`（产品标称，像面起算 mm）。`lensmath` 结尾会打印结构清单，缺 MFD 会打 ★。
- 变焦的 0.06x 由 `zmx.zoom.betas` 控制（默认 `[0.06]`）；专利近距态本身不进结构（`zoom.include_near: true` 才进）。

**交付前八道卡，一道都不能省：**
① `vignet.py` 的逐面余量报告里**没有「★ 光束超出口径」**，且**每个结构每个视场都是 `OK`**
（Py=±1 / Px=±1 四条都过）；多结构文件还要确认 `.zmx` 里真有 `FVCY/FVDY` 行；
② `clearance.py` 看到「0 处不合格」（确属设计特征的例外要写进回话，见下）；
③ `layout_check.py` 叠加图，**用眼睛看一眼**红点是不是贴着镜片轮廓内侧；
④ **每个 `GLAS` 牌号都能在 GCAT 指的那几本目录里查到**，日系专利里没有国产牌号，
且同一家目录里没有停产的老牌号（HIKARI 不许出现 E-/P-/无前缀）；
⑤ **`vignet.py` 的轴上体检打印「全部通过：没有任何面切到轴上满光瞳」** ——
出现「★★ 切到轴上光瞳」就等于 F 数被改掉了，必须先抬口径再交付；
另外 **`vignetting_cfg` 里任何 (结构, 视场) 都不许是全 0** —— 全 0 = 满光瞳，是最坏的兜底，
Zemax 会据此把上游各面的自动口径撑到造不出来（实测面9~12 被撑到 31.7，真实光束只有 27.7）；
⑥ **`apcap.py` 报 0 处不合格，且「按光束收紧」那一段跑过了**（口径全固定时必跑）——
断面图量到的是玻璃外径，不收紧就会比实际需要大 0.5~2mm；
⑦ `make_zmx.py` 的自校验 EFL 与专利 f 对得上（**带 Offset 解时要把偏移加回去再算**），
且打印「孔径类型 Paraxial Working F/#」+「与孔径模型逐结构一致 ✓」；
⑦½ **定焦件逐结构重新对焦：轴上离焦 MTF（FFT Through Focus，多色，50 lp/mm）的峰值必须在 0 离焦**（用户 2026-09-25 要求）。
lensmath 的对焦间隔是**近轴**像面解，残余球差/色差让 MTF 峰偏几十 µm：JP2013-054269A（EF28 IS）四个结构峰位都在 −0.06~−0.07mm，
轴上 50 lp/mm MTF 只有 0.24~0.29；`zapi_refocus.ps1` 对 MCE 里的对焦间隔（Variable 那行 THIC）做一维极大化
（「峰值在 0」⇔「像面上轴上 MTF 对对焦间隔取极大」），D5 +0.062~+0.079 后峰位 ±0.0001、MTF 0.66~0.74（0.02x 解出 6.5349，用户手调 6.5300）。
**必须排在 zapi_vigfit 之前**：对焦组一挪，贴边解出的渐晕就不成立（实测挪 0.07mm 后所有视场 ±1 都被挡），要重新 Set Vignetting。
轴上视场零渐晕，对焦结果不依赖渐晕，所以顺序是 refocus → vigfit → CheckOnly。双浮动只动第一组。
**对焦会改近距结构的轴上光锥**：整组前伸 / 后组前移时 BF 一变，近距结构的轴上需求跟着变（US8970966B2 EF40 STM：refocus 后 MFD 面7/8/9 超出 0.005~0.011，被切着的轴上光束又反过来把 MTF 峰拉偏 −0.005）。完整顺序：make_zmx → refocus → **OpticStudio 量轴上需求（不挡光、5 波长×全结构）+0.05 抬口径** → 抬过就再 refocus 一遍 → vigfit → CheckOnly → 最后 `zapi_refocus.ps1 -Scan 0.05`（不带 -Out）复查峰位全 0。
⑧ **本机有 OpticStudio 就用 ZOS-API 真加载一遍**（`zapi_vigfit.ps1 -CheckOnly`，无界面、30 秒）：
逐结构 `PWFN = APER`、`WFNO ≈ PWFN`、`PMAG` = 设计倍率、`TOTR` 各结构相等、**Py/Px=±1 四条实光线全过**。
vignet.py 自检说 OK 不算数 —— 它已按 OpticStudio 的 Real 瞄准建模（见「Real 瞄准的光阑半径」），
但仍是纯 Python 近似（椭圆光瞳、目录外玻璃用 Cauchy 色散），边沿上会差几个千分点，最终以真追迹为准。
一个能打开但镜片互相穿插、边缘厚度为负、牌号根本不存在、或者给索尼配了国产玻璃的文件，
在光学设计师眼里是废品。

然后 `SendUserFile` 交付（文件在 `E:\Download\`），改过的脚本写回 `E:\Download\patent-lens-to-excel\` 并 git 提交。

## 双浮动对焦群（两组独立移动的对焦组）

索尼 135GM（WO2019187633）、50/1.2GM 这类近年的大光圈镜头用**浮动对焦**：
两组对焦透镜各自移动、常常**方向相反**。识别特征：

- 正文里出现「**第１フォーカスレンズ群 / 第２フォーカスレンズ群**」；
- 可变间隔表有 **4 个 d 在变**，且**两两配对守恒**：
  `d1+d2 = const`（第1对焦群）、`d3+d4 = const`（第2对焦群）；
- 断面图下方有**两个方括号 + 两个箭头**，箭头指向相反。

**spec 写法**：`zmx.focus` 给第一组，`zmx.focus2` 给第二组（字段同名）。

**求解的原理性限制（回话必须说明）**：一个像面共轭方程解不出两个未知量。
`lensmath.py` 的做法是把第二组位置当成第一组的函数 —— 用专利给出的各对焦状态
拟合**凸轮曲线** `kb2 = q(kb1)`（n 点 → n−1 次拉格朗日），再对每个 kb1 解物距使像面不动。
所以 **INF / 专利记载态 / MFD 三个状态是专利原值，中间插的 0.02x / 0.06x 两组的分工是插值出来的**：
焦点位置和倍率准确，但那两态的像差校正专利没有背书。

**zmx 写法**：两个 Position 解 + MCE 三行（物距 + 两个 key_before）。
实测 WO2019187633 Ex1：`TOLE 10 32.6072`（写在面15）、`TOLE 16 31.4054`（写在面19），
MCE 里 `THIC 0/10/16` 各 4 个结构。`key_after` 两个面**不进 MCE**，由位置解自动跟随。

**自检**：两组的守恒和要**分别**验；解出的 β 与专利印的（四舍五入后）一致。

## 变焦镜头 —— W/M/T 各 ∞ + 0.06x，六个结构

实测回归基准：**WO2024214585A1 実施例2 = NIKKOR Z 24-70mm f/2.8 S II**（内变焦：G1 固定、G2~G7 移动；
对焦 = G5、G6 各自前伸，D18+D21+D23 在每个变焦位置内守恒但三个位置各不相同 30.483 / 34.060 / 32.862）。
spec：`E:\Download\patent_specs\spec_WO2024214585A1_Ex02_NikonZ2470f28SII.final.json`。

### spec 写法

专利的「可変間隔データ」一般是「無限遠 W/M/T + 近距離 W/M/T」六列 —— **原样录成 6 个 state，所有可变间隔都录**
（变焦间隔、对焦间隔、BF 一个不落）：

```json
"states": ["W-INF","M-INF","T-INF","W-MFD","M-MFD","T-MFD"],
"variable": {"D5": {"W-INF": 42.598, …}, "D8": …, "D13": …, "D18": …, "D21": …, "D23": …, "D25": …},
"zmx": {"fno": 2.91, "max_y": 21.70, "gcat": {…},
  "zoom": {"positions": [
             {"name":"W","label":"Wide","inf":"W-INF","near":["W-MFD"],"f":24.70,"fno":2.91},
             {"name":"M","label":"Mid", "inf":"M-INF","near":["M-MFD"],"fno":2.91},
             {"name":"T","label":"Tele","inf":"T-INF","near":["T-MFD"],"f":67.87,"fno":2.91}],
           "betas": [0.06], "near_d0_printed": 165.0}}
```

- **不要写 `zmx.focus` / `focus2`**：变焦分支不用它们（每个位置的守恒和不同，位置解 TOLE 的长度进不了 MCE）。
  专利没印某位置的近距态时，才用 `zmx.focus`（单组 key_before + key_after）让脚本平移那一组，结果全标 ★外推。
- `positions[].fno`：每个变焦位置的 ∞ F 数。恒定光圈变焦专利常只印 FnoW/FnoT，中间态照填并在 note 里写明。
- 结构名自动生成：`Wide 24.7mm INF` / `Wide 24.7mm 0.06x`（焦距取该位置的近轴 EFL）。

### 脚本怎么处理（都已实现）

| 步骤 | 变焦时的行为 |
|---|---|
| `lensmath.py` | `zoom_configs()`：逐位置在「∞ 态 → 近距态」的**间隔空间里分段线性**走参数 t（两态时就是定焦分支那条凸轮直线，单组/双浮动/链式通吃），对每个 t 解物距使**近轴像距 = 该结构末面间隔**（扣掉 ∞ 态印刷 BF 的舍入差），再二分出 \|β\|=0.06。**每个结构写全所有可变间隔**。`--betas` 缺省时变焦取 `zoom.betas`（默认 0.06） |
| `covercheck.py` | 末面 BF 随变焦变化：每个 state **和已生成的每个结构**都减同一个空气换算长（近轴焦点不动） |
| `aptrace.py` / `layout_check.py` | 用 states[0]（广角 ∞）几何 —— 专利断面图画的就是广角端 ∞ |
| `vignet.aperture_cfg` | **按变焦位置分组**：每组在自己的 ∞ 结构上按 `positions[].fno` 定光阑，同组的 0.06x 按光阑固定算工作 F 数。恒定光圈变焦的光阑近轴半径随焦距变（本篇 8.37 / 11.00 / 12.22），全变焦共用一个光阑是错的 |
| `apcap.py` / `clearance.py` | 相邻面干涉按**全行程最小间隔**算（专利各态 + 各结构取 min）：本篇 D5 在 T 端只剩 1.238、D18 在 T 近距只剩 2.164 |
| `make_zmx.py` | 不写 TOLE；**每个会变的间隔逐结构进 MCE THIC**（所有结构都一样的行省掉）；对焦间隔状态位 = 变量 |
| `make_seq.py` | 不写 OAL；每个会变的间隔一行 `ZOO THI`；对焦间隔 `ZOO THC 0` |

### 变焦专有的三道硬验证（回话要摆出来）

1. **专利近距态反解物距 = 专利印的近距離**：lensmath 会用专利近距态的间隔反解物距。本篇 W/M/T 解出
   **165.06 / 165.02 / 164.99**，专利印「近距離(165mm)」—— 数据、对焦群、像面条件三件事一起对上。
2. **各变焦位置的近轴 EFL** 对专利 fW/fT（本篇 24.6996 / 67.8790 vs 24.70 / 67.87；中间态 49.9992 = 50mm）。
3. **vignet 解出的最大视场实际半角 = 专利 2ω/2**（本篇 W 42.75° vs 85.5/2、T 17.01° vs 34.0/2）。
   OpticStudio `-CheckOnly` 里 `TOTR` 同一变焦位置的 ∞ 与 0.06x 相等（本篇 155.006 / 155.006 / 155.014 —— T 端差 8µm 是专利间隔三位小数的舍入）。

哪个実施例是实物：变焦专利的実施例往往 f/F 数/全长全都一样，**只能靠枚数/群数/非球面位置/末片形状**对官方结构图。
本篇 6 个実施例全是 24.70-67.8x F2.91；官方「14枚10群、非球面3枚」→ 只剩 Ex2/Ex5；
官方图末片是**非球面负弯月**、G3 的 ED 胶合件前还有一片单独正透镜 → Ex2（Ex5 末片是球面正透镜）。
尼康官网结构图：`https://imaging.nikon.com/imaging/lineup/lens/z-mount/<型号>/img/lensconstruction.jpg`。

## 配套评价函数与对焦变量 —— 打开就能直接优化（定焦 / 变焦通用）

用户 2026-09 原话：「我希望 skill 转换完也有配套的评价函数，方便我打开直接优化。对焦厚度间隙给变量就行，用户自己去优化。」
样板是他在 OpticStudio 里手工做的 `E:\Download\WO2024214585A1_Ex02_NikonZ24-70mmF28SII_catalog_OPT.zmx`，
`make_zmx.py` 默认就生成同一套（`--no-merit` 关掉，`--mf-freq` 改频率）：

- **评价函数** = 优化向导 **Contrast，s+t，80 lp/mm，Gaussian Quadrature 3 环 6 臂，无空气/玻璃约束**，**逐结构一份**。
- **变焦镜头另加焦距约束**（用户 2026-09-23 要求）：评价函数**最前面、DMFS 之前**集中一段 `CONF 1 / BLNK / EFFL / CONF 2 / EFFL / CONF 3 / EFFL …`，`EFFL 0 <主波长> 0 0 0 0 <标称焦距> 1 0 0`，目标取 `zmx.zoom.positions[].f`，近距结构不加；权重 `zmx.effl_weight`。放最前面是为了打开 MFE 第一屏就看到全部结构（放各结构段首时 M/T 在第 494/984 行，用户以为只有广角端），且重跑优化向导（只替换 DMFS 之后）不会丢。★ 第 1 行必须是 CONF：否则 OpticStudio 计算时自动插一个 CONF 1、挤掉最后一个操作数。
- **负厚度的无光焦度面（遮光平面/FS，如 d=-2.59）交付前用 `dropneg.py spec.json` 删掉**（mkspec 之后、lensmath 之前跑；用户 2026-09-23 要求）：前间隔 += 负厚度，其后面号 −1，可变间隔名 / 非球面面号 / 口径表一起改名。光学完全不变（EFL/BF/全长逐位相同）。
- **.seq 的玻璃要在本机 CODE V 目录里真的存在**：make_seq 会读 CODE V 安装目录 `glass/*.xml` 的 `<GlassName>`，查不到的牌号（如 CODE V 2026 OHARA 没有 S-LAL18N / S-LAH66N）自动写成模型玻璃并打印告警；目录位置可用环境变量 `CODEV_DIR` 指定。
  脚本输出与样板 2931 行逐行一致（数值差 ≤2e-16），OpticStudio 读出 1440 MECS + 1440 MECT + 43 BLNK + 7 CONF + 1 DMFS。
- **变量** = 对焦间隔的 MCE THIC 行，**所有结构都开**（∞ 结构也开 = 无穷远重新对焦）：
  - 定焦：`focus` / `focus2` 的 key_before（key_after / key_last 由位置解 TOLE 跟随，守恒和自动保持）；
  - 变焦：同一变焦位置内会变的间隔，按面序**去掉最后一个**（样板：D18、D21 变量，D23 不动）；
  - `zmx.focus_vars = ["D18","D21"]` 可显式覆盖。
  - ⚠ 变焦时补偿段（D23）不是变量也没有解，重新对焦会让 G6 之后连同像面整体挪几十 µm（样板实测 W 端约 −52µm）。
    用户的样板就是这么设的，照做；要严格保持像面，自己把 D23 也设变量并加 `TTHI 18 23` 约束。
- `.seq` 侧：对焦间隔 `ZOO THC S<n> 0 …`（0 = 变量，100 = 冻结），`--no-vars` 关掉。CODE V 的 AUT 评价函数不写（本机 CODE V 无许可、没法验）。

**.zmx 格式要点（实证自样板）**：
- 评价函数段放在最后一个 `SURF`（像面）之后、`TOL TOFF` 之前。行格式
  `MECS 0 <波长> <视场> <freq> <Px> <Py> 0 <权重> 0 0`，块结构
  `CONF 1` / `DMFS` / `BLNK contrast s+t … GQ 3 rings 6 arms` / 每个结构 `CONF n` + `BLNK No air or glass constraints.` + 每个视场 `BLNK Operands for field i.` + 操作数。
- 权重 = 环权重（GQ：3 环 5/18、8/18、5/18，ρ = √((1+x)/2)）× 波长权重/最大波长权重 × 视场权重/最大视场权重 × 臂角权重；
  只有 Y 视场时只追半个光瞳：离轴 3 条臂 θ = 60°/0°/−60°、每臂 π/3；**轴上视场只追 θ=0 一条臂、权重 π**。
- MCE `THIC <面> <结构> <值> <状态> …`：**值后第一个字段 = 状态，0 固定 / 1 变量**。
- **`.zmx` 里的 `CONF` 行是评价函数操作数**，不是「当前结构」标记 —— 旧版在 MCE 之后写的那行 `CONF 1`
  会变成评价函数末尾多出来的一个 CONF（OpticStudio 读出 2932 个操作数），已删。

**验证（本篇，OpticStudio 2024 R2 ZOS-API）**：生成的文件直接 DLS 自动循环，评价函数 0.5435 → 0.4203，
D18/D21 收敛到与用户手工优化结果差 ≤1µm（W∞ D18 11.9057 vs 11.9063，T 0.06x D21 16.1621 vs 16.1625）。

## 传感器盖板 —— 先看专利有没有，**没有就是没有，不要自己补**

用户 2026-09 的原话：「**不一定有 cover glass。专利没有应该就是没有**」。
所以顺序是：**先判专利自带 → 自带就用专利的 → 不自带就别补**，除非有正面证据
（同厂同期另一件专利明确带、或产品拆解已知带）。凭「日系可换镜就该有」直接 `--force-add`
是过去被用户纠正过的做法，不要再当默认。

早年那条「索尼把盖板整块拿掉、把空气换算长折进 BF」的观察仍然成立，但**只对那几篇索尼专利成立**，
不能推广到佳能。佳能的专利（US20250028154A1、JP2022-85382A）盖板都是**自己印在面数据表里**的，
不需要也不该再补。

```bash
python3 scripts/covercheck.py spec.matched.json --force-add --write   # 出 .cg.json
```

**先看专利是不是自己就给了**：末端出现「平面带玻璃 + 平面空气」两面就是盖板，直接跳过。
US20150092100 面14-15 = 2.00mm nd1.516798 + 1.00mm 空气；
WO2019187633 面25-26 = 2.50mm nd1.51680/νd64.20 + 1.00mm 空气 —— 后者正是 HOYA BSC7，
还能顺便当「这一列是 d 线」的旁证。
判断要看**倒数第一面和倒数第二面**都是平面 —— 别去看倒数第三面，
那是盖板前面那片透镜、本来就不该是平面。

**尼康 Z 卡口的正面证据**：尼康自家 US11768360B2（Z 24mm f/1.8 S）面数据表里**印了**盖板
1.60mm（nd 1.51680）+ 空气 0.97mm（按像高=1 归一化 ×21.63 后）。所以尼康 Z 专利不带盖板时按这个补：
`covercheck.py --force-add --t 1.6 --air 0.97`，玻璃取 HIKARI J-BK7A。
实测 WO2024214585A1 Ex2（Z 24-70/2.8 S II）补上后轴上 TA-RMS 还改善 25%（0.00273 → 0.00204）。
（WO2021117429A1 Z20 当时按通用 2.5mm 补的，那是这条证据找到之前的做法。）

不自带、且有正面证据非补不可时（`--force-add`）：
保持空气换算长不变（`d_last' = d_last − t/n − air`），近轴焦点不动，ΣD 增加 `t − t/n`。
物理厚度按画幅惯例：全画幅/APS-C 可换镜 **2.5 mm BSC7/D263 + 1.0 mm 空气**；
1型/M4/3 1.5~2.0；手机模组（IR-cut）0.21~0.40。
补完记得给盖板面填 `"glass": "HOYA BSC7"`，否则目录版里它会退成模型玻璃。

### 球差判据的盲区（必须知道）

脚本量的是「轴上实光线在**专利自己那个像面**上的横向像差 RMS」随平板厚度的变化
（按光瞳面积加权，不允许离焦 —— 允许离焦的话 RMS 单调下降，没有鉴别力）。
**它只能查出「剥掉盖板但没重新优化」的情况。厂家剥掉后又重新优化过的，数据已经自洽，
这个判据永远查不出来 —— 它会说"别补"，而那是错的。**

| 专利 | t=0 的 TA-RMS | 补 2.5mm 后 | 判据结论 | 真相 |
|---|---|---|---|---|
| JP7428179B2 Ex2（索尼 20/1.8G） | 0.00901 | 0.00449（改善 50%） | 该补 | 该补 |
| JPWO2019073744A1 Ex1（索尼 24/1.4GM） | 0.01644 | 0.00488（改善 70%） | 该补 | 该补 |
| WO2025253787A1 Ex1（索尼 16/1.8G） | 0.00277 | 0.00712（变差 157%） | 别补 | 存疑，同属索尼可换镜 |
| **JPWO2017138250A1 Ex2（索尼 50/1.4ZA）** | 0.00304 | 0.00866（变差 185%） | **别补** | **★ 实物有盖板，用户确认** |
| US20150092100A1 Ex1 / WO2019187633A1 Ex1 | — | — | — | 专利自带盖板 |

所以：**判据只用来确认「明显该补」，绝不用来下「别补」的结论。**
可换镜产品对应的专利，末端没有平板 → 补。

**别把两件事混起来**：补盖板**不会**改变 EFL。「印刷 f 对不上」不能靠补盖板解释。

## 断面图 —— 先 `aptrace.py` 逐面量，`figmeas.py` 只当逐元件的老路

**首选 `aptrace.py`（逐面）。** `figmeas.py` 是按**元件**给一个口径的，两个问题：
1) 一页两图、单图只有 70~80mm 宽的小幅断面图上，连通域会整组串位 —— 实测 JP2025052870A 図1
   把前片 φ62.7 读成 **φ21.6**，多个元件读数还雷同；
2) 更要命的是「一个元件一个口径」本身就错（见红线 4）。

```bash
python3 scripts/aptrace.py in.pdf 41 spec.matched.cg.json -o spec.fig.json \
    --crop 2080x760+400+950 --rotate 0 --dpi 600 \
    [--pxmm 10.4989 --x0 96.1] [--clip 1010:735,999999:606] [--thr 170] [--edge 0]
```

做法是**确定性**的，不依赖连通域：对每个面从 r=3mm 起沿它自己的 `z = z顶点 + sag(r)`
（含非球面项）往外走，在 ±4px 窗口里找墨迹，连续缺 0.5mm 就判定这条弧到头。
只扫**光轴下半平面** —— 标注引出线基本都在上方。

三个要点：
- **必须上 600dpi**。小幅断面图在 150dpi 下比例尺才 ~2.9 px/mm，r=1.5mm 只有 4 个像素，
  连标定都做不了（figmeas 会直接报「交点太少」）。
- **`--clip` 要分区截断底边**。图下方的群括号（AF / A / F1 / F2 / R）会被当成元件轮廓，
  而左右两半的括号高度往往不同，所以按 x 分区给行上限，如 `1010:735,999999:606`。
- **`--thr` 是灰度阈值，默认 170**。专利细弧抗锯齿后灰度不低，用 figmeas 的 140 会把
  面6/8/12 这类细弧扫丢（实测直接读成 11mm / 6mm）。扫进标注时再往下调。
- **滤镜/盖板一定要 `--edge 0`**（脚本默认就是 0）：平板没有磨边净口径的概念，
  减了余量 φ 会小于像高，反而自己切掉边缘视场（实测 21.375 < Ymax 21.70）。

**量完必须再跑 `apcap.py`**，见下一节。

### （旧）figmeas.py —— 逐元件版，留作对照

专利的レンズ断面図（图1 / FIG.1）是**按比例作的工程图**，与面数据相互独立。
专利不给有効径时，**优先从这里量**（`clearance.py --solve` 的可造性反解只是下界：
实测 US20150092100 Ex1，下界给 16.8/17.8mm，图上画的只有 14.5mm，差 20%）。

```bash
python3 scripts/figmeas.py in.pdf 30 spec.matched.cg.json -o spec.fig.json \
        --crop 900x1310+1215+1735 --rotate 90 [--edge 0.6]
```

### 三个坑，都已经在脚本里解决了 —— 不要再手工重走

**（1）标定不能拿像面线倒推。** `layout_check.py` 默认那套是循环论证：
用假设的 Ymax 去定 px/mm，再用它去量 Ymax。像面线画得稍不准就整体偏。
`figmeas.py` 改成：在 r≈1.5 / 2.5mm 两个高度上取各面曲线与该高度的交点，
和**已知的各面顶点 z** 做最小二乘。实测 JPWO2017138250A1 Ex2：
像面线法 8.091 px/mm（掩码重合度 73.3%），顶点拟合 **8.2044**（77.9%），差 **1.4%**。
口径全部跟着偏 —— 这一步错了后面全错。

**（2）量口径不能靠像素滤波。** 标注文字、引出线、群括号（GR1/GR2/G1a）、
对焦方向箭头经常**正好落在和镜片边缘同一半径上**。取上下较小者、对称性判据、
删长横线 —— 三种都试过，**都不彻底**（L22 被箭头顶到 26.8mm，真值 20.2）。
`figmeas.py` 改成**连通域**：

- 先对整图做 8-连通标号；
- **用算出来的面型曲线当种子**：沿每个面的理论 sag 曲线在 r=2~10mm 上取点，
  找到落在曲线上的连通域号 ——
  **注意光轴点划线是断开的，各元件轮廓并不连成一个域，所以必须逐元件按曲线播种，
  不能用「最大连通域」**（试过，全是 0）；
- 只在这些连通域里取该元件列窗内的最外侧像素 → 机械半径；
- 光轴上下各算一遍取**较小者**（污染只会往外加，不会往内减）。

输出会同时打印上下两侧读数和差值。**两侧差 >0.4mm 说明有一侧被污染**，
已自动取小的那个；差特别大时去叠加图上看一眼。

**（3）列窗必须按矢高展开，不能只取「顶点到顶点」。**
强弯月片的整圈边缘落在两个顶点之外：WO2019187633 面1（R=67.6，中心厚 8.68，
但 r=38mm 处矢高已经 11mm）被读成 **33.5mm，真值 38.8mm**。
脚本现在按 `z[k] + sag(R[k], r_max)` 展开列窗。
**这个 bug 影响过去所有大孔径广角/标头的口径读数，那几篇建议重跑。**

### 磨边余量按口径成比例，不是固定 0.6mm

有効径 φ = 2 ×（机械半径 − 余量），余量默认 `clamp(0.02·r, 0.25, 0.80)`。
**固定 0.6mm 对小口径件太狠**：WO2019187633 面17（r=16.54）被切到 15.94，
比实际光束需要的 16.06 还小 —— 于是这个面被误判成渐晕面、把离轴上光瞳切掉了，
渐晕系数整个不可信。用户直接反馈「离轴视场的上光瞳光线被错误口径遮挡」。
`--edge` 仍可强制固定值。

### 还需要人眼的地方

- **日系断面图多是竖排的**（像面在上），`--rotate 90`；**美国专利和 WO 小册子里的图常常是横排**
  （像面在右），`--rotate 0` —— 先渲染缩略图看一眼再决定。
- **同一页常常还有像差图/另一个实施例**，必须 `--crop` 先圈出目标图。
- **相邻两片轮廓在图上相接时连通域会合并**，两块读数会一模一样（脚本会打 ★ 告警），
  取到的是外包络，小的那片偏大。实测 WO2019187633 面1-2 与面3-4 都读成 37.67。
- **已经补了盖板的 spec，`figmeas.py` 会自动把盖板折回空气换算长**（靠 `cover` / `cover_air` 标记），
  因为图画的是专利原始数据；专利自带盖板时反而不用折。
- **`layout_check.py` 需要 spec 里有 `zmx.semi_diameters`** —— 先跑 `clearance.py --write`。
  最后仍要跑一次它出叠加图并**用眼睛看**（手动标定用 `--pxmm` / `--x0` 传 figmeas 解出的值）：

| 看到的 | 含义 |
|---|---|
| 红点贴着轮廓内侧 0.5~1.5mm | ✅ 就是这个关系 |
| 红点跑到轮廓外 | 口径算大了 —— 渐晕设少了 |
| 红点离轮廓 3mm 以上 | 口径算小了 —— 渐晕设过头（典型症状：用了单参数缩光瞳） |
| 前片余量特别大 | 正常，它画的是带法兰的机械外径 |

US20150092100 Ex1 的人工读数（老办法，留作回归对照）：
L11+L12 17.4 / L13+L14 17.0 / L21 13.2 / L31 14.5 / L32 15.7 / 盖板 22.5（机械半径 mm）。

## 光谱与视场 —— 固定约定，不要自己发明

**光谱固定用这五条加权组，主波长是第 2 条 e 线：**

| # | λ (μm) | Weight |
|---|---|---|
| 1 | 0.4861 | 12 |
| **2** | **0.5461** | **30**（Primary） |
| 3 | 0.6563 | 3 |
| 4 | 0.5876 | 22 |
| 5 | 0.4358 | 3 |

写法：`WAVM <i> <λ> <weight>` + `PWAV 2`。**不要**拿专利像差图图例里的三条波长当默认值。

**视场用最大像高的 6 等分点，由大到小，类型 Real Image Height**（`FTYP 3 ...`）：
`YFLN = Ymax × [1.0, 0.8, 0.6, 0.4, 0.2, 0.0]`，`FWGN` 前 6 个写 1。

最大像高 `Ymax` **取专利自己给的值**，不要默认填 21.63，拿像面行的有効径/2 交叉验证。
只给了 ω 和 f、没给 Y 时：`Ymax ≈ f·tan(ω)` 只能当起点，广角畸变大，
必须用横像差图上的 Y′ 校正（WO2025253787 Ex1：近轴 22.9，实际 20.40）。
实在什么都没有，按传感器推（全画幅 21.63 / APS-C 14.2 / M4/3 10.8 / 1″ 8.0），**回话里说明是推的**。
⚠ **佳能专利是个例外，不许默认 21.63** —— 它印的 ω 是 `arctan(Y′max/f)` 而 Y′max 远小于 21.63，见「佳能专利的三条自家规矩」一节。
**事后还有一道硬验证**：渐晕解完后印出的 1.0 视场实际半角，应当接近专利印的 ω
（US20150092100 Ex1 实测 **22.15° vs 印刷 22.15**；JPWO2017138250 Ex2 **23.19° vs 23.19**；
WO2019187633 Ex1 **9.31° vs 9.38** —— 差 0.7% 属正常，实光线 vs 近轴）。
对上了，Ymax、口径、标定三件事同时验证通过 —— 别跳过这一条。

### 半视场 >90° 的鱼眼：视场改用角度（`zmx.field_type: "angle"`）

**OpticStudio 的 Real Image Height 解不出 >90° 的主光线**（FTYP 3 下视场1 整条追不出来，zapi 报 `Py/Px@S0`）；
Angle 视场到 95°/100° 照常追（官方样例 `Wide angle lens 200 degree field.zmx` 就是 `FTYP 0`）。spec 写
`"field_type": "angle", "max_angle": <专利 ω>` → make_zmx 写 `FTYP 0` + `YFLN ω×[1,.8,.6,.4,.2,0]`（等距投影鱼眼等角 ≈ 等像高），
make_seq 写 `YAN` 并自动加 **`WID Y`**（CODE V Wide Angle Mode，>90° 必须开，只能配 XAN/YAN）。
**vignet.py 不支持 >90°**（`tan(p)` + 搜索上限 70°）：渐晕直接交给 `zapi_vigfit.ps1`（Set Vignetting + 收 ±1），
轴上需求用 ZOS-API 不挡光追一遍（5 波长 × 全结构取最大）再 +0.05 抬口径 —— 口径要改在面的 `extra["有効径 φi"]`，
**make_zmx 读的是它，不是 `zmx.semi_diameters`**。

**近距结构的物面是平面，>90° 的视场在平物面上没有交点**：OpticStudio 会把 95.49° 折成 −84.6°、像高跑到 −7.60
（算的其实是另一侧 84.6° 的视场）。用 `"fields_cfg": {结构名: [视场值…]}` 把近距结构的视场1 收到 89° →
make_zmx 写 MCE `YFIE <视场> <结构> <值>`，make_seq 写 `ZOO YAN F<i>`（OpticStudio 实测读得回）。
实测回归：US20220221688A1 Ex2（RF5.2mm F2.8 L Dual Fisheye，95.49° ↔ 实像高 8.572，专利印 8.55）。

## 光线瞄准 Ray Aiming —— 默认就要开 Real

`.zmx` 里就是 `RAIM` 行的**第 2 位**：**0 = Off / 1 = Paraxial / 2 = Real**。

```
RAIM 0 2 1 1 0 0 0 0 0 1        ← Real + Use Ray Aiming Cache
```

证据（扫了用户机器 `Documents\Zemax\Samples` 下 474 个 .zmx）：十个位里只有第 2 位出现过
三个值 {0,1,2}，正好对应下拉框三项；取 1 的 21 个全是广角、鱼眼、目镜、光刻物镜；
取 2 的三个是 F/1.2 非球面练习件和两个「Relative illumination and distortion」例子。
同名 `.zos` 二进制文件 `0x9E` 处也是一个独立 int32，取 0/1/2。

**什么时候必须开**：大孔径（F/2 以下）、大视场（半角 >30°）、**光阑前面有强负组的反远距结构**、
有限共轭、算相对照度。镜头专利基本都落在这几条里，所以 `make_zmx.py` **默认写 Real**。

**差别有多大** —— `clearance.py --compare-aim` 直接量。JPWO2019073744A1 Ex1（索尼 24/1.4GM）：
用近轴入瞳瞄准发出的光线，实际落在光阑上的位置 / 光阑半径（理想应等于 Py）：

| 视场 Y | 半角 | Py=−1.0 | Py=−0.5 | Py=0 | Py=+0.5 | Py=+1.0 |
|---|---|---|---|---|---|---|
| 21.63 | 42.39° | 追不到 | −0.456 | **−0.060** | +0.344 | **+0.764** |
| 12.98 | 28.93° | −0.888 | −0.447 | −0.009 | +0.442 | +0.928 |
| 0 | 0° | −1.055 | −0.506 | 0.000 | +0.506 | **+1.055** |

1. **轴上就已经差 5.5%**。口径自动时 Zemax 会把光阑撑大 5.5%（近轴 15.06 → 自动 15.88），
   **你以为在算 F/1.44，实际算的不是。**
2. **42° 视场上主光线偏了光阑半径的 6%**，光瞳一端到 +0.764、另一端根本追不到。
   采样的「满光瞳」既偏心又被压扁，渐晕系数、各面光束足迹、自动口径全是错的。

代价：Real 每条光线要迭代求解，慢；勾上 Use Ray Aiming Cache（第 10 位写 1）可缓解。
开了 Real 后大视场边缘会有少量光线解不出来 —— **那不是 bug，就是这些光线物理上进不来**。

顺带查清的相邻字段：`PUSH <6个浮点>` 才是 Pupil Shift/Compress；`SDMA <%> <开关> <绝对值>`
是 Semi-Diameter Margin；`GLRS <面号> <flag>` 是全局坐标参考面。三个都与 Ray Aiming 无关。

## 口径体检 —— 镜片得磨得出来、装得进去

一个能在 Zemax 里打开、EFL 也对的文件，依然可能是**物理上造不出来的**。
不设渐晕 + 口径全自动时，Zemax 按满光瞳追迹，边缘几片的自动口径会被撑到远超真实值
（50/1.4ZA 实测面16 被撑到半径 30.7mm，真值 17.3）。

```bash
python3 scripts/clearance.py <spec>                    # 体检（默认 Real 瞄准）
python3 scripts/clearance.py <spec> --compare-aim      # 近轴瞄准 vs 实际瞄准
python3 scripts/clearance.py <spec> --solve --write    # 反解渐晕（没断面图时的下策）
python3 scripts/clearance.py <spec> --write out.json   # 不解渐晕，只把 semi_diameters 写回
```

spec 里有 `zmx.semi_3d`（`vignet.py` 写的 3D 斜光线结果）时，`clearance.py` **自动改用它**，
因为它含 VCX，比这里的子午近似准。

### 三条工艺约束

把面序列拆成「玻璃段 / 空气段」，在两面 clear semi-dia 的较大者上算 sag（含非球面）：

| 约束 | 含义 | 默认 |
|---|---|---|
| 边缘厚度 `t + z₂(y) − z₁(y)` | 磨边、装配、防崩边的绝对下限 | `--et-min 1.25` mm |
| **中心厚/边缘厚 ≤ 6** | 摄影镜头的**薄厚比**工艺极限；正透镜越厚，边就得留越多 | `--ct-et-max 6.0` |
| 空气边缘间隙 | 前后两片不能在边缘相撞，还要放得下隔圈 | `--ec-min 0.30` mm |

玻璃段的要求是 `ET ≥ max(et_min, CT / 6)`。边缘厚度的绝对值随画幅缩：
**全画幅摄影镜头 1.0~1.5mm**（索尼 24GM 实测就在 1.25 量级），手机模组要按口径比例调小。

> 注意：这三条只对**正透镜**真正起作用。负透镜边厚大于中心厚，CT/ET < 1 永远不卡；
> 反解口径上限时要取**满足约束的最大 y**，而不是「第一次不满足就停」。

### 哪些「不合格」其实是设计特征，要讲清楚而不是改数据

- **近贴合空气透镜**：两个半径几乎同心、间隔只有 0.3mm 的相邻面。
  实测 WO2019187633 面6→7（R=41.4576 / 42.3083，d=0.300）算到 r≈28.3mm 就贴上了，
  但实际光束最大只到 27.9mm —— **光束内不干涉，是有意做的空气透镜**，不是数据错。
- **胶合件外侧那片边缘偏薄**：有胶层支撑，CT/ET 略超 6 可接受。
  实测 WO2019187633 面18→19：ET 0.77mm、CT/ET 7.2。

**JPWO2019073744A1 Ex1 实测（回归基准）：** 不设渐晕时四处不合格 ——
面 14→15（胶合组正透镜，CT=9.69）边缘厚 **−1.008**、面 17→18 **−0.673**、
面 20→21 空气隙 **−0.616**（前后打架）、面 1 的非球面在 y=22.8 处跑出有效域。
只加「边厚不为负」还不够：面 14 修到 ET=0.99 时 CT/ET 高达 **9.8**，依然磨不出来。

### 没有断面图可量时才走 `--solve`

**不要用「整体缩光瞳」的单参数去扫**（那会把前组也一起缩小，24GM 实测前组被缩了 3~5mm）。
正确做法是 **逐视场解可行光瞳区间**：先由三条工艺约束反解出每面口径上限；
再对每个 Py 追一条实光线，超上限即不可行；取**最长的一段连续可行区间**，
中点 → VDY、半宽 → 1−VCY。24GM 实测（路二）：

| 视场 Y | 21.63 | 17.30 | 12.98 | 8.65 | 4.33 | 0 |
|---|---|---|---|---|---|---|
| VDY | −0.0583 | −0.1167 | −0.1083 | −0.0583 | −0.0083 | 0 |
| VCY | **0.4417** | 0.2500 | 0.1250 | 0.0583 | 0.0083 | 0 |
| 通过光瞳 | 55.8% | 75.0% | 87.5% | 94.2% | 99.2% | 100% |

## 口径全固定以后必须跑 `apcap.py` —— 否则前后透镜会互相侵入

把 clear semi-dia 全部固定（`DIAM` flag=1）能挡住 Zemax 自己发明口径，
但同时也**关掉了它替你查相邻面撞不撞**这件事。强弯月/强非球面的相邻两面在大半径处会反向弯：

> 实测 JP2025052870A 面31（R=+37.80163）与面32（R=−124.60117，非球面）轴上隔 **7.53mm**，
> 口径给到 19.45 / 19.55 时在 **r≈18.95 就已经穿插**，空气间隙边缘厚度变成负的 —— 用户打回。

```bash
python3 scripts/apcap.py spec.final.json -o spec.cap.json \
       [--ec 0.30] [--et 0.80] [--floor 0.10] [--trim 0.30] [--back 0.05]
```

```
第一步：干涉收口（几何上限）  第二步：按实际光束收紧（--trim 0.30）  第三步：抬到轴上满光瞳之上（--axm 0.05，硬底线）
```

**轴上满光瞳是硬底线，压倒前两步。** 断面图是按 ∞ 态画的，而近距结构的轴上锥更粗；
量到的玻璃外径可能本来就比轴上需求小。这时**以轴上需求为准**（那是测量误差，不是设计特征）。
正确的先后是：先跑一次 `vignet.py` 拿到 `axial_3d` → **把偏小的面先抬上去** →
再跑一次 `vignet.py` 出最终渐晕 → clearance → apcap（收口 + 收紧 + 轴上抬升）→ make_zmx / make_seq。
实测本篇：面21 φ40.20→40.76、面22 φ40.20→40.85、面23 φ39.70→40.20，抬完 F 数才真是 1.23。

**第二步是必做的。** 断面图量到的是**玻璃外径**（含磨边和法兰），直接当净口径普遍偏大 0.5~2mm ——
用户 2026-09 打回过：「口径其实都可以再减小 0.5mm，甚至 1mm，还是太大了」。
净口径应当只比**实际通光光束**大一点点：`口径 = semi_3d 光束半径 + --trim`。
实测 JP2025052870A：34 个面里 25 个收紧了 0.10~1.93mm（面16 −1.93、面14 −1.33、面17 −1.52）。

> ⚠ **收紧之后绝不能再跑一次 `vignet.py`。** 口径是渐晕解的**输入**：收小 → 光束变小 →
> 再收更小，会自激塌缩。顺序只能是 vignet → clearance → apcap（收口+收紧）→ make_zmx / make_seq。

剩下收不动的面（本篇是 面1、面8~12、面22~24、面35）不是脚本偷懒：**光束已经贴到玻璃外径**，
再收就是在切光、等于改设计的通光量。回话时要把这几个面单独点名，附上余量。

逐段按真实 sag（含非球面）二分出几何上限：
- **空气段**要求边缘间隙 ≥ `min(--ec, 0.5×轴上间隔)` —— 自动放宽是为了照顾 0.2mm 的设计薄隙；
- **玻璃段**要求边缘厚度 ≥ `--et`（0.80mm 绝对下限）；
- 收口后仍须比 `semi_3d` 光束半径大出 `--floor`，顶不住就保留光束余量并打 ★；
- **`CT/ET ≤ 6` 的薄厚比只报告、不拿来收口** —— 大孔径厚正透镜本来就超
  （本篇面9→10 是 6.4、面11→12 是 8.1），照它收会切光束。

两个坑：
- **上限要跟「这一面自己」的现口径比，不能跟相邻两面的较小者比。**
  面1 现口径 31.75、面2 只有 26.25，拿 min 去比就会漏掉面1 该收到 31.105
  （超过 |R2|=31.105 面2 根本不存在）。
- **apcap 必须排在 `vignet.py --write` 之后**：vignet 只把「渐晕定义面」**并入** `fix_semi_surfaces`
  （另存 `vig_def_surfaces`，不再覆盖原有全量）；apcap 结束时再把所有有口径的面列进去（`--no-fix-all` 可关）。
  跳过 apcap 直接 make_zmx 时，专利/断面图口径也保持固定，不会退回自动口径造成「望远端轴上被切」的假报。

本篇最终只收了 3 个面：面1 31.75→31.105、面31/32 19.45·19.55→18.656；
收完逐段复查 0 处不合格，面31→32 边缘间隙 +0.306mm。

## 孔径：Paraxial Working F/#（逐结构 APER）—— 不许用像方空间 F/#

### 为什么（用户 2026-09 打回）

JP2021-047297A（RF100mm F2.8L Macro）旧文件写 `FNUM 2.92 0` = **Image Space F/#**。OpticStudio 手册 15.20：
*"ratio of the paraxial effective focal length calculated at infinite conjugates over the paraxial entrance pupil diameter …
infinite conjugates are used … even if the lens is not used at infinite conjugates"* —— 用的是**该结构自己的** EFL。
浮动对焦近距 EFL 从 100.8 掉到 46.2（1x）/ 36.0（1.4x），同一个 2.92 就把入瞳缩成 15.7 / 12.3，
状态栏 **WFNO 9.15 @1x、13.45 @1.4x**。说明书实效 F 只有 5.7 / 6.6。

### .zmx / .seq 的写法（实证，不是猜）

| .zmx 头 | 孔径类型（ZPL `SYSP 10` / MCE `SATP` / ZOS-API 同一编号） |
|---|---|
| `ENPD v` | 0 Entrance Pupil Diameter |
| `FNUM v 0` | 1 Image Space F/# |
| `OBNA v 0` | 2 Object Space NA |
| `FLOA` | 3 Float By Stop Size |
| **`FNUM v 1`** | **4 Paraxial Working F/#** |
| `OBNA v 1` | 5 Object Cone Angle |

证据：OpticStudio 2024 R2 用 ZOS-API 无界面加载 `FNUM 5.5 0/1`，读回 ImageSpaceFNum / ParaxialWorkingFNum；
反过来 API 设六种类型存盘，头部逐字就是上表。**文件格式手册里查不到**，只能这么验。
- **Paraxial Working F/#** = 1/(2 n tan θ)，θ = **所用共轭下**的近轴边缘光线像方角（手册 15.37）。
- 状态栏 **WFNO** = 1/(2 n sin θ) 的**实光线**工作 F 数，**计入渐晕系数**（所以轴上视场留着 VCY 会把它抬高）。
- MCE 的 **`APER`** = 当前孔径类型下的值 —— 类型是 Paraxial Working F/# 时，`APER` 就是该结构的工作 F 数。
- **多重结构 `SATP` 写法（2026-12 新增支持）**：允许在 MCE 中用 **`SATP 0 <结构> <0..5>`** 逐结构切换系统孔径类型，典型写法是头部 `FNUM <F> 0` + ∞ 结构 `SATP=1`（Image Space F/#）+ 有限物距结构 `SATP=4`（Paraxial Working F/#）+ 逐结构 `APER`（与全结构 `FNUM <F> 1 + APER` 在物理光瞳上完全等价）。`make_zmx.py`（`verify()` 与 `--satp` / `zmx.satp_mode`）、`seq2zmx.py`（`--satp`）及 `zapi_vigfit.ps1`（逐结构打印当前 `ApertureType`）均已兼容。

**CODE V 的 `FNO` 天生就是这个量**（LensSystemSetupRM p.27–29：*"adjusts EPD to keep f_ratio satisfied"*，
`NAO = n·sin(atan(EPD/2L))`、`NA = NAO/RED`、`FNO = 1/(2NA)`，即所用共轭下的近轴工作 F 数），
`ZOO FNO` 逐位置给值。所以两条出口写**同一个入瞳**：
`.zmx` → `FNUM <结构1> 1` + `APER 0 <i> <PWFN_i>`；`.seq` → `FNO <结构1>` + `ZOO FNO <FNO_i>`。

⚠ **有限共轭下两边差一个 sin/tan，不能原样照抄。** CODE V 用物方 `NAO = n·sin(atan(EPD/2L))`
（宏 `CODEV2026\macro\fct_ABCD.seq`：F/# used = |m|·√(r²+L²)/(n·EPD)），Zemax 的 PWFN 用近轴斜率 tan。
同一个入瞳下有闭式：**`FNO_CV² = PWFN² + (β/2)²`**（与 EPD、L 无关）。`make_seq.py` 按它写，
`seq2zmx.py` 反算 `PWFN = √(FNO² − (β/2)²)`（β 由写出的 .zmx 逐结构近轴追迹）。
RF100 1.4x：PWFN 6.640 ↔ CODE V FNO 6.677（+0.55%）；∞ 结构两者相同。不改的话 CODE V 那份入瞳大 0.55%。
（本机 CODE V 的 COM 接口没有许可，.seq 是用 seq2zmx 回转后在 OpticStudio 里验的：8 结构 EPD/PWFN/PMAG 与 .zmx 逐位相同。）

### 逐结构的值从哪来：`vignet.aperture_cfg()`（两层）

① **专利印了近距各态的 F 数（`zmx.fno_patent`）→ 以专利为准**，中间结构按 |β| 插值
（n 点 n−1 次拉格朗日，不单调就分段线性；超出记载 |β| 区间按最近一态的「光阑收缩比」外推）。
② **否则物理光阑固定**：∞ 结构按专利 F 数（或 `zmx.epd`）定出光阑近轴半径，逐结构追近轴边缘光线 → WFNO。
∞ 结构两者都恰好等于专利 F 数；整组对焦、内对焦、浮动对焦、光阑前后有无移动组一套式子全覆盖。

守门（自动）：印刷值比「光阑全开不变」还亮 → 不可信丢弃；各态印的都等于 ∞ 值（名义 F 数）→ 整组丢弃。
`zmx.wfno_override = {结构名: F}` 最高优先。`vignet.py --write` 把结果写进
`zmx.aperture = {wfno_cfg, stop_semi_cfg, epd_cfg, wfno_fixed_stop, source, configs}`，
`make_zmx.py` / `make_seq.py` 直接读它（没跑 vignet 就现算）。

**专利近距 F 数到底可不可信 —— 2026-09 专门查过：**

| 专利 | 近距态印的 F | 光阑固定时的工作 F | 结论 |
|---|---|---|---|
| **JP2021-047297A Ex1**（RF100 F2.8L 微距） | 0.5x **4.49** / 1.4x **6.64** | 3.46 / 4.80 | **印刷值是真的**：佳能说明书「撮影倍率と実効FNo.」0.5/1.0/1.4x = **4.5/5.7/6.6**；the-digital-picture 实测光损 1x 2 档、1.4x 2⅓ 档；专利図2(B)(C) 的球差曲线只有按缩小光阑（0.770/0.725 倍）才拟合得上（RMS 0.004/0.006mm）。说明书还写「对焦时光圈叶片会动」—— **这支镜头近距主动收光圈** |
| JP2021-047297A Ex2/Ex3 | 表里 Ex2 印 2.6/1.45、Ex3 照抄 Ex1 | — | 表格有错；图上标签都是 4.5/6.6。**表与图冲突时看图** |
| US20210072505A1（RF85 F2 微距）/ US20220019061A1（RF24 微距）/ US20190113711A1（RF35 微距） | 只印 ∞；近距像差图照抄 ∞ 的 Fno | — | 没有近距信息 → 走② 光阑固定 |
| JP2019-144441A（适马 70 微距） | 0.5x 3.86 / 1x 4.99 | 3.83 / 4.78 | 印刷值略暗（+0.8% / +4.5%），走① |
| JP2021-148808A（适马 105 微距） | 0.5x 4.32 / 1x 5.73 | 3.91 / 4.85 | 暗 11~21%（推断是 G2 后片切轴上光束），走① |

**所有近距印刷值都 ≥ 光阑固定值**，没有反例 —— 守门条件就是按这个定的。
本篇 ① 插出来的 1.00x = **5.79**，说明书 5.7（+1.6%）；0.3x = 3.89，实测 f/4。

### RF100 交付实测（OpticStudio 2024 R2 真加载，回归基准）

| 结构 | INF | 0.02x | 0.06x | 0.10x | 0.25x | 0.50x | 1.00x | MFD 1.40x |
|---|---|---|---|---|---|---|---|---|
| APER = PWFN | 2.920 | 2.988 | 3.123 | 3.256 | 3.739 | 4.490 | 5.792 | 6.640 |
| WFNO（实光线） | 2.917 | 2.986 | 3.123 | 3.258 | 3.743 | 4.494 | 5.801 | 6.651 |
| .seq 的 `ZOO FNO`（sin 定义） | 2.920 | 2.988 | 3.123 | 3.256 | 3.741 | 4.497 | 5.813 | 6.677 |
| 光阑固定时应为 | 2.920 | 2.940 | 2.981 | 3.022 | 3.180 | 3.461 | 4.133 | 4.802 |
| 旧文件（Image Space F/#） | 2.92 | — | — | — | — | — | **9.149** | 13.45 |

### 三个顺带揪出来的坑（都改了）

- **`vignet.py` 近距结构的几何是错的**：主循环只把 `key_before` 塞进 dmap，`key_after`（= 守恒和 − key_before）
  回落到 ∞ 态的值 —— RF100 的 MFD 结构镜头平白长了 **49.6mm**（212.0 vs 162.37），近距渐晕全解在错的系统上。
  新增 `cfg_dmap()` 补齐 key_after / 链式 key_last。**2026-09-17 之前交付的内对焦 / 浮动对焦镜头，近距结构的渐晕都该重出。**
- **光阑面不再参与挡光**：孔径类型已经定义了光阑大小（Zemax 开 Real 瞄准时 Py=±1 落在光阑**实半径** R 上，
  见下一节）；光阑再拿专利有効径去挡，近距结构会凭空写出 VCY≈0.017 的轴上假渐晕（本篇 15.51 > 15.405）。
- **vignet.py 与 Zemax 的瞄准模型不同 → 光瞳坐标改成「光阑参考」**。Zemax RAIM Real 的 Py=±1 是
  **实光线打在光阑上 主光线高度 ± R**，旧脚本用的是入瞳上的 yep±rEP，差的是光瞳像差。
  （这里原先写的是「± 光阑近轴半径」—— **错的**，2026-09-25 用 ZOS-API 实测推翻，见下一节。）
  现在孔径模型启用时逐视场二分出 Py=±1 对应的入瞳高度当搜索边界，VDY/VCY 折回光阑坐标，
  VCX 用斜光线二维瞄准到光阑 (t·R, 光瞳中心 y) 求（追不出来的那侧只许朝目标方向线性外推）。
  对照 OpticStudio Tools→Set Vignetting（口径全部固定时）：

  | 镜头 | 旧（入瞳坐标） | 新（光阑坐标） |
  |---|---|---|
  | RF100 微距，INF~1x 共 26 格 | VDY rms 0.0057 / VCY rms 0.0042 | **0.0025 / 0.0024** |
  | RF16 超广角（52.9°），INF 视场1/2 | VCY 误差 **−0.197 / −0.250** | **−0.007 / −0.016** |
  | RF35 F1.46 近距 | 轴上假渐晕 VCY 0.013~0.057 + 9 个假「切轴上光瞳」 | 消失 |

  ⚠ **拿 OpticStudio 对照时 .zmx 的口径必须全部固定**（apcap 之后的 fix_semi_surfaces）——
  vignet --write 只留渐晕定义面，其余面 Zemax 按自动口径不挡光，对照出来是假的（RF16 一度被这个骗了）。
- **最终渐晕以 OpticStudio 为准**：`zapi_vigfit.ps1` 默认每个结构先跑 OpticStudio 自己的 **Set Vignetting**
  （它正好压在边上，±1 光线照样判渐晕），再按「写进文件后的 4 位小数」向内取整、逐步收到 Py/Px=±1 四条都过
  （本篇每格 0~2 步）；`vigfit_merge.py` 写回 `vignetting_cfg`，两条出口重出，再 `-CheckOnly` 验一遍。
  没有 OpticStudio 的机器上 vignet.py 的光阑参考解就是交付值。

### Real 瞄准的光阑半径 —— 不是近轴半径（2026-09-25 ZOS-API 实测）

孔径类型 Paraxial Working F/#、`RAIM` Real 时，OpticStudio 2024 R2 的规则（TS-E24 II 与 RF5.2 鱼眼逐位对上）：

1. **入瞳**：主波长近轴追迹，边缘光线像方斜率 = 1/(2·APER) → EPD（= `EPDI`）。
2. **光阑实半径 R** = 主波长**轴上实光线瞄近轴入瞳边缘**时在光阑上的高度：
   ∞ 物 = 入射高 EPD/2 的平行光（面1 上的 `REAY` 正好 = EPD/2）；有限共轭 = 轴上物点 → 近轴入瞳面上高 EPD/2 那一点的直线（tan，不是 sin）。
3. 之后**每个视场、每个波长**的 (Px,Py) 都线性落在光阑上：光阑坐标 = 主光线 + (Px,Py)·R（Py=0.5 → 0.5R；F/g 线的 Py=1 也是 R）。

| 镜头 | 光阑近轴半径（`PARY`） | Real 瞄准的 R（`REAY`） | 专利印的光阑有効径/2 |
|---|---|---|---|
| TS-E24 II（F3.56） | 9.794 | **10.061**（+2.7%；MFD 10.117） | 10.045 |
| RF5.2 鱼眼（F2.91） | 3.977 | **4.020** | — |

入瞳有球差时 R 比近轴半径大。旧 vignet 反过来把入瞳缩到「实光线落在近轴半径上」（打印的「实光线瞄准缩放 ×0.975」），
轴上底线和光瞳都小一圈：TS-E24 的 `axial_3d` 说全过，OpticStudio 面14~22 切轴上光束。

`vignet.py` 现在的模型（探针脚本在 `E:\Download\patent_specs\raim\`：`probe.ps1` / `axfull.ps1` / `index.ps1`）：
- 追迹用 .zmx 的**主波长**（默认 e 线；只用 nd 时 TS-E24 光阑近轴半径就差 0.2%：9.7733 vs 9.7937）。
  折射率：目录牌号读 AGF 色散公式；Offset 解 = 基准色散按 (nd−1)/νd 缩放（对 OpticStudio `INDX`：e 线 ≤1.5e-6、g 线 ≤5e-5）；
  目录外按 nd/νd/dPgF 三项 Cauchy。DOE 偏折按 λ/λ0 缩放。
- 逐结构按该结构的 WFNO 在主波长重算入瞳，R 按上面第 2 条；`axial_3d` = **全部系统波长**各自瞄到 R、整条子午光瞳的逐面包络
  （追迹窗口放宽到 1.5×口径，口径已经切进光束时也量得出来）。
- Py：逐视场找光阑上 主光线 ± R 对应的入瞳高度，扫描范围逐级放宽到 8×rEP
  （TS-E24 54° 的 Py=±1 离主光线 2~3 个 rEP，旧版只扫 1.6 个，扫不到就**静默退回入瞳坐标**，把 Py≈−0.33 当 −1：VCY 0.21 vs 0.73）。
- Px：**二维瞄准**（Newton 解入瞳 (px, ye)，使光阑落点正好是 (t·R, 光瞳中心 y)），不再固定入瞳 y 估光阑 x。

回归（口径全部固定；旧 = 改前 HEAD）：

| spec | CheckOnly ±1 被挡格 旧 → 新 | `axial_3d` 比 OpticStudio 低估 旧 → 新 (mm) |
|---|---|---|
| TS-E24 II | 20/24 → **0** | 0.350 → 0.0004 |
| RF100 微距 | 23/48 → **0** | 0.364 → 0.0007 |
| RF800 | 17/24 → **0** | 1.783 → 0（高估 ≤0.007） |
| RF600 F11（DOE） | 0/24 → 0 | 0.387 → 0.0024 |
| RF35 F1.4 | 23/24 → **0** | 0.623 → 0.0004 |
| RF50 F1.4 | 12/24 → **0** | 0.465 → 0.0006 |
| RF16 | 12/24 → **0** | 0.218 → 0.0005 |
| JP2023-140823A Ex6 | 6/24 → **0** | 0.012 → 0.0005 |
| RF1200 | 17/24 → **0** | 1.954 → 0.0017 |
| Z 24-70 f/2.8 S II（变焦） | 15/36 → **0** | 0.284 → 0.0006 |

对 OpticStudio 自己的 Set Vignetting：TS-E24 VCY rms 0.283 → 0.005；全部 10 个 spec VDY rms ≤0.004、VCY ≤0.010、VCX ≤0.013
（剩下的差是 vignet 的 1% 余量，以及 Set Vignetting 在 ±1 光线其实过得去时也给一点 VCX）。

⚠ **按旧底线定的口径会切轴上光束**：新版在现有 final spec 上报出 RF100 面3/4/5/17~20（最多 −0.037）、
RF1200 面15/16（−0.111）、RF50 F1.4 面11/12（−0.306）。2026-09-25 之前经 apcap 交付的镜头都该用新版 vignet 重跑一遍轴上体检。
⚠ 拿 `axial.ps1` 这类探针当真值时要**先把渐晕系数清零**：轴上视场带 VCY 时 OpticStudio 的 Py=1 已被缩过（RF35 一度对出 −1.2mm 的假差）。

### ZOS-API 的几个 PowerShell 坑（写 .ps1 时照抄 `zapi_vigfit.ps1`）

- 安装目录 `E:\ANSYS Inc\v242\Zemax OpticStudio`；`ZOSAPI_NetHelper.dll` → `Initialize($zos)` → `ZOSAPI_Interfaces.dll` + `ZOSAPI.dll`
  → `CreateNewApplication()`（无界面，不碰用户正开着的 OpticStudio）。
- **PowerShell 变量名不分大小写**：`$F`（Fields）和循环变量 `$f`、`$n`（批量追迹）和 `$N`（方向余弦）会互相覆盖。
- `ReadNextResult` 全是 out 参数，要 `[ref]`；`$rt.Close()` 有返回值，不 `$null =` 吞掉会混进函数返回值。
- 含中文注释的 .ps1 **必须存成 UTF-8 带 BOM**，否则 Windows PowerShell 5.1 按 GBK 读、`param()` 直接语法错。
- `IFields.SetVignetting()` / `ClearVignetting()` 存在；切结构后改字段的 VDY/VCY/VCX 会落到该结构的 MCE 格里。

## 口径与渐晕 —— 必须解 VCX，只固定整片镜片

工程上**只会固定几个面的口径**（渐晕定义面）。两个极端都是错的：

- **全部固定在 φ/2** → **轴上光线被切**。专利的有効径是零余量口径：实测
  WO2025253787 Ex1 轴上近轴边缘光线已占 φ/2 的 91~96%。
- **全部自动且不设渐晕** → 渐晕信息全丢，MTF 偏保守，而且口径会撑到造不出来。

```bash
python3 scripts/vignet.py spec.fig.json --write
```

它把 φ 当硬光阑，扫描每个视场实际能通过的光瞳范围，输出 VDY/VCY/**VCX**、卡光面、
实际半角、逐面余量，以及挡光占比 >5% 的「渐晕定义面」。

### 逐结构渐晕 —— 对焦镜头必须写进 MCE（用户打回来过）

`.zmx` 文件头里的 `VDXN / VDYN / VCXN / VCYN` 是**全局**量，只写在头里 =
**所有结构共用一套渐晕**。对焦镜头每个结构的渐晕差得很远，实测 JP2019-144441 Ex1
（适马 70 微距，∞ → 1:1）视场1：

| 结构 | INF | 0.02x | 0.06x | 0.10x | 0.25x | 0.50x | 1.0x(MFD) |
|---|---|---|---|---|---|---|---|
| VDY | +0.126 | +0.117 | +0.099 | +0.080 | +0.010 | **−0.110** | **−0.343** |
| VCY | 0.485 | 0.481 | 0.473 | 0.466 | 0.439 | 0.397 | 0.343 |

**VDY 从 +0.13 一路走到 −0.34，整整跨过零点。**拿 ∞ 的那套去套 1:1，
近距结构的光瞳偏心方向正好反了，Layout 上三条光线里有两条会被口径切掉。

写法：MCE 里加 `APER`（各结构的**近轴工作 F 数**，孔径类型必须是 Paraxial Working F/#，见「孔径」一节）和逐视场的 `FVCY / FVCX / FVDY`
（`FVDX` 旋转对称恒为 0，可省）。**第 1 个参数是视场号，不是面号**；第 2 个是结构号：

```
APER   0   1 2.9      …          ← 每个结构一行
FVCY   1   1 0.4846   …          ← 视场1 / 结构1
FVCY   1   7 0.3428   …          ← 视场1 / 结构7
FVDY   1   7 -0.3427  …
```

某个视场在所有结构里都是 0 就整行省掉（缺行 = 该视场用文件头的全局值）。

> 教训：`references/zmx-format.md` 里**早就写着** `FVCY/FVDY` 的参数是视场号、
> 也写着参考文件「每个结构一套渐晕」—— 主流程却一直没用上，白白被打回一轮。
> **动多重结构前先把那份参考读一遍。**
`vignet.py` 默认就把 `zmx.configs` 里每个结构都解一遍，写成 `zmx.vignetting_cfg`；
`make_zmx.py` 见到它就自动铺这些行。`--first-only` 回到旧的单结构行为。

**有限共轭的两个坑**（都已在脚本里改掉）：
- **物距必须真的用上**：近距结构的入瞳位置和大小都在变（光阑前的 d12 在动），
  实测 ∞ → 1:1 入瞳半径 11.716 → 10.354、入瞳位置 −28.88 → −32.63。
  拿 ∞ 的入瞳去参数化近距光瞳，解出来的渐晕整套是错的。
- **VDY 要翻号**：物高取正解出来的是**像高为负**那个视场点，而 Zemax 的视场是
  「实际像高 +Y」，两者关于光轴镜像。不翻号的话近距结构的 VDY 全反，
  和上表对照一眼就能看出来（该负的时候是正的）。无限远物不存在这个问题
  （+入射角 → +像高，本来就同号）。

**交叉验证**：用户手工用 OpticStudio 的 Tools → Set Vignetting 逐结构跑出来的值，
与脚本解出来的差 0.005 量级（∞ 视场1：0.1219/0.4951 vs 0.1263/0.4846；
1:1：−0.3383/0.3384 vs −0.3427/0.3428）。对得上就说明物距、入瞳、口径三件事都对。

### Py=±1 必须真的过得去 —— 别把椭圆缩到零遮挡

用户实测报的「光瞳三根光线被遮挡」，是 Layout 里 Number of Rays=3 / Upper Pupil=1 /
Lower Pupil=−1 画的那三条**子午**光线，正是椭圆光瞳的 ±Y 端点。它们被切的原因有三条，
`vignet.py` 都改掉了：

- **端点不能靠网格扫出来**：原来在 2·rEP 上撒 600 个点取「最后一个通过的」，
  步长 0.039mm，再四舍五入到 4 位小数就可能把光瞳撑出去一点点。改成**二分**求精确端点。
- **要留余量**：`--margin`（默认 0.010，即入瞳半径的 1%）在两端各内缩一点。
  Zemax 开了 RAIM Real 以后打的是**真实光阑**而不是近轴入瞳，落点与脚本的模型差一点点，
  没有余量就正好卡在口径上。
- **VCX 不能被余量减出假底**：X 向压根没被挡住时 VCX 就是 0，
  旧代码无脑减 margin，结果连轴上视场都写出 VCX=0.01。

**反过来，绝不能为了「椭圆边界零遮挡」去收缩光瞳。**真实通光区是几个圆的交集，
椭圆必然在斜方位上探出去一点 —— 那是 Zemax 椭圆渐晕模型的固有近似，OpticStudio 自己
也会把那几条切掉。实测硬缩到零遮挡要多丢 **12%** 的光，VCX 从 0.027 被推到 0.164，
MTF 和相对照度全废。脚本只在 `--fit-ellipse` 时才收缩，默认只报告「斜 56/72」这样的计数。

验收看 `vignet.py` 那一列：每个结构每个视场都要是 `OK`（= Py=±1 与 Px=±1 四条都过），
出现 `★Py/Px±1被挡` 就不能交付。

### VCX 不能留 0 —— 这是用户打回来过的

只算子午面、把 VCX 写 0，**Zemax 会按全宽 X 光瞳追迹**，光阑后各面的自动口径必然被撑大，
离轴视场的上光瞳光线也会被错误口径遮挡。
实测 WO2019187633 Ex1（面17-19 = 光阑正后方的胶合件，图上有効径/2 = 16.21）：

| 面 | VCX 解出后 | VCX=0（旧） | 旧值多出 |
|---|---|---|---|
| 17 | 16.78 | 17.54 | **+0.76** |
| 18 | 16.75 | 17.46 | **+0.71** |
| 19 | 16.77 | 17.46 | **+0.69** |

`vignet.py` 现在带 **3D 斜光线追迹器 `trace3()`**（旋转对称系统：面型只依赖 r=hypot(x,y)，
法线 = (−sl·x/r, −sl·y/r, 1)）。VDY/VCY 仍由子午扫描解，
**VCX 由光瞳中心高度上的横向扫描解**（Zemax 的渐晕模型是椭圆光瞳，X 半轴取在椭圆中心处，
正是这条扫描线）。VDX 由对称性恒为 0。

### 渐晕定义面要按「整片镜片」固定

一个物理镜片只有一圈边。某个面被定为渐晕面时，**同一玻璃块（含胶合件）的其余面必须一起固定**，
否则 Zemax 只钉住一个面、相邻面仍按椭圆光瞳自动放大。
`vignet.py` 会自动把定义面扩展到整块（实测 WO2019187633：[1,17] → **[1,2,17,18,19]**）。
剩下的那 0.5mm 左右的差是**椭圆光瞳模型的固有近似**（真实通光区是两个圆的交集，不是椭圆），
把整片固定住就消掉了。

### 逐面余量报告 —— 交付第一道卡

`vignet.py` 会打印「3D 渐晕光束最大半径 vs 断面图有効径/2」的逐面对照。
**出现「★ 光束超出口径」就说明图上那个面量小了**，该面会把离轴光瞳边缘误切掉，
渐晕系数不可信 —— 回去核口径，不要带着它往下走。
统计最大半径时**只能统计没被挡住的光线**，否则会把「挡住它的那个面」上的越界高度记进去，报告自相矛盾。

WO2019187633 Ex1 实测（修好后）：

| 视场 Y′ | 实际半角 | VDY | VCY | **VCX** | 通过光瞳 | 卡光面 |
|---|---|---|---|---|---|---|
| 21.63 | 9.31° | +0.2033 | 0.4500 | **0.0795** | 55.0% | 面1, 面17 |
| 17.31 | 7.49° | +0.1850 | 0.3283 | **0.0227** | 67.2% | 面1, 面17 |
| 12.98 | 5.64° | +0.1567 | 0.2167 | 0 | 78.3% | 面1, 面17 |
| 0 | 0° | 0 | 0 | 0 | 100% | — |

大光圈中长焦角上通光只剩五成是正常的。
JPWO2017138250A1 Ex2 实测渐晕定义面 = 面 1/3/12/14/16，角上 43.3%；
WO2025253787 Ex1 = 面 2/14/15/16，1.0 视场实际半角 54.30° vs 专利 54.29°。

**仍存的一条局限要如实告知**：折射率用 d 线目录值而非 e 线。

## 佳能专利的三条自家规矩（US/JP 通用）

1. **玻璃 OHARA 优先**：`--vendors OHARA HOYA CDGM --alt-only CDGM`，见「玻璃匹配」。
2. **盖板专利自己会印**（末端两个平面），照抄即可，不要 `--force-add`。
   校验：`d(末透镜→盖板) + t/n + air` 应等于专利印的 BF，`ΣD(到末透镜) + BF` 应等于印的全长。
   实测 US20250028154A1 Ex3：13.52 + 1.00/1.51633 + 1.00 = **15.18** = 印的 BF；
   102.99 + 15.18 = **118.17** = 印的 L。对上了就说明盖板和 BF 都录对了。
3. ⚠ **各種データ里印的「半画角 / Angle of View」不是实半角，也不是 arctan(21.63/f)。**
   它是 `arctan(Y′max / f)`，其中 **Y′max = 设计视场处的实像高**，而设计视场取在
   物方角 `arctan(21.63/f)`。佳能 RF 镜头光学桶形畸变极大（−13% ~ −16%），
   所以实像高远小于 21.63 —— **`zmx.max_y` 要填这个实像高，不能默认 21.63。**

   反推步骤（两分钟）：`Y′max = f · tan(ω印)` → 直接填进 `max_y`；
   然后 `vignet.py` 解出的 1.0 视场「实际半角」应当回到 `arctan(21.63/f)`，对上就闭环。

   | 专利 | f | ω印 | **max_y = f·tanω** | vignet 实际半角 | arctan(21.63/f) |
   |---|---|---|---|---|---|
   | US20250028154A1 Ex3（RF 24/1.4L VCM） | 24.72 | 37.14° | **18.72** | 41.19° | 41.20° ✓ |
   | JP2022-85382A Ex3（RF 16/2.8 STM） | 16.48 | 47.84° | **18.20** | 52.96° | 52.68° ✓ |

   三条旁证都要顺手验一下：**断面图上像面线的半长**（US20250028154A1 实测 ≈18.7mm）；
   **像差图畸变曲线端点**（实测 −13.4%，与追迹在 arctan(21.63/f) 处的 −13.45% 吻合）；
   **光阑后各面画出来的玻璃外径**够不够 21.63 的主光线过（本篇面21~27 差 0.5~1.2mm，过不去）。
   这三条一致指向小像高，就别再纠结「全画幅怎么可能不是 21.63」—— 18.7mm 的原始像圈
   经机内强制畸变校正拉伸后才填满全画幅，对应佳能标称的 84° 对角画角。

   附带一个小出入：US20250028154A1 的 FIG.6A 印的是 ω=37.6°，既不等于表里的 37.14
   也不等于实半角 41.19，当作专利自身的印刷出入，以**各種データ的表值**为准。

## 折射率列到底是 nd 还是 ne

**日系专利（尤其索尼）常常把 e 线折射率 ne(546.074nm) 印在写着「nd」的列里**，
而 νd 仍是 d 线阿贝数。正文会白纸黑字写「d線（587.6nm）に対する屈折率」，**不要信它**。
但也不要反过来预设日系一定是 e 线 —— JPWO2019073744A1、US20150092100A1、JPWO2017138250A1、
WO2019187633A1 都是货真价实的 nd。**让脚本判。**

`lensmath.py` 已自动化：分别按 nd 和 ne 匹配一遍，比较中位偏差。
ne 侧收敛到 0 而 nd 侧散在 0.001~0.008，就判 e 线。手算校验：(n_e − n_d)/(n_F − n_C) ≈ 0.236。
实测 50/1.4ZA：按 nd 中位偏差 0.00001、按 ne 0.00207 → 判 d 线。
WO2019187633：按 nd **0.00000**、按 ne 0.00192 → d 线（表里那个 1.51680/64.20 的盖板
正是 HOYA BSC7 的 d 线值，可当旁证）。

判定成立的标志（回话时要摆出来）：**全部材料 Δne = 0.00000**，且非球面镜正好落在
模压料（M- / MP- / MC- / D- / Q- / OHARA 的 L-）上。实测 WO2025253787 实施例1：
15 面 Δne 全 0，3 组非球面命中 M-BACD12 / L-LAH91 / M-TAFD305。

成立时另开一张「e线鉴定证据」表。色散公式在 `.AGF` 的 `NM` + `CD` 行，
公式 2（Sellmeier1）覆盖绝大多数玻璃：`n² = 1 + Σ Ki·λ²/(λ²−Li)`。

## 玻璃匹配

### 厂家优先级是硬约束 —— 精确命中也不能推翻它

**厂商不会跨国乱用料。日系厂商（索尼、尼康、佳能、腾龙、适马）的专利：
HOYA / OHARA 优先，CDGM 只当备选列出来、永远不做首选。** 中国厂商反过来，CDGM 放第一。
**按厂商分**（顺序即优先级，用户逐条确认过）：

| 专利厂商 | 命令行 |
|---|---|
| 索尼 / 腾龙 / 适马 | `--vendors HOYA OHARA CDGM --alt-only CDGM` |
| **佳能** | `--vendors OHARA HOYA CDGM --alt-only CDGM` ← **OHARA 第一** |
| 尼康 | `--vendors HIKARI HOYA OHARA CDGM --alt-only CDGM` |
| 中国厂商 | `--vendors CDGM HOYA OHARA` |

佳能这条是用户 2026-09 明确的。实证 US20250028154A1 実施例3：OHARA 优先 → 16 面全部
Δnd=0.00000 精确命中、一个 Offset 解都不用；HOYA 优先 → 面16/19/21 要退成 Offset 解。
**厂家顺序选对了，匹配结果自己会变干净；要写一堆 Offset 解就是顺序错了的信号。**

**旧的「精确命中优先于厂家顺序」是错的，用户为此打回过。** 反例
（WO2019187633 面9，印 1.58313/59.38，非球面）：

| 牌号 | Δnd | νd | Δvd | 旧逻辑 |
|---|---|---|---|---|
| CDGM D-ZK2 | 0.00000 | 59.3817 | +0.0017 | 落在 2 位小数半刻度 0.005 内 → **唯一 tie=0，被选中** |
| OHARA S-BAL42 | −0.000004 | 59.3747 | −0.0053 | 差 0.0003 出界 → tie=1 |
| **HOYA M-BACD12** | 0.00000 | 59.4600 | +0.0800 | tie=1 |

**νd 第 4 位小数的 0.0003 把索尼镜头的玻璃判给了国产料**，而品牌优先带又因为
「已有精确命中」被跳过。各家 νd 的定义与舍入本来就有 0.1 量级差异，
**拿它当厂家裁决依据毫无道理。**

现在的逻辑：按 `--vendors` 顺序找**第一家有可接受候选**的厂商，在这家内部再按分数选。
可接受 = `|Δnd| ≤ max(印刷半刻度, --match-tol)` 且 `|Δvd| ≤ max(印刷半刻度, 0.12)`；
球面件仍排除模压料。`--alt-only` 里的厂家永不做首选。
改完面9 → **HOYA M-BACD12**（模压料配非球面，正是应有的样子），其余 13 面不变。

`--brand-slack`（默认 0.0020）仍作为兜底的「同一档」带宽保留。

实测 JPWO2019073744A1 Ex1：面 21（非球面）1.85235/40.1 无精确命中，
CDGM D-ZLAF85A Δ−0.00013 最近但品牌优先后选 HOYA M-TAFD305。
实测 US20150092100A1 Ex1：8 面全部精确命中，全是 HOYA
（E-FL5 / TAC8 / FDS90-SG / M-TAF101 / FC5 / M-PCD51 / E-FD15L / BSC7）。
实测 WO2019187633A1 Ex1：14 面全部 Δnd = 0.00000，HOYA 10 面 + OHARA 3 面 + 盖板 BSC7，
GCAT 只需 `HOYA20260707 OHARA_240131`。

### 牌号世代：HIKARI 的 E-/P- 是停产老款，新镜头用 J-/Q-

用户 2026-09 打回过一版：给尼康 Z 35/1.2 S 配了一串 E- 开头的牌号。
**HIKARI 目录里 E-/J- 常常是同 nd 的新旧两代**（E-LAK01↔J-LAK01、E-BK7↔J-BK7A、
E-PSKH1↔J-PSKH1、E-SK15↔J-SK15），P- 是模压料的旧名、对应现行的 Q-，
完全没前缀的（SK15 / LAF9 / PK2）更老。**按 Δ 排序必然挑到 E-**（老款的 νd 常常更贴印刷值，
如 E-LAK01 60.09 vs J-LAK01 60.19，而专利印 60.1），所以必须显式让老牌号靠后。
`lensmath.py` 的 `CURRENT` + `_gen()` 就是干这个的，只在**同一家目录内部**排序，不跨厂家。
新增厂家有同类问题时往 `CURRENT` 里加一条即可。当前两条：

```python
CURRENT = {'HIKARI': re.compile(r'^[JQ]-'),        # 尼康自家玻璃厂：J-(研磨) / Q-(模压)
           'OHARA':  re.compile(r'^(S-|L-)')}      # OHARA：S-(无铅) / L-(无铅低Tg模压)
```

### OHARA 的含铅老系列 —— 2000 年以后的镜头一律不许用（用户 2026-09 打回）

OHARA 目录 433 支里有 **210 支不以 `S-`/`L-` 开头**，全是 2000 年环保化之前的**含铅**老系列：
`PBM / PBH / PBL / BPH / BPM / BAL / BAM / BSL / BSM / TIM / TIH / LAL / LAH / NSL / FSL …`。
`S-` 是无铅无砷的环保款，`L-` 是无铅低 Tg 模压款。含铅款只有 EF 时代的老镜头才会出现。

**只靠 AGF 的 Obsolete 位挡不住** —— NM 行第 8 个数是 status
（`0=Standard 1=Preferred 2=Obsolete 3=Special 4=Melt`），而 OHARA 留了 15 支非 `S-/L-` 的
**仍标 Preferred** 的含铅款，几乎都是 `-Y` 后缀：
`PBM2Y / PBM8Y / PBM18Y / PBL1Y / PBL6Y / PBL25Y / PBL26Y / PBL35Y / BSL7Y / BSM51Y / BAL15Y / BAL35Y / PBM2R`
（外加 `SK-1300 / SK-1310` 两支 i 线光刻玻璃，也不是相机料）。所以**名字规则与 status 位两条都要有**。

`lensmath.py` 默认开 eco 过滤：`legacy(g) = (status==2) or (_gen(g)!=0)` 的牌号**完全不参与**
（首选和备选都不进）；某一面无铅池里一个候选都没有时，会自动回退全目录并打印
`★ 面X 无铅目录里没有候选，回退到…`，绝不静默。**2000 年前的老专利**（EF 85/1.2 那种）
才加 `--allow-legacy` 关掉它。

实测 US20250028154A1 実施例3 换掉的三面（都是 Δnd 0.00000 的等价替换，处方一个字没改）：

| 面 | 含铅老款 | 换成 | 说明 |
|---|---|---|---|
| 面10 | OHARA PBM2Y 1.62004/36.2693 [Preferred] | **OHARA S-TIM2** 1.62004/36.2634 | 同一支的无铅版 |
| 面26 | OHARA BPH5 1.65412/39.6876 [Obsolete] | **OHARA S-NBH5** 1.65412/39.6828 | 同一支的无铅版 |
| 面23 | OHARA PBH21 1.92286/20.8842 [Obsolete] | **HOYA E-FDS1-W** 1.92286/20.88 | OHARA 的无铅 S-NPH2 νd 只有 18.90，差 2.0 ⇒ 按厂家硬约束让给 HOYA |

**HOYA 目录不用管这件事**：HOYA20260707 里含铅的老款（F2 / FEL1 / FDS1 / ADF50 …）已经整体下架，
留下的就是 `E-` 开头的环保款和本来就无铅的 TAF/NBFD/FCD/PCD 系列。

### 无等效牌号的面：**贴合实物的基准玻璃 + Zemax 官方 Offset 玻璃解**

**d 线时绝不能把印刷 nd 覆盖成目录值。** 实测 JPWO2017138250A1 面12（nd 1.99502/νd 29.3）
四家目录都没有等效品，最近的 2.00100/29.13（TAFD55 / S-LAH99 / H-ZLAF91 / J-LASFH16）差 +0.006，
换上去 EFL 从 50.31 跳到 50.72 —— 那是**另一个镜头**。
`--match-tol`（默认 2e-5）就是这道闸：超出就保留印刷值、不写 `glass`，单独列进「无等效牌号」清单。

**但不要就此退化成模型玻璃。** 用户 2026-09 明确要求：**找一颗贴合实物的玻璃当基准，
再用 Zemax 官方的 Offset 玻璃解**把 Nd/Vd 偏移补上 —— 这样既精确还原专利印刷的 nd/vd，
又保住真实玻璃的整条色散曲线（部分色散、热光系数、透过率全都在），比模型玻璃好得多。

基准怎么挑（`lensmath.offset_base()` 自动，写进 `s['glass_offset']`）。
**Offset 能把 nd 的差整块吃掉，吃不掉的是色散曲线的形状** —— 所以基准先贴色散、再看 nd：
- **按 `--vendors` 顺序**：首选厂家有「合理」候选就用它，不管「最近牌号」落在哪家；`--alt-only` 的厂家不做基准；
- **球面元件绝不用模压料**（`M-`/`MP-`/`MC-`/`D-`/`Q-`/`L-`，`best()` 的首选也一样）。
  **非球面按整块元件判**：胶合/单片里只要有一面是非球面，这块就是模压件，
  优先取模压料。nd 挂在前表面而 `*` 号常常打在后表面
  （JP2025052870A 的 L31 = 面23 带 nd + 面24 带 `*`），只看本面会漏掉；
- **窗口内**（`|Δnd|≤0.002` 且 `|Δvd|≤1.0`）：按厂家顺序取第一家，家内「模压料(仅非球面件) → 现行 → nd 最近」；
  只卡 nd 会挑出阿贝数差 30 的火石料（实测面23 一度选到 J-F16：nd 只差 0.00024，νd 差 32.6）；
- **窗口外**：`|Δnd|≤0.03` 内按色散打分（νd 0.2 ≈ dPgF 0.001 ≈ nd 0.02；spec 面上给了专利印的 θgF `pgf` 才算 dPgF 项），
  首选厂家的最优只要 `|Δvd|≤max(1.0, 全局最优+0.5)` 就算合理；
- 含铅老一代照旧排除；**停产但无铅**的（OHARA `S-BSM4` 这类，AGF status=2）允许做基准、只小罚 ——
  老专利用的正是它们。CDGM/HOYA 没有世代前缀可证无铅，它们的停产牌号不放行。

实测 US20100208366A1（TS-E24mm F3.5L II）三面，旧逻辑全挑错：

| 面 | 专利印 | 旧基准 | 新基准 |
|---|---|---|---|
| 7 | 1.61601/58.7 | HOYA BACD4（只在「最近牌号」那家找） | OHARA S-BSM4 1.61272/58.72（停产无铅） |
| 18 | 1.55400/52.2 | HOYA E-FEL1（νd 45.8，Vd offset +6.38） | OHARA S-BAL3 1.57135/52.95 |
| 19 | 1.84175/37.2（球面胶合） | HOYA MP-NBFD10-20（模压料） | OHARA S-LAH60V 1.83400/37.21 |

实测 JP2025052870A（尼康 Z 35/1.2 S）三个非球面元件：

| 面 | 专利印 | 基准（HIKARI 模压料） | Nd offset | Vd offset |
|---|---|---|---|---|
| 23/24 | 1.59294/67.9 | Q-PSKH1S 1.59255/67.8569 | +0.00039 | +0.0431 |
| 25/26 | 1.77503/47.3 | Q-LASFH11S 1.77387/47.2524 | +0.00116 | +0.0476 |
| 32/33 | 1.62372/58.4 | Q-SK15S 1.62291/58.3024 | +0.00081 | +0.0976 |

**offset 不能省**：直接拿这三颗 Q- 的目录值上机，EFL 会从 34.4045 跑到 34.4369（+0.032mm）。

**`.zmx` 里的写法（实测 OpticStudio 2024R2 存出来的，别猜）**：

```
GLAS <基准牌号> 4 0 <基准nd> <基准vd> <基准dPgF> 0 0 0 <Nd offset> <Vd offset>
GLAS Q-PSKH1S 4 0 1.5925500096082019 67.856870609093363 0.0136 0 0 0 0.00039 0.0431
```

字段 2 是**玻璃解代码**：`0`=Fixed、`1`=Model(`___BLANK`)、`2`=Pickup、`3`=Substitute、`4`=Offset
（3 有实证：`Samples\Short course\Optical System Design Using OpticStudio\Advanced_SC_doubleGauss_final.ZMX`
写 `GLAS N-LAK34 3 0 ...`，同目录的起始文件 `sc_dbga1.zmx` 是 0）。
**两个偏移量在最后两个字段，不在 4/5** —— 字段 4/5/6 放的是**基准玻璃**自己的 nd/vd/dPgF。
（这条我猜错过一次：把偏移量写进 4/5，OpticStudio 读出来 offset 全是 0，白跑一轮。）
`make_zmx.py` 见到面上有 `glass_offset` 就自动铺这行，GCAT 也会把基准牌号的厂家算进去；
**自校验也要把 offset 加回去**，否则会拿基准玻璃算 EFL，把 Offset 的意义整个抹掉。

**万不得已用模型玻璃时，dPgF 不能留 0。**
没有等效牌号时，拿**最接近那颗玻璃的 dPgF** 填进去，否则相对部分色散整个丢掉，二级光谱全错。
`lensmath.py` 自动算并写进 `s['dpgf']`：

```
Pg,F = (ng − nF)/(nF − nC)     λ: g=0.4358 F=0.4861 C=0.6563 μm
dPgF = Pg,F − (0.6438 − 0.001682·νd)      ← Zemax 的「正常线」
```

`make_zmx.py` 写成 `GLAS ___BLANK 1 0 <nd> <vd> <dPgF> 0 0 0 0 0`。
**模型玻璃版的每一面都要有 dPgF**，不只是没匹配上的那面。

> ⚠ **AGF 的色散公式远不止 formula 1/2。** HIKARI 目录实测：formula **1** 有 182 支、
> **13（Extended3）175 支**、**12（Extended2）21 支**、**6（Sellmeier3）12 支**。
> 老版 `_n()` 把 13 当 Sellmeier 型算（错的）、12 压根没实现（返回 None → dPgF 写成 0，
> 正犯上面那条红线）。现在 1/2/6/10/11/12/13 都实现了，且**加载时逐支自校验**：
> 拿系数反算 d 线折射率跟 NM 行的 nd 对不上（>2e-4）就把系数作废、不参与 e 线判定与 dPgF，
> 并在开头打印「formula X × N 支未通过」。绝不拿一条错的色散曲线往下算。
> 公式：`13: n²=a0+a1λ²+a2λ⁴+a3λ⁻²+a4λ⁻⁴+a5λ⁻⁶+a6λ⁻⁸+a7λ⁻¹⁰+a8λ⁻¹²`；
> `12: n²=a0+a1λ²+a2λ⁻²+a3λ⁻⁴+a4λ⁻⁶+a5λ⁻⁸+a6λ⁴+a7λ⁶`。

**专利若印了 θgF 列，那是玻璃匹配的独立验证**，一定要拿来对：
实测 JP2025052870A 面16 印 0.5896 / J-KZFH9 算 **0.5895**，面29 印 0.6546 / HOYA FDS18-W 算 **0.6545**，
四位小数对上 —— 这两面的牌号就板上钉钉了。
实测索尼 50/1.4ZA：FCD515 +0.01573（ED 料的异常色散）、FDS18-W +0.04101（重火石）、
面12 借 TAFD55-W 的 +0.00469。

### 其余几条

- **印刷精度以内一律算平局**。νd 只印 1 位小数时，81.605/81.610/81.613 的差别毫无意义。
  另：νd 印 1 位小数时半刻度正好 0.05，目录里 30.05 的牌号会因浮点误差被判出局，
  比较时要给 1e-9 容差。
- **球面件给模压料扣分，非球面件不扣**。模压前缀：CDGM `D-`、HOYA `M-`/`MP-`/`MC-`、
  HIKARI `Q-`、OHARA `L-`。面上要标 `"type": "非球面"`。
- **非球面镜落在模压料上是匹配可信的标志**；反过来，模压非球面镜也往往根本不在目录里
  （厂商封闭料，Δn 就是降不下去）—— 那几片要单独点名。
- **哪几面没有好替代品**，是回话时最该点名的东西。

## 录入自检

`lensmath.py` 自动跑 ΣD 和 EFL。剩下这几项自己数：

- **面数**：胶合面共用一行；N 片非胶合镜 = 2N 个面。数一遍对不对得上专利声称的片数。
  空气隔开的组数能验证「N群M枚」（US20150092100 Ex1：5群7枚，和 SEL55F18Z 规格一致；
  JPWO2017138250 Ex2：12 枚，和 SEL50F14Z 的 9群12枚 对得上；
  WO2019187633 Ex1：5+2+1+2 = **10群13枚**，和 SEL135F18GM 一致）。
- **末行 D = BF**，和规格表核对（50/1.4ZA：近轴 15.521 vs 印刷 15.506）。
- **可变间隔守恒**：各状态下两端固定面之间的间隔总和相等。
  **双浮动对焦群要分别验两组**。
- **对焦解反算的 β** 应等于专利印的 β（24GM −0.17164 vs 印刷 −0.172；
  55ZA −0.03319 vs −0.033；50/1.4ZA −0.14954 vs −0.15；
  135GM −0.2451 vs 印刷 −0.25 —— 印刷值是两位小数的四舍五入标签）。
- **物距 + ΣD 应等于产品标称的 MFD**（24GM 240.6mm vs 0.24m；55ZA 499.8mm vs 0.5m；
  50/1.4ZA 454.4mm vs 0.45m；135GM 704.6mm vs 0.7m）。
- **渐晕解出的 1.0 视场实际半角** 应接近专利印的 ω。
- **断面图上量到的边缘厚度能反过来验证 R**：50/1.4ZA 面1 印的 R=9999.000（近似平面，
  一度怀疑印错），图上量到边缘厚 1.83mm，按 R=9999 算是 1.73mm —— 对上了，印刷值是真的。

对不上时不要硬改数据，先怀疑自己看错行，再怀疑专利印刷。确属印错的，
把原值留在表里、在 `note` 里用 `★` 开头写明疑点。

## 专利表格漏印 / 印错的补救

- **最后一面的 d 栏空缺（BF 漏印）**：两条独立途径互相印证 —— (a) 全長 L 减前面所有 d；
  (b) 近轴合焦解。
- **规格表的 f 和 ω 双双印错**：去翻**条件式表**。条件式给了「R2f/f = 1.292」这类比值，
  `R2f ÷ 比值` 就能独立反算 f；再拿同篇另一个实施例做对照。实测 JP7428179B2 Ex2：
  印刷 f=19.05、ω=30.12°，条件式反算 19.51、近轴 EFL 19.5069，规格表那一行整个不可信。
- **半画角 ω 与像高 Y 矛盾**：以**像差图上标注的 Y′** 为准。
- **像圈不一定是 21.63**：拿像面行的有効径/2 或断面图上像面线半长交叉验证。
- **表里没有传感器盖板**：见「盖板」一节 —— 可换镜产品默认补，别信判据的「别补」。
- **「最至近 xxx mm」**：多半是**自像面起算**的拍摄距离（MFD）。
- **近轴解与近距状态差 1~2%**：正常，如实说明，不要硬凑。

## Zemax .zmx 格式要点

纯 ASCII / latin-1 + CRLF。中文名要转 ASCII。
**拿不准就去用户机器上读 OpticStudio 自带的样例对照**：
`E:\Documents\Zemax\Samples\**\*.zmx`（UTF-16LE，`iconv -f UTF-16LE -t UTF-8`）。
整个 Samples 树有 400+ 个文件，把同一行的取值分布统计一下，字段含义基本能反推出来。

### 头部四处踩过雷

```
VERS 190513 693 1 L000001
```
第 3 位是**序列号**。写 `123456` 会让 OpticStudio 弹
*「This file was created with a cracked license key (serial number 123456)…」* ——
123456 是盗版装机的经典序列号。Zemax 自己发的样例写 `1` / `L000001`。

```
COFN QF "COATING.DAT" "SCATTER_PROFILE.DAT" "ABG_DATA.DAT" "PROFILE.GRD"
COFN COATING.DAT SCATTER_PROFILE.DAT ABG_DATA.DAT PROFILE.GRD
```
**必须给满 4 个数据文件名**。只写一个，OpticStudio 会拿空文件名去开面形目录，
弹 *「Can't open File …\Zemax\PROFILES\!」*。

```
RAIM 0 2 1 1 0 0 0 0 0 1
```
第 2 位 = Ray Aiming（0/1/2 = Off/Paraxial/Real），默认写 **2**。

```
GCAT HOYA20260707 OHARA_260529_CATALOG
```
**写用户机器上真实存在的目录文件名**，不要写 `HOYA OHARA`（那是好几年前的自带版本，
新牌号不在里面，文件打不开）。由 spec 的 `zmx.gcat` 映射得到。

其余照 Zemax 原生写法补齐：`OMMA 1 1`、`HYPR 0`、`POLS 1 0 1 0 0 1 0`、`PUSH 0 0 0 0 0 0`、
`SDMA 0 1 0`、`GSTD 0 100.000×6 0 1 1 0 0 1 1 1 1 1 1`、
`NSCD 100 500 0 1e-6 10 1e-6 0 0 0 0 0 1 1000000 0 2`。
头部顺序：VERS → MODE → NAME → NOTE → PFIL → LANG → UNIT → **FNUM** → ENVD → GFAC → GCAT
→ RAIM → PUSH → SDMA → OMMA → FTYP → ROPD → HYPR → PICB → XFLN/YFLN/FWGN → 渐晕 → WAVM → PWAV。

### 面块结构（顺序照抄，不要自创 token）

```
SURF 26
  TYPE EVENASPH            ← 球面写 STANDARD
  CURV 0.0026068  0 0 0 0
  HIDE 0 0 0 0 0 0 0 0 0 0
  MIRR 2 0
  STOP                     ← 只有光阑面写这一行
  PARM 1 0                 ← r² 项，恒为 0
  PARM 2 <A4>  …  PARM 7 <A14>   PARM 8 <A16>   ← **到 r¹⁶ 为止，A18/A20 放不下**
  DISZ  3.83
  TOLE 13 35.86            ← 位置厚度解
  CONI  0
  GLAS  M-TAFD305 0 0 1.85135 40.1 0 0 0 0 0 0
  DIAM  11.96 0 0 0 1 ""   ← 第 2 位：0=自动、1=固定（只给渐晕定义面写 1）
  MEMA  11.96 0 0 0 1 ""   ← 机械半口径，与 DIAM 同值、第 2 位恒 0
  POPS 0 0 0 0 0 0 0 0 1 1 1 1 0 0 0 0
```

- 模型玻璃：`GLAS ___BLANK 1 0 <nd> <vd> <dPgF> 0 0 0 0 0`。**两个版本都出，dPgF 都要填。**
- **`FNUM <结构1的工作F数> 1`** = Paraxial Working F/#（`0` 是 Image Space F/#，**不许用**，见「孔径」一节）；
  `FTYP 3 0 <场数> <波长数> 0 0 0` 首位 3 = 实际像高场。
- 渐晕：`VDXN` / `VDYN` / `VCXN` / `VCYN` 每行按视场号排，长度补齐到 12。**VCXN 不许全 0。**
- 物面 `DISZ INFINITY`；像面单独一个 SURF，`DISZ 0`。专利的有効径列是**直径**，要除 2。

### 高阶非球面：A18/A20 装不下 Even Asphere，换 Extended Asphere（`XASPHERE`）

**判据（逐面判，不是逐文件）**：该面的 r¹⁸ / r²⁰ 系数只要有一个非零 → `TYPE XASPHERE`；
否则仍写 `EVENASPH`。这与用户自己的 CODE V 宏 **cv2zmx**（github.com/anvcor/cv2zmx，
`^opt_asp`）是同一套策略，两条出口保持一致。`make_zmx.py --asph-type auto|extended|even`
默认 `auto` 就是这条判据。

**面型式子与 Even Asphere 同源**，所以 `CURV` / `CONI` 原样照写，只是多项式搬进 Extra Data：

```
z = c·r² / (1 + √(1 − (1+k)·c²·r²)) + Σᵢ αᵢ · (r/Rn)^(2i)
```

**XDAT 行的排布（实证，不是推断）** —— 用户机器上 5 个不同 OpticStudio 版本存出来的真文件
（`135 1.4 ART DG.zmx`、`FE 16-35mm F2.8 GM II.zmx`、`GF 110mm F5.6 TS Macro.zmx`、
`12mm F1.4 DC.zmx`、`Autosave/649/000.zmx`）逐字一致，且与 cv2zmx 宏写出来的一致：

```
SURF 7
  TYPE XASPHERE
  CURV 0.0111994624258 0 0 0 0 ""
  HIDE 0 0 0 0 0 0 0 0 0 0
  MIRR 2 0
  XDAT 1  1.000000000000E+01 0 0 1.000000000000E+00 0.000000000000E+00 0 ""   ← 项数 N = 10
  XDAT 2  1.000000000000E+00 0 0 …                                            ← 归一化半径 Rn = 1
  XDAT 3  0.000000000000E+00 0 0 …                                            ← ρ² 项，**必须 0**
  XDAT 4  <A4>   XDAT 5 <A6>   XDAT 6 <A8>    XDAT 7 <A10>   XDAT 8  <A12>
  XDAT 9  <A14>  XDAT 10 <A16> XDAT 11 <A18>  XDAT 12 <A20>
  DISZ 7.4823
  CONI -2.0205
  GLAS …
  DIAM …
```

每行尾部那串 `0 0 1.000000000000E+00 0.000000000000E+00 0 ""` 是求解/变量字段，照抄即可；
数值用 `%.12E`（真文件就是 12 位小数的 E 记法）。XDAT 块放在 `PARM` 原来的位置
（`MIRR`/`STOP` 之后、`DISZ` 之前）。

**这个面型的四个坑：**

1. **`XDAT 2`（Norm Radius）必须留 1.0。** 取 1 时 αᵢ 就是专利印的 A4…A20，一比一照抄；
   一旦改成别的值（比如净口径），每个系数都要乘 `Rn^(2i)` —— 漏乘就是一只完全不同的镜头。
2. **`XDAT 3`（ρ² 项）必须留 0。** 它等价于改曲率，非零会直接改掉近轴光焦度，EFL 对不上专利。
   专利的非球面表从 A4 起，本来就没有这一项。
3. **`XDAT 1` 写项数，恒填 10**（真文件全是 10，即 r²~r²⁰）。少填会把高次项截掉，
   等于又回到丢项。自校验要数 XDAT 行数 = **2 + 10 = 12** 行。
4. **系数在 Extra Data Editor 里，不在 Lens Data Editor。** 做变量、做公差、写 MCE 操作数时
   引用的是 EDE 的列（`PRAM` 换成 `EDVA`/`XDAT`），别照搬 Even Asphere 的写法。
   另外 XASPHERE 是迭代求交，追迹比 EVENASPH 慢，只在真需要时才用（所以默认逐面判）。

**CODE V 侧没有这个问题**：`ASP` 原生带到 r²⁰（`A..D`=r⁴~r¹⁰、`E..H`=r¹²~r¹⁸、`J`=r²⁰），
`make_seq.py` 直接精确写出。

**交付前验一遍**：把生成的 `.zmx` 反解析回来，逐面比 `CURV`/`CONI`/9 个系数是不是与专利表
**逐位相同**，并在净口径上对比矢高（应当是 0，不是"小残差"）。

### 对焦组与位置厚度解 —— 默认就要带上

**哪两个 d 在对焦时一增一减且和恒定，夹在中间的那些面就是对焦组**。
位置解就是 `DISZ` 行后紧跟 `TOLE <起始面号> <总厚度>`（总厚度 = 起始面到本面之间全部厚度之和），
对应界面里的 Thickness solve → **Position**, From Surf, Length。
**用了这个解，MCE 里就不要再写该面的 THIC 行**。
有两组对焦群时写两条 TOLE，见「双浮动对焦群」。

### 多重结构

```
TOL TOFF   0   0              0              0   0 0 0 0
MNUM 4 1
LTTL   0   1 "INF" 0 0 0 1 1 1 0 0
…
THIC   0   1 1.00E+10 0 0 0 1 1 1 0 0     ← 物距，无限远写 1e10
…
THIC  10   1 3.00 0 0 0 1 1 1 0 0         ← 第1对焦群前那个可变间隔
THIC  16   1 12.6914 1 0 0 1 1 1 0 0      ← 第2对焦群前那个（双浮动时才有）；值后第一个字段 1 = 变量
…
```
（旧版在 MCE 最后写一行 `CONF 1` —— 错的：`.zmx` 里 `CONF` 是**评价函数操作数**，见「配套评价函数」一节。）

渐晕操作数跟在 THIC 后面（见「逐结构渐晕」）：

```
APER   0   1 2.9 0 0 0 1 1 1 0 0          ← Paraxial Working F/# 下 = 该结构的工作 F 数，逐结构不同
FVCY   1   1 0.4846 0 0 0 1 1 1 0 0
FVCX   1   1 0.0271 0 0 0 1 1 1 0 0
FVDY   1   1 0.1263 0 0 0 1 1 1 0 0
```

定焦默认四个结构 **INF / 0.02x / 0.06x / MFD**；变焦六个 **W∞ / M∞ / T∞ / W 0.06x / M 0.06x / T 0.06x**
（变焦时每个会变的间隔都进 MCE、不写 TOLE，见「变焦镜头」一节）。
**只有对焦组前面那几个间隔进 MCE**：spec 里若还有别的「可变量」（常见的是末面 BF 那一列，
各状态其实恒定），不能当成 key_after 用 `sum − key_before` 去算 ——
那会把 BF 写成对焦间隔的值。`make_zmx.py` 已按基准状态取值处理。

## 已修的坑（回归基准，别再踩）

| 脚本 | 症状 | 修法 |
|---|---|---|
| `lensmath.py` | **给索尼专利选了 CDGM 玻璃**：νd 第 4 位小数的 0.0003 让国产牌号成为唯一「精确命中」，品牌优先带又因「已有精确命中」被跳过 | 厂家优先改成**硬约束**：按 `--vendors` 顺序取第一家有可接受候选的厂商；新增 `--alt-only` |
| `lensmath.py` | d 线时也把印刷 nd 换成目录值；无等效牌号的面被顶掉后 EFL 偏 0.4mm | `--match-tol`（默认 2e-5）以外保留印刷值、不写 glass |
| `lensmath.py` | 模型玻璃没有相对部分色散 | 自动算 dPgF 写进 `s['dpgf']` |
| `lensmath.py` / `make_zmx.py` | 只支持一组对焦群，双浮动对焦的镜头做不了 | 新增 `zmx.focus2`：凸轮曲线拟合求解 + 双 Position 解 + MCE 双行 |
| `lensmath.py` | **双浮动对焦分支的扫描范围只取 `min(xs)~max(xs)`（专利记载的那两态）**，记载范围窄时 0.06x 被误判「超出对焦行程」。JP2017-173409 Ex2 近距态只到 β=−0.025，中招 | 改成按机械行程扫（与单组分支一致），并加 `ok_x()` 保证凸轮映射出的第 2 组间隔也留得住 0.10mm；超出记载范围的解打 ★外推 |
| `lensmath.py` | 专利近距态离产品 MFD 很远时，只能靠手工试 `--betas` 去凑物距 | 新增 `--mfd <撮影距離mm>`：按 `物距 = MFD − ΣD` 二分解出 MFD 态，并打印 1:x 倍率 |
| **`vignet.py`** | **VCX 恒为 0**，Zemax 按全宽 X 光瞳追迹，光阑后各面自动口径被撑大 0.7mm、离轴上光瞳被错误遮挡 | 新增 3D 斜光线 `trace3()`，在光瞳中心高度上横向扫描解出 VCX |
| `vignet.py` | 渐晕定义面只钉住单个面，同一胶合件的相邻面仍被放大 | 定义面自动扩展到整个玻璃块 |
| `vignet.py` | 逐面最大半径把「被挡光线在挡它那个面上的越界高度」也统计了进去，报告自相矛盾 | 只统计 `blk is None` 的光线 |
| `vignet.py` | 主光线二分把「追失」当成 +∞，把搜索赶进死区，中等视场角整片解不出（半角卡在 11.5°） | 先粗扫找变号区间再二分 |
| **`vignet.py`** | **渐晕只解了基准结构**，7 个结构共用一套；1:1 结构的 VDY 该是 −0.34 却写成 ∞ 的 +0.13，Layout 三条子午光线被切掉两条 | 逐结构求解（支持有限共轭物距、入瞳随结构重算）→ `zmx.vignetting_cfg`；`make_zmx.py` 铺 APER/FVCY/FVCX/FVDY 行 |
| **`vignet.py`** | 有限共轭时物高取正 → 解的是像高为负那个视场点，近距结构 VDY 整套反号 | 有限共轭解完把 VDY 翻号（VCY/VCX 镜像对称不变） |
| `vignet.py` | 光瞳端点靠 600 点网格扫 + 四舍五入，撑出去一点点；Py=±1 正好被口径切掉 | 改成二分求精确端点 + `--margin` 两端内缩 1% 入瞳半径 |
| `vignet.py` | X 向没被挡住时也减了 margin，轴上视场都写出 VCX=0.01 的假底 | 只有真扫到遮挡才减余量 |
| **`figmeas.py`** | **列窗只取顶点到顶点**，强弯月片整圈边缘在窗外，面1 读成 33.5mm（真值 38.8） | 列窗按 `z + sag(R, r_max)` 展开 |
| `figmeas.py` | 固定 0.6mm 磨边余量对小口径件太狠，切出比实际光束还小的口径，把该面误判成渐晕面 | 改成 `clamp(0.02·r, 0.25, 0.80)`，`--edge` 仍可强制 |
| `figmeas.py` | 相邻两片轮廓相接时连通域合并，读数相同却不报警 | 相邻块读数差 <0.05mm 时打 ★ 告警 |
| `clearance.py` | `_bracket` 返回 `(None, None)` 后 `lo=None` 又被当参数传进下一次调用 → TypeError 崩溃 | 每次 `_bracket` 后立即判 None 并返回 |
| `clearance.py` | 口径用子午近似，与 vignet 的 3D 结果不一致 | spec 里有 `zmx.semi_3d` 时直接采用 |
| `covercheck.py` | 末面 D 是变量时不肯写盖板 | 各状态恒定时自动落成定值 |
| `covercheck.py` | 球差判据给出「别补」的假阴性 | `--force-add`，并在结论里写明盲区 |
| `make_zmx.py` | 第三个可变量（末面 BF）被当成 key_after 写成 `sum − D11` | 回落到 `emb['variable']` 按基准状态取值 |
| `make_zmx.py` | `GCAT HOYA OHARA` 指向用户机器上过时的自带目录，牌号不存在 | 由 `zmx.gcat` 写真实目录文件名 |
| `layout_check.py` | 标定用像面线倒推（循环论证），偏 1.4% | 改用 `figmeas.py` 的顶点最小二乘 |
| **口径** | **只查了渐晕光束，没查轴上满光瞳**：面21/22/23 把轴上锥切掉 1.0~1.3% 半径，等效 F 数 1.23 → 1.247 | `vignet.py` 新增 `axial_3d`（不加渐晕、不受口径阻挡的轴上需求）+ 逐面体检；`apcap.py` 拿它当硬底线（`--axm`） |
| **`make_seq.py`** | CODE V 的视场顺序与 Zemax 相反（轴上在第 1 行），照抄会把最大视场的渐晕安到轴上 | `YRI` 与 VUY/VLY/VUX/VLX、`ZOO … F<i>` 一起倒序 |
| `make_seq.py` | 照抄 CODE V 导出的双层引号 `TITLE '"INF"'` / `TIT Z1 ""INF""`，CODE V 自己读不回来，四个结构名全变成 `' '` | 写入改单层引号 `TITLE 'INF'` / `TIT Z1 "INF"` |
| **`make_seq.py`** | **照抄 CODE V 导出时「OAL 解 + `ZOO THI` 同一面都写」的写法**，而 `.seq` 是顺序执行的命令流，后面那行把解覆盖成定值 → 「求解不起作用」 | 被解那一面不再写 `ZOO THI` / `ZOO THC`。**教训：CODE V 的导出是当前值转储，不等于合法输入** |
| **`lensmath.py`** | **AGF 色散公式只实现了 1/2，13 还实现错了（当成 Sellmeier 型）、12 没实现** → HIKARI 的 ne 全是错的、dPgF 返回 None 写成 0 | 补全 1/2/6/10/11/12/13，并在**加载时逐支自校验**（反算 d 线 nd 对不上就作废系数并告警） |
| `lensmath.py` | **同一家目录里挑到停产老牌号**：HIKARI 的 E-/J- 是同 nd 的新旧两代，老款 νd 常常更贴印刷值，按 Δ 排序必挑 E- | `CURRENT` + `_gen()`：同厂家内部现行牌号（`^[JQ]-`）优先 |
| `lensmath.py` | 无等效牌号只会退化成模型玻璃，丢掉真实色散曲线 | 自动挑「现行 + 同厂家 + nd/νd 都近 + 非球面元件取模压料」的基准，写 `glass_offset`（Offset 解） |
| `lensmath.py` | Offset 基准只卡 nd 不卡 νd，挑出阿贝数差 32 的火石料（面23 → J-F16） | 加 `|Δvd|≤1.0`；非球面按**整块元件**判（`lens` 字段），不只看本面 |
| **`lensmath.py`** | **Offset 基准三连错**（TS-E24 II）：只在「最近牌号」那家找（面7 BACD4 而非 OHARA S-BSM4）；窗口外直接拿 nd 最近（面18 E-FEL1，Vd offset +6.38）；球面胶合件用模压料（面19 MP-NBFD10-20，+60 罚分被 nd 项淹没） | 新 `offset_base()`：按厂家顺序、球面件模压料直接出局（`best(mold_ok=)` 同样）、窗口外色散优先；停产无铅牌号可做基准 |
| **`vignet.py`** | **有限共轭解物高时从 hi=Y 起盲目 ×1.6 外推**，物高一大主光线追失就把 hi 推上天，最大视场整片解不出 → `vignetting_cfg` 退成全 0（满光瞳），Zemax 把面9~12 的自动口径撑到 31.7（真实光束 27.7） | 先用 p=0.05Y 探线性放大率给出 p0，再在 [0, 1.6·p0] 内二分 |
| `vignet.py` | 主光线自己被挡时直接 `append([0,0,0,0])` —— 那等于满光瞳，是最坏的兜底 | 扫全入瞳取最长连续可行区间，用中点当搜索种子，VDY 仍相对主光线 |
| **`make_zmx.py`** | **Offset 玻璃解的偏移量写在字段 4/5**（猜的），OpticStudio 读出来 offset 全是 0 | 实测格式：字段 4/5/6 是**基准玻璃**的 nd/vd/dPgF，两个偏移量在**最后两个字段** |
| `make_zmx.py` | 自校验拿 GLAS 的字段4 当折射率，Offset 面用的是基准玻璃 → EFL 算成 34.4369（真值 34.4045） | code=4 时把最后第 2 个字段的 Nd offset 加回去 |
| **口径** | **按元件给一个口径**，强弯月片的深弯面被推到半球边上出锋利刃口（面2 r/|R|=0.98） | 改用 `aptrace.py` **逐面**量 |
| **口径** | 口径全固定后没人再查相邻面干涉，面31/32 在 r≈18.95 处穿插、空气间隙为负 | 新增 `apcap.py`，排在 vignet 之后、make_zmx 之前 |
| **`make_zmx.py`** | **非球面一律写 EVENASPH，A18/A20 被悄悄丢掉**。JP2023-183894A 面7 的 A18·r¹⁸ 在净口径处就有 2.1mm，丢了轴上 TA-RMS 从 0.0028 崩到 0.94mm；退而求其次"重拟合进 r¹⁶"残差 24nm 仍被用户打回 | 逐面判断，有 r¹⁸/r²⁰ 就写 **Extended Asphere `TYPE XASPHERE` + XDAT**（格式实证自 5 个真文件与 cv2zmx 宏），零残差；`--asph-type` 可强制 |
| `lensmath.py` / `vignet.py` / `clearance.py` / `covercheck.py` / `apcap.py` / `aptrace.py` | 非球面式子只算到 **A16**，追迹、盖板判据、口径、渐晕全部建立在一张**错的面**上 | 各处系数表补到 `A18`/`A20`；`sag()` 加 `y²<1e6` 护栏（r²⁰ 在追迹发散时会 OverflowError） |
| **`lensmath.py`** | **单组对焦的 key_after 就是 BF（最后一面到像面）时解不出任何倍率**：光阑+后组整体前移、D12 减 BF 增（US20100208366A1 TS-E24 II），求解器把像距钉在 ∞ 的 BF 上，0.02x/0.06x/MFD 全报「超出对焦行程」 | key_after 是最后一面的间隔时，像距目标 = BF0 + (key_before_∞ − key_before)；修后 MFD 0.21m 反解 0.334x（官方 0.34x） |
| `lensmath.py` | **单对焦组分支根本没有 `--mfd`**（只有双浮动分支有），按产品标称 MFD 反解一态用不了 | 单组分支补上同样的二分反解，输出 `1:x` 倍率 |
| **`vignet.py`** | **主光线求根取"从最负端数过来第一个变号"，撞上伪根**：大孔径强像差系统 h_stop(ye) 不单调，外层按像高二分视场角的 bracket 随之塌掉 —— 实测 12.98/8.65 两个视场都被钉在 8.69°（真值 14.9°/10.1°） | 扫全区间收集所有变号段，取 **\|ye\| 最小**的那个（真主光线按定义过近轴入瞳中心） |
| `figmeas.py` / `aptrace.py` / `layout_check.py` | 裁切/旋转/画叠加图调 `convert`，**Windows 上 `convert.exe` 是 FAT→NTFS 转换器**，同名撞车 | 改用 Pillow：`figmeas.crop_rotate()` 等价 `-crop/-rotate`，`layout_check.im_draw()` 实现 `-draw` 的 line/rectangle/text 子集 |
| 口径 | **相接的空气透镜**（两面弧在边缘正好碰上）会让 `aptrace.py` 顺着邻片轮廓一路跑过头，口径读大 1~2mm，解出来的渐晕偏松 | 先 `apcap.py --trim 0` 收口到干涉极限，**再**跑 `vignet.py`；`--trim` 的按光束收紧仍放在最后（顺序见下） |
| **`make_zmx.py`** | **链式三段浮动（`key_last`）根本进不了 `make_zmx.py`**：`kb, ka = fc['key_before'], fc['key_after']` 硬取键，链式 spec 没有 `key_after` → 直接 KeyError，`.zmx` 写出个 0 字节文件（实测 JP2021-148808A 実施例1 = 适马 105 微距，G2 与开口絞り各自移动） | `fc.get('key_after')` + 新增 `kl = fc.get('key_last')` 分支：该面 DISZ = `sum − kb − kb2`（随后被位置解 `TOLE` 覆盖）。`make_seq.py` 本来就支持，两条出口现在一致 |
| **口径** | **`aptrace.py` 只有 `--clip`（截底边）、没有截顶边**。上下半平面**都有**标注时（上：群括号+引出线；下：CL 括号+focus 箭头）两侧都会被污染，单跑一侧必错 | **两侧各跑一遍 `--side lower` / `--side upper`，逐面取较小者**（污染只会往外加、不会往内减，与 figmeas 取小的逻辑同源）。实测该篇两侧大多差 <0.3mm，只有面9/10 下半被 CL1 括号顶到 19.50（真值 17.35/17.10） |
| **`make_seq.py`** | **双浮动对焦群只写了一条 `THI OAL` 位置解**：第二组的 key_after（如 d22）既没有解、也不进 `ZOO THI`，四个结构里被钉死在 ∞ 态的值上，像面跟着跑掉（zmx 侧本来就是两条 `TOLE`，不受影响） | 对 `focus` 与 `focus2` **各写一条 OAL**，`solved` 从标量改成列表 |
| **`make_zmx.py`** | **孔径写 Image Space F/#（`FNUM v 0`）**：按各结构自己的 ∞ 共轭 EFL 定入瞳，浮动对焦近距 EFL 变短 → 光阑被缩，RF100 1.00x WFNO 9.15（实效 5.7） | `FNUM <v> 1` = Paraxial Working F/# + 逐结构 `APER`（`vignet.aperture_cfg`：专利近距 F 数优先，否则物理光阑固定）；自校验由各结构 APER 反推光阑近轴半径，与孔径模型逐结构比对 |
| **`make_seq.py`** | **把 ∞ 的 F 数原样铺满 `ZOO FNO`**。CODE V 的 FNO 是所用共轭下的工作 F 数，近距结构会把入瞳**放大**去凑（JP2021-148808A 1:1 结构 EPD 35.7 → 146.7） | `FNO` + `ZOO FNO` 写与 zmx `APER` 同一组逐结构工作 F 数 |
| `seq2zmx.py` | `FNO` 写成 `FNUM v 0`、`ZOO FNO` 丢掉不转（当时误以为铺 APER 会「二次缩小光瞳」） | 两边定义相同：`FNUM v 1` + `ZOO FNO` 逐结构原样铺 `APER` |
| **`vignet.py`** | **近距结构只覆盖了 key_before，key_after 回落到 ∞ 态** → 镜头变长、像面跑掉（RF100 MFD 结构总长 212.0，真值 162.37），近距渐晕全解在错的系统上 | `cfg_dmap()` 补齐 key_after（= 守恒和 − key_before）与链式 key_last |
| `vignet.py` | 近距入瞳按 `rEP=(1/2F)/|u_A|` 逐结构算 = 像方空间 F/# 的定义，内对焦时光阑被缩 | `aperture_cfg()` 给逐结构入瞳（与 zmx APER 同一模型），光阑面本身不再参与挡光 |
| **`lensmath.py`** | **`solve_obj` 的求根括号从 `1.001·|f_∞|` 起扫**，高倍率微距近距 EFL 变短（100.8→36.0）、物距 92.3 < f_∞ → 真根被跳过，MFD 态 d0 解成 nan | 括号起点取 `min(|该结构 EFL|, |f_∞|)`（双浮动与单组两处） |
| `lensmath.py` | 双浮动分支只把 `sts[-1]` 收进 configs，专利记载的中间态（RF100 的 0.5 倍）被丢 | `sts[1:]` 全收 |
| **渐晕** | 脚本自检 Py/Px±1 全 OK，OpticStudio（RAIM Real）里 INF~0.25x 视场1~4 仍被面1/2/3 切 —— 近轴入瞳瞄准 vs 真实光阑瞄准的光瞳像差；超广角 RF16 的 VCY 差到 0.25 | `vignet.py` 光瞳改成**光阑参考坐标**（逐视场二分 Py=±1 的入瞳高度）；`zapi_vigfit.ps1`（Set Vignetting 起步 + 取整后收到 ±1 全过）+ `vigfit_merge.py` 写回；交付第八道卡 |
| `vignet.py` | 实光线瞄准缩放的括号收缩 `while hi > rEP: hi=(hi+rEP)/2` 在 rEP 尾数为奇时浮点卡死（>2 万次追迹） | 改成 40 次有界循环（2026-09-25 整段删掉：缩放本身是错的，见下一行） |
| **`vignet.py`** | **把 Real 瞄准的光阑半径当成近轴半径**，入瞳反缩 ×0.975：`axial_3d` 普遍低估 0.2~1.9mm，TS-E24 面14~22 在 OpticStudio 切轴上光束；只按 nd 追迹（.zmx 主波长是 e 线） | R = 主波长轴上实光线瞄近轴入瞳边缘时的光阑高度；主波长追迹、全波长轴上包络（见「Real 瞄准的光阑半径」） |
| **`vignet.py`** | 光阑参考坐标的 Py 边界只扫 1.6×rEP，扫不到**静默退回入瞳坐标**：TS-E24 54° 视场 VCY 0.21（OpticStudio 0.73），面1 挡光完全没看见 | 扫描范围逐级放宽到 8×rEP；卡光面统计也改按光阑坐标的 ±1 范围扫 |
| `vignet.py` | VCX 固定入瞳 y、用 sqrt(r²−y²) 估光阑 x，斜光线在光阑上的 y 会漂 → VCX 偏小，回归 6 格 Px±1 被挡 | 二维 Newton 瞄准；门槛取 1e-7·R（RF800 求交噪声 ~1e-6mm，绝对门槛收不住会被当成挡光，VCX 假到 0.55） |
| `vignet.py` | `trace(apert=False)` 仍按 1.05×口径开求交窗口：口径已切进光束时轴上底线量不出来（RF35 MFD g 线面12 需 16.994，窗口 16.985），迭代静默退回主波长入瞳 | 轴上包络用 `wide=True`（1.5×口径+1）；迭代失败回退到上一个好点 |
| `vignet.py` | 光阑参考坐标的边界搜索追不出光线时**不看方向**就线性外推，RF16 有 24 处外推到反方向，轴上视场写出假渐晕、7 个视场报 ★被挡 | 只许朝目标方向外推；`ye_find` 按目标在主光线哪一侧决定先扫哪边 |
| `vignet.py` | `fno_patent` 没写 INF 键时，比最小记载 \|β\| 还小的结构（含 ∞）按收缩比外推，∞ 的 F 数被改成 3.79；光阑按 `cfgs[0]` 定而不是按 ∞ 结构；名义 F 数判定排在逐点丢弃之后永远不触发；`cfg_dmap` 丢字符串数值 | ∞ 锚点自动补；光阑按 ∞ 结构定；名义判定先做；键对不上结构名时告警；数值字符串照收 |
| **`make_zmx.py`** | `wfno_cfg` 读 `zmx.aperture` 缓存：改了结构名直接 UnboundLocalError；vignet 之后改 `wfno_override` / `fno_patent` 不生效 | 每次现算（纯近轴毫秒级），缓存只拿来比对，过期就告警「要重跑 vignet」 |
| `make_zmx.py` | 孔径自校验的近轴追迹漏了衍射面 `2·C2·y` 项，DOE 镜头（RF600/800 F11）报假的「光阑半径不一致 21%」 | 抽成 `cfg_paraxial()`，与 EFL 自校验同一套（含 BINARY_2） |
| `seq2zmx.py` | 只有头部 `FNO` 没有 `ZOO FNO` 时不铺 APER，近距结构没法做 sin/tan 换算；头部是 `EPD` 的 .seq 直接 KeyError | 没有 ZOO FNO 也逐结构铺；`EPD`/`ZOO EPD` → `ENPD` + APER |
| **`lensmath.py`** | **给 2023 年的佳能镜头配了含铅玻璃**（OHARA PBM2Y / PBH21 / BPH5）。只看 AGF 的 Obsolete 位挡不住 —— `-Y` 后缀的含铅款仍标 Preferred | `load()` 读 NM 行 status 位；`CURRENT` 加 `'OHARA': ^(S-|L-)`；`best(eco=True)` 把 `status==2` 或 `_gen!=0` 的牌号**完全排除**，空池自动回退并告警；老专利用 `--allow-legacy` |
| **`make_zmx.py` / `seq2zmx.py`** | MCE 最后写一行 `CONF 1` 当「当前结构」—— 但 `.zmx` 里 `CONF` 是**评价函数操作数**，有评价函数时读出来多一个 CONF（2931 → 2932），没有时凭空生成一个只含 CONF 的评价函数 | 删掉那一行（OpticStudio 自己存的文件只在评价函数段里有 CONF） |
| **`make_zmx.py`** | 只会出 ∞/对焦结构：`zx['focus']` 硬取键，变焦 spec（没有 focus）直接 KeyError；位置解 TOLE 的长度又进不了 MCE，变焦各位置守恒和不同时写不出来 | 变焦分支：不写 TOLE，每个会变的间隔逐结构进 MCE THIC；focus 改 `.get` |
| `vignet.py` | `cfg_dmap` 在 focus 有 `key_last` 却没 `sum` 时 `float(fc['sum'])` KeyError（`setdefault` 的参数会先求值） | 先判 `'sum' in fc` |
| `vignet.py` | 孔径模型只按**一个** ∞ 结构定光阑 —— 变焦镜头 W/M/T 光阑近轴半径各不相同（8.37/11.00/12.22），共用一个会把 M/T 的 F 数算错 | `aperture_cfg` 按结构的 `zoom` 键分组，每组按 `positions[].fno` 各定光阑 |
| `covercheck.py` | 末面 BF 是随状态变化的变量时直接「请手工改 variable 表」退出 —— 变焦镜头的 BF 就是变的 | 每个状态、以及 lensmath 已写好的每个结构都减同一个空气换算长 |
| `apcap.py` / `clearance.py` | 相邻面干涉只按基准态（广角 ∞）的间隔查，变焦到望远端 / 对焦到近距时间隔小得多（D5 42.6 → 1.24） | 可变间隔取专利各态与各结构的最小值 |
| `make_seq.py` | `_si()` 面号计数器是模块级状态，只对部分面调用时非整数面号（STO/CG1）会编错 | 每个面都过一遍并在循环前清零 |
| **`covercheck.py`** | 末面间隔是**由守恒和算出来的**（链式 key_last / key_after）时只减了 variable 表、没减 `focus.sum` —— 下游 cfg_dmap / make_zmx 用 sum 把旧 BF 算回来，**所有结构离焦 −1.99mm** 且自校验看不出（对抗审查复现，Z24 变体） | 同时减 `focus.sum`（链式连 focus2.sum）；写完用 `cfg_dmap` 逐结构重建末面间隔，核对「正好减了 eq」再写 ✓ |
| **`covercheck.py`** | 「BF 各状态恒定」只看 variable 表：整組繰り出し且专利只印 ∞（US20210263286A1 的 D12）被当成恒定 BF 落成定值、从结构里删掉 → make_zmx KeyError；旧版不崩但 MCE 里的 D12 没减、离焦 2.65mm | 恒定性连结构值一起判，**对焦间隔永远不算恒定**；走变量分支逐状态逐结构减 |
| **`make_seq.py`** | 链式三段（key_last）不写 OAL（1102c1d 重构时丢的）；对焦间隔设成变量后 CODE V 里优化，守恒和不保持、全长漂移 | key_last 也写 `THI S<va> OAL S<vb>..<va+1>`（Z24：`S22 OAL S14..23 45.6393` = zmx 的 TOLE 14） |
| `make_seq.py` | `--no-oal` 时第二对焦群的 key_after 不进 ZOO THI（RF100 的 D29 一直是 ∞ 值，近距结构全长 162→188） | 补上 focus2 key_after 行 |
| `apcap.py` / `clearance.py` | 「全行程最小间隔」只读结构里存着的键，key_after / key_last（由 sum 算）漏掉 —— RF800 D16 真最小 11.43 却按 32.21 查 | 结构值走 `vignet.cfg_dmap` 补齐 |
| **`make_zmx.py` / `make_seq.py`** | **focus2 整个嵌在 focus 的区间里**（US5315441A：focus D2/D20，focus2 D11/D17）时，外层位置解长度只加了定值厚度，漏掉 focus2 的守恒和（TOLE 2 少 5.3）；make_seq 另有 `_si()` 计数器被 `and` 短路跳过变量面，D11 后的 STO 编成 11，OAL S11..18 漏了光阑后 7.75 | `make_zmx.nested_focus_sum()`（两边共用，部分重叠直接报错）；make_seq 先整体编号再求和 |
| **`make_zmx.py` / `make_seq.py` / `lensmath.py`** | **光阑是 spec 里插入的独立 `"STO"` 行**（专利没给光阑编号，US3663095 Ex2：R19=R20=∞ 间隙里插光阑）时，其后真实面号比专利标签大 1；`var_before` 按标签写 29，MCE 的 `THIC 29` 动到 L13 厚度而不是后焦（refocus NaN）；make_seq 的面号按标签计数，`ZOO THI/THC` 标到 S29，手改 var_before=30 后 `ZOO THC S30` 又成 100 | 面号一律按顺序数（不看 i 标签）；`make_zmx.focus_resolved()` 由 key_before / key_after / key_last 反查真实面号，make_zmx / make_seq / lensmath / refocus_merge 共用，spec 里写的数不同就提示并以 key 为准（lensmath --write 回写） |
| `zapi_vigfit.ps1` | Set Vignetting 给轴上视场 ~1% 假渐晕（VDX 也非零），PWFN≠APER（US5315441A INF 1.4337 vs 1.41） | Set Vignetting 后轴上视场归零，真被挡再由 ±1 循环收 |
| `lensmath.py` | 变焦 `include_near` 且一个位置有多个近距态时，全部叫「… MFD」重名（fno_patent / wfno_override 按名字查会串）；`near_d0_printed` 印到每个近距态上；t 步进累加浮点把正好 0.10 的间隔判出界 | 只有最后一个近距态叫 MFD、其余用专利状态名；整数步进 + 二分到 0.10 |

## 出口三（反向）：CODE V `.seq` → Zemax `.zmx`（`seq2zmx.py`）

前两条出口都是「专利 → 文件」。还有一种来活方式：**用户自己在 CODE V 里做的设计**（`A2628.seq` 这种），
要拿进 Zemax 看 MTF / 做公差。这条路不经过 `spec.json`，直接读 `.seq` 写 `.zmx`。

```bash
python3 scripts/seq2zmx.py A2628.seq -o A2628.zmx \
    [--gcat "CDGM=CDGM-ZEMAX202609,HOYA=HOYA20260707"] [--glassdir DIR] \
    [--reverse-fields] [--raim 0|1|2] [--no-clap]
```

> ⚠ **不要让用户用 CODE V 自带的「导出 Zemax」。** 实测 A2628：9 个面的玻璃全退成
> `GLAS ___BLANK 1 0 1.5 0`（nd=1.5 / **vd=0**），5 个结构的物距和对焦间隔**全写成同一个值**
> （对焦整个丢掉），渐晕的 **VDY 还整列反了号**。那是个废文件，只能重做。

对照表见 `references/codev-seq.md`（那份是 zmx→seq，反过来读即可）。反向特有的五条：

- **渐晕要反算，符号别弄反**：`VCY=(VUY+VLY)/2`、**`VDY=(VLY−VUY)/2`**、`VCX=VUX(=VLX)`、`VDX=0`。
  物理上：CODE V 的 VUY 是**上光瞳被切掉的比例**，切得多 ⇒ 剩下的光瞳中心偏下 ⇒ **VDY 为负**。
  实测 A2628 最大视场 VUY 0.7623 / VLY 0.1612 → VCY 0.4617 / **VDY −0.3006**。
- **`FNO` → `FNUM <v> 1`（Paraxial Working F/#），`ZOO FNO` → 逐结构 `APER` 原样搬。**
  CODE V 的 FNO 与 Zemax 的 Paraxial Working F/# 是**同一个量**（所用共轭下的近轴工作 F 数），
  CODE V 在每个位置算出的入瞳 Zemax 会原样复现。（旧写法 `FNUM v 0` + 丢掉 ZOO FNO 是错的：
  那是 Image Space F/#，按 ∞ 共轭定义。）顺带：A2628 手填的 2.94/3.0/3.1/3.45 是按 2.9·(1+|β|) 估的，
  没算光瞳放大率，CODE V 据此在 Z5 把入瞳缩到 9.68（设计意图 10.0）—— 那是文件本身的值，转换照抄，要改在 CODE V 里改。
- **`CIR` 是挡光的实口径**（不是 Zemax 那个只用来画图的 semi-diameter）→ 写
  `DIAM <v> 1 0 0 1 ""` + `CLAP 0 <v> 0`；`.seq` 里没写 CIR 的面留自动（`DIAM 0 0 0 0 1 ""`）。
- **玻璃名反查**：`DQK3L_CDGM` → 拆掉厂家后缀，按「去掉所有非字母数字」和目录牌号比对 → `D-QK3L`；
  `MTAFD315_HOYA` → `M-TAFD315`。**查不到就报错退出**，不许默默退化成模型玻璃。
  `GCAT` 写用户机器上真实存在的目录文件名（`--gcat`，或从 `--glassdir` 里的文件名自动取）。
- **视场/波长顺序默认原样保留**（CODE V 轴上在前、波长降序、`PWAV` = `REF`），这样两个文件逐项对得上；
  要 Zemax 的习惯（最大视场在前）加 `--reverse-fields`，那时四行渐晕和 `FVCY/FVDY/FVCX` 的**视场号会一起倒**。

**不转的东西**（脚本会逐条打印出来，回话要说）：`CCY`/`THC` 变量标记（那是优化变量不是处方）、
`PIK` 拾取解（数值已经是当前值，但改上游不会跟随）、`CMP`/`DSX`/`DSY`/`BTX`/`BTY` 公差与补偿器。
`H`(r¹⁸)/`J`(r²⁰) 非零时脚本**自动改写成 Extended Asphere（`TYPE XASPHERE`）**，系数进 Extra Data（见「高阶非球面」一节），不再需要手工改。

**交付前的自校验**（`.seq` 没给 f，没法跟专利对，所以这条更重要）：反解析自己写出来的 `.zmx`，
逐结构做近轴追迹，**近轴像面应当落在像面上**。实测 A2628 五个结构偏 +5/+11/+15/+18/+14 μm ——
量级就是球差引起的最佳焦点位移，说明曲率、厚度、玻璃、对焦间隔全对。
偏出零点几毫米就是抄错了，回去查。

## 脚本一览

| 脚本 | 作用 |
|---|---|
| `find_tables.py` | 横线密度给页打分；**`--locate "TABLE 1"` 一条命令从标题算到裁图参数**（含分栏、内容带、过高自动切段） |
| `crop_sheet.py` | 把多页多条带拼成宽1500/高≤2000的图 |
| `lensmath.py` | d/e 线判定 + 玻璃匹配（**厂家优先硬约束** / **同厂家内现行牌号优先** / `--alt-only` / `--match-tol` / **Offset 解基准与偏移** / dPgF，色散公式 1·2·6·10·11·12·13 + 加载自校验）+ ΣD/EFL 校验 + 对焦位置解（**支持双浮动对焦群与链式三段**，按机械行程扫描，`--mfd` / `zmx.mfd` 按产品标称 MFD 反解一态）；**变焦 `zoom_configs()`：W/M/T 各 ∞ + 各 \|β\| 结构，写全所有可变间隔** |
| `covercheck.py` | 盖板判定与补回；`--force-add` 强制补（有正面证据时）；**末面 BF 随变焦变化时每个状态与结构各减空气换算长** |
| **`aptrace.py`** | **断面图：逐面沿各自面型曲线扫墨迹 → 每个面自己的净口径（首选）**；`--clip` 分区截底边、`--thr` 灰度阈值、`--dpi 600` 必须 |
| `figmeas.py` | 断面图逐**元件**量口径（顶点最小二乘标定 + 连通域）；小幅图上会串位，留作对照 |
| **`apcap.py`** | **固定口径的相邻面干涉体检与收口**（空气边缘间隙 / 玻璃边缘厚度，含非球面 sag）＋**按实际光束收紧 `--trim`**＋重建 `fix_semi_surfaces`；口径全固定时**必跑**，且要排在 vignet 之后；**可变间隔按全行程最小值查干涉** |
| **`vignet.py`** | **孔径模型 `aperture_cfg()`：逐结构近轴工作 F 数（专利近距 F 数优先 / 物理光阑固定）→ `zmx.aperture`**；`cfg_dmap()` 补齐 key_after/key_last；**轴上满光瞳需求体检（写 `zmx.axial_3d`）**；**逐结构**（含有限共轭）3D 斜光线追迹 → VDY/VCY/**VCX** → `vignetting_cfg`；渐晕定义面（整片扩展）+ 逐面余量报告（取全结构最大光束）+ 实际半角（验 ω）+ 写 `semi_3d`；`--margin` / `--first-only` / `--fit-ellipse` |
| `clearance.py` | 边缘厚度/间隙/薄厚比体检；`--compare-aim`；`--solve` 反解渐晕；优先采用 `semi_3d` |
| `layout_check.py` | 叠加图（交付第三道卡）；`--pxmm`/`--x0` 手动标定；`--grid N` 毫米刻度线 |
| `make_zmx.py` | spec → **目录版 .zmx（默认只出这一个，`--modelglass` 另出模型玻璃版）**，**自带配套评价函数（Contrast s+t 80lp/mm GQ3×6 逐结构）+ 对焦间隔 MCE 变量**（`--no-merit` / `--mf-freq`）；**变焦时每个可变间隔逐结构进 MCE**；含全部约定与自校验（**Offset 解的偏移会加回去再算 EFL**；自校验会报每个非球面的面型与 XDAT 行数）；**`glass_offset` → `GLAS <基准> 4 …`**；**有 A18/A20 的面自动写成 Extended Asphere `XASPHERE`+XDAT**（`--asph-type auto\|extended\|even`）；**孔径 `FNUM <v> 1` + 逐结构 APER**（自校验反推各结构光阑半径）；MCE 铺 THIC + **APER/FVCY/FVCX/FVDY** |
| **`make_seq.py`** | **spec → CODE V 序列文件 `.seq`**（另一条出口，省掉 Zemax→CODE V 的往返）；波长/视场（**倒序**）/渐晕（**要换算**）/口径/非球面（**A..J 到 r²⁰，精确**）/位置解/多重结构全套对应；**对焦间隔 `ZOO THC 0`（变量，`--no-vars` 关）**；变焦时每个可变间隔一行 `ZOO THI`、不写 OAL；`--glass catalog\|exact`、`--no-oal` |
| **`seq2zmx.py`** | **反方向：CODE V `.seq` → Zemax `.zmx`**（用户自己在 CODE V 里做的设计要拿进 Zemax 时用；不经过 spec.json）；玻璃名反查目录牌号、渐晕反算、CIR→DIAM+CLAP、多重结构；`--reverse-fields` / `--raim` / `--gcat` |
| **`zapi_vigfit.ps1`** | **本机 OpticStudio（ZOS-API 无界面）当判官**：报孔径类型、逐结构 PWFN/WFNO/EPD/PMAG/TOTR；每个结构先 OpticStudio 自己的 Set Vignetting（`-NoSetVig` 关掉），再按 4 位小数向内取整、逐视场追 Py/Px=±1 收到全过，`-Out` 写 JSON；`-CheckOnly` 只验不改；每进一个结构先按快照复位（没有 MCE 行的视场是全局量，否则会漏到后面的结构） |
| **`zapi_refocus.ps1`** | **定焦重新对焦**：逐结构对 MCE 里的对焦间隔做一维极大化（轴上 (MTFT+MTFS)/2，多色，FFT，`-Freq 50`），再用 OpticStudio 的 FFT Through Focus MTF 读回峰位验收；`-Out` 写 JSON。PowerShell 变量不分大小写：`$t`/`$T`、`$out`/`$Out` 都撞过 |
| **`refocus_merge.py`** | 把 `zapi_refocus.ps1` 的 JSON 按结构名写回 `zmx.configs` 的 focus key_before（key_after 由位置解跟随），然后重出 zmx/seq |
| **`vigfit_merge.py`** | 把 `zapi_vigfit.ps1` 的 JSON 写回 `zmx.vignetting_cfg`（打印逐项变化），然后重出 zmx/seq |
| `build_workbook.py` | spec → Excel 工作簿 |
| `glasslib.py` / `hikari_xlsx_to_csv.py` | 旧的 nd 速查器 / HIKARI 目录转 CSV |
| `which_example.py` + `p2p_index.json` | **开工第一步**：查 PhotonsToPhotos Optical Bench 索引，「这篇专利哪个実施例是实物」一条命令出答案（缓存 1280 条，`--refresh` 重抓） |

追迹与拟合全是纯标准库（自带二分法求根、MGS 最小二乘、2D/3D 实光线追迹）。
外部依赖：`poppler-utils`（渲染断面图）、**`Pillow`**（裁切/旋转/画叠加图，2026-09 起取代 ImageMagick）、
`openpyxl`（Excel）、**`pypdf`**（抽表格数值，见 §2）。

## 出口二：CODE V 序列文件（`make_seq.py`）

用户同时用 CODE V。以前的做法是「Zemax 建好 → 导入 CODE V → 再导出 .seq」，白跑一趟往返。

```bash
python3 scripts/make_seq.py spec.final.json -o Z3512.seq \
       [--glass catalog|exact] [--no-oal] [--title INF]
```

生成结果与 CODE V 2026 自己导出的 `.seq` **逐行结构一致**（拿用户的 `Z3512.seq` 对过）。
完整格式、Zemax↔CODE V 对照表、排版细节见 `references/codev-seq.md`。**动它之前先读那份。**

三条最容易错的：

- **视场顺序与 Zemax 相反**：CODE V 第 1 行是**轴上**、逐行增大、第 6 行才是最大视场
  （Zemax 是由大到小）。用户明确要求。`YRI` 与四行渐晕、以及 `ZOO … F<i>` 全部要跟着倒过来 ——
  只倒 YRI 不倒渐晕，等于把最大视场的渐晕安到轴上，是最隐蔽的一种错。
- **渐晕要换算，不是照抄**：`VUY = VCY − VDY`、`VLY = VCY + VDY`、`VUX = VLX = VCX`
  （实证 Zemax 最大视场 −0.1670 / 0.4315 → CODE V 0.5985 / 0.2645）。
- **波长要按降序重排**，`REF` 是主波长在重排后的序号，`WTW` 跟着一起排。
- **孔径：`FNO <结构1>` + `ZOO FNO <逐结构工作 F 数>`**，与 zmx 的 `APER` 同一组值。CODE V 的 FNO 是
  **所用共轭下**的近轴工作 F 数，不是 EFL/EPD；铺满同一个 ∞ 值会让近距入瞳被放大。
- **CODE V 没有 Offset 玻璃解**：那些面会退化成基准目录玻璃、偏移量丢掉
  （实测 EFL 34.4045 → 34.4369）。要 EFL 对得上就 `--glass exact` 走模型玻璃。
  脚本默认 `catalog`（＝复刻 CODE V 自己导入的结果）并把丢掉的偏移量逐面打印出来。

`UID S<n> "<guid>"` 那一大段是纯标识，不写也行，CODE V 打开时会自己补。

**往返验证（回归基准）**：把脚本生成的 `.seq` 在 CODE V 2026 里打开再导出，规范化后比对
（忽略 UID / RDM;LEN / 浮点尾巴 / 续行位置）—— **语义零差异**，CODE V 只加了 UID 那一段。
以后改 `make_seq.py` 都该这么验一次。

**结构名的引号：写入用单层，别照抄 CODE V 的导出格式。**
CODE V 导出时写 `TITLE '"INF"'` / `TIT Z1 ""INF""`（双层引号），但它**自己读不回来** ——
实测过一遍 CODE V，四个结构名全变成 `' '`。所以要写 `TITLE 'INF'` / `TIT Z1 "INF"`。
名字丢了不影响光学，但在 4 个变焦位置上做优化时分不清哪个是哪个，很碍事。

### 不要试图直接生成 `.len`

用户问过能不能直接出 CODE V 的 `.len`。**不要做**：那是**版本号绑定的专有二进制**
（实测 Z3512.len 91,365 字节，头部 `]\x00\x00\x00\\\x00\x00\x00…`，
里面是定长记录 + 小端双精度数组 + 80 字节定长的结构名 + `THI THI THI THI THC THC THC THC`
这样的操作数令牌表 + 36 个 UUID），文件头写着 `LENS VERSION: 92`，换个版本就可能变。
从零构造它性价比极低且极易生成废文件。
**`.seq` 才是正路**：它是纯文本的命令流，CODE V 打开即执行，往返验证过语义零差异；
`.len` 让 CODE V 自己另存就行。真有 `.seq` 表达不了的设置，也应该写成一段
**CODE V 宏命令**追加在末尾（`.seq` 本来就是命令序列，能在命令窗口敲的都能写进去），
而不是去碰二进制。

### 对焦组：文件只负责铺好起点，位置靠优化定

用户（CODE V 侧）的习惯是**用评价函数优化**出对焦组位置，不依赖软件的 solve。
所以 `make_seq.py` 的任务只是把文件铺好、让他直接开优化，不必去复刻 Zemax 那套位置解语义：

- 各可变间隔在 `ZOO THI S<n>` 里逐结构给出起始值；**对焦间隔默认 `ZOO THC S<n> 0 …`（变量）**，
  其余 `100 …`（冻结、逐结构独立）—— 与 .zmx 的 MCE 变量是同一组（`make_zmx.focus_vars`），`--no-vars` 全冻结；
- 默认仍写一行 `THI S<va> OAL S<vb>..<va+1> <len>`：它编码的是「前群 A + 光阑与像面都固定 ⇒
  三段间隔之和恒定」这条**物理约束**，留着省事，也不妨碍把 d18/d22 设成变量；
- ⚠ **带 OAL 解的那一面绝不能再写 `ZOO THI S<va>`。** `.seq` 是按顺序执行的命令流，
  `ZOO THI S26 …` 排在 `THI S26 OAL …` 后面，会把解直接覆盖成一组定值 —— 表现就是
  「求解不起作用」，用户实测打回过。**CODE V 自己导出时两行都写**（它只是在转储当前值），
  但那份导出**不是一份合法的输入**，别照抄。这条与 zmx 侧同源：用了位置解，MCE 里就不要再写该面的 THIC 行。
  `make_seq.py` 现在自动跳过被解那一面的 `ZOO THI` / `ZOO THC`；`--no-aal` 时才把它写回来。
- 想让三个间隔全都自由参与优化，用 **`--no-oal`** 把这行去掉；
- CODE V 允许同一面**既有 OAL 解、又有 `ZOO THI` 逐结构值**（它自己导出时也这么写），不冲突。

> 原理性限制照旧（与 zmx 侧同源）：一个像面共轭方程解不出两个未知量。链式三段浮动只能钉住其中一个，
> 另一个要么按凸轮曲线给值、要么交给优化 —— 后者正是 CODE V 侧的做法。

## 玻璃目录

**首选用户机器上的**（见前文「玻璃目录」一节）。skill 自带的 `assets/glass/` 只作兜底：
OHARA / HOYA / CDGM 用 `.AGF`，HIKARI 用三列 CSV。
脚本从外部目录跑时用 `PATENT_GLASS_DIR` 环境变量指过去。

```bash
export PATENT_GLASS_DIR=/tmp/gc
python3 scripts/hikari_xlsx_to_csv.py HIKARI_ALL_Catalog_Data.xlsx -o assets/glass/HIKARI.csv
```

**新增厂家不需要改代码** —— 把 `<厂家名大写>.AGF` 或 `.csv` 放进去，`vendors` 里写同名即可。
**只有 `.AGF` 带色散公式系数**，CSV 厂家算不出 ne 和 dPgF，所以 e 线判定用不上 HIKARI。