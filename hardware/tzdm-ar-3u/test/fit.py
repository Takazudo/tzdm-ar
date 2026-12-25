#!/usr/bin/env python3
"""Mechanical fit and placement of the committed board and panel files. Standard library only.

    python3 hardware/tzdm-ar-3u/test/fit.py [--mutate] [--report]

Positions are read back from the .kicad_pcb files, not from layout.py. Every limit below is a calculation from drawings,
maximum part heights and project trial values; none of it is fit proof.
"""
from __future__ import annotations

import argparse
import copy
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
CAD = HERE.parent / 'cad'
sys.path[:0] = [str(CAD), str(HERE.parents[1] / 'shared/gen')]
import layout as L  # noqa: E402
import model_geometry as G  # noqa: E402
import spec  # noqa: E402
from core import child, children, parse  # noqa: E402

JACK, SLIDER, TOGGLE, BUTTON, POWER = (G.P[k] for k in ('jack', 'slider', 'toggle', 'button', 'power'))
ORIGIN = 100.0          # board_tools.ORIGIN, which needs pcbnew to import
BODY_TOL = JACK['tolerance']
SLIDER_TOL = 0.25       # Bourns, each side of the body: +/-0.5 on the size
TOGGLE_TOL = TOGGLE['tolerance'] / 2  # each side of the body
BUTTON_TOL = 0.10       # trial, each side of the body
AXIS_ERR = 0.10         # part or card placement error, as used for tzdm-ao
ROUTE_TOL = 0.20        # routed board edge
BORE_TOL = 0.10
CARD_MAX_H = 110.0
EDGE_COPPER = 0.30
HOLE_TO_HOLE = 0.45
SCREW_HEAD_D = 6.0      # trial M3 oval head
PLUG_D, PLUG_D_WIDE = 8.0, 10.0  # trial plug barrels; only the first is a limit
PLUG_ALLOW = 0.6        # combined barrel diameter and position allowance, as used for tzdm-ao
SLIDER_LENGTH_TOL = 0.5 # Bourns, on the body depth, the lever height and the terminals
LEVER_TOL = 0.05        # Bourns, each side of the lever: +/-0.1 on the size
LEVER_OUT = 4.0         # trial: slider lever left in front of the panel for a finger
FINGER = 4.0            # trial room for a finger, as used for tzdm-osc and tzdm-sh
LEVER_ANGLE = 15.0      # trial; the toggle drawing prints no angle
LEVER_SWING = math.tan(math.radians(LEVER_ANGLE)) * TOGGLE['lever_h']
WEB_MIN = 1.0           # trial panel material beside a hole
SLOT_WEB_MIN = 0.5      # trial panel material between a screw slot and the panel side
PANEL_T_TOL = 0.10      # relative
NUT_TOL = 0.10
SPARE_THREAD_MIN = 0.3  # trial: the whole nut is on the thread, with some thread left
TOGGLE_SPARE_MIN = 0.4  # trial, for the toggles: the nut is fully on the thread
STEM_TOL = 0.1          # C&K, height; also used for the stem diameter
STEM_OUT = 0.8          # trial: the pressed stem still stands out of the panel this much
SLOT = L.HP * L.HP_PITCH
SLOT_SIDE = (SLOT - L.PANEL_W) / 2  # half of the gap to the next panel
RAIL_Y = 9.0            # trial: rails and their screws stay above this line and below its mirror image
SOCKET_TOL = 0.075      # half of the +/-0.15 on the socket width and length
SOLDER_GAP = 0.35       # trial room between a courtyard and a pad that is soldered by hand
SHROUD_TOL = 0.15       # XUNPU drawing: +/-0.30 on the length, half of it here; the width has half as much
SIDE_GAP = 0.2          # trial room between a rear part and the side of the shroud
DECOUPLING_MAX = 3.0    # brief: 100 nF within 3 mm of the supply pin
NEAR_MAX = 7.0          # trial: feedback and timing parts to their pins
PAIR_MAX = 12.0         # trial: base resistors to the matched pair
WARM_APART = 15.0       # trial: matched pair to the regulator, fuses and Schottky diodes
TRIM_FREE = 10.0        # trial room between the TIME trimmer and the plugged power cable
CAP_MAX = 8.0           # trial track length of the timing node
CAP_APART = 0.6         # trial distance from the timing node to a track of a logic net on its own layer
LOGIC = ('GATE', 'GATE_N', 'GATE_D', 'CLK', 'UP', 'UP_N', 'CLR_N', 'PRE_N', 'REL_N', 'PEAK_N', 'TOP', 'BOT', 'TOP_N', 'BOT_N', 'RISE_N', 'FALL_N',
         'STAGE_N', 'EOC', 'EOC_N', 'STG', 'READY', 'ASR', 'ASR_N', 'LOOP', 'IDLE_D', 'EOC_DRV', 'STG_DRV')
WARM = ('U4', 'F1', 'F2', 'D1', 'D2')


def _rect(tree):
    xs, ys = [], []
    for s in children(tree, 'gr_line'):
        if child(s, 'layer')[1] == 'Edge.Cuts':
            for p in (child(s, 'start'), child(s, 'end')):
                xs.append(float(p[1]) - ORIGIN)
                ys.append(float(p[2]) - ORIGIN)
    return ('rect', min(xs), min(ys), max(xs), max(ys))


def _windows(tree) -> list:
    """Bounding boxes of the closed openings inside the outline, from left to right."""
    point = lambda p: tuple(round(float(v) - ORIGIN, 3) for v in p[1:3])
    pieces = [[point(q) for k in ('start', 'mid', 'end') if (q := child(s, k))] for kind in ('gr_line', 'gr_arc') for s in children(tree, kind) if child(s, 'layer')[1] == 'Edge.Cuts']
    loops: list[set] = []
    for piece in pieces:
        joined = [l for l in loops if l & {piece[0], piece[-1]}]
        loops = [l for l in loops if l not in joined] + [set(piece).union(*joined)]
    boxes = sorted((min(x), min(y), max(x), max(y)) for l in loops for x, y in [zip(*l)])
    return [('rect', *b) for b in boxes if b[0] > 0]


def _parts(tree):
    out = {}
    for fp in children(tree, 'footprint'):
        name = {p[1]: p[2] for p in children(fp, 'property')}
        at = [float(v) for v in child(fp, 'at')[1:]]
        ref = name['Reference']
        out[ref] = dict(ref=ref, x=at[0] - ORIGIN, y=at[1] - ORIGIN, rot=(at + [0.0])[2], value=name['Value'],
                        rear=child(fp, 'layer')[1] == 'B.Cu', footprint=fp[1].split(':')[-1],
                        nets={p[1]: (child(p, 'net') or [''])[-1] for p in children(fp, 'pad')},
                        drill=[float(child(p, 'drill')[1]) for p in children(fp, 'pad') if child(p, 'drill') and child(p, 'drill')[1] != 'oval'],
                        slot=[tuple(map(float, child(p, 'drill')[2:4])) for p in children(fp, 'pad') if child(p, 'drill') and child(p, 'drill')[1] == 'oval'])
    return out


def _tracks(tree) -> dict[str, list]:
    """{net without its sheet: [(start, end, width, layer)]}."""
    out: dict[str, list] = {}
    for t in children(tree, 'segment'):
        a, b = (tuple(float(v) - ORIGIN for v in child(t, k)[1:]) for k in ('start', 'end'))
        out.setdefault(child(t, 'net')[1].split('/')[-1], []).append((a, b, float(child(t, 'width')[1]), child(t, 'layer')[1]))
    return out


def read() -> dict:
    """Everything the checks need, from the two board files."""
    board, panel = (parse((CAD / f'{L.VARIANT}{s}.kicad_pcb').read_text()) for s in ('', '-panel'))
    thickness = lambda t: float(child(child(t, 'general'), 'thickness')[1])
    holes, parts = _parts(panel), _parts(board)
    sliders = sorted((r for r, p in parts.items() if p['footprint'] == spec.SLIDER_FP), key=lambda r: parts[r]['x'])
    return dict(card=_rect(board), face=_rect(panel), card_t=thickness(board), panel_t=thickness(panel), tracks=_tracks(board), parts=parts,
                windows=dict(zip(sliders, _windows(panel), strict=True)),
                bores={p['value']: (p['x'], p['y'], p['drill'][0]) for r, p in holes.items() if r.startswith('B')},
                fix={r: (round(p['x'], 3), round(p['y'], 3), *p['slot'][0]) for r, p in holes.items() if r.startswith('H')})


def inside(shape, rect) -> float:
    """Smallest distance from a shape to the inside of a rectangle; negative when it sticks out."""
    if shape[0] == 'circle':
        r = shape[3] / 2
        shape = ('rect', shape[1] - r, shape[2] - r, shape[1] + r, shape[2] + r)
    return min(shape[1] - rect[1], shape[2] - rect[2], rect[3] - shape[3], rect[4] - shape[4])


def solids(d: dict) -> list[dict]:
    """Every body, terminal, joint and cable envelope of the module in board coordinates."""
    return [f for p in d['parts'].values() for f in G.placed_features(p, d['card_t'], d['panel_t'])]


def pad(p: dict, name: str):
    return G.place(G.pad_shape(name, p['footprint']), p['x'], p['y'], p['rot'], p['rear'])


def pads(p: dict) -> list:
    return [pad(p, n) for n in G.pads(p['footprint'])]


def middle(shape) -> tuple[float, float]:
    return (shape[1], shape[2]) if shape[0] == 'circle' else ((shape[1] + shape[3]) / 2, (shape[2] + shape[4]) / 2)


def length(d: dict, net: str) -> float:
    return sum(math.dist(a, b) for a, b, *_ in d['tracks'][net])


def _segment_gap(s, t) -> float:
    """Edge to edge distance of two straight tracks."""
    (a, b, w, _), (c, e, v, _) = s, t
    side = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    if side(a, b, c) * side(a, b, e) < 0 and side(c, e, a) * side(c, e, b) < 0:
        return -(w + v) / 2

    def point(p, q, r):
        dx, dy = r[0] - q[0], r[1] - q[1]
        k = ((p[0] - q[0]) * dx + (p[1] - q[1]) * dy) / ((dx * dx + dy * dy) or 1)
        k = min(1.0, max(0.0, k))
        return math.hypot(p[0] - q[0] - k * dx, p[1] - q[1] - k * dy)
    return min(point(a, c, e), point(b, c, e), point(c, a, b), point(e, a, b)) - (w + v) / 2


def apart(d: dict, one: str, two: str) -> float:
    """Smallest gap between the tracks of two nets on the same layer."""
    return min((_segment_gap(s, t) for s in d['tracks'][one] for t in d['tracks'].get(two, ()) if s[3] == t[3]), default=math.inf)


def supply_pins() -> list[tuple[str, str, str, str]]:
    """(chip, supply pin, capacitor, its pin) from the roles in the circuit source."""
    nets, out = spec.nets(), []
    logic = {'U5', 'U6', 'U7', 'U8', 'U9', 'U10', 'U11'}  # one supply, one capacitor
    for ref, part in spec.placed().items():
        words = part['Role'].split()
        if words[-1] == 'decoupling':
            chip, rail = words[:2]
            its = next(pin for (r, pin), net in nets.items() if r == ref and net == rail)
            power = {'U1': ('4', '11'), 'U2': ('4', '11'), 'U3': ('11', '6'), 'U12': ('13', '4'), 'U11': ('16',)}.get(chip, ('8', '14') if chip in logic else ())
            out += [(chip, pin, ref, its) for pin in power if nets.get((chip, pin)) == rail]
    return out


def measure(d: dict) -> list[tuple[str, float, float, str]]:
    """(check, nominal, what is left after the allowance, meaning of the allowance). Left over below 0 fails."""
    rows = []

    def row(name, nominal, allowance, why):
        rows.append((name, round(nominal, 3) + 0.0, round(nominal - allowance, 3) + 0.0, why))

    parts, card, face, every = d['parts'], d['card'], d['face'], solids(d)
    of = lambda fp: {r: p for r, p in parts.items() if p['footprint'] == fp}
    jacks, sliders, toggles = of(spec.JACK_FP), of(spec.SLIDER_FP), of(spec.TOGGLE_FP)
    button = of(spec.BUTTON_FP)
    front = {**jacks, **sliders, **toggles, **button}
    f = {(s['ref'], s['name']): s for s in every}
    shape = lambda ref, name: f[ref, name]['shape']
    gap = lambda one, two: min((G.clearance(a, b) for ra, a in one for rb, b in two if ra != rb), default=math.inf)
    named = lambda refs, *names: [(r, shape(r, n)) for r in refs for n in names]
    copper = lambda refs: [(r, c) for r in refs for c in pads(parts[r])]
    terminals = lambda refs: [(s['ref'], s['shape']) for s in every if s['ref'] in refs and s['name'].startswith('terminal')]

    # Parts on the front of the board
    row('jack body to the next jack body', gap(named(jacks, 'body'), named(jacks, 'body')), 2 * BODY_TOL + 2 * AXIS_ERR, 'body 0.15 and position 0.10, both jacks')
    row('jack body to the next jack pad copper', gap(named(jacks, 'body'), copper(jacks)), BODY_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('slider body to the next slider body', gap(named(sliders, 'body'), named(sliders, 'body')), 2 * SLIDER_TOL + 2 * AXIS_ERR, 'bodies 0.25, position 0.10, both')
    row('slider body to another kind of body', gap(named(sliders, 'body'), named([*jacks, *toggles, *button], 'body') + named(jacks, 'sleeve-tab')), SLIDER_TOL + BODY_TOL + 2 * AXIS_ERR, 'bodies 0.25 and 0.15, position 0.10 both')
    row('toggle body to the next toggle body', gap(named(toggles, 'body'), named(toggles, 'body')), 2 * TOGGLE_TOL + 2 * AXIS_ERR, 'bodies 0.125, position 0.10, both')
    row('toggle body to another kind of body', gap(named(toggles, 'body'), named([*jacks, *button], 'body')), TOGGLE_TOL + BODY_TOL + 2 * AXIS_ERR, 'bodies 0.125 and 0.15, position 0.10 both')
    row('button body to another body', gap(named(button, 'body'), named([*jacks, *sliders, *toggles], 'body')), BUTTON_TOL + BODY_TOL + 2 * AXIS_ERR, 'bodies 0.10 and 0.15, position 0.10 both')
    row('body to the button pads', gap(named([*jacks, *sliders, *toggles], 'body'), copper(button)), BODY_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('body to another part\'s pad copper', min(gap(named(jacks, 'body'), copper([*sliders, *toggles, 'P1'])), gap(named([*toggles, *button], 'body'), copper([*front, 'P1']))),
        BODY_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('slider body to another part\'s pad copper', gap(named(sliders, 'body'), copper([*front, 'P1'])), SLIDER_TOL + AXIS_ERR, 'body 0.25, position 0.10')
    row('hole of one part to a hole of the next', gap(terminals([*front, 'P1']), terminals([*front, 'P1'])), HOLE_TO_HOLE, 'hole to hole 0.45')
    row('pad copper to the card edge', min(inside(c, card) for _, c in copper(parts)), EDGE_COPPER, 'copper to edge 0.30')
    row('front bodies inside the card', min(inside(s, card) for _, s in named(front, 'body')), SLIDER_TOL, 'body 0.25 at most')

    # Card and panel outline
    sides = lambda s: min(s[1] - face[1], face[3] - s[3])
    row('card height below 110', CARD_MAX_H - (card[4] - card[2]), ROUTE_TOL, 'routed edge 0.20')
    row('card inside the 30.48 slot', sides(card) + SLOT_SIDE, ROUTE_TOL + AXIS_ERR, 'routed edge 0.20, position 0.10')
    row('card away from the rails', min(card[2] - RAIL_Y, (face[4] - RAIL_Y) - card[4]), ROUTE_TOL / 2 + AXIS_ERR, 'trial rail line 9.0 from both panel ends, edge 0.10, position 0.10')
    row('panel width inside 6HP', SLOT - (face[3] - face[1]), 0.0, 'none')

    # Panel holes
    if set(d['bores']) != set(front) - set(sliders) or set(d['windows']) != set(sliders) or {r: h[2:] for r, h in d['fix'].items()} != dict.fromkeys(L.FIX, (L.FIX_L, L.FIX_D)):
        raise SystemExit('FAIL panel holes do not match the front parts and two screw slots')
    hole = lambda r: d['bores'][r][:2] if r in d['bores'] else middle(d['windows'][r])
    off = lambda r: max(abs(a - parts[r][k]) for a, k in zip(hole(r), 'xy'))
    row('panel hole centre to part axis (0.01 limit)', 0.01 - max(map(off, front)), 0.0, 'none')
    radial = lambda refs, dia: min((d['bores'][r][2] - dia) / 2 - off(r) for r in refs)
    row('jack thread in its panel hole, radial', radial(jacks, JACK['thread_d']), (BORE_TOL + BODY_TOL) / 2 + AXIS_ERR, 'hole 0.10 and thread 0.15 on diameter, position 0.10')
    row('jack step beyond the edge of its panel hole, at the corners', math.hypot(JACK['step_w'], JACK['step_l']) / 2 - max(d['bores'][r][2] for r in d['bores'] if r.startswith('J')) / 2,
        (L.JACK_BORE_D - JACK['thread_d'] + BORE_TOL) / 2 + BODY_TOL + 0.5, 'thread at the side of its hole 0.55, step 0.15, trial 0.5')
    row('toggle thread in its panel hole, radial', radial(toggles, TOGGLE['bushing_d']), BORE_TOL / 2 + 2 * AXIS_ERR, 'hole 0.10 on diameter, position 0.20; the major diameter is a maximum')
    row('button stem in its panel hole, radial', radial(button, BUTTON['stem_d']), (BORE_TOL + STEM_TOL) / 2 + 2 * AXIS_ERR, 'hole 0.10 and stem 0.10 on diameter, position 0.20')
    spare = lambda axis: min((d['windows'][r][3 + axis] - d['windows'][r][1 + axis]) / 2 - half[axis] - off(r) for r in sliders)
    half = SLIDER['lever_w'] / 2, (SLIDER['travel'] + SLIDER['lever_base_l']) / 2
    row('slider lever to the side of its slot', spare(0), BORE_TOL / 2 + LEVER_TOL + 2 * AXIS_ERR, 'slot 0.05, lever 0.05, position 0.20')
    row('slider lever to the end of its slot', spare(1), BORE_TOL / 2 + LEVER_TOL + SLIDER_TOL + 2 * AXIS_ERR, 'slot 0.05, lever 0.05, travel 0.25, position 0.20; lever with its 6.6 foot')
    row('toggle washer wider than its hole', min(TOGGLE['washer_d'] - d['bores'][r][2] for r in toggles), BORE_TOL + 1.0, 'hole 0.10, trial 1.0')
    circle = lambda x, y, dia: ('circle', x, y, dia)
    bores = [circle(*h) for h in d['bores'].values()]
    slots = [('rect', x - length / 2, y - width / 2, x + length / 2, y + width / 2) for x, y, length, width in d['fix'].values()]
    pairs = lambda shapes: min(G.clearance(a, b) for i, a in enumerate(shapes) for b in shapes[:i])
    openings = bores + list(d['windows'].values())
    row('panel material beside a hole', min(inside(h, face) for h in openings), WEB_MIN - BORE_TOL / 2, 'trial minimum 1.0')
    row('panel material beside a screw slot', min(inside(s, face) for s in slots), SLOT_WEB_MIN + BORE_TOL / 2, 'trial minimum 0.5 at the round end of the slot')
    row('panel material between holes', pairs(openings + slots), WEB_MIN, 'trial minimum 1.0')

    # In front of the panel
    heads = [circle(x + k * (length - width) / 2, y, SCREW_HEAD_D) for x, y, length, width in d['fix'].values() for k in (-1, -0.5, 0, 0.5, 1)]    # anywhere along the slot
    nuts, toggle_nuts = ([s for _, s in named(refs, part)] for refs, part in ((jacks, 'washer'), (toggles, 'nut')))
    stems, slides = [s for _, s in named(button, 'stem')], slide_sweeps(d)
    plugs = {w: [circle(p['x'], p['y'], w) for p in jacks.values()] for w in (PLUG_D, PLUG_D_WIDE)}
    levers = lever_sweeps(d)
    across = lambda one, two: min(G.clearance(a, b) for a in one for b in two)
    edge = lambda s: sides(('rect', s[1] - s[3] / 2, 0, s[1] + s[3] / 2, 0))
    row('screw head inside the panel sides, middle of the slot', min(sides(('rect', x - SCREW_HEAD_D / 2, 0, x + SCREW_HEAD_D / 2, 0)) for x, *_ in d['fix'].values()), AXIS_ERR, 'position 0.10')
    row('screw head to a washer, slider slot or 8 mm plug', across(heads, nuts + toggle_nuts + list(d['windows'].values()) + plugs[PLUG_D]), PLUG_ALLOW, 'trial 0.6')
    row('washer inside the panel sides', min(map(edge, nuts + toggle_nuts)), AXIS_ERR, 'position 0.10')
    row('toggle nut to the next toggle nut', pairs(toggle_nuts), 2 * AXIS_ERR + 0.5, 'position 0.10 both, trial 0.5 for the wall of a tool')
    row('slider lever to a washer', across(slides, nuts + toggle_nuts), AXIS_ERR * 2 + LEVER_TOL, 'position 0.10 both, lever 0.05')
    row('slider lever to the next slider lever', pairs(slides), FINGER, 'trial 4.0 for a finger')
    row('slider lever to an 8 mm plug', across(slides, plugs[PLUG_D]), FINGER, 'trial 4.0 for a finger, over the whole travel')
    row('slider lever to the button stem', across(slides, stems), FINGER, 'trial 4.0 for a finger')
    row('toggle lever to a slider lever', across(levers, slides), FINGER, f'trial 4.0 for a finger, lever at {LEVER_ANGLE:.0f} degrees')
    row('toggle lever to an 8 mm plug', across(levers, plugs[PLUG_D]), FINGER, f'trial 4.0 for a finger, lever at {LEVER_ANGLE:.0f} degrees')
    row('toggle lever to the next lever', pairs(levers), FINGER, 'trial 4.0 for a finger')
    row('toggle lever to the button stem', across(levers, stems), FINGER, 'trial 4.0 for a finger')
    row('button stem to an 8 mm plug', across(stems, plugs[PLUG_D]), FINGER, 'trial 4.0 for a finger')
    row('8 mm plug to the next plug', pairs(plugs[PLUG_D]), PLUG_ALLOW, 'trial 0.6')
    xs = lambda refs: [p['x'] for p in refs.values()]
    row('8 mm plug to a plug of the same module next door', min(xs(jacks)) + SLOT - max(xs(jacks)) - PLUG_D, PLUG_ALLOW, 'trial 0.6')
    row('slider lever to a slider lever of the same module next door', min(xs(sliders)) + SLOT - max(xs(sliders)) - SLIDER['lever_w'], FINGER, 'trial 4.0 for a finger')
    row('toggle lever to a lever of the same module next door', min(xs(toggles)) + SLOT - max(xs(toggles)) - TOGGLE['lever_d'], FINGER, 'trial 4.0 for a finger')

    # Rear parts, header and cable
    package = [(s['ref'], s['shape']) for s in every if s['name'] == 'package']
    by_hand = [r for r in front if r not in button] + ['P1']
    shroud, cable = shape('P1', 'insulator'), shape('P1', 'idc-socket')
    row('rear part to a pad soldered by hand', gap(package, copper(by_hand)), SOLDER_GAP, 'trial 0.35 from the courtyard')
    row('rear part to the next rear part', gap(package, package), 0.0, 'courtyards, none')
    row('rear parts inside the card', min(inside(s, card) for _, s in package), 0.0, 'courtyards, none')
    row('shroud inside the card', inside(shroud, card), SHROUD_TOL + AXIS_ERR, 'body 0.15, position 0.10')
    row('shroud to a pad soldered from the rear', gap([('P1', shroud)], copper([r for r in by_hand if r != 'P1'])), SHROUD_TOL / 2 + SOLDER_GAP, 'body 0.075, trial 0.35')
    row('rear part beside the shroud', gap(package, [('P1', shroud)]), SHROUD_TOL + SIDE_GAP, 'body 0.15, trial 0.2')
    row('tallest surface-mount part below the shroud', POWER['body_depth'] - max(G.HEIGHTS[p['footprint']] + p.get('raised', 0) for p in parts.values() if p['footprint'] in G.HEIGHTS), 1.0, 'maximum part height, trial 1.0')
    hit = G.conflicts(every)
    row('colliding bodies, terminals and cable in this module' + (f' ({hit[0]})' if hit else ''), -float(len(hit)), 0.0, 'none')
    shift = lambda s: ('rect', s[1] + SLOT, s[2], s[3] + SLOT, s[4]) if s[0] == 'rect' else ('circle', s[1] + SLOT, *s[2:])
    hit = [c for c in G.conflicts(every + [dict(s, ref='next ' + s['ref'], shape=shift(s['shape'])) for s in every]) if c.count('next ') == 1]
    row('collisions with the same module next door' + (f' ({hit[0]})' if hit else ''), -float(len(hit)), 0.0, 'none')
    row('cable socket inside the panel sides', sides(cable), SOCKET_TOL + AXIS_ERR, 'socket 0.075, position 0.10')
    row('cable socket above the lower rail line', face[4] - RAIL_Y - cable[4], SOCKET_TOL + AXIS_ERR, 'socket 0.075, position 0.10')
    row('TIME trimmer away from the plugged power cable', gap([(r, s) for r, s in package if r == 'RV3'], [('P1', cable)]), TRIM_FREE, 'trial 10')

    # Electrical placement
    to = lambda ref, pin, other, its: math.dist(middle(pad(parts[ref], pin)), middle(pad(parts[other], its)))
    row('100 nF within 3 mm of its supply pin', DECOUPLING_MAX - max(G.clearance(pad(parts[a], m), pad(parts[b], n)) for a, m, b, n in supply_pins()), 0.0, 'between pad edges')
    near = (('U1', '2', 'C51', '2'), ('U1', '6', 'C52', '2'), ('U1', '9', 'C53', '2'), ('U1', '13', 'C54', '2'), ('U2', '2', 'C82', '2'), ('U2', '6', 'C84', '2'),
            ('U11', '14', 'C17', '1'), ('U11', '15', 'C17', '2'), ('U3', '5', 'C81', '1'), ('U2', '3', 'C81', '1'))
    row('feedback and timing capacitors within 7 mm of their pins', NEAR_MAX - max(to(*r) for r in near), 0.0, 'pad centres')
    centre = lambda r: (parts[r]['x'], parts[r]['y'])
    bases = [r for r, p in parts.items() if r[0] in 'RC' and {'VB1', 'VB2', 'I_EXP_E', 'I_EXP_REF'} & {n.split('/')[-1] for n in p['nets'].values()}]
    row('resistors and capacitors of the exponential converter close to the matched pair', PAIR_MAX - max(math.dist(centre('Q1'), centre(r)) for r in bases), 0.0, 'part centres')
    row('matched pair away from the warm parts', min(math.dist(centre('Q1'), centre(r)) for r in WARM), WARM_APART, 'trial 15 between part centres')
    row('timing node CAP shorter than 8 mm', CAP_MAX - length(d, 'CAP'), 0.0, 'all tracks of the net')
    row('timing node CAP on the rear layer only', 0.0 if {t[3] for t in d['tracks']['CAP']} == {L.B} else -1.0, 0.0, 'none')
    row('timing node CAP away from logic tracks on its layer', min(apart(d, 'CAP', n) for n in LOGIC), CAP_APART, 'trial 0.6')
    up = lambda p: middle(pad(p, '3'))[1] < middle(pad(p, '2'))[1] < middle(pad(p, '1'))[1]
    last = lambda p, pin: p['nets'][pin].split('/')[-1]
    row('contact 3 of every toggle at the top', 0.0 if all(up(p) and (last(p, '1'), last(p, '3')) == LEVER[r] for r, p in toggles.items()) else -1.0, 0.0,
        'up is ASR, curved and RISE if the lever points at the closed contact')
    row('sliders with the 5 V end at the top and the lamp anode at pin B',
        min(middle(pad(p, '1'))[1] - middle(pad(p, '3'))[1] if last(p, '3') == '+5V' and p['nets']['1'] == p['nets']['E'] == spec.GND and last(p, 'B').endswith('_B') and 'unconnected' in p['nets']['L']
            else -1.0 for p in sliders.values()), 0.0, 'terminal 1 is on GND, so up is longer; the dummy pin L stays free')

    # Stack
    row('drawn panel thickness', 0.001 - abs(d['panel_t'] - L.PANEL_T), 0.0, 'none')
    row('drawn card thickness', 0.001 - abs(d['card_t'] - L.BOARD_T), 0.0, 'none')
    row('shortest terminal beyond the card rear', min(p['terminal_len'] for p in (JACK, TOGGLE, POWER)) - d['card_t'], 0.25 + d['card_t'] * 0.1 + 0.5,
        'terminal 0.25, card 10 %, trial 0.5 solder length')
    row('shortest slider terminal beyond the card rear', SLIDER['terminal_len'] - d['card_t'], SLIDER_LENGTH_TOL + d['card_t'] * 0.1 + 0.5, 'terminal 0.50, card 10 %, trial 0.5 solder length')
    row('jack bodies seat on the panel before the sliders', G.FRONT_Z - SLIDER['body_depth'], BODY_TOL + SLIDER_LENGTH_TOL, 'bodies 0.15 and 0.50')
    row('jack bodies seat on the panel before the toggles', G.FRONT_Z - TOGGLE['body_depth'], BODY_TOL, 'jack body 0.15; the toggle body has another 0.25')
    row('button body behind the panel', G.FRONT_Z - BUTTON['body_depth'] - BUTTON['rivet_h'], BODY_TOL + 1.0, 'jack body 0.15, trial 1.0')
    for t in (L.PANEL_T,):
        tol = BODY_TOL + t * PANEL_T_TOL
        row(f'spare jack thread in front of the nut, {t} panel', JACK['bushing_h'] - JACK['collar_h'] - t - JACK['washer_h'] - JACK['nut_h'],
            tol + NUT_TOL + SPARE_THREAD_MIN, 'thread 0.15, panel 10 %, nut 0.10, trial 0.3 left')
        row(f'spare toggle thread in front of the nut, {t} panel', TOGGLE['body_depth'] + TOGGLE['bushing_h'] - G.FRONT_Z - t - TOGGLE['washer_h'] - TOGGLE['nut_h'],
            tol + TOGGLE['tolerance'] + NUT_TOL + TOGGLE_SPARE_MIN, 'jack 0.15, toggle 0.25, panel 10 %, nut 0.10, trial 0.4 left')
        out = SLIDER['body_depth'] + SLIDER['lever_h'] - G.FRONT_Z - t
        row(f'slider lever in front of the panel, {t} panel', out, tol + 2 * SLIDER_LENGTH_TOL + LEVER_OUT, 'jack 0.15, panel 10 %, slider body and lever 0.50 each, trial 4.0 for a finger')
        row(f'lamp window of the lever in front of the panel, {t} panel', out - SLIDER['window_h'], tol + 2 * SLIDER_LENGTH_TOL, 'jack 0.15, panel 10 %, slider body and lever 0.50 each')
        row(f'pressed button in front of the panel, {t} panel', BUTTON['height'] - BUTTON['travel'] - G.FRONT_Z - t, tol + STEM_TOL + STEM_OUT,
            'jack body 0.15, panel 10 %, stem 0.10, trial 0.8 left')
    return rows


LEVER = {'SW1': ('LOOP', 'ASR'), 'SW2': ('GND', 'BIP_CORE'), 'SW3': ('FALL_N', 'RISE_N')}  # contacts 1 and 3


def lever_sweeps(d: dict) -> list:
    """Area over which each toggle lever moves, along its row of terminals."""
    half, s = TOGGLE['lever_d'] / 2, LEVER_SWING
    return [G.place(('rect', -half - s, -half, half + s, half), p['x'], p['y'], p['rot']) for p in d['parts'].values() if p['footprint'] == spec.TOGGLE_FP]


def slide_sweeps(d: dict) -> list:
    """Area over which each slider lever moves."""
    return [G.place(G._box(SLIDER['lever_w'], SLIDER['lever_l'] + SLIDER['travel']), p['x'], p['y'], p['rot']) for p in d['parts'].values() if p['footprint'] == spec.SLIDER_FP]


def reported(d: dict) -> list[str]:
    """Values without a pass limit."""
    every = solids(d)
    f = {(s['ref'], s['name']): s for s in every}
    deep = lambda name: G.FRONT_Z - f['P1', name]['z'][0]
    cable = f['P1', 'idc-socket']['shape']
    jacks = [p for p in d['parts'].values() if p['footprint'] == spec.JACK_FP]
    ends = [(p['x'], p['y']) for p in jacks]
    wide = min(math.dist(a, b) for i, a in enumerate(ends) for b in ends[:i]) - PLUG_D_WIDE
    levers = lever_sweeps(d)
    neighbours = sorted((round(apart(d, 'CAP', n), 2), n) for n in d['tracks'] if n != 'CAP')
    out = lambda top: f'{top - G.FRONT_Z - L.PANEL_T:.1f} over the {L.PANEL_T} panel'
    return [f'depth behind the panel: {deep("insulator"):.1f} to the shroud, {deep("idc-socket"):.1f} to the top of the mated cable socket, '
            f'{deep("cable-bend"):.1f} with the {POWER["bend"]:.0f} mm trial cable bend',
            f'cable socket X {cable[1]:.2f} to {cable[3]:.2f}, Y {cable[2]:.2f} to {cable[4]:.2f}: {d["face"][4] - cable[4]:.2f} above the lower panel end',
            f'10 mm plugs: {wide:.2f} between plugs, {min(x for x, _ in ends) + SLOT - max(x for x, _ in ends) - PLUG_D_WIDE:.2f} to a plug of the same module next door',
            f'finger room between toggle levers: {min(G.clearance(a, b) for i, a in enumerate(levers) for b in levers[:i]):.2f} side by side',
            f'button stem: {out(BUTTON["height"])}; {out(BUTTON["height"] - BUTTON["travel"])} when pressed ({BUTTON["travel"]} trial travel)',
            f'CAP: {length(d, "CAP"):.1f} mm of track; nearest tracks on its layer: ' + ', '.join(f'{n} {g:.2f}' for g, n in neighbours[:4])]


def failures(d: dict) -> list[str]:
    return [f'{name}: {left:+.3f} left' for name, _, left, _ in measure(d) if left < -1e-6]


def _part(d, ref, dx=0.0, dy=0.0, bore=True, **fields):
    p = d['parts'][ref]
    d['parts'][ref] = dict(p, x=p['x'] + dx, y=p['y'] + dy, **fields)
    if bore and ref in d['bores']:
        x, y, dia = d['bores'][ref]
        d['bores'][ref] = (x + dx, y + dy, dia)
    if bore and ref in d['windows']:
        _, x0, y0, x1, y1 = d['windows'][ref]
        d['windows'][ref] = ('rect', x0 + dx, y0 + dy, x1 + dx, y1 + dy)


def _set(d, key, **fields):
    names = ('_', 'x0', 'y0', 'x1', 'y1')
    d[key] = tuple(fields.get(n, v) for n, v in zip(names, d[key]))


def _hole(d, ref, dia):
    d['bores'][ref] = (*d['bores'][ref][:2], dia)


def _window(d, ref, by_x=0.0, by_y=0.0):
    _, x0, y0, x1, y1 = d['windows'][ref]
    d['windows'][ref] = ('rect', x0 - by_x, y0 - by_y, x1 + by_x, y1 + by_y)


def _track(d, net, *points, layer=L.F):
    d['tracks'][net] = [*d['tracks'][net], *((a, b, 0.25, layer) for a, b in zip(points, points[1:]))]


def _swap(d, ref):
    nets = d['parts'][ref]['nets']
    _part(d, ref, nets={**nets, '1': nets['3'], '3': nets['1']})


def _slot(d, ref, dx=0.0, dy=0.0):
    x, y, *size = d['fix'][ref]
    d['fix'][ref] = (x + dx, y + dy, *size)


MUTATIONS = {
    'overlapping jacks': ('jack body to the next jack body', lambda d: _part(d, 'J4', dy=-12.5)),
    'jacks too close to each other\'s pads': ('next jack pad copper', lambda d: _part(d, 'J4', dy=-1.0)),
    'sliders that stand together': ('next slider body', lambda d: _part(d, 'RV2', dx=-7.5)),
    'a slider against a jack': ('slider body to another kind of body', lambda d: _part(d, 'RV1', dy=2.0)),
    'a slider against a toggle': ('slider body to another kind of body', lambda d: _part(d, 'RV2', dx=-1.0)),
    'toggles that stand together': ('next toggle body', lambda d: _part(d, 'SW2', dy=-7.2)),
    'a toggle against a jack': ('another kind of body', lambda d: _part(d, 'SW3', dx=-4.5, dy=8.0)),
    'a button against a jack': ('button body to another body', lambda d: _part(d, 'SW4', dy=7.6)),
    'a jack on the button pads': ('body to the button pads', lambda d: _part(d, 'J1', dx=7.9)),
    'a header under a jack': ('another part\'s pad copper', lambda d: _part(d, 'P1', dy=-9.0)),
    'holes that meet': ('hole of one part', lambda d: _part(d, 'J4', dy=-9.6)),
    'a slider column moved outwards': ('pad copper to the card edge', lambda d: _part(d, 'RV1', dx=-1.8)),
    'a jack past the card side': ('front bodies inside the card', lambda d: _part(d, 'J1', dx=-3.1)),
    'a card that is too tall': ('card height', lambda d: _set(d, 'card', y1=d['card'][4] + 0.2)),
    'a card that is too wide': ('card inside the 30.48 slot', lambda d: _set(d, 'card', x1=d['card'][3] + 0.3)),
    'a card at the rail': ('card away from the rails', lambda d: _set(d, 'card', y0=9.1)),
    'a panel wider than 6HP': ('panel width', lambda d: _set(d, 'face', x1=30.6)),
    'a shifted panel hole': ('panel hole centre', lambda d: _part(d, 'J3', dx=0.1, bore=False)),
    'a small jack hole': ('jack thread', lambda d: _hole(d, 'J3', 6.2)),
    'a wide jack hole': ('jack step', lambda d: _hole(d, 'J3', 9.0)),
    'a narrow slider slot': ('side of its slot', lambda d: _window(d, 'RV2', by_x=-0.2)),
    'a short slider slot': ('end of its slot', lambda d: _window(d, 'RV1', by_y=-0.2)),
    'a small toggle hole': ('toggle thread in its', lambda d: _hole(d, 'SW2', 4.95)),
    'a small button hole': ('button stem in its', lambda d: _hole(d, 'SW4', 3.8)),
    'a toggle hole that swallows the washer': ('toggle washer wider', lambda d: _hole(d, 'SW1', 7.0)),
    'a slider slot at the side': ('panel material beside', lambda d: _window(d, 'RV1', by_x=4.5)),
    'a slider slot at a toggle hole': ('panel material between', lambda d: _window(d, 'RV1', by_x=3.7)),
    'a screw slot at the side': ('beside a screw slot', lambda d: _slot(d, 'H2', dx=-0.4)),
    'a screw slot near a front part': ('screw head to a washer', lambda d: _slot(d, 'H1', dy=12.0)),
    'a washer past the panel side': ('washer inside', lambda d: _part(d, 'J3', dx=2.6)),
    'toggle nuts without room for a tool': ('next toggle nut', lambda d: _part(d, 'SW2', dy=-6.5)),
    'a slider lever at a washer': ('slider lever to a washer', lambda d: _part(d, 'RV1', dx=4.0)),
    'slider levers that stand together': ('next slider lever', lambda d: _part(d, 'RV2', dx=-11.0)),
    'a slider at a plug': ('slider lever to an 8 mm plug', lambda d: _part(d, 'RV1', dy=5.0)),
    'a slider at the button': ('slider lever to the button stem', lambda d: _part(d, 'RV2', dy=7.0)),
    'a lever at a slider': ('toggle lever to a slider lever', lambda d: _part(d, 'SW1', dx=-2.5)),
    'a lever at a plug': ('toggle lever to an 8 mm plug', lambda d: _part(d, 'SW3', dx=-4.0, dy=5.0)),
    'levers too close for a finger': ('toggle lever to the next lever', lambda d: _part(d, 'SW2', dy=-4.0)),
    'a lever at the button': ('lever to the button stem', lambda d: _part(d, 'SW3', dx=4.0, dy=9.0)),
    'a button at a plug': ('button stem to an 8 mm plug', lambda d: _part(d, 'SW4', dy=5.7)),
    'plugs that touch': ('8 mm plug to the next plug', lambda d: _part(d, 'J5', dx=-8.5)),
    'plugs that touch next door': ('8 mm plug to a plug of the same module', lambda d: _part(d, 'J5', dx=7.4)),
    'sliders that touch next door': ('slider lever of the same module', lambda d: _part(d, 'RV2', dx=9.0)),
    'levers that touch next door': ('lever of the same module', lambda d: _part(d, 'SW3', dx=25.0)),
    'a part on a hand-soldered joint': ('soldered by hand', lambda d: _part(d, 'C15', dx=3.5, dy=16.0)),
    'two rear parts on each other': ('next rear part', lambda d: _part(d, 'U10', dx=3.0)),
    'a part past the card side': ('rear parts inside', lambda d: _part(d, 'C1', dx=1.0)),
    'a shroud past the card end': ('shroud inside the card', lambda d: _part(d, 'P1', dy=0.3)),
    'a shroud at the jack joints': ('shroud to a pad', lambda d: _part(d, 'P1', dy=-6.0)),
    'a diode against the shroud': ('beside the shroud', lambda d: _part(d, 'D1', dx=-0.2)),
    'a tall rear part': ('tallest surface-mount part', lambda d: _part(d, 'C2', raised=7.0)),
    'a header behind the jack joints': ('colliding bodies', lambda d: _part(d, 'P1', dy=-20.0)),
    'a module that reaches next door': ('next door', lambda d: _part(d, 'P1', dx=8.0)),
    'a cable past the panel side': ('cable socket inside', lambda d: _part(d, 'P1', dx=6.5)),
    'a cable at the rail': ('lower rail line', lambda d: _part(d, 'P1', dy=2.3)),
    'a trimmer under the power cable': ('TIME trimmer away', lambda d: _part(d, 'RV3', dy=26.0)),
    'a distant 100 nF capacitor': ('100 nF within', lambda d: _part(d, 'C87', dy=-8.0)),
    'a distant feedback capacitor': ('feedback and timing', lambda d: _part(d, 'C84', dy=-8.0)),
    'a distant base resistor': ('exponential converter close', lambda d: _part(d, 'R65', dy=-16.0)),
    'a matched pair at the regulator': ('warm parts', lambda d: _part(d, 'Q1', dy=16.0)),
    'a long timing node': ('CAP shorter', lambda d: _track(d, 'CAP', (12.0, 90.0), (12.0, 99.0), layer=L.B)),
    'a timing node on the front': ('CAP on the rear layer only', lambda d: _track(d, 'CAP', (12.0, 90.0), (12.0, 91.0))),
    'a logic track beside the timing node': ('CAP away from logic', lambda d: _track(d, 'UP', d['tracks']['CAP'][0][0], d['tracks']['CAP'][0][1], layer=L.B)),
    'a toggle turned around': ('contact 3 of every toggle', lambda d: _part(d, 'SW1', rot=90.0)),
    'a toggle with swapped contacts': ('contact 3 of every toggle', lambda d: _swap(d, 'SW3')),
    'a slider with swapped ends': ('5 V end at the top', lambda d: _swap(d, 'RV2')),
    'a slider turned around': ('5 V end at the top', lambda d: _part(d, 'RV2', rot=180.0)),
    'a slider lamp turned around': ('5 V end at the top', lambda d: _part(d, 'RV1', nets=dict(d['parts']['RV1']['nets'], B='GND', E='RISE_B'))),
    'a thick panel': ('drawn panel thickness', lambda d: d.update(panel_t=3.0)),
    'a thick card': ('beyond the card rear', lambda d: d.update(card_t=3.0)),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--mutate', action='store_true')
    ap.add_argument('--report', action='store_true', help='print every value as a Markdown table')
    a = ap.parse_args()
    good = read()
    rows = measure(good)
    if a.report:
        print('| Check | Nominal | Left after allowance | Allowance |\n| --- | --- | --- | --- |')
        for name, nominal, left, why in rows:
            print(f'| {name[0].upper() + name[1:]} | {nominal:.3f} | {left:.3f} | {why} |')
    for line in reported(good):
        print('REPORT', line)
    if bad := failures(good):
        print('\n'.join(f'FAIL {b}' for b in bad))
        return 1
    print(f'PASS fit: {len(rows)} checks on the committed board and panel')
    for label, (want, change) in MUTATIONS.items() if a.mutate else ():
        d = copy.deepcopy(good)
        change(d)
        hit = [f for f in failures(d) if want in f]
        if not hit:
            print(f'FAIL accepts {label}: {failures(d)}')
            return 1
        print(f'PASS rejects {label}: {hit[0]}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
