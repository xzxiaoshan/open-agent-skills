# 维护与扩展

修改 `scripts/` 里的任何脚本之前先读完本文。SKILL.md 讲怎么用工具；这里讲它由哪些文件组成、
改它时哪些地方不能碰、怎么确认没改坏、以及还没做什么。

## 1. 文件说明

| 文件 | 作用 | 需要 FreeCAD |
|---|---|---|
| `scripts/find_freecad.py` | 在运行时查找 FreeCAD 的 Python 和 OpenSCAD（`--python`、`--openscad`、`--check`），任意 Python 3.9+ 可运行 | 否 |
| `scripts/s2s` | bash 启动器：找一个 Python 3 去问 `find_freecad.py`，再用 FreeCAD 自带的 Python 运行 `s2s.py` | — |
| `scripts/s2s.py` | 入口，只导入内核包，别的都不导入 | 间接 |
| `scripts/scad2step/cli.py` | 全部命令、日志、退出码 | 是（用到时才加载） |
| `scripts/scad2step/model.py` | 模型文件夹：`new`、读入并检查 `model.py`、工作目录；各工作文件的名字和各默认值也定义在这里 | 否 |
| `scripts/scad2step/meshes.py` | 让 OpenSCAD 渲染参照网格（own / hi / tiny），读 OpenSCAD 的日志；找出 .scad 用到而 `FN_VARIABLES` 没列的分辨率变量 | 否 |
| `scripts/scad2step/scad_values.py` | 分段数值的还原；收集 OpenSCAD 的 ERROR / WARNING | 否 |
| `scripts/scad2step/features.py` | 特征：`Prism`、`Cylinder`、`Cone`、`Pocket` 及两个工厂函数 | 否 |
| `scripts/scad2step/outlines.py` | 二维轮廓：元素、面积、距离、`offset`、凸包、减圆 | 否 |
| `scripts/scad2step/volumes.py` | 带倒角实体和凹槽的体积 | 否 |
| `scripts/scad2step/tally.py` | `volumes` 的对账：各网格的体积与特征总量相比、体积限值；`verify` 的体积检查与它共用 | 否 |
| `scripts/scad2step/meshlib.py` | STL 读写、体积、网格加速测距 | 否 |
| `scripts/scad2step/env.py` | 运行时查找 OpenSCAD 和 FreeCAD（环境变量、PATH、注册表、常见目录）、运行外部程序、哈希、临时目录 | 否（加载 FreeCAD 的函数在这里） |
| `scripts/scad2step/brep.py` | OCCT 积木：平面、棱柱、倒角、凹槽切削体、布尔、导出、读回、细分、清点 | 是 |
| `scripts/scad2step/builder.py` | 特征列表 → 实体（先融合加料特征，再切除） | 是 |
| `scripts/scad2step/build.py` | 构建、构建期检查、写 STEP、细分、`metrics.json` | 是 |
| `scripts/scad2step/verify.py` | 七项检查、诊断提示、`report.json` | 是 |
| `scripts/scad2step/render.py` | z-buffer 渲染与深度图比较（numpy，写 PNG 用 Pillow） | 否 |
| `scripts/scad2step/deliver.py` | 交付前的检查与保护，复制并读回 | 只有读回 |
| `scripts/scad2step/templates/` | `s2s new` 写进模型文件夹的两个模板 | — |
| `scripts/examples/<名字>/` | 两个自带示例（`bracket`、`cover`）：`source.scad`、`dump_append.scad`、`model.py`、`model.json`、`expected.json` | — |
| `scripts/counterexamples/hull_notch/` | 反例：`hull()` 薄板倒角遇上 L 形板的凹角，验证必然失败 | — |
| `scripts/tests/` | pytest 单元测试和集成测试；`coverage_under_freecad.py` 覆盖率报告 | 部分 |
| `evals/evals.json` | 这个技能自身的测试题 | — |
| `pyproject.toml` | pytest、ruff、black、isort 的配置 | — |

依赖方向：`outlines`、`meshlib`、`env`、`scad_values` 是底层；`features` 用 `outlines` 和 `volumes`；
`tally` 用 `meshes` 和 `volumes`；`brep` 用 `outlines`；`builder` 用 `brep` 和 `features`；
`build`、`verify`、`deliver` 在它们之上（`verify` 的体积限值取自 `tally`）；
`cli` 调用所有。表里"需要 FreeCAD"一栏为"否"的模块都不依赖 FreeCAD，所以能在系统的 Python 下用
pytest 测试。库函数不打印，只返回数据；输出一律走 `logging`，名字是 `scad2step.*`。

每个模型的工作目录是系统临时目录下的 `scad-to-step/<名字>-<8 位编号>/`（编号由模型文件夹的路径算出，
同名而不同文件夹的模型互不干扰）。里面放着 STEP、`report.json`、`metrics.json`、参照网格、`render/` 里的图；
`build` 每次开始时先删掉上一次的 STEP 和报告，所以一次失败的构建不会留下可以被 `deliver` 交出去的旧文件。

按 SKILL.md 的写法运行（都带 `-B`）不会在技能文件夹里留下任何东西。只有维护者跑 pytest 和 ruff 时会出现
`__pycache__/` 和 `.ruff_cache/`（pytest 的缓存已关掉），分发技能前删掉它们。

## 2. 环境的坑

- **必须用 FreeCAD 自带的 Python**（Windows），带 `-B -I -X utf8`。Windows 上系统的 Python 导入不了 FreeCAD，
  会报 `ImportError: Module use of python313.dll conflicts with this version of Python`；`-B` 不写字节码。
- **Python 版本**：`find_freecad.py` 和 `env.py` 要 3.9 或更高（`functools.cache`）；内核其余部分要 3.10
  （类型别名的 `|` 写法、`zip(strict=True)`）。FreeCAD 26.3 自带 3.13。
- **两套 numpy。** FreeCAD 自带的是 numpy 2.x（去掉了 `ndarray.ptp()`，要写成 `np.ptp(...)`），
  很多系统环境还是 1.26。单元测试在系统 Python 下跑，所以 2.x 删除的方法只有到 FreeCAD 下才炸。
  新写的数值代码要在 FreeCAD 的 Python 下也跑一遍；`scripts/tests/test_selftest.py` 里有一个渲染冒烟测试专门守这一点。
- **`import FreeCAD` 会清空 `__main__` 里的模块名。** 临时写脚本查看 FreeCAD 文档或试 OCCT 时，
  除 `os`、`sys` 外的 `import` 一律放在 `import FreeCAD` 之后，否则报 `NameError`。内核自己不受影响：
  FreeCAD 是在普通模块里加载的（`env.import_freecad()`），`s2s.py` 什么都不导入。可以直接照抄的写法，
  用 `find_freecad.py --python` 给出的解释器运行：

  ```python
  import os
  import sys
  sys.path.insert(0, os.path.join("<技能目录>", "scripts"))
  from scad2step import env
  FreeCAD = env.import_freecad()   # 运行时查找并导入 FreeCAD
  import math, json, numpy         # 其余模块一律放在它后面
  ```
- **`@functools.cache` 不要加括号。** 写成 `@functools.cache()` 或 `@functools.cache(maxsize=None)` 都会直接报错
  （`cache` 就是不带参数的 `lru_cache(maxsize=None)`）。
- **OpenSCAD 的控制台输出，脚本抓不到。** 通过管道启动时，解析错误或断言失败的 stderr 是空的、退出码 1，
  渲染摘要倒是能拿到。但 OpenSCAD 会把详细消息**写进 `-o x.echo` 的输出文件**——断言失败的原因就在那里。
  `scad_values.complaints()` 负责收集；渲染失败时 `meshes._render_failure()` 再跑一遍 echo 导出取原因。
- **流形与否只认 OpenSCAD 自己的判定。** 日志里有 `non-manifold` 才拒绝网格；找不到它那一行摘要时只警告、
  照常检查（别的版本可能换了措辞），不猜。
- **查开着的 CAD 窗口时不查 OpenSCAD。** 它打不开 STEP，而 .scad 在它窗口里开着时，窗口标题与同名 STEP
  的主干相同；把它算进 `deliver.CAD_PROCESS_PATTERN`，最常见的"按 .scad 的名字交付"会被误拒。
- **OpenSCAD 的 `function` 不能返回几何**，要写成 `module`。解析错误的行号指的是 `dump.scad`
  （原文件 + 帮助函数 + echo 行），不是原文件的行号。

## 3. 几何与 OCCT 的坑

- **平面由轮廓的线成 Wire 再成 Face**（`Part.Face(Part.Wire([...]))`），并核对面积等于轮廓面积；
  然后拉伸成体。
- **倒角用 `Solid.makeChamfer(d, edges_at(z))`**，尖角和平滑相切的轮廓都吃得下。
  倒角尺寸等于所在棱的高度时它会失败（`StdFail_NotDone`）：凹槽口部的喇叭口因此换个做法——
  先做一个立在口部、顶棱倒角的棱柱，再镜像（`brep.pocket_tool()`）。
- **镜像只能用 `transformShape(matrix, True)`。** `transformGeometry()` 会把解析面全部变成 B 样条。
- **45° 平面与 90° 圆锥相交是抛物线。** 凹槽轮廓有折角时，布尔运算会给出真正的 `Parabola` 边
  （写进 STEP 也是标准的圆锥曲线，在 `ALLOWED_CURVES` 清单里），不算错误。
- **`Part.Face([outer, inner])` 不会挖孔**（面积是两者之和，形状无效）。要
  `Part.makeFace([outer, inner], "Part::FaceMakerBullseye")`。`Shape.upgrade()` 不存在。
- **`shape.getTolerance(1, kind)` 的 `kind` 是类型**（`Part.Vertex`），不是字符串。
- **闭式体积要求特征不重叠。** 凸台与板只接触没问题；两个切除特征打在同一块材料上会被重复计算。
- **同一个形状只细分一次。** 对一个形状先按弦高 0.0002、再按 0.005 调用 `tessellate()`，第二次不会变粗：
  OCCT 沿用已有的更细三角化。画图和深度图用的网格因此只按 `build.PICTURE_TESSELLATION` 细分一次，
  它的弦高必须远小于 `render.DEPTH_GAP`。
- **OpenSCAD 这边**：
  - `hull()` 薄板倒角**只对凸轮廓成立**；L 形板的凹角会在整个板高上被填平，而截面检查发现不了
    （凸包的顶点仍是原轮廓的顶点），只有体积、表面和深度图检查会报。任何轮廓都成立的写法是
    `minkowski() { 直壁段; union() { 下圆锥; 上圆锥 } }`（`minkowski` 对所有子对象依次求和，两个圆锥必须先 `union()`）。
  - `offset(r = R) polygon()` 是**向外长大 R**，不是「原地倒圆角」：凸角变圆弧（圆心就是原顶点）并外移，凹角保持尖角外移；
    `R` 为负时向内缩：凸角保持尖角，凹角变圆弧（圆心也是原顶点）。
  - `minkowski()` 在 1440 段时很慢，`bracket` 示例因此设 `HIGH_SEGMENTS = 720`。
  - 拿不准一种写法的含义时，让 OpenSCAD 渲染一个最小的例子来对，不要凭注释下结论。

## 4. 限值在哪里

| 常量 | 文件 | 含义 |
|---|---|---|
| `LEVEL_TOLERANCE`、`OWN_LEVEL_TOLERANCE` | `verify.py` | 逐层轮廓：按各网格自身的弦高决定（粗网格的弦高可达 4.4e-3 mm，写死一个较小的值会误报） |
| `VOLUME_ABSOLUTE`、`VOLUME_RELATIVE`、`CHORD_MARGIN`、`volume_limit()` | `tally.py` | 体积限值：绝对 + 相对 + 网格自身的那一份（`volumes.mesh_volume_share`），`s2s volumes` 与 `verify` 的体积检查共用；`CHORD_MARGIN` 也是其余随弦高走的限值乘的系数 |
| `NEARBY`、`DEEP_SAMPLE`、`MESH_QUERIES`、`SAMPLE_DENSITY`、`MINIMUM_PER_FACE`、`QUERY_SEED` | `verify.py` | 精确测距的取样、加速和固定的随机种子 |
| `Z_LEVEL_TOLERANCE`、`TINY_ARTEFACT` | `verify.py` | 高度比较（网格独有的高度上，顶点若都落在 STEP 的斜面或曲面上就算已解释）、tiny 网格默认余量 |
| `SILHOUETTE_SHARE`、`SILHOUETTE_PER_CHORD`、`DEPTH_GAP`、`DEPTH_PER_CHORD`、`MINIMUM_CHECKED`、`FILL` | `render.py` | 深度图比较：两项限值各由一个常数加上随参照网格弦高放宽的一项组成（`limits()`）；至少检查 8 % 画面；按包围盒自动取景 |
| `VOLUME_TOLERANCE`、`PICTURE_TESSELLATION` | `build.py` | 构建期体积核对、画图用网格的弦高 |
| `CROSSCHECK_TOLERANCE`、`VOLUME_TOLERANCE`、`EXACT_KEYS` | `cli.py` | dump 与公式的核对；示例的记录数字（体积带相对容差，其余精确比较） |
| `OVERSHOOT` | `features.py` | 切削工具伸出材料的长度 |

改限值之前先想清楚它证明什么（`how-it-works.md` 第 4、5 节）。放宽限值会让检查失去意义；
真正的错误比这些限值大一个数量级以上。
每一项拿网格作参照的检查，限值都必须随**参照网格自己**的弦高走：写死一个值，粗一点的网格或大一点的半径就会误报。

## 5. 测试

```bash
S="<技能目录>"; PY="$(python "$S/scripts/find_freecad.py" --python)"
cd "$S"
uvx --with numpy pytest scripts/tests -m unit                           # 单元测试：十几秒，不需要 FreeCAD
uvx --with numpy pytest scripts/tests -m "not slow"                     # 加上集成测试，约半分钟
uvx --with numpy pytest scripts/tests                                   # 全部，含一次对 OpenSCAD 网格的完整验证，再加约 3 分钟
uvx ruff check scripts && uvx black --check scripts && uvx isort --check-only scripts   # 代码风格
"$PY" -B -I -X utf8 "$S/scripts/s2s.py" selftest --quick                # 两个示例重建并核对记录的数字，十几秒
"$PY" -B -I -X utf8 "$S/scripts/s2s.py" selftest                        # 完整：加上对 OpenSCAD 网格的全部检查，约 6 分钟
"$PY" -B -I -X utf8 "$S/scripts/tests/coverage_under_freecad.py"        # 覆盖率报告，约 4～5 分钟（加 --quick 约 1.5 分钟）
```

时间是在 Windows 11、OpenSCAD 2026.11 和 FreeCAD 26.3 上实测的；机器越慢或越忙，耗时越长。

- `uvx` 是可选的。没有 `uv` 时，在装有 pytest 和 numpy 的任意 Python 3.10+ 下直接 `pytest scripts/tests -m unit`
  即可；没有 pytest 时后三条仍可运行，它们只要 FreeCAD 和 OpenSCAD。
- 这些命令都读写示例在临时目录里的工作目录，**绝不要同时运行**，也不要和 `s2s all` 同时运行。
- 改过任何脚本之后至少跑：单元测试、`selftest --quick`。动过 `verify.py`、`render.py`、`brep.py`、
  `build.py` 的再跑完整的 `selftest`。
- 示例的数字记录在各示例的 `expected.json` 里：面数、边数、亏格、面的种类、边的种类、体积，以及
  STEP 文本（去掉时间戳行）的 sha256。`s2s selftest --record` 在完整验证通过之后重新记录，只给
  维护者用。换了一版 OCCT 后 STEP 文本可能不同而数字相同：那是警告，不是失败。
- 改了示例的 `.scad`（哪怕只是注释）之后，要同步更新它 `model.json` 里的 sha256 和字节数。
- 覆盖率：pytest 的 `--cov` 只能看到不依赖 FreeCAD 的模块。`coverage_under_freecad.py`
  在 FreeCAD 的 Python 下把命令行完整走一遍（含各种拒绝分支），用 `sys.monitoring` 统计执行到的行，
  只算行覆盖，不判断分支。其中每条命令的退出码都按预期核对，不对就中止并打印那次命令的输出。
- **分辨率变量的告警靠正则**（`meshes.unlisted_resolution_variables`）：只认 `$fn` / `$fa` / `$fs` 被赋值，
  以及赋给它们的另一个 `$` 变量（`$fn = $SMOOTH;`）。.scad 用别的方式决定分段数时这条告警不响，
  细网格里那部分会偏粗，最终由 `LEVELS` / `SURFACE` 检查拦下。

## 6. 已知限制与扩展方向

- **只做沿 Z 轴的 2.5D 零件**，棱柱、孔、沉孔、凹槽，倒角是 45°（截面轮廓随高度线性收缩）。
  绕 X/Y 轴的部分要像 `bracket` 的 `SideBore` 那样写成自定义特征，或先把坐标摆正。
- **曲面只认平面、圆柱面、圆锥面**（`ALLOWED_SURFACES`），边只认直线、圆和圆锥曲线。
  球面、圆环面、圆角（截面按圆弧变化，不是线性）都不行。扩展方向：自定义特征给出实体和各高度截面，
  再把曲面种类加进允许清单。
- **特征不能重叠**（第 3 节）。扩展方向：重叠的几个写成一个自定义特征，由它给出合并后的体积。
- **`hull()` 薄板遇到凹角**：OpenSCAD 渲染的不是倒角而是填角。本技能不替用户决定按哪种几何出图。
- **`rotate_extrude()`、`import()` 进来的网格、`text()`、`minkowski()` 圆角**：没有现成特征；
  文字和网格的轮廓是样条，不在允许清单里。
- **`minkowski()` 在 1440 段时很慢**（高分辨率渲染一次要几分钟）。示例 `bracket` 因此把
  `HIGH_SEGMENTS` 降到 720。
- **只交付 STEP。** 不生成 FCStd，不改 .scad。
- **平台**：已在 Windows 11 + OpenSCAD 2026.11-RC1 + FreeCAD 26.3 上验证。macOS 和 Linux 上查找工具的逻辑
  是按公开的目录约定写的，没有实测；找不到时用 `FREECAD_PYTHON` / `FREECAD_BIN` / `OPENSCAD_EXE` 指定。
  「CAD 窗口是否开着同名文件」的检查只在 Windows 上做。
