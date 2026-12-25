#!/usr/bin/env python3
"""Project symbol, footprint and 3D model library.

    python3 library.py --sources DIR           # rebuild from checkouts of the source repositories, DIR/tzdm-osc and so on
    python3 library.py --check                 # offline: committed files match the receipt and the generated files
    python3 library.py --check --sources DIR   # also rebuild from the checkouts and compare

Footprints and package models are copies from the source repositories with only the library name changed: pads and drills are
untouched. So are most symbols. The slider footprint and the other symbols are drawn here from their data sheets.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_geometry  # noqa: E402
import spec  # noqa: E402
from core import block  # noqa: E402

LIBDIR = HERE.parent / 'lib'
SOURCES = {'osc': ('https://github.com/Takazudo/tzdm-osc', '87f8784da3b4b57fe1f4a2c9a7a963c74fe0aa1e'),
           'sh': ('https://github.com/Takazudo/tzdm-sh', '79781c23db9d405501b81880876ecd2f0b8c37b0'),
           'central': ('https://github.com/Takazudo/tzdm-central', '70f7b1be24107650977f50a60f91b6d41b603843')}
FOLDER = 'hardware/shared/lib'
SYM, RECEIPT = f'{spec.LIB}.kicad_sym', 'library-receipts.json'
COPIED = {'PJ301CM': 'central',
          **dict.fromkeys(('OPA4197IPWR', 'D_Schottky', 'Conn_02x05_Odd_Even', 'Polyfuse', 'R', 'C', 'TC33X', 'PWR_FLAG', 'Toggle_SPDT',
                           'LM393BIPWR', 'TMUX6112PWR', 'BAT54S'), 'osc'),
          **dict.fromkeys(('UA78L05ACDR', 'CD74HC221', 'PTS645_SMT'), 'sh')}
FOOTPRINTS = sorted({fp for _, _, fp, *_ in spec.LINES.values()})
FROM = {spec.BUTTON_FP: 'sh', spec.JACK_FP: 'central'}         # every other footprint comes from osc, except the ones drawn here
MESHES = [fp for fp in FOOTPRINTS if fp not in model_geometry.KIND and fp != spec.TRIM_FP]
WRLS = ('IC_SOIC-16_3.9x9.9', 'IC_SOIC-8_3.9x4.9', 'IC_SOT-23', 'IC_SOT-363_SC-70-6', 'IC_TSSOP-14_4.4x5.0', 'IC_TSSOP-16_4.4x5.0')

_FONT = '(effects (font (size 1.27 1.27)){})'


def _pin(number, name, kind, x, y, angle):
    return (f'(pin {kind} line (at {x:g} {y:g} {angle}) (length 2.54) (name "{name}" {_FONT.format("")}) (number "{number}" {_FONT.format("")}))')


def _line(*points, fill='none'):
    return f'(polyline (pts {" ".join(f"(xy {x:g} {y:g})" for x, y in points)}) (stroke (width 0.254) (type default)) (fill (type {fill})))'


def _symbol(name: str, reference: str, description: str, units: dict[int, tuple[list[str], list[tuple]]], names: bool = True) -> str:
    """units: {unit: (graphics, pins as (number, name, electrical type, x, y, angle))}."""
    hide = _FONT.format(' (hide yes)')
    bodies = '\n    '.join(f'(symbol "{name}_{unit}_1"\n      ' + '\n      '.join([*graphics, *(_pin(*p) for p in pins)]) + '\n    )'
                           for unit, (graphics, pins) in units.items())
    return f'''(symbol "{name}"
    (pin_names (offset 1.016){"" if names else " (hide yes)"})
    (exclude_from_sim no) (in_bom yes) (on_board yes)
    (property "Reference" "{reference}" (at 0 2.54 0) {_FONT.format('')})
    (property "Value" "{name}" (at 0 -2.54 0) {_FONT.format('')})
    (property "Footprint" "" (at 0 0 0) {hide})
    (property "Datasheet" "" (at 0 0 0) {hide})
    (property "Description" "{description}" (at 0 0 0) {hide})
    {bodies}
  )'''


def own_footprints() -> dict[str, str]:
    """Bourns PTL data sheet, page 2, 30 mm: Mounting Hole Detail, seen from the lever side like the top view, whose 1 stands on the same
    side. Turned so that the four holes are below: 2, 1, L, E from the left, then 3 and B above. Origin in the middle of the body."""
    holes = {'2': (-3.75, 20), '1': (-1.25, 20), 'L': (1.25, 20), 'E': (3.75, 20), '3': (-1.25, -20), 'B': (3.75, -20)}
    line = lambda layer, x, y, w: '\n'.join(f'  (fp_line (start {a:g} {b:g}) (end {c:g} {d:g}) (stroke (width {w}) (type default)) (layer "{layer}"))' for a, b, c, d in (
        (-x, -y, x, -y), (x, -y, x, y), (x, y, -x, y), (-x, y, -x, -y)))
    pads = '\n'.join(f'  (pad "{n}" thru_hole circle (at {x:g} {y:g}) (size 1.9 1.9) (drill 1.2) (layers "*.Cu" "*.Mask"))' for n, (x, y) in holes.items())
    return {spec.SLIDER_FP: f'''(footprint "{spec.SLIDER_FP}"
  (version 20240108)
  (generator "tzdm_ar_library")
  (layer "F.Cu")
  (attr through_hole)
  (descr "Bourns PTL30, 30 mm slide potentiometer with a lamp in the lever; data sheet page 2. Holes 1.1 +0.2/-0. Wiper 2 meets end 1 with the lever down.")
  (property "Reference" "REF**" (at 0 -24 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
  (property "Value" "{spec.SLIDER_FP}" (at 0 24 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))
{line("F.Fab", 4.5, 22.5, 0.1)}
{pads}
{line("F.CrtYd", 4.75, 22.75, 0.05)}
  (model "${{KIPRJMOD}}/../../shared/lib/{spec.LIB}.3dshapes/{spec.SLIDER_FP}.wrl" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))
)
'''}


def own_symbols() -> list[str]:
    box = lambda x, y: f'(rectangle (start {-x:g} {y:g}) (end {x:g} {-y:g}) (stroke (width 0.254) (type default)) (fill (type background)))'
    # TI SNOSBW2F, pin configuration: (number, name, electrical type) by half, in the order of spec.OTA.
    # The output is a current, and halves may share a load, so it is passive for the electrical rules check.
    half = lambda pins: ([box(10.16, 7.62)], [
        (pins[2], 'IN+', 'input', -12.7, 5.08, 0), (pins[3], 'IN-', 'input', -12.7, 2.54, 0), (pins[1], 'DIODE BIAS', 'passive', -12.7, -2.54, 0),
        (pins[0], 'BIAS', 'passive', -12.7, -5.08, 0), (pins[4], 'OUT', 'passive', 12.7, 5.08, 180),
        (pins[5], 'BUF IN', 'input', 12.7, 0, 180), (pins[6], 'BUF OUT', 'output', 12.7, -5.08, 180)])
    ota = _symbol('LM13700', 'U', 'Dual operational transconductance amplifier with linearizing diodes and buffers, SOIC-16', {
        1: half(spec.OTA[1]), 2: half(spec.OTA[2]),
        3: ([box(2.54, 5.08)], [('11', 'V+', 'power_in', 0, 7.62, 270), ('6', 'V-', 'power_in', 0, -7.62, 90)])})
    # TI SCLS034H and SCLS094F, pin functions. One symbol unit per gate or flip-flop, and one for the supply pair.
    supply = ([box(2.54, 5.08)], [('14', 'VCC', 'power_in', 0, 7.62, 270), ('7', 'GND', 'power_in', 0, -7.62, 90)])
    nand = _symbol('SN74HC132', 'U', 'Quad 2-input NAND gate with Schmitt-trigger inputs, TSSOP-14', {
        **{n: ([box(5.08, 5.08)], [(one, 'A', 'input', -7.62, 2.54, 0), (two, 'B', 'input', -7.62, -2.54, 0), (out, 'Y', 'output', 7.62, 0, 180)])
           for n, (one, two, out) in spec.GATES.items()}, 5: supply})
    flop = _symbol('SN74HC74', 'U', 'Dual D flip-flop with clear and preset, both active low, TSSOP-14', {
        **{n: ([box(7.62, 7.62)], [(clear, '~{CLR}', 'input', -10.16, -5.08, 0), (d, 'D', 'input', -10.16, 2.54, 0), (clock, 'CLK', 'input', -10.16, 0, 0),
                                   (preset, '~{PRE}', 'input', -10.16, 5.08, 0), (q, 'Q', 'output', 10.16, 2.54, 180), (qn, '~{Q}', 'output', 10.16, -2.54, 180)])
           for n, (clear, d, clock, preset, q, qn) in spec.FLOPS.items()}, 3: supply})
    # Nexperia BCM857BS, Table 2: 1 emitter, 2 base, 6 collector of TR1; 4 emitter, 5 base, 3 collector of TR2.
    arrow = [_line((-2.54, 0), (0, 0)), _line((0, 2.54), (0, -2.54)), _line((0, 1.27), (2.54, 2.54)), _line((0, -1.27), (2.54, -2.54)),
             _line((0.508, 1.524), (1.27, 2.413), (1.778, 1.524), (0.508, 1.524), fill='outline')]
    pair = _symbol('BCM857BS', 'Q', 'Matched PNP transistor pair, -45 V, -100 mA, SOT-363', {
        n: (arrow, [(b, 'B', 'passive', -5.08, 0, 0), (e, 'E', 'passive', 2.54, 5.08, 270), (c, 'C', 'passive', 2.54, -5.08, 90)])
        for n, (b, e, c) in spec.PAIR.items()}, names=False)
    # Nexperia BAT54A, Table 2: 1 cathode of diode 1, 2 cathode of diode 2, 3 common anode.
    anodes = _symbol('BAT54A', 'D', 'Schottky diode pair with a common anode, SOT-23', {1: (
        [_line((-5.08, 0), (5.08, 0)), _line((0, 0), (0, -2.54)), _line((-1.27, 1.27), (-3.81, 0), (-1.27, -1.27), (-1.27, 1.27)), _line((-3.81, 1.27), (-3.81, -1.27)),
         _line((1.27, 1.27), (3.81, 0), (1.27, -1.27), (1.27, 1.27)), _line((3.81, 1.27), (3.81, -1.27))],
        [('1', 'K1', 'passive', -7.62, 0, 0), ('2', 'K2', 'passive', 7.62, 0, 180), ('3', 'A', 'passive', 0, -5.08, 90)])}, names=False)
    # Nexperia 2N7002, Table 2: 1 gate, 2 source, 3 drain.
    fet = _symbol('2N7002', 'Q', 'N-channel MOSFET, 60 V, 300 mA, SOT-23', {1: (
        [_line((-2.54, 0), (-1.27, 0)), _line((-1.27, 2.54), (-1.27, -2.54)), _line((0, 2.54), (0, 1.27)), _line((0, 0.635), (0, -0.635)), _line((0, -1.27), (0, -2.54)),
         _line((0, 1.905), (2.54, 1.905), (2.54, 2.54)), _line((0, -1.905), (2.54, -1.905), (2.54, -2.54)), _line((2.54, -1.905), (2.54, 0), (0, 0)),
         _line((0, 0), (1.27, 0.635), (1.27, -0.635), (0, 0), fill='outline')],
        [('1', 'G', 'passive', -5.08, 0, 0), ('2', 'S', 'passive', 2.54, -5.08, 90), ('3', 'D', 'passive', 2.54, 5.08, 270)])}, names=False)
    # Bourns PTL data sheet: schematic on page 1 (1, 2, 3) and circuit on page 4: B (+), E (-), L is a dummy terminal.
    slider = _symbol('PTL30', 'RV', 'Slide potentiometer, 30 mm, with a lamp in the lever', {1: ([box(5.08, 7.62)], [
        ('3', 'UPPER END', 'passive', -7.62, 5.08, 0), ('2', 'WIPER', 'passive', -7.62, 2.54, 0), ('1', 'LOWER END', 'passive', -7.62, 0, 0),
        ('B', 'LAMP +', 'passive', 7.62, 5.08, 180), ('E', 'LAMP -', 'passive', 7.62, 0, 180), ('L', 'DUMMY', 'passive', 7.62, -5.08, 180)])})
    return [ota, nand, flop, pair, anodes, fet, slider]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def shape_file(fp: str) -> str:
    return f'{spec.LIB}.3dshapes/{fp}.wrl'


def footprint_path(repo: str, fp: str) -> str:
    return f'catalog/footprints/{fp}.kicad_mod' if repo == 'central' else f'{FOLDER}/tzdm-{repo}.pretty/{fp}.kicad_mod'


def symbol_library(repo: str) -> str:
    return 'catalog/symbols/PJ301CM.kicad_sym' if repo == 'central' else f'{FOLDER}/tzdm-{repo}.kicad_sym'


def build(paths: dict[str, Path]) -> dict[str, bytes]:
    def show(repo, path):
        return subprocess.run(['git', '-C', str(paths[repo]), 'show', f'{SOURCES[repo][1]}:{path}'], check=True, capture_output=True).stdout
    there = lambda name, repo='osc': name.replace(spec.LIB, f'tzdm-{repo}')
    texts = {r: show(r, symbol_library(r)).decode() for r in SOURCES}
    symbols = [block(texts[r], f'(symbol "{name}"').replace(f'tzdm-{r}', spec.LIB) for name, r in COPIED.items()] + own_symbols()
    out = {SYM: ('(kicad_symbol_lib\n  (version 20241209)\n  (generator "tzdm_ar_library")\n  (generator_version "10.0")\n  '
                 + '\n  '.join(symbols) + '\n)\n').encode()}
    origin = {SYM: {'from': 'symbols of the source repositories and symbols drawn by hardware/shared/gen/library.py',
                    'source_sha256': {f'{r}: {symbol_library(r)}': sha(t.encode()) for r, t in texts.items()}}}
    receipts = {r: json.loads(show(r, f'{FOLDER}/{RECEIPT}'))['files'] for r in SOURCES if r != 'central'} | {'central': {}}
    own = own_footprints()
    for fp, text in own.items():
        out[f'{spec.LIB}.pretty/{fp}.kicad_mod'] = text.encode()
        origin[f'{spec.LIB}.pretty/{fp}.kicad_mod'] = {'generated_by': 'hardware/shared/gen/library.py'}
    for name in [*(f'{spec.LIB}.pretty/{fp}.kicad_mod' for fp in FOOTPRINTS if fp not in own), *(shape_file(w) for w in WRLS), *(f'packages/{fp}.glb' for fp in MESHES)]:
        repo = FROM.get(Path(name).stem, 'osc')
        source = there(name, repo)
        path = footprint_path(repo, spec.JACK_FP) if repo == 'central' else f'{FOLDER}/{source}'
        raw = show(repo, path)
        out[name] = raw.replace(f'tzdm-{repo}'.encode(), spec.LIB.encode()) if name.endswith('.kicad_mod') else raw
        origin[name] = {'repository': repo, 'from': path, 'source_sha256': sha(raw), 'change': 'none' if raw == out[name] else 'library name only',
                        **{k: receipts[repo][source][k] for k in ('fidelity', 'licence', 'step', 'step_sha256') if k in receipts[repo].get(source, {})}}
    for fp in model_geometry.KIND:
        out[shape_file(fp)] = model_geometry.wrl(fp).encode()
        origin[shape_file(fp)] = {'generated_by': 'hardware/shared/gen/model_geometry.py'}
    receipt = {'sources': {k: {'repository': url, 'commit': commit} for k, (url, commit) in SOURCES.items()},
               'files': {k: {'sha256': sha(v)} | origin[k] for k, v in sorted(out.items())}}
    return out | {RECEIPT: (json.dumps(receipt, indent=2) + '\n').encode()}


def check() -> list[str]:
    receipt = json.loads((LIBDIR / RECEIPT).read_text())
    problems = [f'{k}: differs from the receipt' for k, v in receipt['files'].items() if sha((LIBDIR / k).read_bytes()) != v['sha256']]
    present = {str(p.relative_to(LIBDIR)) for p in LIBDIR.rglob('*') if p.is_file()}
    problems += [f'{k}: not in the receipt' for k in sorted(present - set(receipt['files']) - {RECEIPT})]
    problems += [f'{shape_file(fp)}: differs from model_geometry.py' for fp in model_geometry.KIND
                 if (LIBDIR / shape_file(fp)).read_bytes() != model_geometry.wrl(fp).encode()]
    problems += [f'{fp}: differs from library.py' for fp, text in own_footprints().items() if (LIBDIR / f'{spec.LIB}.pretty/{fp}.kicad_mod').read_text() != text]
    library = (LIBDIR / SYM).read_text()
    return problems + [f'{SYM}: a symbol differs from library.py' for symbol in own_symbols() if symbol not in library]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--sources', type=Path)
    ap.add_argument('--check', action='store_true')
    a = ap.parse_args()
    if not a.check and not a.sources:
        ap.error('--sources DIR is required to rebuild')
    paths = {name: a.sources / f'tzdm-{name}' for name in SOURCES} if a.sources else {}
    if not a.check:                 # the part shapes read their footprints
        for fp in model_geometry.KIND:
            repo = FROM.get(fp, 'osc')
            path = LIBDIR / f'{spec.LIB}.pretty/{fp}.kicad_mod'
            path.parent.mkdir(parents=True, exist_ok=True)
            if fp in own_footprints():
                path.write_text(own_footprints()[fp])
                continue
            path.write_bytes(subprocess.run(['git', '-C', str(paths[repo]), 'show', f'{SOURCES[repo][1]}:{footprint_path(repo, fp)}'],
                                            check=True, capture_output=True).stdout.replace(f'tzdm-{repo}'.encode(), spec.LIB.encode()))
    files = build(paths) if paths else {}
    if a.check:
        problems = check() + [f'{k}: differs from a rebuild' for k, v in files.items() if (LIBDIR / k).read_bytes() != v]
        for p in problems:
            print('FAIL', p)
        if not problems:
            print('PASS library matches its receipt' + (' and a rebuild from its sources' if files else ''))
        return 1 if problems else 0
    for k, v in files.items():
        (LIBDIR / k).parent.mkdir(parents=True, exist_ok=True)
        (LIBDIR / k).write_bytes(v)
    print(f'{len(files)} files written')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
