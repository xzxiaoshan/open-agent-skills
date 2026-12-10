
// ==== scad-to-step dump: every value the rebuild needs, at full precision ====
// P = a raw parameter, D = a value the .scad derives (its own function is called, so the dump
// shows what OpenSCAD computed).  _s2s_sp prints one number, _s2s_vx a 2-D vector.
echo(str("P length ", _s2s_sp(length)));
echo(str("P width ", _s2s_sp(width)));
echo(str("P leg ", _s2s_sp(leg)));
echo(str("P thickness ", _s2s_sp(thickness)));
echo(str("P corner_radius ", _s2s_sp(corner_radius)));
echo(str("P edge_chamfer ", _s2s_sp(edge_chamfer)));
echo(str("P boss_x ", _s2s_sp(boss_x)));
echo(str("P boss_y ", _s2s_sp(boss_y)));
echo(str("P boss_dia ", _s2s_sp(boss_dia)));
echo(str("P boss_height ", _s2s_sp(boss_height)));
echo(str("P boss_chamfer ", _s2s_sp(boss_chamfer)));
echo(str("P hole_x ", _s2s_sp(hole_x)));
echo(str("P hole_y ", _s2s_sp(hole_y)));
echo(str("P hole_dia ", _s2s_sp(hole_dia)));
echo(str("P hole_chamfer ", _s2s_sp(hole_chamfer)));
echo(str("P csk_x ", _s2s_sp(csk_x)));
echo(str("P csk_y ", _s2s_sp(csk_y)));
echo(str("P csk_bore ", _s2s_sp(csk_bore)));
echo(str("P csk_dia ", _s2s_sp(csk_dia)));
echo(str("P csk_angle ", _s2s_sp(csk_angle)));
echo(str("P pocket_x ", _s2s_sp(pocket_x)));
echo(str("P pocket_y ", _s2s_sp(pocket_y)));
echo(str("P pocket_0 ", _s2s_sp(pocket[0])));
echo(str("P pocket_1 ", _s2s_sp(pocket[1])));
echo(str("P pocket_depth ", _s2s_sp(pocket_depth)));
echo(str("P pocket_chamfer ", _s2s_sp(pocket_chamfer)));
echo(str("P side_y ", _s2s_sp(side_y)));
echo(str("P side_z ", _s2s_sp(side_z)));
echo(str("P side_dia ", _s2s_sp(side_dia)));
echo(str("P _EPS ", _s2s_sp(_EPS)));
echo(str("P _OVERSHOOT ", _s2s_sp(_OVERSHOOT)));
echo(str("P fn ", _s2s_sp($fn)));
echo(str("D chamfer ", _s2s_sp(chamfer())));
echo(str("D boss_chamfer_eff ", _s2s_sp(boss_chamfer_eff())));
echo(str("D pocket_chamfer_eff ", _s2s_sp(pocket_chamfer_eff())));
echo(str("D csk_depth ", _s2s_sp(csk_depth())));
echo(str("D csk_k ", _s2s_sp(tan(csk_angle / 2))));
for (k = [0:5])
    echo(str("D corner_", k, " ", _s2s_vx(corners()[k])));
