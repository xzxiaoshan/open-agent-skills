# 怎么写 model.py

`model.py` 是转换里唯一需要动脑的文件：它告诉内核这个零件由哪些特征组成。
SKILL.md 讲的是整条流程；这里对应其中的第 0 步和第 4 步——把 .scad 读成一张特征清单，再用内核的积木写出来。
读本文的时机：

- 开始写 `model.py` 的时候（第 1～6 节）。
- .scad 里有第 2 节对照表没有的写法，要自己写一个特征（第 7 节）。
- 验证没过，怀疑自己读错了 .scad（第 1 节的清单、第 8 节的例子）。

完整的例子在 `scripts/examples/`：`bracket`（通用，推荐先读）、`cover`（最复杂：肾形凹槽、旋转对称副本、两个分辨率变量、epsilon 技巧的申报）。

## 1. 先把 .scad 读成一张清单

打开 .scad，找到最外层的那一行（通常叫 `bracket()`、`cover()` 或与文件同名），形如：

```openscad
difference() {
    union() { plate_body(); boss(); }
    translate([hole_x, hole_y, 0]) { through_hole(hole_dia); mouth_chamfer(hole_dia, hole_chamfer); }
    translate([csk_x, csk_y, 0]) countersunk_hole(csk_bore, csk_dia);
    pocket_cutter();
    side_bore();
}
```

把它的每个操作数写成一行：**加料还是切除、Z 范围、截面轮廓是什么、倒角是怎么做出来的**。
`bracket` 的清单：

| 操作数 | 加/切 | Z 范围 | 截面轮廓 | 倒角做法 | 内核特征 |
|---|---|---|---|---|---|
| `plate_body()` | 加 | 0 ~ 6 | 圆角 L（`offset(r) polygon`） | `minkowski()` 双圆锥，上下各 0.6 | `ft.Prism` |
| `boss()` | 加 | 6 ~ 9 | 圆 | 圆柱 + 圆锥，顶 0.8 | `ft.Prism` |
| `through_hole` + `mouth_chamfer` | 切 | 贯穿 | 圆 | 孔口 0.5 | `ft.Cylinder` + `ft.mouth_chamfer` |
| `countersunk_hole` | 切 | 贯穿 | 圆 + 锥面 | — | `ft.countersunk_hole` |
| `pocket_cutter` | 切 | 5.2 ~ 6 | 方形 | 口部放样 0.4 | `ft.Pocket` |
| `side_bore` | 切 | 横穿 | — | — | 自定义 `SideBore` |

读的时候盯住三件事，它们决定 STEP 与 OpenSCAD 的渲染是否一致：

1. **分辨率变量。** 全局的 `$fn`；有的文件在模块里另设 `$SMOOTH` 之类（`$fn = $SMOOTH;`）。全部列进
   `FN_VARIABLES`，最粗的那个填 `OWN_SEGMENTS`。它们不影响真实几何，只用于参照网格。这两项在 `new`
   之后、第一次 `meshes` 之前就填好：模板里只有 `$fn`，细网格只提高列进去的变量，`meshes` 会对漏列的变量告警。
2. **epsilon 常量。** `_EPS`、`_OVERSHOOT`、`_DOT`。只起"避免共面"作用时没事；如果它们改变了
   形状（薄板的位置、小方块代替点），OpenSCAD 的渲染就与设计意图差 0.01 mm 量级，要申报
   （`references/how-it-works.md` 第 3 节）。
3. **倒角是怎么做出来的。**

   | 写法 | 对什么轮廓成立 | 内核里 |
   |---|---|---|
   | `hull()` { 中间直壁段，上下薄板 } | **只对凸轮廓**（圆角矩形、圆、长圆、凸多边形） | `ft.Prism(..., chamfer_bottom=c, chamfer_top=c)` |
   | `minkowski()` { 直壁段，`union()` 双圆锥 } | 任何轮廓，含凹角 | 同上 |
   | `cylinder` + `cylinder(d1, d2)` | 圆 | 同上（圆的 `Prism`） |
   | 侧壁 + 口部放样（凹槽） | 任何轮廓 | `ft.Pocket` |

   **`hull()` 遇到凹角会把凹角填掉。** 它取的是所有薄板的凸包：L 形板、带缺口或耳朵的板用这种写法时，
   OpenSCAD 渲染出来的并不是"倒了角的板"，凹角在整个板高上都被填平了。而且 `LEVELS` 检查发现不了
   （凸包的顶点仍是原轮廓的顶点）。症状是：`LEVELS`、`HEIGHTS`、`GENUS` 通过，`VOLUME` 显示 OpenSCAD
   大出上千 mm³，`SURFACE`、`POINTS` 报毫米级的距离，`DEPTH MAPS` 的轮廓差好几个百分点的像素。
   遇到这种 .scad 要停下来告诉用户（见 SKILL.md「不适用时怎么办」），不要自行决定按哪一种几何出图。
   任一轮廓都成立的写法是 `minkowski()`（注意两个圆锥要先 `union()`）。

然后用 `s2s meshes` 的输出核对清单：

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

- 每个特征的起止高度都应该出现在 `HEIGHT` 行里，每一条 `HEIGHT` 行也都应该能归到某个特征。
  多出来的高度说明清单漏了东西；汇总在最后一行里的零星高度是网格在采样倾斜的圆柱面或圆锥面（`bracket`
  的横向孔就是这样），不是特征。
- `genus` 是通孔数。把它和自己清单里"贯穿"的特征数对一下。
- 体积不用自己粗估：`model.py` 写完后 `volumes` 把各特征的体积加起来，按限值与网格的体积比（第 9 节）。

最后一条规则：**加料特征之间不重叠，切除特征之间也不重叠**。凸台"站在"板上（只接触）可以，
孔穿过凹槽底不行。内核用"各特征体积相加减"核对 OCCT 算出的体积，重叠会让体积重复计算而报错。
确实重叠时，把重叠的那几个写成一个自定义特征，由它给出合并后的 `volume()`。

## 2. OpenSCAD 写法与内核积木对照

| OpenSCAD 写法 | 含义 | 内核写法 |
|---|---|---|
| `linear_extrude(h) 形状` | 直棱柱 | `ft.Prism(outline_at, z0, z1)` |
| `hull()` 薄板、`minkowski` 双圆锥 | 上下 45° 倒角的棱柱 | `ft.Prism(..., chamfer_bottom=c, chamfer_top=c)` |
| `cylinder(h, d)` | 圆柱（孔或凸台） | `ft.Cylinder(centre, radius, z0, z1, pad_bottom, pad_top)` |
| `cylinder(h, d1, d2)` | 圆台 | `ft.Cone(centre, r0, r1, z0, z1)` |
| 沉孔（通孔 + 锥面） | 沉孔 | `ft.countersunk_hole(...)`，`clipped` 对应锥面是否在板面截断 |
| `mouth_chamfer` | 孔口 45° 倒角 | `ft.mouth_chamfer(...)` |
| 侧壁 `linear_extrude` + 口部 `hull()` 放样 | 口部 45° 倒角的凹槽 | `ft.Pocket(outline_at, face, depth, chamfer)` |
| `offset(r = R) polygon()` | 多边形向外长 R（凸角变圆弧，凹角外移） | `ol.offset_polygon(vertices, R)` |
| `offset(r = R) square(center = true)` | 圆角矩形 | `ol.rounded_rect_outline(length, width, R)` |
| 两个等圆的 `hull()` | 长圆 | `ol.stadium_between(p1, p2, r)`、`ol.stadium_outline(...)` |
| 若干个不等圆的 `hull()` | 凸包 | `ol.hull_outline(disks, ol.hull_of_disks(disks), shrink)` |
| `hull()` 再减去一个圆（保护体） | 凸包减圆 | `ol.subtract_disk(hull, centre, radius)` |
| `translate([x, y])`、`rotate([0, 0, a])` 作用在二维形状上 | 平移、绕 Z 轴旋转 | `ol.translated(outline, (x, y))`、`ol.rotated(outline, a)` |
| `$fn`、`$SMOOTH` 等 | 只影响网格精度 | 只用于参照网格（`FN_VARIABLES`、`OWN_SEGMENTS`） |

## 3. 轮廓函数（`outlines`）

轮廓是一串首尾相接的元素，沿逆时针方向走、区域在左手边。`scad2step.outlines`（例子里简写成 `ol`）提供：

| 函数 | 说明 |
|---|---|
| `circle(centre, radius)` | 圆 |
| `polygon(points)` | 多边形，顶点逆时针或顺时针都行（内核会摆正） |
| `rounded_rect_outline(length, width, radius, limit=1e-9)` | 以原点为中心的圆角矩形；`radius` 为 0 时就是矩形；圆角最多缩到短边的一半减 `limit`，与 OpenSCAD 的 `rounded_rect` 写法一致 |
| `offset_polygon(vertices, radius)` | OpenSCAD 的 `offset(r = radius) polygon(vertices)`：`radius` 为正向外长（凸角变圆弧、凹角外移保持尖角），为负向内缩（凸角保持尖角、凹角变圆弧）。`radius = R - inset` 就是 `offset(r = R)` 的轮廓向内收缩 `inset` |
| `stadium_between(first, second, radius)` | 以两个点为圆心的等圆长圆 |
| `stadium_outline(centre, heading, reach, radius)` | 同上，给出中心、方向和半长 |
| `hull_of_disks(disks)` | 若干个圆的凸包，返回逆时针的圆弧链；`disks` 是 `((x, y), r)` 的列表 |
| `hull_outline(disks, chain, shrink)` | 凸包的轮廓，所有半径同时减去 `shrink` |
| `subtract_disk(outline, centre, radius)` | 轮廓区域内、圆外的部分：圆穿过轮廓的那一段被换成凹进去的圆弧 |
| `translated(outline, shift)`、`rotated(outline, degrees)` | 平移、绕原点旋转（角度也跟着转） |
| `outline_area(outline)` | 面积，可用于自查 |

**倒角处的轮廓怎么变。** 带倒角的棱柱和带口部倒角的凹槽，都要给出"向内收缩 `inset` 之后的轮廓"，
而且收缩前后的轮廓必须是同一个形状的平行曲线：线段平行移动，圆弧圆心不动、半径减小，元素的个数和顺序不变。

| 收缩前的轮廓 | `outline_at(inset)` |
|---|---|
| 圆角矩形 | `ol.rounded_rect_outline(length - 2*inset, width - 2*inset, max(radius - inset, 0))` |
| `offset(r = R) polygon()` | `ol.offset_polygon(vertices, R - inset)` |
| 圆 | `ol.circle(centre, radius - inset)` |
| 长圆 | `ol.stadium_between(p1, p2, radius - inset)` |
| 不等圆的凸包 | `ol.hull_outline(disks, chain, inset)`（`chain` 不随收缩变，算一次即可） |
| 尖角多边形 | `ol.offset_polygon(vertices, -inset)`（各边平行内移，角仍是尖的） |

## 4. 特征（`scad2step.features`，例子里简写成 `ft`）

每个特征知道三件事：在任一高度它的截面是什么（`curves`）、它带来多少材料（`volume`）、它在布尔的哪一边
（`is_additive`）。OpenSCAD 的切削体都会伸出零件一段（`_OVERSHOOT`），好把口部切干净。`ft.countersunk_hole`、
`ft.mouth_chamfer` 和 `ft.Pocket` 自己带上这段伸出量；`ft.Cylinder` 要你自己给出：
`pad_bottom`、`pad_top` 直接写 `ft.OVERSHOOT, ft.OVERSHOOT`。

| 特征 | 参数 | 对应的 OpenSCAD |
|---|---|---|
| `ft.Prism(outline_at, z0, z1, chamfer_bottom=0, chamfer_top=0, late=0, label=...)` | `outline_at(inset)` 给出向内收缩 `inset` 的轮廓；`late` 见下 | 棱柱、倒角棱柱、圆凸台 |
| `ft.Cylinder(centre, radius, z0, z1, pad_bottom=0, pad_top=0, label=...)` | `z0`~`z1` 是孔在材料里的范围；`pad_*` 是工具伸出材料两端的量 | 直孔 |
| `ft.Cone(centre, r0, r1, z0, z1, extend_top=0, label=...)` | `z0` 处半径 `r0`，`z1` 处半径 `r1`；`extend_top` 让锥面按自己的斜率继续伸到 `z1` 之上 | 圆台 |
| `ft.Pocket(outline_at, face, depth, chamfer, label=...)` | `face` 是凹槽口所在的板面高度；`outline_at(shrink)` 给出向凹槽内收缩 `shrink` 的轮廓 | 口部倒角的凹槽 |
| `ft.countersunk_hole(centre, bore_r, mouth_r, slope, face, thickness, pad=OVERSHOOT, clipped=True, label=...)` → 列表 | `slope` 是锥面的 dr/dz；`clipped=True` 表示锥面在板面处截断，`False` 表示像未截断的 `countersink()` 那样继续外扩 | 沉孔 |
| `ft.mouth_chamfer(centre, radius, chamfer, top, pad=OVERSHOOT, label=...)` → 列表 | `top` 是孔口所在的面；倒角为 0 时返回空列表 | `mouth_chamfer()` |

`late`：OpenSCAD 用 `hull()` 薄板做倒角时，如果中间那块薄板放在直壁段结束之处再往上，圆锥会比设计意图
晚 `_EPS` 开始（`cover` 的长圆凸台就是这样）。`late=values["_EPS"]` 把这件事告诉检查；STEP 里仍是设计意图的 45°。
规律：薄板 `hull()` 的斜面连的是最外侧的两个圈，小轮廓的薄板在大轮廓**上方**（凸台收顶）时圆锥才晚开始，
在**下方**（板体倒角、凹槽口部的放样）时是精确的 45°（`references/how-it-works.md` 第 3 节）。

**闭式体积。** 每个特征的 `volume()` 是它自己那块材料的体积：孔是"底孔 + 锥面多出来的环"，凹槽是
"侧壁段 + 倒角段的积分"。整件的体积 = 加料特征之和 − 切除特征之和，构建时用它核对 OCCT 算出的体积。
所以特征之间不能重叠（第 1 节）。

**孔的 `thickness` 按孔周围材料的高度填，不按切削体的长度。** OpenSCAD 的通孔常常按总厚度写（贯穿到凸台顶），
孔旁边却只有底板那么厚：`ft.Cylinder` 的 `z0`~`z1` 和 `countersunk_hole()` 的 `thickness` 都写材料的那一段
（如底板厚度），工具伸出材料的部分由 `pad` 负责。写成总厚度会让闭式体积多扣一截，构建期的体积核对会报
`OCCT's volume is …, the features add up to …`。

## 5. `crosscheck()`

把 .scad 里派生值的公式**照抄**一遍，返回 `{名字: |OpenSCAD 的值 − 自己算的值|}`：

```python
def crosscheck(values: dict[str, Any]) -> dict[str, float]:
    eps = values["_EPS"]
    expected = {
        "chamfer": max(0.0, min(values["edge_chamfer"], values["thickness"] / 2 - eps)),
        "csk_depth": (values["csk_dia"] - values["csk_bore"]) / 2
        / math.tan(math.radians(values["csk_angle"] / 2)),
    }
    return {name: abs(values[name] - number) for name, number in expected.items()}
```

`dump` 发现差超过 1e-9 就停：要么分段数值读错了，要么公式抄错了，两者都是必须在建模前解决的问题。
`crosscheck()` 用到的每个值都要在 `dump_append.scad` 里有对应的一行 `echo`，否则 `dump` 会指出缺的是哪一个。
没有派生值时返回空字典。

## 6. `model.py` 里的可选项

| 名字 | 默认 | 何时写 |
|---|---|---|
| `FN_VARIABLES`、`OWN_SEGMENTS` | 必填 | 见第 1 节 |
| `HIGH_SEGMENTS` | 1440 | 细网格每个圆的分段数。.scad 里有 `minkowski()` 时渲染很慢，可降到 720。各项检查的限值随这份网格的弦高走，调低只是检查变粗，不会因此失败 |
| `TINY_OVERRIDES` | 无 | epsilon 技巧改变了形状时，如 `{"_EPS": 1e-5, "_DOT": 2e-5}` |
| `ARTEFACT_MM`、`ARTEFACT_MM3` | 无 | OpenSCAD 默认渲染允许偏离意图多少（距离、体积），按 `own`、`hi` 填。`ARTEFACT_MM3` 要算不要猜：一处晚 ε 开始的 45° 倒角多出的材料是一条从 ε 收窄到 0 的环，体积 ≈ 该处的周长 × ε × 倒角高度 ÷ 2；各处加起来，与第一次 `all` 的 `VOLUME hi` 行对得上，才说明偏离都来自已知的技巧。不用手算时，`volumes` 会直接给出该申报的数 |
| `ALLOWED_SURFACES`、`ALLOWED_CURVES` | 平面、圆柱、圆锥；直线、圆、圆锥曲线 | 自定义特征用到球面、圆环面等时加上 |

## 7. 自定义特征

内核只认识上表的几种。别的形状自己写一个类，照 `Feature` 协议给出 `label`、`is_additive`、`curves()`、
`volume()`、`solids()` 五样。下面是 `bracket` 里的横向通孔
（OpenSCAD：`rotate([0, 90, 0]) cylinder(...)`）：

```python
class SideBore:
    is_additive = False                      # 在布尔的哪一边

    def __init__(self, y, z, radius, x_min, x_max):
        self.y, self.z, self.radius = y, z, radius
        self.x_min, self.x_max = x_min, x_max

    @property
    def label(self):
        return f"side bore d={2 * self.radius:g}"   # 输出里叫什么

    def curves(self, z, faithful=False):    # 高度 z 处，它的截面轮廓
        half = math.sqrt(max(self.radius**2 - (z - self.z) ** 2, 0.0))
        return [ol.polygon([(self.x_min, self.y - half), (self.x_max, self.y - half),
                            (self.x_max, self.y + half), (self.x_min, self.y + half)])]

    def volume(self):                       # 它拿掉多少材料
        return math.pi * self.radius**2 * (self.x_max - self.x_min)

    def solids(self):                       # 切削（或加料）用的实体
        from scad2step import brep          # 在这里才导入 FreeCAD，不要在 model.py 顶部
        return [brep.Part.makeCylinder(self.radius, self.x_max - self.x_min,
                                       brep.Vector(self.x_min, self.y, self.z), brep.Vector(1, 0, 0))]
```

要点：

- `curves(z)` 返回的轮廓用于"逐层轮廓"检查：OpenSCAD 网格在这个高度上的每个顶点，都必须落在这些轮廓上。
  孔在两端面上的开口不用管（那里的顶点落在别的特征上），但孔壁与别的面的交线要管：上例中高度 z 处孔壁是
  两条直线 `y = 中心 ± half`，所以返回一个从 `x_min` 拉到 `x_max` 的细长方形。
- `volume()` 只算材料里的部分。横向孔全长都在板子里，所以是整根圆柱。
- `solids()` 返回的是切削用的实体，要覆盖材料里要切掉的整段。上例的孔正好从板子一端穿到另一端，
  两端面就是孔口，所以从 0 到板长即可；要是切削体停在材料里面，就让它伸出材料一些（`ft.OVERSHOOT`）。
- `from scad2step import brep` 放在函数里：`brep` 一导入就加载 FreeCAD，而 `model.py` 也被不加载 FreeCAD 的
  测试导入。
- 用到的面必须在 `ALLOWED_SURFACES` 里（默认只有平面、圆柱面、圆锥面），否则构建时会报错。

## 8. 两个自带例子里的要点

**`bracket`（通用，推荐先读）。**

- 圆角 L 形板是 `offset(r = corner_radius - inset) polygon(corners())`，上下倒角用 `minkowski()` 双圆锥，
  所以 `HIGH_SEGMENTS = 720`；
- 方凹槽是 `offset_polygon(square_corners, -shrink)` 再平移到凹槽中心；
- 沉孔的锥面在 .scad 里用 `intersection()` 截断，所以 `countersunk_hole(...)` 用默认的 `clipped=True`；
- 横向通孔演示了自定义特征 `SideBore` 的完整写法。

**`cover`（最复杂）。** 四处值得看：

- **肾形凹槽**的轮廓是四个圆的凸包减去"腰身圆"：`kidney_outline()` 一共三行（口部是 5 段弧与 5 条线交替）。
  腰身圆与左下、右下圆外切，但切点落在凸包内部，所以它直接穿过凸包的底边留下两个折角——这是 .scad 的真实几何，
  `subtract_disk` 原样保留，在 STEP 里每个肾形凹槽产生两条真实的抛物线边（共 4 条）；
- **旋转对称副本**：右下角的肾形凹槽是左上角那个绕板中心转 180°，直接 `ol.rotated(upper(shrink), 180.0)`，
  不需要写第二遍；
- **双分辨率变量与未截断沉孔**：`FN_VARIABLES = ["$fn", "$SMOOTH"]`，`OWN_SEGMENTS = 64`（取较粗的）；
  M4 沉孔锥面没有截断，所以传 `clipped=False`；
- **epsilon 技巧申报**：凸台倒角比意图晚 `_EPS` 开始（`late=values["_EPS"]`），腰身处也晚 `_EPS`，
  左侧边有两个 `_DOT` 小方块，因此申报了 `TINY_OVERRIDES`、`ARTEFACT_MM`、`ARTEFACT_MM3`。

## 9. 写完之后

先对一次体积（几秒钟，不需要 FreeCAD），再跑完整验证（几分钟）：

```bash
S="<技能目录>"
bash "$S/scripts/s2s" volumes "<模型文件夹>"     # 每个特征的体积、总量，按限值与 OpenSCAD 新渲染的网格相比
bash "$S/scripts/s2s" all "<模型文件夹>"         # 取数值、构建、验证
```

`volumes` 的末行是 `TALLY PASS` 才跑 `all`。`TALLY FAIL` 时上面有 `HINT` 行，分三种情况：

| 输出 | 含义 | 处理 |
|---|---|---|
| `MESH tiny` 在限值内，`MESH hi` 不在 | .scad 的 epsilon 技巧让默认渲染多了或少了这些体积 | 按 `HINT` 给的数写 `ARTEFACT_MM3 = {"hi": …}`，重跑 `volumes` |
| `MESH tiny` 也不在限值内 | `model.py` 读错了 .scad | 对照 `VOLUME` 行逐个核对特征：一个该有几百 mm³ 的孔只有个位数，多半是漏了伸出量（`pad`）；总量小上千，多半是 `hull()` 填平了凹角（第 1 节） |
| 没有 `MESH tiny` 行 | 读错和 epsilon 技巧分不清 | 申报 `TINY_OVERRIDES`，重跑 `volumes` |

`all` 以最后一行为准：`VERDICT PASS` 才继续；`VERDICT FAIL: …` 时上面会有 `HINT` 行说明通常是哪一类问题，
按 SKILL.md「故障排查」处理。
