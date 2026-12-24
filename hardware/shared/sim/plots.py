#!/usr/bin/env python3
"""Draw the simulated contours and the time law of the docs into doc/public/simulation/ (ngspice 42 and numpy).

    python3 hardware/shared/sim/plots.py [--check]

Every picture names the circuit it was drawn from. --check runs offline and fails when that is no longer the present circuit.
"""
from __future__ import annotations

import math
from pathlib import Path
import sys

import run as S

OUT = S.HERE.parents[2] / 'doc/public/simulation'
INK, MUTED, GRID, LINE = '#1f2328', '#59636e', '#d8dee4', '#2a78d6'
TRIGGER, HELD = 'PULSE(0 5 60m 1u 1u 1m 1)', 'PULSE(0 5 60m 1u 1u 60m 1)'
KNOBS = {'RISE': 0.42, 'FALL': 0.5}
SCENES = [('AR, linear', dict(sources={'SIG': TRIGGER})), ('AR, curved', dict(sources={'SIG': TRIGGER}, curved=True)),
          ('ASR, linear, SIG high for 60 ms', dict(sources={'SIG': HELD}, mode='ASR')), ('LOOP, curved', dict(mode=S.LOOP_LATER, curved=True))]
START, LENGTH = 50e-3, 200e-3


def text(x, y, content, more='') -> str:
    return f'<text x="{x:.1f}" y="{y:.1f}" {more}>{content}</text>'


def line(points, colour=LINE, width=2) -> str:
    return f'<polyline points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in points)}" fill="none" stroke="{colour}" stroke-width="{width}" stroke-linejoin="round"/>'


def axes(left, top, width, height, title, x_ticks, y_ticks) -> str:
    """Ticks are {position 0 to 1: label}."""
    out = [text(left, top - 12, title, f'fill="{INK}" font-weight="600"')]
    for at, label in y_ticks.items():
        y = top + (1 - at) * height
        out += [f'<line x1="{left}" x2="{left + width}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>', text(left - 8, y + 4, label, f'fill="{MUTED}" text-anchor="end"')]
    for at, label in x_ticks.items():
        x = left + at * width
        out += [f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top}" y2="{top + height}" stroke="{GRID}"/>', text(x, top + height + 18, label, f'fill="{MUTED}" text-anchor="middle"')]
    return '\n'.join(out)


def scene(left, top, title, t, y) -> str:
    """ENV with the logic states below it."""
    width, height, lane = 250, 120, 20
    keep = [n for n in range(len(t)) if t[n] >= START]
    px = lambda n: left + (t[n] - START) / LENGTH * width
    ticks = {n / 4: f'{50 * n}' + (' ms' if n == 4 else '') for n in range(5)}
    out = [axes(left, top, width, height + 3 * lane, title, ticks, {1: '8 V', 1 - height / (height + 3 * lane): '0'}),
           line([(px(n), top + height * (1 - y['env_core'][n] / 8)) for n in keep[::10]])]
    for row, (name, label) in enumerate((('gate', 'SIG'), ('eoc', 'EOC'))):
        base = top + height + lane * (row + 1) + 12
        out += [text(left - 8, base, label, f'fill="{MUTED}" text-anchor="end"'), line([(px(n), base - 12 * (y[name][n] > 2.5)) for n in keep], INK, 1.5)]
    return '\n'.join(out)


def svg(name: str, width: int, height: int, title: str, body: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text('\n'.join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" font-family="system-ui, sans-serif" font-size="13">',
        f'<title>{title}</title>', f'<desc>Simulated, not measured. Circuit {S.circuit_digest()}</desc>',
        f'<rect width="{width}" height="{height}" rx="6" fill="#ffffff"/>', *body, '</svg>']) + '\n')


def main() -> int:
    if sys.argv[1:] == ['--check']:
        stale = [n for n in ('contours.svg', 'time-law.svg') if S.circuit_digest() not in (OUT / n).read_text()]
        print(f'FAIL drawn from another circuit: {stale}; run sim/plots.py' if stale else 'PASS: the simulated curves belong to this circuit')
        return bool(stale)
    S.LIBRARIES[:] = S.models()
    trim = S.trimmed()
    with S.ThreadPoolExecutor(4) as pool:
        traces = list(pool.map(lambda s: S.tran(START + LENGTH, 'env_core gate eoc', step=2e-5, knobs=KNOBS | {'TIME': trim}, **s[1]), SCENES))
    svg('contours.svg', 680, 520, 'ENV in the three modes, simulated',
        [scene(60 + 330 * (n % 2), 44 + 250 * (n // 2), title, *trace) for n, ((title, _), trace) in enumerate(zip(SCENES, traces))])
    travel = [n / 20 for n in range(21)]
    level = lambda seconds: (math.log10(seconds) + 4) / 6
    body = [axes(80, 44, 560, 300, 'Length of a linear rise, 0 V at the CV input', {n / 4: f'{25 * n} %' for n in range(5)},
                 {level(10.0 ** n): label for n, label in zip(range(-4, 3), ('0.1 ms', '1 ms', '10 ms', '100 ms', '1 s', '10 s', '100 s'))}),
            line([(80 + 560 * x, 344 - 300 * level(S.stage_guess('RISE', knobs={'RISE': x, 'FALL': x, 'TIME': trim}))) for x in travel]),
            text(360, 384, 'RISE slider, share of its travel', f'fill="{MUTED}" text-anchor="middle"')]
    svg('time-law.svg', 680, 400, 'Time against slider travel, simulated', body)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
