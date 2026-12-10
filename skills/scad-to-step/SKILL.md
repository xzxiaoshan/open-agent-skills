---
name: scad-to-step
description: 把 OpenSCAD 模型（.scad）转成精确的 STEP 文件：用真正的平面、圆柱面、圆锥面重建零件，再和 OpenSCAD 自己渲染的网格逐点比对证明一致。当用户要把 .scad「转成 STEP」「导出 STEP」「生成 step 文件」，或要 OpenSCAD 零件的可编辑 CAD 版本、给下游 CAD/CAM 用时使用；哪怕只说「转个 step」、没提文件后缀也要用。
compatibility: 需要能运行本地命令的环境、OpenSCAD、FreeCAD（其自带的 Python 须能导入 numpy 和 Pillow），以及 PATH 上任意一个 Python 3.9 或更高用于查找工具。已在 Windows 11 + OpenSCAD 2026.11 + FreeCAD 26.3 上验证；macOS 和 Linux 未测试。工具不在常见位置时用环境变量 OPENSCAD_EXE、FREECAD_BIN、FREECAD_PYTHON 指定。
metadata:
  version: 1.1.0
---

# SCAD 转 STEP

把 OpenSCAD 的 `.scad` 模型转成真正的 CAD 实体（STEP，AP214，单位 mm）。OpenSCAD 导不出 STEP，
把网格包进 STEP 得到的是一堆三角小面；这里是在 FreeCAD 里用真实的平面、圆柱面、圆锥面把零件重建一遍，
再拿 OpenSCAD 自己渲染的网格当裁判，逐点证明重建结果是对的。一条命令完成验证和出图。
自带示例实测：`bracket`（L 形支架）→ 52 个面，与 OpenSCAD 细网格最大偏差 6.6e-5 mm；
`cover`（端盖，含肾形凹槽与 epsilon 技巧）→ 94 个面，与 OpenSCAD 细网格最大偏差 2.0e-5 mm。
这两个示例一次完整转换 3～5 分钟；分辨率变量多、零件复杂时可达七八分钟。

## 使用场景

遇到下列任一情况就使用本技能：

- 用户给出一个或多个 `.scad` 文件，要「转成 step」「导出 step」「生成 step 文件」。
- 用户要 OpenSCAD 零件的「CAD 文件」「可编辑的模型」「给 SolidWorks / Fusion / 工厂用的文件」。
- 用户用 FreeCAD 自带的 OpenSCAD 导入失败，或导入后孔是多边形、侧面全是三角面，想要干净的实体。
- 用户之前用本技能出过 STEP，改了 `.scad` 的参数或模型，要重新出图。
- 用户问某个 `.scad` 能不能转、转出来是什么样。

## 前置条件

需要三样东西：

1. **OpenSCAD**（实测 2026.11-RC1）。
2. **FreeCAD**（实测 26.3）。脚本用它的 Python 运行，这个 Python 要能导入 numpy 和 Pillow
   （Windows 版 FreeCAD 自带）；Windows 上系统自带的 Python 加载不了 FreeCAD。
3. **PATH 上任意一个 Python 3.9 或更高**，只用来查出上一步的那个 Python。没有它时，把环境变量
   `FREECAD_PYTHON` 设为 FreeCAD 的 `python.exe`：启动器就不再需要别的 Python，也可以直接用那个解释器运行 `scripts/s2s.py`。

技能目录指 `SKILL.md` 所在的目录，下文记为 `$S`，所有脚本都在它的 `scripts/` 子目录里。
每台机器上工具的安装位置不同，不要假设路径：脚本在运行时查找。

Shell 变量不跨命令保留，所以下面每段命令都重复了 `$S` 的赋值，整段照抄即可。
`scripts/s2s` 是启动器，它先找一个 Python 去查出 FreeCAD 的 Python，再用后者运行内核：

```bash
S="<技能目录>"                       # SKILL.md 所在的目录
bash "$S/scripts/s2s" env            # 列出找到的工具
```

没有 bash 时（例如 PowerShell）直接调用入口，用 `find_freecad.py` 查出的解释器：

```powershell
$S = "<技能目录>"; $PY = python "$S/scripts/find_freecad.py" --python    # 找不到时退出码为 2
& $PY -B -I -X utf8 "$S/scripts/s2s.py" env
```

`python` 换成本机其他的 Python 3 也可以（Linux 和 macOS 上通常是 `python3`）。三个参数的含义：
`-B` 不写字节码，技能文件夹保持原样；`-I` 是隔离模式，不加载用户的 site-packages；`-X utf8` 让输出固定为 UTF-8。

### 检查运行环境

在一台新机器上第一次使用时先运行预检。它查找 OpenSCAD 和 FreeCAD，用 FreeCAD 的 Python 运行 `env`，
确认两个工具和依赖都可用，并打印临时目录的位置：

```bash
S="<技能目录>"; python "$S/scripts/find_freecad.py" --check
```

输出如下（路径已换成占位符；版本号取自在 Windows 11 + OpenSCAD 2026.11-RC1 + FreeCAD 26.3 上验证时的输出）：

```text
OpenSCAD   <OpenSCAD 安装目录>/openscad.com (OpenSCAD version 2026.11-RC1)
scratch    <临时目录>/scad-to-step
FreeCAD    <FreeCAD 安装目录>/bin/python.exe (module directory <FreeCAD 安装目录>/bin)
           FreeCAD 26.3.0, Python 3.13.18, numpy 2.5.3, Pillow 12.3.0, 64 bit
```

预检的退出码：`0` 环境可用，`2` 找不到 OpenSCAD 或 FreeCAD、或 FreeCAD 的 Python 里缺 Pillow（输出里有原因），
`1` 其他失败。

每个命令的退出码：`0` 成功，`1` 失败（最后一行 `ERROR …`、`TALLY FAIL …` 或 `VERDICT FAIL …` 说明原因），
`2` 缺少工具或依赖；命令行参数写错时也是 `2`，并同时打印用法。
`-v`（打印完整的 traceback）写在命令前后都可以。

脚本在运行时按「环境变量 → `PATH` → 注册表与常见安装目录」查找工具。找得不准或没找到时，用环境变量指定：

| 环境变量 | 指定什么 |
|---|---|
| `OPENSCAD_EXE` | OpenSCAD 命令行程序（Windows 上是 `openscad.com`，其他平台是 `openscad`） |
| `FREECAD_PYTHON` | 能导入 FreeCAD 的 Python 解释器（Windows 安装版是 `<FreeCAD 安装目录>/bin/python.exe`） |
| `FREECAD_BIN` | 含 FreeCAD 模块（`FreeCAD.pyd`、`FreeCAD.so` 或 `FreeCAD.dylib`）的目录 |

单独查询路径可用 `python "$S/scripts/find_freecad.py" --python` 或 `--openscad`。
macOS 和 Linux 上的查找逻辑是按公开的目录约定写的，尚未实测；在这两个平台上 `--check` 没通过时，
直接设置上述环境变量。

## 操作步骤

### 第 0 步：看一眼 .scad

通读要转的 `.scad`，找到最外层那行 `difference()` / `union()`，把它的每个操作数记成一行
（加料还是切除、Z 范围、截面轮廓、倒角怎么做的）。清单的写法和要盯住的三件事
（分辨率变量、epsilon 常量、倒角的作法）见 `references/writing-a-model.md` 第 1 节。
用户一次给多个文件时，每个文件各走一遍下面的步骤。

### 第 1 步：建模型文件夹

```bash
S="<技能目录>"; W="<工作目录>"                 # 工作目录：任意可写的文件夹
bash "$S/scripts/s2s" new "$W/<名字>" "<用户的 .scad>"
```

`new` 把 `.scad` **复制**进模型文件夹（原文件只被读取，不会被改），并写入四个文件：
`source.scad`（副本）、`model.json`（名字和原文件的 sha256）、`dump_append.scad` 和 `model.py`（两个待填的模板）。
模型文件夹必须不存在或为空，否则拒绝，不会覆盖任何东西。

`<名字>` 默认取 .scad 的文件名，其中非 ASCII 的字符被替换成 `-`；替换后什么都不剩时叫 `part`
（此时会有一条警告）。中文名时用 `--name` 另起英文名；交付时的文件名可以是中文。

每个模型的工作文件（STEP、参照网格、渲染图、报告）放在系统临时目录下的
`scad-to-step/<名字>-<编号>/` 里，编号由模型文件夹的路径算出。不往用户的文件夹里写任何中间文件。

### 第 2 步：看 OpenSCAD 把它渲染成什么样

```bash
S="<技能目录>"; W="<工作目录>"
bash "$S/scripts/s2s" meshes "$W/<名字>"
```

输出里 `HEIGHT z=… N vertices` 的每一行都是一个特征的起点或终点，`genus` 是通孔数
（下面是自带示例 `bracket` 的输出）：

```text
MESH own: 1864 triangles, 48 segments per circle, volume 10310.614474 mm3, genus 3
MESH hi: 26730 triangles, 720 segments per circle, volume 10310.074972 mm3, genus 3
HEIGHT z=0.000000     163 vertices
HEIGHT z=0.600000     127 vertices
HEIGHT z=3.650000      48 vertices
HEIGHT z=5.400000     127 vertices
HEIGHT z=5.500000      48 vertices
HEIGHT z=6.000000     215 vertices
HEIGHT z=8.200000      48 vertices
HEIGHT z=9.000000      48 vertices
HEIGHT and 27 more heights from 1.100000 to 5.600000 with at most 4 vertices each: a mesh sampling a tilted or curved surface
OpenSCAD puts vertices only where the cross-section changes: these heights are where the part's features start and end
```

拿这张表核对第 0 步的清单：每个特征的起止高度都在表里，表里每一行都归得回某个特征。
模板默认 `FN_VARIABLES = ["$fn"]`、`OWN_SEGMENTS = 96`。.scad 另有分辨率变量（如 `$SMOOTH`）或 `$fn` 不是 96 时，
先按实际值改进 `model.py`，**再跑一次 `meshes`**：细网格只提高列出来的变量，漏列的会停在 .scad 自己的值上，
而之后的检查正是拿细网格当裁判；漏列时 `meshes` 会打印 `WARNING the .scad sets a resolution from …`。

### 第 3 步：让 OpenSCAD 打印所有数值

在 `dump_append.scad` 里为 `model.py` 要用到的每个参数和派生值各写一行 `echo`
（直接改掉模板里那三行示例）：

```openscad
echo(str("P thickness ", _s2s_sp(thickness)));          // P：.scad 的参数
echo(str("D chamfer ", _s2s_sp(chamfer())));           // D：派生值，调用 .scad 自己的函数
echo(str("D corner_0 ", _s2s_vx(corners()[0])));       // 向量用 _s2s_vx
```

```bash
S="<技能目录>"; W="<工作目录>"
bash "$S/scripts/s2s" dump "$W/<名字>"
```

`VALUE 名字 数值` 一行一个。OpenSCAD 直接 `echo` 只给 6 位有效数字，`_s2s_sp` 把一个数拆成
4 段打印，还原后是完整的双精度。

### 第 4 步：写 model.py

按 `references/writing-a-model.md` 写 `model.py` 里的三个函数：
`crosscheck()`（照抄 .scad 的派生公式）、`additive()`（零件由什么组成）、`subtractive()`（切掉什么）。
内核的积木只有四种——`ft.Prism`（棱柱、倒角棱柱、圆凸台）、`ft.Cylinder`（孔）、`ft.Cone`（圆台）、
`ft.Pocket`（口部倒角的凹槽）——外加沉孔和孔口倒角两个便捷函数。下面是 `scripts/examples/bracket/model.py`
里 `additive()` 和 `subtractive()` 的节选（省略了方凹槽的轮廓函数和自定义的横向孔 `SideBore`）：

```python
def additive(values):
    thick = values["thickness"]
    plate = ft.Prism(lambda inset: plate_outline(values, inset), 0.0, thick,
                     chamfer_bottom=values["chamfer"], chamfer_top=values["chamfer"], label="plate")
    boss = ft.Prism(lambda inset: ol.circle((values["boss_x"], values["boss_y"]), values["boss_dia"] / 2 - inset),
                    thick, thick + values["boss_height"], chamfer_top=values["boss_chamfer_eff"], label="boss")
    return [plate, boss]

def subtractive(values):
    thick, pad = values["thickness"], ft.OVERSHOOT
    bore = (values["hole_x"], values["hole_y"])
    tools = [ft.Cylinder(bore, values["hole_dia"] / 2, 0.0, thick, pad, pad, label="bore")]
    tools += ft.mouth_chamfer(bore, values["hole_dia"] / 2, values["hole_chamfer"], thick)
    tools += ft.countersunk_hole((values["csk_x"], values["csk_y"]), values["csk_bore"] / 2,
                                 values["csk_dia"] / 2, values["csk_k"], thick, thick)
    ...
    return tools
```

照着 `scripts/examples/` 里最接近的一个改：`bracket`（通用：L 形板、圆凸台、孔与沉孔、方凹槽、自定义横向孔）
或 `cover`（复杂：斜向长圆凸台、肾形凹槽、180° 对称副本、两个分辨率变量、epsilon 技巧的申报）。
一个加料特征要"站在"另一个上面（凸台在板上），只让它们接触，不要重叠；切除特征之间也不重叠。

写完之后先对一次体积（几秒钟），再去跑要好几分钟的 `all`。`volumes` 让 OpenSCAD 重新渲染参照网格，列出每个特征的
体积和总量，并按第 5 步体积检查的同一条限值与各网格相比；不需要 FreeCAD：

```bash
S="<技能目录>"; W="<工作目录>"
bash "$S/scripts/s2s" volumes "$W/<名字>"
```

```text
VOLUME + plate                          10988.502872 mm3
VOLUME + boss                              448.275950 mm3
VOLUME - bore                              199.098434 mm3
...
TOTAL   the features add up to 10310.072563 mm3
MESH    own  OpenSCAD 10310.614474 mm3, difference +0.541911 mm3 (reported only: a coarse mesh's chords move a volume by themselves)
MESH    hi   OpenSCAD 10310.074972 mm3, difference +0.002409 mm3 (limit 0.178022)
TALLY   PASS
```

末行 `TALLY PASS`（退出码 0）才做第 5 步；`TALLY FAIL` 时退出码为 1，上面有 `HINT` 行，按它和「故障排查」里 `TALLY FAIL` 那一行处理。

### 第 5 步：构建、导出并验证

```bash
S="<技能目录>"; W="<工作目录>"
bash "$S/scripts/s2s" all "$W/<名字>" > "$W/<名字>.log" 2>&1; tail -n 20 "$W/<名字>.log"
```

`all` 依次完成：取数值、构建、写 STEP、渲染参照网格、七项检查、渲染图。几十个面的零件约 3～5 分钟，
所以这条命令的超时要设得够长；不要同时运行多个 `all` / `selftest`。
（PowerShell 里把输出重定向后，用 `Get-Content "<日志>" -Tail 20` 看结尾。）
以最后一行为准：`VERDICT PASS` 才往下走；`VERDICT FAIL: …` 时上面有 `HINT` 行，
按[故障排查](#故障排查)处理。各项通过的输出长这样（自带示例 `bracket`，路径已换成占位符）：

```text
STEP bracket: one solid, 52 faces, 115 edges, genus 3, volume 10310.072563 mm3
SURFACES {'Cone': 13, 'Cylinder': 9, 'Plane': 30}
CURVES   {'Circle': 31, 'Line': 84}
HEIGHTS of the STEP's edges: [0.0, 0.6, 3.65, 4.7, 5.2, 5.4, 5.5, 5.6, 6.0, 8.2, 9.0]
SIZE     from ('0.0000', '0.0000', '0.0000') to ('60.0000', '40.0000', '9.0000') mm, largest tolerance 1.0e-04
LEVELS own     928 vertices on 35 heights, farthest 4.366e-03 mm (limit 1.57e-02), beyond 0
LEVELS hi    13360 vertices on 371 heights, farthest 1.942e-05 mm (limit 1.20e-04), beyond 0
HEIGHTS  STEP 11, OpenSCAD 35; only in STEP []; only in OpenSCAD []; OpenSCAD vertices sampling sloped surfaces of the STEP at 24 heights, 1.1000 to 4.6846 (a height counts as the same within 0.0000 mm)
GENUS    STEP 3, OpenSCAD 3
VOLUME hi   OpenSCAD 10310.074972, STEP 10310.072563, difference +0.002409 mm3 (limit 0.178022)
SURFACE hi    40811 points on the STEP, farthest 6.608e-05 mm from OpenSCAD's mesh (limit 7.00e-05), beyond 0
POINTS own    2792 points of OpenSCAD's mesh, farthest 1.332e-02 mm from the STEP (limit 1.57e-02), beyond 0
POINTS hi    40000 points of OpenSCAD's mesh, farthest 5.923e-05 mm from the STEP (limit 7.00e-05), beyond 0
DEPTH MAPS  worst silhouette difference 0.0007 % of the pixels (limit 0.0222 %), worst depth gap 1.76e-04 mm away from edges (limit 2.83e-03), at least 17.1 % of each picture checked (limit 8 %); pictures in <临时目录>/scad-to-step/bracket-<编号>/render
VERDICT PASS
```

| 行 | 证明什么 | 看哪个数 |
|---|---|---|
| `STEP`、`SURFACES`、`CURVES`、`SIZE` | 一个实体，规模多大，由哪几种面和边组成 | 面数应是几十到一百多；上千说明出了网格而不是实体 |
| `LEVELS` | OpenSCAD 的每个顶点都落在按它的高度算出的截面轮廓上 | `farthest` ≤ `limit`，`beyond 0` |
| `HEIGHTS` | 两边的特征起止高度一致（倾斜面的采样点另列） | 两个列表都是 `[]` |
| `GENUS` | 通孔数一致 | 两个数相同 |
| `VOLUME` | 体积对得上 | `difference` ≤ `limit` |
| `SURFACE`、`POINTS` | STEP 上没有 OpenSCAD 没有的东西，反过来也没有 | `farthest` ≤ `limit`，`beyond 0` |
| `DEPTH MAPS` | 整体外形一致，顺带出了渲染图 | 都在 `limit` 以内 |

`own` 是 .scad 默认分辨率（`$fn`）的渲染，`hi` 是细网格渲染（默认 1440 段，有 `minkowski()` 时可设 720）。
`own` 的限值宽，因为它的多边形本来就粗；**`hi`（或 `tiny`）那一行才是真正的裁判**。
默认分辨率那份网格（`own`）每次渲染的三角形数、顶点数会略有出入，所以 `own` 行和 `POINTS own` 行的个数可能相差几个；
其余数字每次相同。

### 第 6 步：看渲染图

用 Read 工具看三张图，确认外形和读 .scad 时的预期一致。图在 `DEPTH MAPS` 那一行末尾印出的目录里
（`…/scad-to-step/<名字>-<编号>/render/`）：`step_tilt_top.png`（看凹槽、沉孔）、`step_iso.png`（看整体）、
`step_bottom.png`（看背面）。
数值检查管不到"读反了图纸"这类问题：比如把凸台画在了另一头，两边照样对得上。图是给人看的最后一道。

### 第 7 步：交付

```bash
S="<技能目录>"; W="<工作目录>"
bash "$S/scripts/s2s" deliver "$W/<名字>" "<用户的文件夹>"
```

它把 STEP 复制过去并读回检查，然后打印 `DELIVERED …`。下面这些情况它都会拒绝，并说明原因：

| 情况 | 输出里的文字 | 处理 |
|---|---|---|
| 目标文件已存在 | `… already exists and is left alone` | **不要覆盖。** 问用户，或用 `--as "<另一个文件名>.step"` |
| .scad 在转换期间被改过（用户常在编辑器里改参数） | `… is not what was converted (its sha256 differs …)` | 对新版本重跑 `all`，再交付 |
| 已有 CAD 窗口打开着同名文件（只在 Windows 上检查） | `a CAD program has a file called … open` | 用 `--as` 另起名字 |
| 这份 STEP 没有通过验证：没验证过、验证失败、验证之后又被重新构建 | `the STEP for … is not delivered, it …` | 先让 `all` 以 `VERDICT PASS` 结束 |
| `--as` 给的名字不是纯文件名，或者不以 `.step` / `.stp` 结尾 | `… is not a plain file name`、`… does not end in .step` | 只给文件名本身，例如 `--as "零件.step"` |

STEP 文件名默认是 `<名字>.step`；要中文名用 `--as "零件.step"`（文件名可以是中文，STEP 内部的产品名保持 ASCII）。
交付前 `ls` 一下用户的文件夹，确认没有同名的文件，也别动用户自己导出的 STL、3MF。

### 第 8 步：向用户汇报

一次说清这几项，数字都在 `all` 的输出里：

1. 交付的文件（路径）和它的规模：`SIZE` 一行的外形尺寸，`STEP` 一行的面数；曲面的孔壁是真正的圆柱面。
2. 验证结果一句：`SURFACE`、`POINTS` 的 `hi`（或 `tiny`）行里离限值最远的那个数，即与 OpenSCAD 细网格的最大偏差。
3. STEP 与 OpenSCAD 预览不同的地方（如有）：.scad 用了 0.01 mm 的 epsilon 技巧时，STEP 里是设计意图的 45° 倒角。
4. 读 .scad 时发现的问题（如有），不擅自改 .scad，由用户决定。
5. 提醒：STEP 是当前默认参数的快照，之后改参数不会跟着变，需要时再转一次。

## 示例

### 示例 1：常规零件（`bracket`，L 形支架）

`scripts/examples/bracket/source.scad`：圆角 L 形板（`offset(r) polygon`）、`minkowski()` 双圆锥上下倒角、
圆凸台、带孔口倒角的通孔、沉孔、方凹槽、自定义横向通孔 `SideBore`。在一台新机器上第一次使用时，
可以用这个自带示例跑一遍，确认工具链正常：

```bash
S="<技能目录>"
bash "$S/scripts/s2s" all "$S/scripts/examples/bracket"
```

约 3 分钟后最后一行是 `VERDICT PASS`，输出就是第 5 步那一段。52 个面（30 平面、9 圆柱、13 圆锥）、
115 条边（84 直线、31 圆）、60 × 40 × 9 mm、体积 10310.072563 mm³、亏格 3，
与 OpenSCAD 720 段细网格的最大偏差 6.6e-5 mm（限 7.0e-5 mm）。横向孔让 OpenSCAD 多出 24 个高度，
那是它的多边形在采样一个倾斜的圆柱面，不是漏了特征。

### 示例 2：.scad 里带 epsilon 技巧（`cover`，端盖）

`scripts/examples/cover/source.scad`：圆角矩形板、斜向长圆凸台（`hull()` 薄板倒角比意图晚 0.01 mm 开始）、
两个 M8 孔、两个 M4 未截断沉孔、中间长圆凹槽、两个 180° 对称的肾形凹槽（四圆凸包减腰身圆，腰身处也晚 0.01 mm，
并带两个折角）。`model.py` 里申报了 `TINY_OVERRIDES`、`ARTEFACT_MM`、`ARTEFACT_MM3`：

```bash
S="<技能目录>"
bash "$S/scripts/s2s" all "$S/scripts/examples/cover"
```

输出如下（开头 `STEP` 到 `SIZE` 的五行格式同第 5 步，这里略去；路径已换成占位符）：

```text
LEVELS own    4257 vertices on 17 heights, farthest 1.000e-02 mm (limit 2.19e-02), beyond 0
LEVELS hi    46928 vertices on 41 heights, farthest 1.000e-02 mm (limit 1.11e-02), beyond 0
LEVELS tiny  46821 vertices on 39 heights, farthest 1.000e-05 mm (limit 8.65e-05), beyond 0
HEIGHTS  STEP 11, OpenSCAD 17; only in STEP []; only in OpenSCAD []; OpenSCAD vertices sampling sloped surfaces of the STEP at 3 heights, 6.6732 to 6.9225 (a height counts as the same within 0.0110 mm)
GENUS    STEP 4, OpenSCAD 4
VOLUME hi   OpenSCAD 19470.288755, STEP 19469.986895, difference +0.301860 mm3 (limit 0.623809)
VOLUME tiny OpenSCAD 19469.986606, STEP 19469.986895, difference -0.000289 mm3 (limit 0.123809)
SURFACE tiny  55507 points on the STEP, farthest 2.046e-05 mm from OpenSCAD's mesh (limit 3.65e-05), beyond 0
POINTS own   12783 points of OpenSCAD's mesh, farthest 7.071e-03 mm from the STEP (limit 2.19e-02), beyond 0
POINTS hi    40000 points of OpenSCAD's mesh, farthest 7.071e-03 mm from the STEP (limit 1.10e-02), beyond 0
POINTS tiny  40000 points of OpenSCAD's mesh, farthest 1.819e-05 mm from the STEP (limit 3.65e-05), beyond 0
DEPTH MAPS  worst silhouette difference 0.0005 % of the pixels (limit 0.0206 %), worst depth gap 6.53e-05 mm away from edges (limit 1.91e-03), at least 21.5 % of each picture checked (limit 8 %); pictures in <临时目录>/scad-to-step/cover-<编号>/render
VERDICT PASS
```

94 个面（46 平面、22 圆柱、26 圆锥）、216 条边（142 直线、70 圆、4 抛物线）、64 × 44 × 9 mm。
`own`、`hi` 的 `LEVELS` 恰好是 1.000e-02 mm、`POINTS` 恰好是 7.071e-03 mm（0.01 / √2）、体积差 0.30 mm³，
就是那两处晚开始的倒角；`tiny` 行说明 STEP 与"没有 epsilon 的 OpenSCAD"一致到 2.0e-5 mm。
向用户汇报时要讲明这一点（第 8 步的第 3 项）。

只确认两个自带示例能否按记录的数字重现（不渲染网格），用自测，十几秒，以末行 `SELFTEST-OK 2 examples` 为准：

```bash
S="<技能目录>"
bash "$S/scripts/s2s" selftest --quick
```

### 示例 3：不适用——`hull()` 遇到了凹角

自带一个反例 `scripts/counterexamples/hull_notch/`：与 `bracket` 只差一处，板体的上下倒角改用最常见的
`hull()` 薄板写法。L 形板有凹角，`hull()` 取凸包会把凹角在整个板高上填平，所以 OpenSCAD 渲染的并不是"倒了角的板"：

```bash
S="<技能目录>"
bash "$S/scripts/s2s" all "$S/scripts/counterexamples/hull_notch"
```

```text
LEVELS hi    10833 vertices on 371 heights, farthest 5.298e-09 mm (limit 1.20e-04), beyond 0
VOLUME hi   OpenSCAD 11642.432579, STEP 10310.072563, difference +1332.360017 mm3 (limit 0.178022)
SURFACE hi    40811 points on the STEP, farthest 2.815e+00 mm from OpenSCAD's mesh (limit 7.00e-05), beyond 2384, farthest at (30.0000, 22.0000, 3.1846)
POINTS hi    32507 points of OpenSCAD's mesh, farthest 8.368e+00 mm from the STEP (limit 7.00e-05), beyond 120, farthest at (37.7678, 32.9037, 6.0000)
DEPTH MAPS  worst silhouette difference 6.9706 % of the pixels (limit 0.0222 %), worst depth gap 5.93e+00 mm away from edges (limit 2.83e-03), at least 17.1 % of each picture checked (limit 8 %); pictures in <临时目录>/scad-to-step/hull_notch-<编号>/render
VERDICT FAIL: volume, surface, points, depth maps
```

（节选。）截面、高度、亏格三项全部通过——凸包的顶点仍是原轮廓的顶点，所以逐层轮廓检查看不出问题；
发现问题是另外四项，行尾的 `farthest at (…)` 直接指到了凹角的两面内壁上。
按[不适用时怎么办](#不适用时怎么办)的第一行处理：不交付，告诉用户，由用户定。

## 判断是否适用

全部满足才适用：

1. 零件是**沿 Z 轴的 2.5D 形体**：每个高度的截面由直线和圆弧组成，截面随高度线性变化
   （直壁、45° 倒角、沉孔、拔模）。
2. 面只有**平面、圆柱面、圆锥面**；边只有直线、圆和圆锥曲线。
3. 特征是**棱柱、圆凸台、通孔、沉孔、口部 45° 倒角的凹槽**，或是能用几行代码描述的自定义特征。
4. 加料特征之间、切除特征之间**不重叠**。
5. .scad 在默认参数下能渲染（`meshes` 不报错）。

已验证的零件类型：

- 圆角 L 形板（含凹角与 `minkowski()` 上下倒角）、圆凸台、通孔与沉孔、方凹槽、沿水平方向的圆柱孔（`bracket`）。
- 圆角矩形板、斜向长圆凸台、长圆凹槽、四圆凸包减圆的肾形凹槽（含折角与抛物线边）、旋转对称特征、带 epsilon 技巧的模型（`cover`）。
- 轮廓带尖角（矩形）、带凹角（L 形）、带内凹圆弧的凹槽：口部倒角都能做。

## 不适用时怎么办

先分清是哪一种情况：

| 情况 | 怎么认出来 | 处理 |
|---|---|---|
| **`hull()` 薄板遇到凹角**（L 形板、带缺口或耳朵的板） | `LEVELS`、`HEIGHTS`、`GENUS` 通过；`VOLUME` 里 OpenSCAD 大出上千 mm³（反例是 1332 mm³）；`SURFACE`、`POINTS` 报毫米级；`DEPTH MAPS` 的轮廓差好几个百分点 | **停下来告诉用户**：OpenSCAD 渲染的不是倒了角的板，凹角被填平了；问要按"意图上的倒角"出图，还是按 OpenSCAD 现在的样子。两种都能做（前者就是 `model.py` 里已经写好的 `Prism`），但由用户定 |
| 球面、圆环面、`rotate_extrude()`、圆角（半径随高度按圆弧变） | `build` 或 `all` 报 `not exact geometry: surfaces [...]` | 告诉用户本技能不做这类曲面。用户同意时可以扩展内核：自定义特征 + 放宽 `ALLOWED_SURFACES`（`references/maintenance.md` 第 6 节） |
| `import()` 进来的 STL/STEP、`text()` 文字 | 轮廓是样条，同样报 `not exact geometry` | 不适用，如实说明 |
| 特征重叠（孔穿过凹槽底） | 报 `OCCT's volume is …, the features add up to …` | 把重叠的几个写成一个自定义特征，由它给出合并后的体积（`references/writing-a-model.md` 第 7 节） |
| 零件的主方向不是 Z | 截面随高度不是线性变化 | 可以描述的照常描述（如自定义特征）；描述不了的告诉用户 |
| .scad 默认参数下渲染不出（断言失败） | `meshes` 或 `dump` 的 `ERROR` 里带 OpenSCAD 的断言原文 | 把断言的内容告诉用户，问按哪组参数出图 |
| 用户手里只有网格（STL）或 FreeCAD 的 `.FCStd`，没有 .scad | — | 请用户给 .scad；本技能从 .scad 重建，不从网格恢复 |

无论哪种情况，都不要在 `VERDICT FAIL` 的情况下交付（`deliver` 也会拒绝），也不要自行修改用户的 .scad。

## 故障排查

先看退出码和最后一行，再在上面的输出里找对应的文字。

| 输出里的文字 | 退出码 | 原因 | 处理 |
|---|---|---|---|
| `no Python 3 on the PATH`（启动器） | 2 | 这台机器上 PATH 里没有可用的 Python 3 | 装 Python 3.9 或更高；或设 `FREECAD_PYTHON` 后直接运行 `s2s.py` |
| `FreeCAD's Python not found`、`OpenSCAD not found`、`… is not a file`、`FREECAD_BIN points to … which does not hold FreeCAD's Python module` | 2 | 软件没装，或不在查找得到的位置，或环境变量指错了目录 | 设正确的 `OPENSCAD_EXE`、`FREECAD_BIN` 或 `FREECAD_PYTHON`，再跑 `find_freecad.py --check` |
| `… cannot import FreeCAD`、`the kernel needs a library this Python lacks` | 2 | 运行内核的 Python 不对（Windows 上常见于系统自带的 Python：加载不了 FreeCAD，或没有 numpy） | 用 `scripts/s2s`，或 `find_freecad.py --python` 给出的解释器 |
| `… cannot import Pillow` | 2 | FreeCAD 的 Python 里缺 Pillow（画图和深度图要用） | 把 Pillow 装进那个 Python |
| `no model.json in …` / `no model.py in …` | 1 | 这个文件夹不是模型文件夹 | 先跑 `new` |
| `… already holds files: pick an empty folder` | 1 | `new` 的目标文件夹里有东西 | 换一个空文件夹 |
| `OpenSCAD failed on the dump. Assertion '…' failed: "…" in file dump.scad, line N` | 1 | .scad 自带的参数检查没过。行号是 `dump.scad` 的（原文件后面接着帮助函数和 echo 行） | 把断言的内容告诉用户，问按哪组参数出图 |
| `WARNING OpenSCAD: undefined operation …`、`Ignoring unknown function '…'`、`printed 'undef'` | 1 | `dump_append.scad` 里的名字 .scad 没有 | 对照 .scad 改名；警告里带着 `dump.scad` 的行号 |
| `the dump disagrees with the formulas copied from the .scad (largest gap … in …)` | 1 | `crosscheck()` 里的公式抄错，或值读错 | 核对那个名字 |
| `crosscheck() in model.py needs the value …` | 1 | `crosscheck()` 用到了 `dump_append.scad` 没打印的值 | 给那个值加一行 `echo` |
| `OpenSCAD could not render … (mesh 'hi')` | 1 | 高分辨率渲染太慢或失败，`minkowski()` 常见 | `model.py` 里设 `HIGH_SEGMENTS = 720` |
| `… is not a manifold 3D object` | 1 | OpenSCAD 自己报告渲染结果不是流形 | .scad 的几何有问题，把输出里 OpenSCAD 的原话告诉用户 |
| `not exact geometry: surfaces […], curves […]` | 1 | 用到了允许清单之外的面 | 见[不适用时怎么办](#不适用时怎么办) |
| `OCCT's volume is …, the features add up to …` | 1 | 特征重叠；某个特征建的和自己描述的不一样；或孔的 `thickness` 填成了切削体的长度，而不是孔周围材料的高度 | 见[不适用时怎么办](#不适用时怎么办)；核对该特征的 `volume()` |
| `expected 1 solid, got N`、`fails OCCT's check`、`the faces do not sew` | 1 | 布尔运算把实体弄碎了 | 加 `-v` 看 traceback；检查特征有没有擦边、有没有伸出材料（`OVERSHOOT`） |
| `no STEP built for …` | 1 | 还没构建就运行了 `verify` 或 `deliver` | 先跑 `all`（或 `build`） |
| `VERDICT FAIL: levels` | 1 | 某个高度的截面和 OpenSCAD 不一样 | 看没通过的那一行末尾的 `farthest at (x, y, z)`，对照 `meshes` 的 `HEIGHT` 行检查那处的直径、倒角、位置 |
| `VERDICT FAIL: heights` | 1 | STEP 或 OpenSCAD 有对方没有的高度 | `only in STEP`：某特征高度写错；`only in OpenSCAD`：漏了特征，或是 epsilon 技巧（申报 `ARTEFACT_MM`） |
| `VERDICT FAIL: genus` | 1 | 通孔数不一致 | 数一数贯穿的特征，看有没有漏掉或堵上的孔 |
| `LEVELS`、`HEIGHTS`、`GENUS` 过，`VOLUME`、`SURFACE`、`POINTS`、`DEPTH MAPS` 不过 | 1 | `hull()` 遇到凹角 | 见[不适用时怎么办](#不适用时怎么办)，不交付 |
| `TALLY FAIL: hi`（`volumes` 的末行） | 1 | `MESH tiny` 在限值内：.scad 的 epsilon 技巧挪动了体积而没有申报；`MESH tiny` 也不在限值内或没有这一行：`model.py` 读错了 .scad | 前者按 `HINT` 给的数申报 `ARTEFACT_MM3`；后者对照 `VOLUME` 行逐个核对特征（该有几百 mm³ 的孔只有个位数，多半是漏了伸出量 `pad`；总量小上千，多半是 `hull()` 填平了凹角），没有 `MESH tiny` 行时先申报 `TINY_OVERRIDES` |
| `LEVELS`、`POINTS` 的残差正好是 0.0071 或 0.01 mm，且 `tiny` 行很干净 | 0（已申报）或 1 | .scad 的 epsilon 技巧 | 在 `model.py` 里申报 `TINY_OVERRIDES`、`ARTEFACT_MM`、`ARTEFACT_MM3`（最后一个填多少由 `volumes` 给出），看 `tiny` 行（`references/how-it-works.md` 第 3 节） |
| `… already exists and is left alone` | 1 | 目标文件已存在 | 不覆盖；`--as` 另起名字，或问用户 |
| `… is not what was converted (its sha256 differs …)` | 1 | .scad 在转换期间被改了 | 对新版本重跑 `all` |
| `a CAD program has a file called … open` | 1 | 目标文件在 CAD 窗口里开着 | `--as` 另起名字 |
| `the STEP for … is not delivered, it …` | 1 | 这份 STEP 没通过验证 | 让 `all` 以 `VERDICT PASS` 结束后再交付 |
| `WARNING OpenSCAD's manifold summary line was not found` | 0 | 这个 OpenSCAD 版本的日志措辞不同 | 照常进行；通孔数由 `GENUS` 一行的 `STEP` 一侧给出，没有与 OpenSCAD 对照 |
| `WARNING the scratch folder's path is not ASCII` | 0 | 临时目录带非 ASCII 字符，OpenSCAD 可能拒绝 | 把环境变量 `TEMP` 或 `TMPDIR` 设成纯英文路径后再运行 |

验证失败时 `HINT` 行会按通过的检查推断通常是哪一类问题，先读它。
完整的数字在工作目录的 `report.json`，面的清单在同目录的 `metrics.json`（`faces_table`）。

## 技巧

- **别用 FreeCAD 自带的 OpenSCAD 导入。** 在 FreeCAD 26.3 上实测：两个自带示例都导入失败
  （`hull()`、`minkowski()` 全部 `Recompute failed`，以 `ValueError('Null input shape')` 中止）；
  只由 `linear_extrude`、`offset`、`cylinder` 组成的小零件才能导入。
- **每段命令都带上 `$S` 的赋值。** Shell 变量不跨命令保留，少了赋值那一行，命令会找不到路径。
- **数值和报错都让 OpenSCAD 自己说。** 派生值不从 .scad 里抄：由它计算，读错公式会在 `crosscheck()` 里立刻暴露；
  用户在定制器里改过的参数也是打印出来的才算数。它的控制台输出脚本抓不到，但会写进 `-o x.echo` 的输出文件，
  断言失败的原因就在那里，`dump` 会原样报出来。
- **先跑 `meshes`，再读代码。** `HEIGHT` 行就是 OpenSCAD 眼里的特征清单，比自己读代码数得准。
- **倒角写法：`hull()` 只对凸轮廓成立，`minkowski()` 对所有子对象依次求和。** 凸包会把凹角悄悄填平（截面检查照样通过）；
  用 `minkowski()` 时要先把两个圆锥 `union()` 成一个双圆锥，再和直壁段求和。薄板 `hull()` 的斜面连的是最外侧的两个圈：
  小轮廓的薄板在大轮廓**上方**（凸台收顶）时圆锥晚 ε 开始，要申报 `late`；在**下方**（板体倒角、口部放样）时不晚。
- **`offset(r = R)` 是长大 R，不是原地倒圆角。** 外凸角变圆弧（圆心是原顶点）并向外移，凹角保持尖角也向外移；
  半径为负是向内缩，凹角才变圆弧。`outline_at(inset)` 要写成 `offset_polygon(vertices, R - inset)`。
- **临时写脚本调用 FreeCAD 时，`import FreeCAD` 要放在最前面。** 它会清空 `__main__` 里的模块名
  （`math`、`json`、`numpy` 都会消失）；除 `os`、`sys` 外的 `import` 一律放在它后面，并用
  `find_freecad.py --python` 给出的解释器运行。可直接照抄的写法在 `references/maintenance.md` 第 2 节。
- **特征之间不重叠。** 凸台"站在"板上可以，两个切除特征打在同一块材料上不行。
- **STEP 是快照。** 它对应转换那一刻的 .scad 和默认参数；交付前 `deliver` 会重新核对 .scad 的 sha256，
  用户改过就拒绝交付。永远不覆盖用户文件夹里的已有文件。
- **改脚本之前先读维护文档。** 凹槽的喇叭口、镜像、FreeCAD 自带的 numpy 2、同一个形状只细分一次，
  这几处的做法都有讲究，`references/maintenance.md` 记录了它们和测试方法。

## 参考文件

| 文件 | 内容 | 何时读 |
|---|---|---|
| `scripts/find_freecad.py` | 运行时查找 FreeCAD 的 Python 与 OpenSCAD；`--check` 做环境预检 | 新机器上第一次使用 |
| `scripts/s2s` | bash 启动器：找出 FreeCAD 的 Python 并用它运行 `s2s.py` | 每一步（bash 下） |
| `scripts/s2s.py` | 命令行入口：`env`、`new`、`meshes`、`dump`、`volumes`、`build`、`verify`、`all`、`deliver`、`selftest` | 每一步；`--help` 看全部选项 |
| `scripts/examples/bracket/` | 通用示例：L 形支架的 .scad、echo 行、`model.py`、`expected.json`，含自定义横向孔 | 第 4 步 |
| `scripts/examples/cover/` | 复杂示例：端盖，含肾形凹槽、旋转对称副本、两个分辨率变量、epsilon 技巧申报 | 第 4 步 |
| `scripts/counterexamples/hull_notch/` | 反例：`hull()` 薄板倒角遇上凹角，验证必然失败 | 截面检查没报错，而 `VOLUME`、`SURFACE`、`POINTS`、`DEPTH MAPS` 不过时 |
| `scripts/scad2step/` | 内核：二维轮廓、特征、OCCT 积木、对账、构建、验证、渲染、交付 | 维护脚本时 |
| `scripts/tests/` | pytest 单元测试与集成测试；`coverage_under_freecad.py` 覆盖率报告 | 改过脚本之后 |
| `references/writing-a-model.md` | 怎么把 .scad 读成特征清单、OpenSCAD 写法与内核积木的对照、自定义特征的写法 | 第 0 步和第 4 步 |
| `references/how-it-works.md` | 工作原理：为什么重建、数值从哪来、epsilon 技巧、七项检查各证明什么、容差怎么定 | 验证没过要判断原因时；用户问结果为什么可信 |
| `references/maintenance.md` | 维护：文件说明、环境和 OCCT 的坑、限值、测试、已知限制 | 修改任何脚本之前 |
| `evals/evals.json` | 这个技能自身的测试题 | 改过 SKILL.md 之后 |
