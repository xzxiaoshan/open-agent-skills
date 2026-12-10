
// ==== scad-to-step dump: every value the rebuild needs, at full precision ====
// _s2s_sp prints one number, _s2s_vx a 2-D vector, each as 4 chunks that together hold
// every digit OpenSCAD knows.  Start a line with P for a raw parameter, with D for a value
// the .scad derives (call its own functions: the dump then shows what OpenSCAD computed,
// not what the formulas were read to mean).  Replace the three lines below.
echo(str("P plate_length ", _s2s_sp(plate_length)));
echo(str("D chamfer ", _s2s_sp(chamfer())));
echo(str("D boss_centre ", _s2s_vx(boss_centre())));
