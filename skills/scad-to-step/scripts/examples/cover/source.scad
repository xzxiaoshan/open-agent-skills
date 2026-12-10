// ============================================================================
//  端盖 cover · scad-to-step 的自带示例之一
//  A cover plate: a bundled sample of the scad-to-step skill
// ----------------------------------------------------------------------------
//  bracket 示例里的写法都是"规规矩矩"的；这个示例专门放几种容易看走眼的 OpenSCAD 写法，
//  对应的 STEP 仍按设计意图出图，差别在 model.py 里申报：
//      · 长圆凸台用 hull() 薄板做顶部倒角，中间那块薄板放在直壁段结束之处再往上——
//        OpenSCAD 渲染出的倒角比意图晚 _EPS 开始（凸台是凸的，hull() 在这里能用）；
//      · 肾形凹槽 = 四个圆的凸包再减去一个"腰身圆"：腰身圆和左下、右下两个圆外切，
//        但切点落在凸包内部，所以它直接穿过凸包的底边，两端各留一个折角；
//      · 腰身保护体的圆柱伸进倒角区 _EPS，腰身处的倒角晚 _EPS 开始，留下一道小台阶；
//      · 沉孔的锥面没有在板面处截断；
//      · 两个分辨率变量：孔用 $fn，轮廓用 $SMOOTH。
//  尺寸是为这个示例编的通用值。单位 mm，原点在板中心，底面 z = 0，+Z 朝上。
//
//  俯视图（从上往下看）：+X 向右，+Y 向上。
//      · 中间一个斜向的长圆凸台，两端各一个 M8 底孔，凸台正中一个横向的长圆凹槽；
//      · 左上、右下两个对角的肾形凹槽，关于板中心旋转对称；
//      · 左右各一个 M4 沉孔。
//  底面完全平整，只有通孔和外缘倒角。
// ============================================================================

/* [ 板体 Plate ] */
// 长度 X
plate_length = 64;          // [40:1:120]
// 宽度 Y
plate_width = 44;           // [28:1:80]
// 底板厚度（底面到凸台所在的平板面）
plate_thickness = 7;         // [3:0.5:20]
// 四角圆角半径
corner_radius = 5;           // [0:0.5:12]
// 四周边缘 45° 倒角（上、下表面的外缘各一圈）；0 = 不倒角
edge_chamfer = 0.5;          // [0.05:0.05:2]

/* [ 长圆凸台 Boss ] */
// 凸台高度（凸台顶面高出底板表面的落差）
boss_height = 2;             // [0.5:0.1:6]
// 凸台顶面半圆半径（以长轴两端的两个端点为圆心）
boss_top_radius = 8;         // [4:0.5:14]
// 凸台顶面边缘的 45° 倒角；0 = 不倒角
boss_chamfer = 0.6;          // [0:0.05:2]
// 凸台长轴右上端点的 X、Y（相对板中心）
boss_end_ur_x = 11;          // [0:0.5:24]
boss_end_ur_y = 5.5;         // [0:0.5:16]
// 凸台长轴左下端点的 X、Y
boss_end_ll_x = -11;         // [-24:0.5:0]
boss_end_ll_y = -5.5;        // [-16:0.5:0]

/* [ M8 螺纹底孔 Threaded M8 ] */
// 底孔直径（打印后自行攻丝）；孔心在凸台长轴的两个端点
hole_dia = 6.8;              // [3:0.1:7.9]
// 孔口 45° 小倒角；0 = 不倒角
hole_chamfer = 0.4;          // [0:0.05:1]

/* [ M4 沉孔 Countersunk M4 ] */
// 两个 M4 孔的中心距（关于板中心对称）
m4_spacing = 50;             // [30:0.1:110]
m4_hole_dia = 4.5;          // [3:0.1:8]
m4_csk_dia = 9;              // [4:0.1:14]
m4_csk_angle = 90;          // [60:1:120]

/* [ 凹槽 Pockets ] */
// 三个凹槽共同的深度
pocket_depth = 1.2;          // [0.3:0.1:3]
// 三个凹槽口部共同的 45° 倒角；0 = 不倒角
pocket_chamfer = 0.4;        // [0:0.05:1]

/* [ 中间长圆凹槽 Middle pocket ] */
// 长圆的总长（长轴与凸台长轴垂直，中心在凸台正中）
mid_length = 12;             // [4:0.5:24]
// 长圆的宽度
mid_width = 6;               // [2:0.5:12]

/* [ 肾形凹槽（两个对角） Kidney pockets ] */
// 凹槽到左右端面的距离
pocket_margin_side = 4;      // [1:0.5:10]
// 凹槽到前后长边的距离
pocket_margin_long = 4;      // [1:0.5:10]
// 凹槽外接矩形的总长（沿板长方向）
pocket_len = 20;             // [8:0.5:36]
// 凹槽外接矩形的总高
pocket_height = 9;           // [5:0.5:20]
// 四个角的圆弧半径：左上、右上、右下、左下
pocket_r_a = 4;              // [1:0.1:8]
pocket_r_b = 2.5;            // [0.5:0.1:6]
pocket_r_t = 3.5;            // [1:0.1:8]
pocket_r_l = 3;              // [1:0.1:8]
// 腰身圆的半径：同时与左下圆、右下圆外切，圆心自动确定。
// 越小，腰身咬进凹槽越深、两端的折角越大；大到一定程度就不再碰到底边
pocket_waist_radius = 4;     // [1:0.1:10]

/* [Hidden] */
$fn = 64;                   // 孔、圆柱用的分段数
$SMOOTH = 192;              // 凸台、凹槽轮廓用的分段数
_EPS = 0.01;                // 避免共面的微小偏置
_OVERSHOOT = 0.5;           // 切削体伸出板面的长度
_DOT = 0.002;               // hull() 里代表"一个点"的微小方块
_MIN_LAND = 0.3;            // 凹槽到凸台、孔口之间要求的最小平地

// 总高：底面到凸台顶面
function total_height() = plate_thickness + boss_height;

// 凸台长轴的两个端点：右上端、左下端
function boss_end_ur() = [boss_end_ur_x, boss_end_ur_y];
function boss_end_ll() = [boss_end_ll_x, boss_end_ll_y];
// 凸台中心 = 两端点的中点（中间凹槽以它为中心）
function slot_center() = (boss_end_ur() + boss_end_ll()) / 2;
function slot_axis() = let (v = boss_end_ur() - boss_end_ll()) v / norm(v);
// 与凸台长轴垂直的方向（中间凹槽的长轴）
function mid_n() = [-slot_axis()[1], slot_axis()[0]];
function mid_angle() = atan2(mid_n()[1], mid_n()[0]);

// 实际采用的各处倒角
function chamfer() = max(0, min(max(edge_chamfer, 0), plate_thickness / 2 - _EPS));
function boss_chamfer_eff() = max(0, min(max(boss_chamfer, 0), boss_height - _EPS));
function pocket_chamfer_eff() =
    max(0, min(max(pocket_chamfer, 0), pocket_depth - _EPS,
               min(pocket_r_a, pocket_r_b, pocket_r_t, pocket_r_l) - _EPS));
function hole_chamfer_size() = max(0, min(max(hole_chamfer, 0), hole_dia / 2 - _EPS));
// M8 孔在凸台顶面处的开口半径
function opening_radius() = hole_dia / 2 + hole_chamfer_size();
function countersink_depth(d, csk_dia, angle) = (csk_dia - d) / 2 / tan(angle / 2);

// 中间长圆两端半圆的圆心距之半：放不下时自动缩短
function mid_half_straight() =
    min(max((mid_length - mid_width) / 2, 0),
        boss_top_radius - mid_width / 2 - pocket_chamfer_eff() - _MIN_LAND);
// 中间凹槽的口部到它自己中心的距离
function mid_reach() = mid_half_straight() + mid_width / 2 + pocket_chamfer_eff();

// ---------------------------------------------------------------- 板体、孔 ------
// 以原点为中心的圆角矩形（2D）
module rounded_rect(size, radius) {
    r = max(0, min(radius, min(size) / 2 - _EPS));
    offset(r = r)
        square([size[0] - 2 * r, size[1] - 2 * r], center = true);
}

// 上（或下）表面的轮廓：外轮廓向内收缩 c，圆角同步减小
module face_outline(c) {
    rounded_rect([plate_length - 2 * c, plate_width - 2 * c],
                 max(corner_radius - c, 0));
}

// 底板：中间直壁段，上、下表面外缘各一圈 45° 倒角（轮廓是凸的）
module plate_body() {
    c = chamfer();
    hull() {
        translate([0, 0, c])
            linear_extrude(plate_thickness - 2 * c) face_outline(0);
        linear_extrude(_EPS) face_outline(c);                                  // 底面
        translate([0, 0, plate_thickness - _EPS])
            linear_extrude(_EPS) face_outline(c);                              // 平板面
    }
}

// 贯穿底板的直孔
module through_hole(d) {
    translate([0, 0, -_OVERSHOOT])
        cylinder(h = plate_thickness + 2 * _OVERSHOOT, d = d);
}

// 锥形沉孔：孔径 d 沿 angle 锥面扩到平板面处的 csk_dia（锥面不截断）
module countersink(d, csk_dia, angle, z_top) {
    k = tan(angle / 2);
    depth = countersink_depth(d, csk_dia, angle);
    translate([0, 0, z_top - depth])
        cylinder(h = depth + _OVERSHOOT,
                 d1 = d, d2 = d + 2 * k * (depth + _OVERSHOOT));
}

// 从 z_top 表面往下看的 45° 孔口倒角
module mouth_chamfer(d, c, z_top) {
    if (c > 0)
        translate([0, 0, z_top - c])
            cylinder(h = c + _OVERSHOOT, d1 = d, d2 = d + 2 * c + 2 * _OVERSHOOT);
}

module countersunk_m4_hole() {
    through_hole(m4_hole_dia);
    countersink(m4_hole_dia, m4_csk_dia, m4_csk_angle, plate_thickness);
}

// 螺纹底孔：从底面一直穿到凸台顶面的直孔 + 凸台顶面孔口倒角
// （注意不能用 through_hole()：它只穿过底板，到不了凸台顶面）
module threaded_hole() {
    translate([0, 0, -_OVERSHOOT])
        cylinder(h = total_height() + 2 * _OVERSHOOT, d = hole_dia);
    mouth_chamfer(hole_dia, hole_chamfer_size(), total_height());
}

// ---------------------------------------------------------------- 凸台 ----------
// 凸台轮廓：以两个端点为圆心的长圆，半径再向外放 extra
module boss_outline(extra) {
    $fn = $SMOOTH;
    hull() {
        translate(boss_end_ur()) circle(r = boss_top_radius + extra);
        translate(boss_end_ll()) circle(r = boss_top_radius + extra);
    }
}

// 凸台：竖直侧壁 + 顶面边缘 45° 倒角（三块薄板的 hull）
module boss_solid() {
    h = boss_height;
    c = boss_chamfer_eff();
    translate([0, 0, plate_thickness - _EPS])
        hull() {
            linear_extrude(2 * _EPS) boss_outline(c);
            translate([0, 0, h - c + _EPS]) linear_extrude(_EPS) boss_outline(c);
            translate([0, 0, h]) linear_extrude(_EPS) boss_outline(0);
        }
}

// ------------------------------------------------------------- 肾形凹槽 --------
// 局部坐标：原点在凹槽外接矩形的左上角，+X 沿板长向右，-Y 朝板中心（"深度"向下量）。
// s = 轮廓向内收缩量（0 = 口部轮廓；s = 倒角 = 侧壁轮廓）
function k_A() = [pocket_r_a, -pocket_r_a];
function k_B() = [pocket_len - pocket_r_b, -pocket_r_b];
function k_T() = [pocket_len - pocket_r_t, -(pocket_height - pocket_r_t)];
function k_L() = [pocket_r_l, -(pocket_height - pocket_r_l)];
function kidney_disks() = [[k_A(), pocket_r_a], [k_B(), pocket_r_b],
                          [k_T(), pocket_r_t], [k_L(), pocket_r_l]];
function kidney_origin() = [-plate_length / 2 + pocket_margin_side,
                           plate_width / 2 - pocket_margin_long];

// 腰身圆心（局部坐标）：腰身圆同时与"左下圆"和"右下圆"外切，圆心由这两个相切条件确定 ——
// 左下圆心、右下圆心、腰身圆心构成一个三角形，三边长 (rW + rL)、(rT + rW)、两圆心距，
// 用余弦定理求出"左下圆心 → 右下圆心"与"左下圆心 → 腰身圆心"的夹角。
// k_waist_cos() 是这个夹角的余弦；不在 [-1, 1] 内说明这三个半径凑不出这样一个三角形
function k_waist_cos() =
    let (v = k_T() - k_L(), D = norm(v), rho = pocket_waist_radius + pocket_r_l,
         s = pocket_r_t + pocket_waist_radius)
    (rho * rho + D * D - s * s) / (2 * rho * D);
function k_waist_ok() = abs(k_waist_cos()) <= 1;
function k_W() =
    let (v = k_T() - k_L(), rho = pocket_waist_radius + pocket_r_l,
         phi = atan2(v[1], v[0]) - acos(max(-1, min(1, k_waist_cos()))))
    k_L() + rho * [cos(phi), sin(phi)];

// 凸包部分：四个角的圆，半径同时减去 s，外加竖直左边两端的两个小方块；
// 各圆之间的直线段由 hull() 自动生成
module kidney_hull_parts(s) {
    $fn = $SMOOTH;
    hull() {
        translate(k_A()) circle(r = max(pocket_r_a - s, _DOT));
        translate(k_B()) circle(r = max(pocket_r_b - s, _DOT));
        translate(k_T()) circle(r = max(pocket_r_t - s, _DOT));
        translate(k_L()) circle(r = max(pocket_r_l - s, _DOT));
        translate([s, -pocket_r_a]) square(_DOT, center = true);
        translate([s, -(pocket_height - pocket_r_l)]) square(_DOT, center = true);
    }
}

// 腰身保护体（局部原点在腰身圆心）：从切削体里扣掉它，腰身内侧的材料才留下。
// 圆柱 = 侧壁，圆锥 = 腰身口部的 45° 倒角
module waist_guard(ch) {
    rw = pocket_waist_radius + ch;
    over = min(_OVERSHOOT, rw - ch - _EPS);       // 伸出板面的量；圆很小时相应减小，保证圆锥仍是 45°
    union() {
        translate([0, 0, -pocket_depth - _OVERSHOOT])
            cylinder(h = pocket_depth - ch + _OVERSHOOT + _EPS, r = rw, $fn = $SMOOTH);
        translate([0, 0, -ch])
            cylinder(h = ch + over, r1 = rw, r2 = rw - ch - over, $fn = $SMOOTH);
    }
}

// 肾形凹槽切削体（局部 z = 0 在平板面）：侧壁 + 口部 45° 倒角，再减去腰身保护体
module kidney_cutter() {
    ch = pocket_chamfer_eff();
    difference() {
        union() {
            translate([0, 0, -pocket_depth])
                linear_extrude(pocket_depth - ch + _EPS) kidney_hull_parts(ch);
            if (ch > 0)
                hull() {
                    translate([0, 0, -ch]) linear_extrude(_EPS) kidney_hull_parts(ch);
                    linear_extrude(_EPS) kidney_hull_parts(0);
                }
        }
        translate([k_W()[0], k_W()[1], 0]) waist_guard(ch);
    }
}

// 肾形凹槽：左上一个；右下那个是它绕板中心旋转 180°
module kidney_pockets_cut() {
    translate([kidney_origin()[0], kidney_origin()[1], plate_thickness])
        kidney_cutter();
    rotate([0, 0, 180])
        translate([kidney_origin()[0], kidney_origin()[1], plate_thickness])
            kidney_cutter();
}

// --------------------------------------------------------- 中间长圆凹槽 --------
// 中心在原点、长轴沿 X 的长圆，两端半圆向内收缩 s
module mid_stadium(s) {
    $fn = $SMOOTH;
    r = max(mid_width / 2 - s, _EPS);
    hull() {
        translate([-mid_half_straight(), 0]) circle(r = r);
        translate([ mid_half_straight(), 0]) circle(r = r);
    }
}

// 中间凹槽切削体（局部 z = 0 在凸台顶面）
module mid_pocket_cutter() {
    ch = pocket_chamfer_eff();
    union() {
        translate([0, 0, -pocket_depth])
            linear_extrude(pocket_depth - ch + _EPS) mid_stadium(ch);
        if (ch > 0)
            hull() {
                translate([0, 0, -ch]) linear_extrude(_EPS) mid_stadium(ch);
                linear_extrude(_EPS) mid_stadium(0);
            }
    }
}

// ------------------------------------------------------------ 造型校验 --------
module check_parameters() {
    land = _MIN_LAND;
    boss_reach = boss_top_radius + boss_chamfer_eff();
    assert(plate_length > 0 && plate_width > 0 && plate_thickness > 0,
           "板体尺寸必须为正数");
    assert(chamfer() > 0, "edge_chamfer 太小：本示例的板体写法需要 edge_chamfer > 0");
    assert(boss_height > 0 && boss_top_radius > 0, "boss_height / boss_top_radius 必须为正数");
    assert(pocket_depth > 0, "pocket_depth 必须为正数");
    assert(hole_dia > 0 && hole_chamfer_size() < hole_dia / 2, "hole_dia / hole_chamfer 不合理");
    assert(m4_spacing > 0 && m4_hole_dia > 0 && m4_csk_dia > m4_hole_dia, "M4 沉孔的参数不合理");
    assert(countersink_depth(m4_hole_dia, m4_csk_dia, m4_csk_angle) + 0.5 <= plate_thickness,
           "M4 沉孔太深：沉孔以下至少还要留 0.5mm 直孔");

    // ---- 凸台落在平板面以内，M8 孔口和中间凹槽都留在凸台顶面上
    assert(abs(boss_end_ur_x) + boss_reach + land <= plate_length / 2 - chamfer()
           && abs(boss_end_ur_y) + boss_reach + land <= plate_width / 2 - chamfer(),
           "凸台超出平板面：请减小 boss_top_radius / boss_chamfer，或把凸台端点向板内挪");
    assert(boss_top_radius - opening_radius() >= land,
           "M8 孔口超出凸台顶面：请加大 boss_top_radius，或减小孔径 / hole_chamfer");
    assert(boss_top_radius - mid_reach() >= land, "中间凹槽超出凸台顶面：请减小 mid_length / mid_width");
    assert(norm(slot_center() - boss_end_ur()) - mid_reach() - opening_radius() >= land,
           "中间凹槽碰到 M8 孔口：请减小 mid_length");

    // ---- M4 沉孔：到板边、到凸台都至少留 0.3
    assert(m4_spacing / 2 + m4_csk_dia / 2 + 0.3 <= plate_length / 2 - chamfer(),
           "M4 沉孔太靠近板边（或 m4_spacing 太大）");
    for (sx = [-1, 1])
        for (e = [boss_end_ur(), boss_end_ll()])
            assert(norm([sx * m4_spacing / 2, 0] - e) - m4_csk_dia / 2 - boss_reach >= 0.3,
                   "凸台碰到 M4 沉孔：请减小凸台，或把 M4 孔向外挪");

    // ---- 肾形凹槽
    // 到板边留平地；两个对角的凹槽互不相碰；不压到 M4 沉孔
    assert(pocket_margin_side >= chamfer() + pocket_chamfer_eff() + 0.2
           && pocket_margin_long >= chamfer() + pocket_chamfer_eff() + 0.2,
           "肾形凹槽会碰到外缘倒角：请加大 pocket_margin_side / pocket_margin_long");
    assert(2 * (pocket_margin_long + pocket_height) + 0.5 <= plate_width,
           "pocket_height 太大：两个对角的肾形凹槽会互相碰到");
    assert(pocket_height + pocket_margin_long + pocket_chamfer_eff() + m4_csk_dia / 2 + 0.3
               <= plate_width / 2,
           "肾形凹槽碰到 M4 沉孔：请加大 plate_width，或减小 pocket_height / m4_csk_dia");
    // 四个圆各占外接矩形的一个角（每个圆的直径都不超过矩形的边长）
    assert(2 * pocket_r_a <= pocket_len && 2 * pocket_r_a <= pocket_height + 0.2
           && 2 * pocket_r_b <= pocket_height + 0.2 && 2 * pocket_r_t <= pocket_height + 0.2
           && 2 * pocket_r_l <= pocket_height + 0.2 && 2 * pocket_r_t <= pocket_len
           && 2 * pocket_r_l <= pocket_len,
           "四个圆放不进外接矩形：请调整 pocket_len / pocket_height 或各半径");
    // 四个圆的圆心到凸台两端都留平地（凸台两端的半径最大）
    for (twin = [0, 1])
        for (d = kidney_disks())
            for (e = [boss_end_ur(), boss_end_ll()]) {
                p = twin ? -(kidney_origin() + d[0]) : kidney_origin() + d[0];
                assert(norm(p - e) - d[1] - boss_reach - pocket_chamfer_eff() >= land,
                       "肾形凹槽碰到凸台：请减小凹槽，或加大 pocket_margin_*");
            }
    // 腰身圆凑得出来，并且穿过凸包的底边（否则凹槽没有折角，这个示例就没意思了）
    assert(k_waist_ok(),
           "腰身圆凑不出来：请调整 pocket_waist_radius 或各圆的位置");
    assert(k_W()[1] + pocket_waist_radius >= -pocket_height + 0.3,
           "腰身圆没有咬进底边：请减小 pocket_waist_radius");
}

// ---------------------------------------------------------------- 成品 ------
module cover() {
    difference() {
        union() {
            plate_body();
            boss_solid();
        }
        for (sx = [-1, 1])
            translate([sx * m4_spacing / 2, 0, 0])
                countersunk_m4_hole();
        translate([boss_end_ur_x, boss_end_ur_y, 0]) threaded_hole();
        translate([boss_end_ll_x, boss_end_ll_y, 0]) threaded_hole();
        kidney_pockets_cut();
        translate([slot_center()[0], slot_center()[1], total_height()])
            rotate(mid_angle()) mid_pocket_cutter();
    }
}

check_parameters();
cover();
