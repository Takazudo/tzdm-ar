# tzdm-ar-3u

Attack-release envelope for Eurorack 3U, 6HP. Jacks: J1 SIG, J2 RISE CV, J3 FALL CV, J4 EOC, J5 STG, J6 ENV, J7 BIP. RV1 is the RISE slider, RV2 FALL, SW1 MODE, SW2 SHAPE, SW3 STAGE and SW4 the TRIG button. The lamps are inside the levers of the sliders. RV3 TIME is a trimmer on the rear. The power header is shrouded. Digital work on physical hold.

- `cad/layout.py` is the only source of the board and panel geometry, including every track and via. After a change, run `/usr/bin/python3 cad/build.py` (KiCad 10.0.9, trimesh), `python3 cad/width_study.py` and `/usr/bin/python3 test/stray.py` (ngspice 42), then commit every file they write. `cad/build.py --renders DIR` also writes pictures to look at.
- `cad/panel.py` holds the names on the panel and the signal path of its lines. Positions come from `layout.py`, the look from `hardware/shared/panel/`.
- The schematics and `cad/tzdm-ar-3u.kicad_pro` come from `hardware/shared/gen/`.
- `cad/fab/` holds Gerbers, drill files, the parts list and the placement file for review only. `cad/assembly/` holds the 3D model.
- `test/check.sh` (needs KiCad) covers the rebuild, design rules, nets and copper isolation, and checks that the phase margin record belongs to the present tracks. `test/offline.sh` (Python standard library) covers the mechanical fit and the placement limits. Both include failing mutations. `python3 test/fit.py --report` prints every value.

## Rules for the layout

- `CAP` stays short, on the rear layer, and away from logic. It gets no test point.
- Inner layer 2 is the ground plane. No track runs on it.
- The matched pair Q1, its op amp and its base resistors stay together, at least 15 mm away from the regulator, the fuses and the power diodes.
- The TIME trimmer stays clear of the power cable.
- The parts were placed and the tracks routed by programs that are not kept. The committed coordinates are the reference; move single parts and tracks by hand and let the checks judge the result.

See the [board page](../../doc/src/content/docs/project/tzdm-ar-3u/index.mdx) for results and holds, and [shared hardware](../shared/README.md) for the board tools.
