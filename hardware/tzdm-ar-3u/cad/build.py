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
    ('SIG', 7.68, 55.95, 0),
    ('RISE CV', 4.92, 72, 0),
    ('FALL CV', 26.85, 70.18, 90),
    ('EOC', 5.08, 84.3, 0),
    ('STG', 22.38, 83.7, 0),
    ('ENV', 7.65, 98.6, 90),
    ('BIP', 22.25, 98.55, 0),
    ('RISE', 7.68, 23.55, 0),
    ('FALL', 20.42, 21.45, 0),
    ('MODE', 3.75, 40.6, 90),
    ('SHAPE', 16.2, 34.35, 90),
    ('STAGE', 26.25, 41.55, 90),
    ('TRIG', 23.52, 54.45, 0),
    ('RISE', 7.68, 10.65, 0),
    ('FALL', 21.92, 10.65, 0),
    ('TIME', 4.8, 76.5, 90),
    ('CW +', 3.58, 82.5, 0),
    ('K', 4.7, 10.9, 0),
    ('K', 19.3, 12.05, 0),
    ('tzdm-ar-3u r1', 28.8, 68.45, 90),
]
# Test points are existing pads. A short line leads from the name to its pad: (x, y, angle, line start, line end)
TEST_POINTS = {
    'VCC': (24.6, 105.35, 0, (26.42, 105.54), (26.69, 105.54)),
    'VEE': (12.8, 100.75, 0, (11.12, 100.07), (10.86, 99.90)),
    '+5V': (26.18, 14.95, 0, (27.37, 15.80), (27.37, 16.07)),
    'GND': (25.38, 36.2, 0, (24.35, 35.34), (24.35, 35.09)),
    'GATE': (5.85, 58.68, 90, (6.71, 58.78), (7.12, 58.78)),
    'UP': (20.15, 67.08, 90, (19.30, 65.97), (19.03, 65.93)),
    'TOP': (18.65, 28.7, 0, (19.38, 27.85), (19.38, 27.54)),
    'BOT': (27.65, 30.35, 0, (28.70, 29.50), (28.70, 29.23)),
    'READY': (25.58, 47.55, 0, (24.62, 48.41), (24.62, 48.66)),
    'ENV_CORE': (14.22, 20.2, 0, (18.36, 19.58), (18.64, 19.46)),
    'VB1': (10.5, 75.1, 90, (10.35, 73.55), (10.35, 73.28)),
}


def silk(board):
    rear = pcbnew.B_SilkS
    for text, x, y, angle in LABELS:
        T.text(board, text, x, y, angle=angle)
    for name, (x, y, angle, start, end) in TEST_POINTS.items():
        T.text(board, name, x, y, angle=angle)
        T.line(board, rear, start, end)
    T.text(board, 'PANEL', 15.0, 12.5)
    T.text(board, 'TOP', 15.0, 14.0)
    for wing in (-0.7, 0.7):
        T.line(board, rear, (15.0, 10.5), (15.0 + wing, 11.4))
    # The pin 1 ring of the header stands between RED and STRIPE.
    T.text(board, '-12 V RED', 14.9, 109.035)
    T.text(board, 'STRIPE', 6.9, 109.01)
    T.text(board, '+12 V', 22.7, 109.01)
    for ref in L.LAMPS:                                 # the front also needs the lamp polarity, the lamps are soldered by hand
        x, y, _ = L.LAMPS[ref]
        T.text(board, 'K', x - 3.35, y, layer=pcbnew.F_SilkS)


def draw_panel():
    if faults := A.check(FACE):
        raise SystemExit('FAIL panel print: ' + '; '.join(faults))
    panel = T.new_board(L.PANEL_T, f'{L.VARIANT} panel', L.REVISION)
    T.outline(panel, 0, 0, L.PANEL_W, L.PANEL_H)
    for ref, (x, y, _) in L.FRONT.items():
        T.npth(panel, f'B{ref}', x, y, L.BORES[T.spec.placed()[ref]['footprint']], ref)
    for ref, (x, y) in L.FIX.items():
        A.slot_on(panel, ref, x, y, L.FIX_L, L.FIX_D)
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
