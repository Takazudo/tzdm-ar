#!/usr/bin/env python3
"""Board checks with KiCad: rebuild, design rules, nets, copper isolation and failing mutations.

    /usr/bin/python3 hardware/tzdm-ar-3u/test/board.py
"""
from __future__ import annotations

import filecmp
from pathlib import Path
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[3]
VARIANT = 'tzdm-ar-3u'
SOURCES = {'layout.py', 'panel.py', 'build.py', 'width_study.py', 'width-study.md', 'fp-lib-table', 'sym-lib-table',
           f'{VARIANT}.kicad_pro', f'{VARIANT}.kicad_sch', 'power.kicad_sch', 'logic.kicad_sch', 'speed.kicad_sch', 'envelope.kicad_sch'}


def tree(cad: Path) -> set[str]:
    return {f.relative_to(cad).as_posix() for f in cad.rglob('*') if f.is_file() and f.suffix not in ('.pyc', '.kicad_prl', '.lck')}


def main() -> int:
    committed = REPO / 'hardware' / VARIANT / 'cad'
    with tempfile.TemporaryDirectory() as d:
        shutil.copytree(REPO / 'hardware', Path(d) / 'hardware')
        cad = Path(d) / 'hardware' / VARIANT / 'cad'
        for name in tree(cad) - SOURCES:
            (cad / name).unlink()
        sys.path[:0] = [str(cad), str(cad.parent / 'test')]
        import build as B
        import copper
        T, L = B.T, B.L

        B.build()
        B.export()
        if tree(cad) != tree(committed):
            raise SystemExit(f'FAIL generated files differ: {sorted(tree(cad) ^ tree(committed))}')
        _, changed, errors = filecmp.cmpfiles(cad, committed, sorted(tree(cad)), shallow=False)
        if changed or errors:
            raise SystemExit(f'FAIL rebuild differs from the committed files: {changed + errors}')
        print(f'PASS rebuild: {len(tree(cad) - SOURCES)} generated files are identical, with the assembly model and part lists')

        placed = B.X.parts(B.PCB)
        listed = {row.split(',')[0] for row in (cad / f'fab/{VARIANT}-placement.csv').read_text().splitlines()[1:]}
        if listed != {r for r, p in placed.items() if p['footprint'] not in T.spec.THROUGH_FP | T.spec.FRONT_FP}:
            raise SystemExit('FAIL the placement file does not list exactly the rear surface-mount parts')

        import verify
        nets = T.spec.nets()
        findings = (T.drc(B.PCB) + T.drc(B.PANEL, parity=False) + verify.check_nets(VARIANT, T.pad_nets(B.PCB))
                    + copper.check(B.PCB, nets))
        if findings:
            raise SystemExit('FAIL\n  ' + '\n  '.join(findings))
        print('PASS design rules with schematic parity: 0 violations, 0 unconnected; pad nets pass the circuit rules')
        print(f'PASS copper traced without net names: {len(set(nets.values()) - {None})} separate nets, every open pin alone, one unbroken ground plane')

        front, inner, plane, rear = B.LAYERS.values()
        tip = lambda n: L.JACKS[f'J{n}'][1] + B.G.pads(T.spec.JACK_FP)['T']['at'][1]

        def bridge(net, *points, layer=front):  # drawn on one net, so only its copper tells
            return lambda pcb: T.track(pcb, net, points, layer)

        def cut(net, *layers):
            def change(pcb):
                for t in list(pcb.GetTracks()):
                    if t.GetNetname() == net and t.GetClass() == 'PCB_TRACK' and t.GetLayer() in layers:
                        pcb.Delete(t)
            return change

        def no_ground(pcb):
            for z in list(pcb.Zones()):
                if z.GetLayer() == plane:
                    pcb.Delete(z)

        jack = L.spec.nets()
        faults = {'a bridge from SIG to RISE CV': (bridge(jack['J1', 'T'], (L.LEFT, tip(1)), (3.0, tip(1) + 2), (3.0, tip(2) - 2), (L.LEFT, tip(2))), jack['J1', 'T']),
                  'a cut timing node': (cut('/envelope/CAP', rear), '/envelope/CAP'), 'a cut base of the matched pair': (cut('/speed/VB1', rear), '/speed/VB1'),
                  'chips without their negative supply': (cut('VEE', inner, rear), 'VEE'), 'a cut feedback net': (cut('/envelope/ENV_FB', rear), '/envelope/ENV_FB'),
                  'a missing ground plane': (no_ground, 'ground plane covers'),
                  'a track through the ground plane': (bridge(T.spec.GND, (2.0, 60.0), (28.0, 60.0), layer=plane), 'a track runs on the ground plane')}
        for label, (change, want) in faults.items():
            pcb = B.draw_board()
            change(pcb)
            B.write(pcb)
            seen, rules = [f for f in copper.check(B.PCB, nets) if want in f], T.drc(B.PCB)
            if not seen or not (rules or 'plane' in want):
                raise SystemExit(f'FAIL accepts {label}: copper {seen}, design rules {len(rules)}')
            print(f'PASS rejects {label}: {seen[0]}; design rules report {len(rules)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
