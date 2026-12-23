#!/usr/bin/env python3
"""Copper connectivity of the board from geometry alone (KiCad's python).

Net names on tracks, vias, pads and zones are ignored: two items are joined when their copper touches on a layer or
through a plated hole. This proves the connections and their isolation without trusting the labels that the design rule
check uses.
"""
from __future__ import annotations

from pathlib import Path

import pcbnew

LAYERS = (pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu)
PLANE = pcbnew.In2_Cu
PLANE_MIN = 0.8  # share of the card that the ground plane must cover, in one piece and without tracks


def islands(board) -> list[set]:
    """Sets of (reference, pad) that share copper, one per connected piece."""
    items = []  # (pad key or None, {layer: shape})
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            items.append(((fp.GetReference(), pad.GetNumber()), {l: pad.GetEffectiveShape(l) for l in LAYERS if pad.IsOnLayer(l)}))
    for t in board.GetTracks():
        items.append((None, {l: t.GetEffectiveShape(l) for l in LAYERS if t.IsOnLayer(l)}))
    for zone in board.Zones():
        for layer in LAYERS:
            if zone.IsOnLayer(layer):
                fill = zone.GetFilledPolysList(layer)
                items += [(None, {layer: fill.UnitSet(i)}) for i in range(fill.OutlineCount())]
    pour = lambda s: isinstance(s, pcbnew.SHAPE_POLY_SET)
    # Pieces of one pour never touch. Asking the pour about a pad is a hundred times slower than asking the pad about the pour.
    touch = lambda a, b: False if pour(a) and pour(b) else b.Collide(a, 0) if pour(a) else a.Collide(b, 0)
    parent = list(range(len(items)))

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i

    for layer in LAYERS:
        boxes = sorted(((lambda b: (b.GetLeft(), b.GetRight(), b.GetTop(), b.GetBottom()))(shapes[layer].BBox()), i) for i, (_, shapes) in enumerate(items) if layer in shapes)
        active = []
        for (x0, x1, y0, y1), i in boxes:
            active = [o for o in active if o[0][1] >= x0]
            for (_, _, v0, v1), j in active:
                if v1 >= y0 and v0 <= y1 and root(i) != root(j) and touch(items[i][1][layer], items[j][1][layer]):
                    parent[root(i)] = root(j)
            active.append(((x0, x1, y0, y1), i))
    out: dict[int, set] = {}
    for i, (key, _) in enumerate(items):
        out.setdefault(root(i), set()).update([key] if key else [])
    return list(out.values())


def check(path: Path, nets: dict) -> list[str]:
    """nets: spec.nets(variant), {(ref, pin): net name or None}. Every net must be exactly one piece of copper."""
    board = pcbnew.LoadBoard(str(path))
    want: dict[str, set] = {}
    for pin, net in nets.items():
        want.setdefault(net or f'unconnected {pin[0]}.{pin[1]}', set()).add(pin)
    have = islands(board)
    out = [f'copper: {name} is not one separate piece' for name, pins in want.items() if pins not in have]
    if not all(have):
        out.append('copper: a piece without any pad')
    box = board.GetBoardEdgesBoundingBox()
    card = box.GetWidth() / 1e6 * box.GetHeight() / 1e6
    pieces = [f.Outline(i).Area() / 1e12 for z in board.Zones() if z.IsOnLayer(PLANE) for f in [z.GetFilledPolysList(PLANE)] for i in range(f.OutlineCount())]
    if max(pieces, default=0) < PLANE_MIN * card:  # small extra pieces stand between the ground pins of the header
        out.append(f'copper: the ground plane covers {max(pieces, default=0):.0f} of {card:.0f} mm2')
    if any(t.GetLayer() == PLANE and t.GetClass() != 'PCB_VIA' for t in board.GetTracks()):
        out.append('copper: a track runs on the ground plane')
    return out
