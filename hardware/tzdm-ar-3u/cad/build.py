#!/usr/bin/env python3
"""Write every generated file from layout.py (KiCad's python + trimesh).

    /usr/bin/python3 hardware/tzdm-ar-3u/cad/build.py [--renders DIR]

--renders also writes KiCad pictures to DIR. They are for looking at and are not committed.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
CAD = Path(__file__).resolve().parent
sys.path[:0] = [str(CAD), str(CAD.parents[1] / 'shared/gen'), str(CAD.parents[1] / 'shared/panel')]
import pcbnew  # noqa: E402

import board_tools as T  # noqa: E402
import exports as X  # noqa: E402
import layout as L  # noqa: E402
import model_geometry as G  # noqa: E402
import panel_art as A  # noqa: E402
from panel import PANEL as FACE  # noqa: E402

PCB, PANEL = CAD / f'{L.VARIANT}.kicad_pcb', CAD / f'{L.VARIANT}-panel.kicad_pcb'
# The inner ground plane reaches every ground pad with two spokes or more; the outer pours only help it.
ONE_SPOKE = '(rule "one spoke is enough beside the ground plane" (condition "(A.Type == \'Zone\' && A.Layer != \'In2.Cu\') || (B.Type == \'Zone\' && B.Layer != \'In2.Cu\')") (constraint min_resolved_spokes 1))\n'
LAYERS = {L.F: pcbnew.F_Cu, L.IN1: pcbnew.In1_Cu, L.IN2: pcbnew.In2_Cu, L.B: pcbnew.B_Cu}


def draw_board():
    board = T.new_board(L.BOARD_T, L.VARIANT, L.REVISION, len(L.LAYERS))
    T.place_parts(board, L.VARIANT, L.positions())
    (x0, x1), (y0, y1) = L.BOARD_X, L.BOARD_Y
    T.outline(board, x0, y0, x1, y1)
    tracks, vias = L.copper()
    for net, layer, width, points in tracks:
        T.track(board, net, points, LAYERS[layer], width)
    for net, x, y in vias:
        T.via(board, net, x, y)
    T.gnd_pour(board, x0 + L.POUR_INSET, y0 + L.POUR_INSET, x1 - L.POUR_INSET, y1 - L.POUR_INSET, layers=LAYERS.values())
    silk(board)
    return board


# Names of the panel parts and the TIME trimmer, each beside or behind its part: (text, x, y, angle)
LABELS = [
    ('SIG', 6.32, 62.4, 0),
    ('RISE CV', 4.2, 73.47, 90),
    ('FALL CV', 23.38, 76.5, 0),
    ('EOC', 6.72, 89.7, 0),
    ('STG', 26.1, 89.88, 90),
    ('ENV', 6.65, 103.35, 0),
    ('BIP', 23.45, 103.8, 0),
    ('RISE', 6.6, 32.28, 90),
    ('FALL', 23.25, 32.28, 90),
    ('MODE', 16.8, 16.45, 90),
    ('SHAPE', 16.8, 32.7, 90),
    ('STAGE', 16.8, 48.9, 90),
    ('TRIG', 23.1, 62.22, 90),
    ('TIME', 3, 77.55, 0),
    ('CW +', 3.12, 84.15, 0),
    ('tzdm-ar-3u r1', 22.55, 55.65, 0),
]
# Test points are existing pads. A short line leads from the name to its pad: (x, y, angle, line start, line end)
TEST_POINTS = {
    'VCC': (20.75, 102.02, 90, (20.35, 100.20), (19.70, 99.85)),
    'VEE': (9.25, 70.3, 0, (9.45, 71.16), (9.45, 71.47)),
    '+5V': (19.98, 16.9, 0, (21.90, 16.65), (22.21, 16.65)),
    'GND': (6.88, 64.55, 0, (8.46, 65.40), (8.49, 65.72)),
    'GATE': (13.1, 48.02, 90, (12.24, 48.08), (11.93, 48.08)),
    'UP': (21.82, 78.1, 0, (20.40, 78.08), (20.09, 78.08)),
    'TOP': (25.45, 38.1, 0, (26.65, 37.24), (26.65, 36.89)),
    'BOT': (25.9, 16.8, 0, (24.90, 17.65), (24.90, 17.85)),
    'READY': (2, 40.52, 90, (2.61, 43.21), (2.74, 43.54)),
    'ENV_CORE': (2, 91.42, 90, (2.71, 95.51), (2.95, 95.80)),
    'VB1': (17.85, 76.65, 0, (16.05, 77.21), (15.73, 77.29)),
}


def silk(board):
    rear = pcbnew.B_SilkS
    for text, x, y, angle in LABELS:
        T.text(board, text, x, y, angle=angle)
    for name, (x, y, angle, start, end) in TEST_POINTS.items():
        T.text(board, name, x, y, angle=angle)
        T.line(board, rear, start, end)
    T.text(board, '-12 V RED', 14.9, 109.035)
    T.text(board, 'STRIPE', 4.75, 106.85, angle=90)
    T.text(board, '+12 V', 25.6, 107.0, angle=90)
    T.text(board, 'PANEL TOP', 14.9, 10.65)
    for wing in (-0.7, 0.7):
        T.line(board, rear, (9.5, 10.2), (9.5 + wing, 11.1))


def draw_panel():
    if faults := A.check(FACE):
        raise SystemExit('FAIL panel print: ' + '; '.join(faults))
    panel = T.new_board(L.PANEL_T, f'{L.VARIANT} panel', L.REVISION)
    T.outline(panel, 0, 0, L.PANEL_W, L.PANEL_H)
    for part in FACE.parts:
        if part.window:
            A.window_on(panel, part)
        else:
            T.npth(panel, f'B{part.ref}', part.x, part.y, L.BORES[T.spec.placed()[part.ref]['footprint']], part.ref)
    A.screws_on(panel, FACE)
    A.print_on(panel, FACE)
    return panel


def write(board, path: Path = PCB) -> None:
    T.save(board, path, T.INTERLOCKED_JACKS + ONE_SPOKE)


def build() -> None:
    write(draw_board())
    T.panel_project(PANEL.with_suffix('.kicad_pro'))
    T.save(draw_panel(), PANEL, None)


def export() -> None:
    drawings, fab = CAD / 'drawings', CAD / 'fab'
    drawings.mkdir(exist_ok=True)
    fab.mkdir(exist_ok=True)
    X.gerbers(PCB, fab / 'gerber')
    X.gerbers(PANEL, fab / 'panel-gerber')
    X.bom(PCB, fab / f'{L.VARIANT}-bom.csv')
    X.placement(PCB, fab / f'{L.VARIANT}-placement.csv')
    X.check_placement(PCB, fab / f'{L.VARIANT}-bom.csv', fab / f'{L.VARIANT}-placement.csv')
    X.assembly_drawing(PCB, drawings / f'{L.VARIANT}-assembly.svg', L.VARIANT,
                       ['Rear parts are seen from the back. The button goes on after the board has been cleaned.', 'Fit the button before the panel, and do not wash it.'])
    X.layer_svg(PCB, drawings / 'board-front-copper.svg', 'F.Cu,Edge.Cuts')
    X.layer_svg(PCB, drawings / 'board-in1-copper.svg', 'In1.Cu,Edge.Cuts')
    X.layer_svg(PCB, drawings / 'board-in2-copper.svg', 'In2.Cu,Edge.Cuts')
    X.layer_svg(PCB, drawings / 'board-rear-copper.svg', 'B.Cu,Edge.Cuts', mirror=True)
    (drawings / 'panel-front.svg').write_text(A.svg(FACE))
    G.write_glb(PCB, A.meshes(FACE, L.BOARD_T + G.FRONT_Z), CAD / f'assembly/{L.VARIANT}-assembly.glb', X.parts(PCB), L.BOARD_T, L.PANEL_T,
                nuts=A.nut_colours(FACE))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--renders', type=Path)
    a = ap.parse_args()
    build()
    export()
    if a.renders:
        a.renders.mkdir(parents=True, exist_ok=True)
        for pcb, name in ((PCB, 'board'), (PANEL, 'panel')):
            for side, view in (('top', 'front'), ('bottom', 'rear')):
                X.render(pcb, a.renders / f'{name}-{view}.png', side, 600, 1800)


if __name__ == '__main__':
    main()
