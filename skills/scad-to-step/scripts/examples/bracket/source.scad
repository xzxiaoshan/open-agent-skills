// ============================================================================
//  L 形支架 bracket · scad-to-step 的通用示例
//  An L-shaped bracket: the worked example of the scad-to-step skill
// ----------------------------------------------------------------------------
//  特征刻意选得杂一些，好覆盖常见的 OpenSCAD 写法：
//      · offset(r) 倒圆角的多边形板（外凸角是圆弧，内角保持尖角）；
//      · 上下两圈 45° 倒角：minkowski() 把中间直壁段和一个 45° 双圆锥求和（见 plate_body 的说明）；
//      · cylinder + cone 做的圆凸台，顶部 45° 倒角；
//      · 带孔口倒角的通孔、沉孔（锥面在板面处截断）；
//      · 口部 45° 倒角的方凹槽；
//      · 一个沿 X 轴横穿底边的通孔（内核没有现成的特征，model.py 里自定义了一个）。
//  单位 mm。原点在板子左下角以内 corner_radius 处（见 corners()），底面 z = 0，+Z 朝上。
// ============================================================================

/* [ 板体 Plate ] */
// 底边长度（沿 X）
length = 60;          // [30:1:120]
// 总高（沿 Y）
width = 40;           // [20:1:80]
// 两条腿的宽度
leg = 22;             // [10:1:40]
// 板厚
thickness = 6;        // [2.5:0.5:20]
// 外凸角的圆角半径（offset(r)）
corner_radius = 4;    // [0:0.5:10]
// 上下表面的外缘 45° 倒角；0 = 不倒角
edge_chamfer = 0.6;   // [0.05:0.05:2]

/* [ 圆凸台 Boss ] */
// 凸台中心
boss_x = 32;          // [10:0.5:50]
boss_y = 11;          // [5:0.5:18]
// 凸台直径、高度
boss_dia = 14;        // [6:0.5:30]
boss_height = 3;      // [0.5:0.1:10]
// 凸台顶部外缘的 45° 倒角；0 = 不倒角
boss_chamfer = 0.8;   // [0:0.05:2]

/* [ 通孔 Bore ] */
// 孔心（在竖着的这条腿上）
hole_x = 11;          // [5:0.5:18]
hole_y = 33;          // [26:0.5:36]
hole_dia = 6.5;       // [2:0.1:12]
// 板面处的孔口 45° 倒角；0 = 不倒角
hole_chamfer = 0.5;   // [0:0.05:1]

/* [ 沉孔 Countersunk hole ] */
// 孔心
csk_x = 11;           // [5:0.5:18]
csk_y = 23.5;        // [19:0.5:28]
// 通孔直径、沉孔锥面外径、锥角
csk_bore = 5.3;       // [2:0.1:9]
csk_dia = 10;         // [4:0.1:16]
csk_angle = 90;       // [60:1:120]

/* [ 方凹槽 Pocket ] */
// 凹槽中心、边长 [X, Y]
pocket_x = 50;        // [40:0.5:56]
pocket_y = 11;        // [5:0.5:18]
pocket = [14, 12];    // [0:0.5:20]
// 铣削深度
pocket_depth = 0.8;   // [0.3:0.1:3]
// 口部 45° 倒角；0 = 不倒角
pocket_chamfer = 0.4; // [0:0.05:1]

/* [ 横向通孔 Side bore ] */
// 沿 X 轴横穿底边的孔：中心的 Y、Z 和直径
side_y = 11;          // [5:0.5:18]
side_z = 2.9;         // [1:0.1:5]
side_dia = 3.6;       // [1:0.1:8]

/* [Hidden] */
$fn = 48;             // 圆的分段数
_EPS = 0.01;          // 避免共面的微小偏置
_OVERSHOOT = 0.5;     // 切削体伸出板面的长度

// 实际采用的倒角：不小于 0，且不超过板厚的一半、凹槽深度和边长的一半
function chamfer() = max(0, min(edge_chamfer, thickness / 2 - _EPS));
function boss_chamfer_eff() = max(0, min(boss_chamfer, boss_height - _EPS));
function pocket_chamfer_eff() =
    max(0, min(pocket_chamfer, pocket_depth - _EPS, min(pocket) / 2 - _EPS));
function csk_depth() = (csk_dia - csk_bore) / 2 / tan(csk_angle / 2);

// 缩进 corner_radius 的尖角 L：外凸的角由 offset(r = corner_radius) 倒圆，内凹的角保持尖角
function corners() = [
    [corner_radius, corner_radius], [length - corner_radius, corner_radius],
    [length - corner_radius, leg - corner_radius], [leg + corner_radius, leg - corner_radius],
    [leg + corner_radius, width - corner_radius], [corner_radius, width - corner_radius]];

// 板在某个高度的轮廓：offset(r = corner_radius - inset)，倒角处向内收缩 inset
module face(inset) offset(r = max(corner_radius - inset, 0)) polygon(corners());

// 板体：中间直壁段 + 上下两圈 45° 倒角。
// 这里不用常见的 hull() 薄板写法：hull() 取的是凸包，L 形的凹角会在整个板高上被填掉
// （薄板倒角只对凸轮廓成立）。minkowski() 把中间直壁段（截面 face(c)）和一个 45° 的双圆锥
// 求和，任一高度 z 的截面就是 face(c) 向外长 z：倒角处轮廓向内收缩 (c - z)，凹角处也一样对。
// （minkowski() 会把所有子对象依次求和，所以两个圆锥必须先 union 成一个双圆锥；直壁段放在
//   z = 0 处，加上双圆锥的 2c 高度正好是板厚。）
module plate_body() {
    c = chamfer();
    minkowski() {
        linear_extrude(thickness - 2 * c) face(c);
        union() {
            cylinder(r1 = 0, r2 = c, h = c);
            translate([0, 0, c]) cylinder(r1 = c, r2 = 0, h = c);
        }
    }
}

// 圆凸台：圆柱 + 顶部 45° 圆锥
module boss() {
    c = boss_chamfer_eff();
    translate([boss_x, boss_y, thickness - _EPS]) {
        cylinder(h = boss_height - c + _EPS, d = boss_dia);
        if (c > 0)
            translate([0, 0, boss_height - c + _EPS]) cylinder(h = c, d1 = boss_dia, d2 = boss_dia - 2 * c);
    }
}

// 贯穿整个板厚的直孔
module through_hole(d) {
    translate([0, 0, -_OVERSHOOT]) cylinder(h = thickness + 2 * _OVERSHOOT, d = d);
}

// 板面处的 45° 孔口倒角
module mouth_chamfer(d, c) {
    if (c > 0)
        translate([0, 0, thickness - c]) cylinder(h = c + _OVERSHOOT, d1 = d, d2 = d + 2 * c + 2 * _OVERSHOOT);
}

// 沉孔：通孔 + 锥面，锥面在板面处被截断（不再向板面以上外扩）
module countersunk_hole(d, head) {
    k = tan(csk_angle / 2);
    depth = csk_depth();
    through_hole(d);
    intersection() {
        translate([0, 0, thickness - depth])
            cylinder(h = depth + _OVERSHOOT, d1 = d, d2 = d + 2 * k * (depth + _OVERSHOOT));
        translate([0, 0, thickness - depth - _OVERSHOOT])
            cylinder(h = depth + 2 * _OVERSHOOT, d = head);
    }
}

// 方凹槽：侧壁向内收缩 pocket_chamfer_eff()，口部一圈 45° 倒角
module pocket_cutter() {
    ch = pocket_chamfer_eff();
    translate([pocket_x, pocket_y, thickness])
        union() {
            translate([0, 0, -pocket_depth])
                linear_extrude(pocket_depth - ch + _EPS) offset(delta = -ch) square(pocket, center = true);
            if (ch > 0)
                hull() {
                    translate([0, 0, -ch]) linear_extrude(_EPS) offset(delta = -ch) square(pocket, center = true);
                    linear_extrude(_EPS) square(pocket, center = true);
                }
        }
}

// 横向通孔：圆柱绕 Y 轴转 90 度，沿 X 轴横穿整块板
module side_bore() {
    translate([-_OVERSHOOT, side_y, side_z])
        rotate([0, 90, 0]) cylinder(h = length + 2 * _OVERSHOOT, d = side_dia);
}

module check_parameters() {
    assert(chamfer() > 0, "edge_chamfer 太小或板厚太薄：本示例的板体写法需要 edge_chamfer > 0");
    assert(2 * corner_radius < min(length, leg, width), "corner_radius 太大");
    assert(boss_chamfer_eff() < boss_height, "boss_chamfer 太大");
    assert(csk_depth() < thickness, "沉孔比板还深");
    assert(pocket_chamfer_eff() > 0, "pocket_chamfer 太小");
    // 孔口、凹槽口到板边至少 0.3（从板的倒角内沿量起），特征彼此之间也至少 0.3
    edge = chamfer() + 0.3;
    assert(hole_x - hole_dia / 2 - hole_chamfer >= edge, "通孔太靠板边");
    assert(width - hole_y - hole_dia / 2 - hole_chamfer >= edge, "通孔太靠板边");
    assert(hole_y - hole_dia / 2 - hole_chamfer - (csk_y + csk_dia / 2) >= 0.3, "通孔与沉孔太近");
    assert(csk_x - csk_dia / 2 >= edge, "沉孔太靠板边");
    assert(csk_y - csk_dia / 2 >= edge && csk_y + csk_dia / 2 <= width - edge, "沉孔太靠板边");
    assert(boss_x + boss_dia / 2 <= length - edge && boss_dia / 2 <= leg - edge, "凸台超出平板面");
    assert(pocket_x + pocket[0] / 2 + pocket_chamfer_eff() <= length - edge, "凹槽太靠板边");
    assert(pocket_y + pocket[1] / 2 + pocket_chamfer_eff() <= leg - edge, "凹槽太靠板边");
    assert(pocket_x - pocket[0] / 2 - pocket_chamfer_eff() - (boss_x + boss_dia / 2) >= 0.3, "凹槽碰到凸台");
    assert(thickness - pocket_depth - (side_z + side_dia / 2) >= 0.3, "横向孔会打穿凹槽底");
    assert(side_z - side_dia / 2 >= edge, "横向孔太靠板底");
}

module bracket() {
    difference() {
        union() { plate_body(); boss(); }
        translate([hole_x, hole_y, 0]) { through_hole(hole_dia); mouth_chamfer(hole_dia, hole_chamfer); }
        translate([csk_x, csk_y, 0]) countersunk_hole(csk_bore, csk_dia);
        pocket_cutter();
        side_bore();
    }
}

check_parameters();
bracket();
