#!/usr/bin/env python3
"""Phase margin of every amplifier with the stray capacitance of the finished board (KiCad's python + numpy, ngspice 42).

    /usr/bin/python3 hardware/tzdm-ar-3u/test/stray.py [--check]

Without --check it reads the copper, runs the phase margin gate of shared/sim/run.py again and writes stray.json. --check
needs no simulator: it confirms that the record belongs to the present copper and circuit.

The estimate leans to the high side: all capacitance goes to ground, 0.15 pF per mm of track (a 0.2 mm track over a ground
plane 0.2 mm below it has about 0.1, ground beside it adds a little) and 0.5 pF for every pad and via.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 'cad'), str(HERE.parents[1] / 'shared/gen'), str(HERE.parents[1] / 'shared/sim')]
import pcbnew  # noqa: E402

import layout as L  # noqa: E402
import run as S  # noqa: E402

RECORD = HERE / 'stray.json'
TRACK, PAD = 0.15, 0.5               # pF per mm, pF per pad or via
LIMIT = 45.0
SUPPLIES = {'GND', 'VCC', 'VEE', '+5V'}


def strays() -> dict[str, float]:
    """{net: pF} of every signal net."""
    board = pcbnew.LoadBoard(str(HERE.parent / 'cad' / f'{L.VARIANT}.kicad_pcb'))
    out: dict[str, float] = {}
    for t in board.GetTracks():
        a, b = t.GetStart(), t.GetEnd()
        out[t.GetNetname()] = out.get(t.GetNetname(), 0.0) + (PAD if t.GetClass() == 'PCB_VIA' else TRACK * math.hypot(a.x - b.x, a.y - b.y) / 1e6)
    for pad in (p for f in board.GetFootprints() for p in f.Pads()):
        out[pad.GetNetname()] = out.get(pad.GetNetname(), 0.0) + PAD
    return {n: round(v, 2) for n, v in sorted(out.items()) if n in S.NETS.values() and n not in SUPPLIES}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    found = strays()
    if a.check:
        record = json.loads(RECORD.read_text())
        if record['circuit_sha256'] != S.circuit_digest() or record['stray_pF'] != found:
            print('FAIL stray.json belongs to another circuit or other tracks; run test/stray.py')
            return 1
        margins = record['phase_margin']
    else:
        S.LIBRARIES[:] = S.models()
        with ThreadPoolExecutor() as pool:
            margins = S.loop_margins(S.trimmed(), lambda f, items: list(pool.map(f, items)), {(S.node(n), '0'): pf * 1e-12 for n, pf in found.items()})
        RECORD.write_text(json.dumps(dict(circuit_sha256=S.circuit_digest(), stray_pF=found, phase_margin=margins), indent=1) + '\n')
    worst = min(margins, key=margins.get)
    ok = margins[worst] >= LIMIT
    print(f'{"PASS" if ok else "FAIL"} phase margin with the stray capacitance of the tracks: {margins[worst]:.1f} degrees at the worst amplifier ({worst}), limit {LIMIT:g}; '
          f'timing node CAP {found["/envelope/CAP"]:.1f} pF')
    return not ok


if __name__ == '__main__':
    raise SystemExit(main())
