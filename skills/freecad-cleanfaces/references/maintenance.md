# 维护与扩展

修改 `scripts/` 里的任何脚本之前先读完本文。SKILL.md 讲的是怎么用工具；这里讲的是改它时哪些地方不能碰、
怎么确认没改坏。运行环境的注意事项（`import FreeCAD` 的顺序、FreeCAD 26.3 的 API、无界面保存丢界面数据）
在 SKILL.md 的「技巧」里。

## 1. 文件说明

| 文件 | 作用 |
|---|---|
| `scripts/find_freecad.py` | 查找 FreeCAD，给出运行工具用的 Python；`--check` 启动它并检查依赖。任意 Python 3 可运行 |
| `scripts/cf_bootstrap.py` | 查找 FreeCAD 的逻辑，入口脚本共用；只用标准库，自己不导入 FreeCAD |
| `scripts/make_sample.py` | 生成样例文档：`flange`、`plate`、`blind_pocket`、`notched_hole`、`side_groove`、`boss_plate`、`rounded_plate`；`--step` 同时写出样例的精确 STEP |
| `scripts/cleanfaces.py` | 一键入口，执行六步并输出报告；`--solid <文件>` 时第 2 步载入精确实体而不是重建 |
| `scripts/diagnose.py` | 诊断：列出各高度的轮廓和尺寸，给出适用与否的判定；不适用时写明原因和位置 |
| `scripts/selftest.py` | 自测：38 个用例 |
| `scripts/cf_profile.py` | 网格拓扑、各高度的轮廓环、侧带；判断一个高度上的轮廓是不是闭环 |
| `scripts/cf_segment.py` | 把轮廓环分解成直线和圆弧 |
| `scripts/cf_profiles.py` | 吸附到设计值，按侧带把轮廓归组为特征，去掉冗余高度；`feature_problems` 是「特征为什么不能重建」的唯一出处 |
| `scripts/cf_solid.py` | 精确放样主体、生成孔工具、布尔切除；载入并安放 `--solid` 的精确实体 |
| `scripts/cf_verify.py` | 闭式体积、包围盒、双向测距；`verify_against_mesh` 用于换入的实体 |
| `scripts/cf_document.py` | 识别网格衍生对象、改写文档、补回界面数据；打开文档，打不开的文件转成拒绝 |
| `scripts/cf_thumbnail.py` | 按 FreeCAD 的默认视角重绘缩略图 |
| `scripts/cf_validate.py` | 对输出文件的验收检查；换入的实体按文件自己的公差放行 |
| `scripts/cf_cli.py` | 命令行输出 |

依赖方向：`cf_bootstrap` 只用标准库，每个入口脚本都先导入它，再导入 FreeCAD。`cf_profile` 和 `cf_segment`
是几何部分的底层；`cf_profiles` 用它们；`cf_solid` 和 `cf_verify` 用 `cf_profiles`；`cf_validate` 从
`cf_solid` 取允许的面类型 `ALLOWED_SURFACES` 和 `surface_kinds`。`cf_document` 和 `cf_validate` 自己导入
FreeCAD，必须在它之后导入。`make_sample.py` 复用 `selftest.py` 里的合成零件和写文档的函数。
库函数不直接打印，只返回数据，输出集中在入口脚本里。

入口脚本和 `find_freecad.py` 关闭了字节码缓存，运行不会在技能目录里留下 `__pycache__/`。

SKILL.md 里「不适用时怎么办」这个小标题被 `cleanfaces.py` 和 `diagnose.py` 的提示文字引用，改名时一并修改。

## 2. 开头几行引导代码是固定写法

`cleanfaces.py`、`diagnose.py`、`selftest.py`、`make_sample.py` 开头的引导代码是同一种写法，不要调整顺序：

```python
import sys

_os = __import__("os")
SCRIPT_DIR = _os.path.dirname(_os.path.realpath(sys.argv[0]))
sys.path.insert(0, SCRIPT_DIR)
sys.dont_write_bytecode = True  # no __pycache__ in the skill folder

import cf_bootstrap  # noqa: E402  (standard library only; it locates FreeCAD and must run before FreeCAD is imported)

cf_bootstrap.utf8_streams()  # readable output even when -X utf8 is missing
try:
    cf_bootstrap.add_freecad_to_path()
    import FreeCAD  # noqa: E402  (must come first: its start-up removes module names from __main__)
except (cf_bootstrap.BootstrapError, ImportError) as exc:
    sys.exit(cf_bootstrap.failure(exc))
```

四个原因：

- 工具用 `-I`（隔离模式）运行，Python 不会把脚本目录加进 `sys.path`，所以要先把 `SCRIPT_DIR` 插进去，`cf_*` 模块才找得到。
- FreeCAD 的安装位置每台机器都不同，脚本里不能写死路径，由 `cf_bootstrap.add_freecad_to_path()` 在运行时查找。
- `import FreeCAD` 会清空 `__main__` 里已导入的模块名，所以引导代码只用 `sys` 和 `__import__("os")`，其余 `import` 一律写在它后面。
- `sys.dont_write_bytecode = True` 让运行不在技能目录里留下 `__pycache__/`。自己写脚本直接导入 `cf_*` 模块时带上 `-B`，
  或者同样先关掉字节码缓存。

`cf_bootstrap` 查找 FreeCAD 的顺序是：环境变量 `FREECAD_BIN`，当前解释器，`PATH` 上的 `freecad`，常见安装位置。
找到目录之后要看它旁边有没有随附的 Python，不能看「当前解释器能不能导入 FreeCAD」：目录一旦加进了 `sys.path`，
任何解释器看起来都像是对的。自测的 `bootstrap_foreign_interpreter` 用例守着这一点。

## 3. 改算法前必须知道的坑

下面每一条都是容易出错的地方和必须这样做的原因，括号里是实现它的位置：

- **直纹放样要得到真实的圆锥面和圆柱面，上下两层的圆弧必须同轴且参数范围完全一致。**
  端点不能直接用带 float32 噪声的网格顶点，要用吸附后的直线和圆求交，否则放样退化成 B 样条面。
  （`cf_solid.make_wire`、`junction_point`；`cf_profiles._check_pair` 检查同轴）
- **float32 网格上三点定圆的半径误差约 0.003 mm**，不能用来检验第四个点。
  先按顶点转角分段，再对整段做最小二乘拟合。（`cf_segment.fit_circle_lsq`）
- **不能用「相邻顶点转角相等」识别圆弧**：D 形孔的两个直角、圆角矩形同一直边两端的切点都会误判。
  正确判据是相邻两边等长且转角不超过 20°。（`cf_segment._vertex_classes`，常量 `LEN_MATCH`、`ARC_MAX_STEP_DEG`）
- **方孔的四个角点共圆**，不加转角上限就会被静默拟合成圆孔。
  自测的 `plate_mixed_holes` 用例守着这一点（方孔必须是 4 个面）。（`cf_segment.ARC_MAX_STEP_DEG`）
- **特征归组不能用质心**，同心的孔会和外框并在一起。要用网格侧面的连接关系。
  （`cf_profile.side_components`、`cf_profiles.link_loops`）
- **网格器会在圆锥面内部留下过渡环或零散顶点。** 恰好是上下两层线性过渡的中间层是冗余的，必须删掉，
  否则一个圆锥面被切成多段；侧带连接要能跳过没有轮廓环的高度。（`cf_profiles.drop_redundant_levels`、`link_loops`）
- **偏差限值不能只按轮廓弦高推算**，面内过渡环比边界粗时实际偏差更大，所以有 0.02 mm 的下限。
  真正的错误（孔做大 0.1 mm）仍会被拦住。（`cf_verify.MIN_LIMIT`；自测用例 `verifier_rejects_error`）
- **`-c` 传给 Python 的检查代码同样受 `import FreeCAD` 的影响。** `find_freecad.py` 里的 `CHECK_CODE`
  必须先 `import FreeCAD`，再导入 `json` 和 `sys`。（自测用例 `find_freecad_cli`）
- **诊断必须以判定结束，不能以 traceback 结束。** `analyze_mesh(strict=False)` 把不是闭环的轮廓收进返回的
  `context`，坏轮廓最多列 `LISTED_PROFILES` 处并给出总数；入口脚本再接住其余的 `ValueError` 并转成判定。
  这一层不是死代码：单个轮廓之外的吸附失败仍会走到这里（自测用例 `diagnose_guard` 用一个模拟的失败守着它）。
  打开文档一律用 `cf_document.open_document`：空文件、截断的文件、不是 FCStd 的文件，`FreeCAD.openDocument`
  抛的是 `OSError`，这里转成 `ValueError`，两个入口都以退出码 2 结束。
  自测用例 `diagnose_refuses_cleanly`、`diagnose_broken_profile`、`unreadable_refused` 守着这一点。
- **Z 高度的多少不是拒绝的理由。** 带很多不同深度倒角的板、细分得细的零件都有几十个 Z 高度（圆锥面上还有
  细分出来的中间环），照样能重建；曲面已经被「轮廓不是闭环」拒绝，不需要另立一条按高度数判断的规则。
  （自测用例 `many_levels`）
- **吸附要给浮点舍入留余量。** 恰好落在 0.0001 网格正中间的值（1.03125 mm，即 66/64 英寸，这一类）到两侧格点
  的距离都是 5e-5，浮点算出来可能大了 1e-14，不留余量就会被当成噪声拒绝。`SNAP_SLACK` 就是这个余量。
  吸附对任何有限的数都成功（0.0001 网格加上半个格距的容差覆盖整个数轴），那条「不在设计网格上」的信息
  只对 NaN 和无穷大出现。
  （`cf_profiles.snap`；自测用例 `grid_midpoint`）
- **缩成一点的轮廓段要报错，不能让它除零。** 两端吸附到同一个格点的直线段长度为 0，和圆弧求交时会除以它。
  检查放在诊断和重建共享的吸附环节（`_check_continuity`），两条路径对它给出同样的拒绝；只放在重建里的话，
  诊断会对同一个零件说「适用」。（`cf_profiles._check_continuity`；自测用例 `collapsed_piece`）
  孔的切削体向两端延伸后的轮廓不经过吸附环节，由 `_hole_tool` 自己检查。（`cf_solid._hole_tool`）
- **多边形轮廓的大小在高度之间变化时，放样出来的是 B 样条面。** 带斜度或倒角的方孔就是这样，斜度大小都一样；
  圆弧轮廓的倒角和拔模（圆锥面）、圆角矩形外框的边缘倒角（平面）不受影响。`build_solid` 一重建完就按面类型
  拒绝：验收本来也会拒绝，但要先等一遍很慢的几何校验，而且退出码是 1。诊断看不出这一点，会对这类零件说「适用」。
  （`cf_solid._check_analytic`；自测用例 `polygon_transition`）
- **没有任何闭环的网格必须给出错误。** 只有一个三角形的网格没有任何轮廓，特征的列表是空的：
  不给出错误的话，诊断会判「适用」，重建在取第一个特征时崩溃。`analyze_mesh` 在没有特征时返回错误，两种模式都适用；Z 高度不足两个时
  （空网格、一张薄片）同样立即返回。（自测用例 `open_triangle_refused`、`empty_mesh_refused`）
- **轮廓不是闭环时按连通分量处理。** 一个高度上只要有分支或断头，就把不是闭环的分量丢掉并记下高度、第一个
  出问题的顶点和「几个顶点带几条轮廓边」，其余闭环照常分析；整个高度一起丢弃的话，一个凹槽口沿上的小台阶
  会让分析一无所获。`notched_hole` 样例在同一个高度上放了一个闭环（外缘）和一个带分支的轮廓（孔口）。
  原因句按整个网格决定：只要有一处断弧带分支点，所有断弧都解释成小台阶，因为台阶在相邻高度也会留下断头
  （只按每一处断弧自己判断的话，`notched_hole` 在 z=5.75 的两段断头会被说成细分环）。反过来，没有分支点的
  台阶仍会被说成细分环：这是这条简单规则的已知局限，只影响提示文字，不影响退出码和判定。
  没有异常顶点的高度仍直接用 `chain_loops`，和逐连通分量串环的结果相同。（`cf_profiles._closed_loops`；
  自测用例 `notched_profile_refused`）
- **侧壁中间的局部特征会被并进外框的特征。** 侧面上的槽口是外框侧带上的闭环，侧带连接把它们连成一个特征；
  「各高度线段数相同、直线平行」的检查拦不住四条线对四条线的这种情形，放样出来会是一个错的实体。
  判据是：特征两端之间有轮廓围着水平面。（`cf_profiles.feature_problems`、
  `cf_profile.lies_on_flat_face`；自测用例 `side_groove_refused`）
- **主体不到顶时，其他特征按主体的范围判断。** 板上有凸台时整体高度比板高，按「贯穿整个高度」判断会把板和
  板上的孔都报成不支持。诊断和重建都把占地最大的特征当主体传给 `feature_problems`；重建先检查其余特征、
  再检查主体，拒绝信息因此指向凸台或盲槽本身。（自测用例 `diagnose_boss_plate`、`boss_plate_refused`）
- **平移精确实体只能用 `transformed(matrix, copy=True)`。** `translate()` 只改摆放（`Placement` 变成非恒等），
  `transformGeometry()` 会把解析面变成 B 样条。平移后核对摆放、面数、面类型、体积和包围盒。
  （`cf_solid.moved_to_mesh`；自测用例 `exact_solid_swapped`）
- **BREP 文件保留摆放，`transformed(copy=True)` 不会去掉它。** 先用 `Part.Solid(Part.Shell(faces))` 把摆放烘焙进
  几何再平移，否则要么对象带着非恒等的摆放写进文档，要么平移后的位置不对。
  （`cf_solid.moved_to_mesh`；自测用例 `exact_solid_variants`）
- **换入的实体：不要拿体积当判据，包围盒按中心对齐。** 网格细分得越粗，体积偏小得越多，拿体积卡会拒绝正确的
  实体。两个方向的测距都要做：网格点落在实体内部时，它到实体表面的距离是 0，缺了一个凹槽只能靠「实体表面离网格
  太远」那一向发现。粗网格的包围盒每个方向都比真实的圆短出不到一个弦高，按下角对齐会把这些差值全挤到一侧，
  所以按中心对齐。测距的限值仍按轮廓弦高推算，弦高用宽松模式重读网格得到；圆弧粗到认不出来时退回下限 0.02 mm。
  （`cf_verify.verify_against_mesh`、`cf_solid.moved_to_mesh`；自测用例 `exact_solid_refused`、`exact_solid_variants`）
- **CAD 导出的文件常有被分割的面，公差也常比 1e-6 松。** 载入时先 `removeSplitter()` 合并被分割的面，否则要到
  验收阶段才以「还能合并面」失败；合并两片半圆柱会把公差放大到 1e-5，所以验收对换入的实体按它自己的公差放行
  （`expected["max_tolerance"]`），但只到 `MAX_LOADED_TOLERANCE`（0.01 mm）为止，更大的拒绝并显示在输出里；
  重建的实体仍卡 1e-6。合并面、去摆放时内核报的错都转成拒绝。验收要查的其余几项在载入时就先查一遍，省掉白等的一遍
  几何校验。（`cf_solid._refined`、`_check_usable`，`cf_validate._shape_checks`；自测用例 `exact_solid_variants`）
- **验收的失败分支也要有测试走到。** 正常的输出永远通不过「面数不对」「还有别的曲面」这些分支，不专门去测，
  它们坏了也没人知道；公差规则（重建的实体卡 1e-6，换入的实体按预期里写明的公差）就靠这些测试守着。
  `archive_checks` 在 `testzip()` 报出损坏的条目后立即返回，`validate_file` 随即不再打开文档：读一个损坏的
  条目、打开一个损坏的文件都只会抛异常。
  （`cf_validate`；自测用例 `validator_rejects_solids`、`validator_rejects_archives`）
- **缩略图不能按文档里保存的相机画。** FreeCAD 存缩略图时用的是一台新相机：默认的视角方向、按场景包围盒取景，
  不读保存的视角。按保存的相机画，用户放大着的视图会把零件裁掉一角。（`cf_thumbnail.thumbnail_camera`；
  自测用例 `thumbnail_framed`）

## 4. 自测

改动过脚本后必须做两项检查：

```bash
S="<技能目录>"; PY="$(python "$S/scripts/find_freecad.py" --python)"; W="<临时目录>"
"$PY" -I -X utf8 "$S/scripts/selftest.py"                                         # 38 个用例全部通过，约 10 分钟
"$PY" -I -X utf8 "$S/scripts/make_sample.py" "$W/flange.FCStd"                     # 生成样例
"$PY" -I -X utf8 "$S/scripts/cleanfaces.py" "$W/flange.FCStd" "$W/flange_优化.FCStd"  # 核对下面的数字
```

自测跑的过程中不要改脚本：多数用例是另起进程运行入口脚本的，改到一半的脚本会被它们读到。

第二项是冒烟测试，比自测快得多。圆法兰样例在 FreeCAD 26.3 上应得到 15 个面（2 平面、8 圆锥、5 圆柱），
体积 8724.964635 mm³，与原网格的最大偏差为 网格->实体 0.00257 mm、实体->网格 0.00494 mm。
换一个 FreeCAD 版本时面数应当不变，体积和偏差的末几位可能不同。最好再拿一个自己熟悉的真实文件核对。

自测的 38 个用例：

| 用例 | 守的是什么 |
|---|---|
| `bootstrap_env_override` | `FREECAD_BIN` 指对了就用它，指错了报错并指出那个目录 |
| `bootstrap_search` | 不设 `FREECAD_BIN` 时，重新找到正在运行自测的这个 FreeCAD，解释器就是当前这个 |
| `bootstrap_foreign_interpreter` | 自己导不了 FreeCAD 的解释器，会被指向 FreeCAD 随附的 Python |
| `bootstrap_not_found` | 哪里都找不到 FreeCAD 时，提示里说明用 `FREECAD_BIN` 怎么办 |
| `find_freecad_cli` | `find_freecad.py` 给出的解释器可用，`--check` 通过，不带 `-X utf8` 输出也可读，`FREECAD_BIN` 错了退出码 2 |
| `sample_documents` | `make_sample.py` 生成的文档工具能处理，`--step` 写出样例自己的精确 STEP，已有的文件不会被覆盖 |
| `plate_mixed_holes` | 方孔、六边形孔、长圆孔、D 形孔、双向倒角圆孔的平板：25 个面 |
| `flange_countersunk` | 双向倒角外缘、中心孔和三个沉孔的圆法兰：15 个面 |
| `mesh_only_document` | 只有网格、还没转实体的文档 |
| `unrelated_object_kept` | 文档里的无关对象不被改动 |
| `blind_pocket_refused` | 盲孔被拒绝（退出码 2），不写输出 |
| `sphere_refused` | 球体被拒绝 |
| `verifier_rejects_error` | 校验能拦住「圆孔做大 0.1 mm」的错误实体 |
| `no_mesh_refused` | 没有网格对象的文档被拒绝 |
| `gui_data_kept` | 无关对象的视图设置保留，碎面对象的视图数据丢弃，缩略图重绘 |
| `dependent_recomputed` | 建在碎面实体上的布尔特征在新实体上重算 |
| `face_reference_refused` | 引用碎面实体特定面的对象导致拒绝 |
| `diagnose_refuses_cleanly` | `diagnose.py` 遇到不存在的文件、打不开的文件、空网格、单个三角形和球面时以判定结束，退出码 2，没有 traceback；Z 高度很多时判定先指出这一点，坏轮廓只列前几处 |
| `diagnose_broken_profile` | 轮廓带分支的孔和侧面带槽的方块：判定写明高度和原因，而不是判成适用；同一高度上的闭环照常保留 |
| `notched_profile_refused` | 轮廓不是闭环的零件被 `cleanfaces.py` 拒绝，信息写明高度和第一个出问题的顶点 |
| `side_groove_refused` | 侧面中间的局部槽被拒绝，信息指向侧面的局部凹槽 |
| `boss_plate_refused` | 带凸台的板被 `cleanfaces.py` 拒绝，信息指向凸台本身 |
| `diagnose_boss_plate` | 带凸台的板：判定只报凸台，底板和贯穿底板的孔不报 |
| `exact_solid_swapped` | `--solid` 用 STEP 和 BREP 换入精确实体：被拒绝的零件清理成功，实体被移到网格所在的位置 |
| `exact_solid_refused` | `--solid` 拒绝找不到的、读不了的、含多个实体、含其他曲面、不是同一个零件、公差超过上限的文件，不写出输出 |
| `exact_solid_variants` | `--solid` 处理 CAD 系统实际写出的文件：带摆放的 BREP、被分割的面、松公差、18 段的粗网格都能换入，对象不带摆放，公差显示在输出里；空网格被拒绝 |
| `empty_mesh_refused` | 空网格被 `cleanfaces.py` 拒绝 |
| `open_triangle_refused` | 没有任何闭环的网格被拒绝，而不是崩溃 |
| `unreadable_refused` | 不是文档的文件被 `cleanfaces.py` 拒绝，而不是 traceback |
| `thumbnail_framed` | 缩略图的取景包住整个实体，无论它离原点多远，视角从上往下 |
| `validator_rejects_solids` | 验收拒绝不干净的实体（球面、壳、两个实体、被分割的面、公差超限）和对不上的预期；预期里写明的公差放行 |
| `validator_rejects_archives` | 验收拒绝损坏的 zip、仍带网格的文件、丢了相机的界面数据，并要求缩略图 |
| `many_levels` | 带十个不同深度倒角通孔的板（二十多个 Z 高度）：诊断适用，重建成 36 个面 |
| `grid_midpoint` | 恰好落在细网格中点上的高度（1.03125 mm、50/64 英寸）被吸附，而不是当成噪声拒绝 |
| `diagnose_guard` | 宽松分析仍放过的错误以判定结束，而不是 traceback |
| `collapsed_piece` | 轮廓里两端吸附到同一个格点的短线段：`cleanfaces.py` 和 `diagnose.py` 都拒绝 |
| `polygon_transition` | 带斜度的方孔、斜度很陡的方孔、带倒角的方孔：都以退出码 2 明确拒绝，不崩溃、不拖到验收 |
| `rounded_plate` | 带外缘倒角的圆角板：细网格和粗网格都能重建成 26 个面；默认细分下圆角的圆锥面上多出一排中间顶点，被拒绝并说明原因 |

`selftest.py` 后面可以跟用例名，只跑指定用例，例如 `selftest.py gui_data_kept`。用例名拼错时自测以退出码 1 结束，
并列出可用的用例，不会出现「0 个用例全部通过」。某个用例意外抛出异常时，它被记为失败，其余用例照常运行。
加 `--keep` 会保留合成出来的输入文档，可以拿它们试 `diagnose.py`。

## 5. 已知限制与扩展方向

- 从网格重建只支持贯穿特征。盲孔、台阶孔、凹槽、凸台、侧面中间的局部槽都只能拒绝；要让重建支持它们，
  需要把「一条侧带一个特征」推广为分段特征，并在台阶面生成平面环。这类零件目前靠 `--solid` 换入精确实体。
- 轮廓不是闭环的零件（口沿带小台阶）同样只能拒绝：分析时把不是闭环的部分丢掉，只报告、不修复。
- 能不能处理取决于网格的细分方式。带外缘倒角的圆角板在自测默认的细分（0.01 mm、5°）下，圆角的圆锥面上
  多出一排只覆盖圆角的中间顶点：平的倒角带上没有对应的顶点，四个圆角在那个高度各是一段断开的弧，
  整个零件被拒绝；同一块样例板在 0.1 mm、10° 下也被拒绝，在 0.001 mm、2° 和 0.5 mm、20° 下能重建
  （换一块 R5、30 x 20 的板，0.1 mm、10° 就能重建：看的是零件尺寸和圆角半径，不只是设置）。判定把原因说成
  「一排网格顶点只覆盖这个高度的一部分」。扩展方向：断弧如果落在同一特征上下两层闭环的线性过渡上，就是冗余的细分环，
  可以像完整的中间环那样跳过。
- 多边形轮廓的大小在高度之间变化（倒角边的直角板、带斜度或倒角的方孔）时侧面是 B 样条面，重建后以退出码 2 拒绝；
  诊断对这类零件说「适用」。要让这类侧面成为平面，得先弄清放样何时给出平面、何时给出 B 样条。
- 一个网格里有几个互不相连的零件（摆在一起的一组打印件）时，`diagnose.py` 判「适用」，`cleanfaces.py` 以
  体积不符拒绝。判断「第二个特征在主体之外」需要轮廓的多边形包含测试，目前没有做。
- `--solid` 只对齐位置，不对齐方向；实体必须已经是网格的方向。它也只接受平面、圆柱面、圆锥面的实体。
- `--solid` 的测距限值从容得下闭环的轮廓上量弦高；圆弧粗到认不出来（每段超过 20°）、或者所有带圆弧的轮廓都
  不是闭环时，限值退回 0.02 mm，粗一点的网格会被拒绝。
- 缩略图固定用 FreeCAD 的默认视角方向。用户在 FreeCAD 里改过「新文档的视角」时，两者方向不同。
- 非 Z 轴零件需要在预处理时旋转，处理后转回。
- 多个网格需要按 `Mesh::Feature` 逐个处理。
- 用时随三角形数增长：几何校验对每个采样点逐个计算距离，约 3000 个三角形半分钟，8804 个约 100 秒。
- 只在 Windows 和 FreeCAD 26.3 上验证过。macOS 和 Linux 上查找 FreeCAD 的逻辑按公开资料编写，没有实测；
  用 snap、flatpak 或 AppImage 安装的 FreeCAD 不会自动找到，需要设 `FREECAD_BIN`。

## 6. 代码风格

FreeCAD 自带的 Python 里通常没法用 `ruff` 和 `black`，格式靠人工保持：函数不超过 50 行，行宽不超过 120。
`cf_bootstrap.py` 和 `find_freecad.py` 会用系统自带的 Python 运行，所以只用标准库，也不用 3.8 之后才有的语法。
