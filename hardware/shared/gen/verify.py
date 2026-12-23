#!/usr/bin/env python3
"""Schematic gate, from KiCad's own ERC and netlist exports.

    python3 verify.py [--mutate]

check_nets() traces the circuit from the jacks and the header with the data sheet pin numbers below, without reading the
specification: it also runs on the pad nets of a board file. Every net it passes must hold exactly the listed terminals. The
netlist is then compared with the specification, and every part with the component inventory. --mutate breaks a copy once per
rule and requires the matching finding.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spec  # noqa: E402

REPO = HERE.parents[2]
KICAD = '10.0.9'
INVENTORY = REPO / '.claude/skills/component-spec-audit/references/inventory.json'
FIELDS = ('MPN', 'Manufacturer', 'LCSC')
KINDS = {line[3]: kind for kind, line in spec.LINES.items()}

# Data sheet pins. Two-pin resistors, capacitors and fuses have no polarity and need no entry.
PINS = {
    'power': {**dict.fromkeys(('1', '2'), 'neg'), **dict.fromkeys('345678', 'gnd'), **dict.fromkeys(('9', '10'), 'pos')},  # Doepfer A-100 10-pin bus
    'opamp': {'1': 'out1', '2': 'in1-', '3': 'in1+', '7': 'out2', '6': 'in2-', '5': 'in2+', '8': 'out3', '9': 'in3-', '10': 'in3+',
              '14': 'out4', '13': 'in4-', '12': 'in4+', '4': 'v+', '11': 'v-'},                                            # OPA4197 PW, TI SBOS737
    'ota': {'1': 'bias1', '2': 'diode1', '3': 'in1+', '4': 'in1-', '5': 'out1', '7': 'buffer-in1', '8': 'buffer-out1', '16': 'bias2', '15': 'diode2',
            '14': 'in2+', '13': 'in2-', '12': 'out2', '10': 'buffer-in2', '9': 'buffer-out2', '6': 'v-', '11': 'v+'},      # LM13700, TI SNOSBW2F
    'comparator': {'1': 'out1', '2': 'in1-', '3': 'in1+', '7': 'out2', '6': 'in2-', '5': 'in2+', '8': 'v+', '4': 'v-'},    # LM393B PW, TI SLCS005
    'nand': {**dict.fromkeys(('1', '2'), 'in1'), '3': 'out1', **dict.fromkeys(('4', '5'), 'in2'), '6': 'out2', **dict.fromkeys(('9', '10'), 'in3'), '8': 'out3',
             **dict.fromkeys(('12', '13'), 'in4'), '11': 'out4', '14': 'v+', '7': 'v-'},                                   # SN74HC132 PW, TI SCLS034H
    'flipflop': {'1': 'clear1', '2': 'd1', '3': 'clock1', '4': 'preset1', '5': 'q1', '6': 'qn1', '13': 'clear2', '12': 'd2', '11': 'clock2', '10': 'preset2',
                 '9': 'q2', '8': 'qn2', '14': 'v+', '7': 'v-'},                                                            # SN74HC74 PW, TI SCLS094F
    'oneshot': {'1': 'a1', '2': 'b1', '3': 'r1', '4': 'qn1', '13': 'q1', '14': 'c1', '15': 'rc1', '9': 'a2', '10': 'b2', '11': 'r2', '12': 'qn2', '5': 'q2',
                '6': 'c2', '7': 'rc2', '16': 'v+', '8': 'v-'},                                                             # CD74HC221 M, TI SCHS166
    'switch': {'3': 's1', '1': 'select1', '2': 'd1', '14': 's2', '16': 'select2', '15': 'd2', '11': 's3', '9': 'select3', '10': 'd3', '6': 's4', '8': 'select4',
               '7': 'd4', '13': 'v+', '4': 'v-', '5': 'gnd', '12': 'nc'},                                                  # TMUX6112 PW, TI SCDS385: a high select closes
    'regulator': {'1': 'out', '2': 'gnd', '3': 'gnd', '6': 'gnd', '7': 'gnd', '8': 'in', '4': 'nc', '5': 'nc'},            # UA78L05 D, TI SLVS010X
    'pair': {'1': 'e1', '2': 'b1', '6': 'c1', '4': 'e2', '5': 'b2', '3': 'c2'},                                            # BCM857BS, Nexperia
    'fet': {'1': 'g', '2': 's', '3': 'd'},                                                                                 # 2N7002, Nexperia
    'pull-down': {'1': 'k', '2': 'k', '3': 'a'},                                                                           # BAT54A: common anode
    'clamp': {'1': 'a', '2': 'k', '3': 'mid'},                                                                             # BAT54S: anode 1, cathode 2, 3 common
    'schottky': {'1': 'k', '2': 'a'},                                                                                      # D_SMA footprint: pad 1 is the cathode band
    'lamp': {'1': 'k', '2': 'a'},                                                                                          # LED_D3.0mm footprint: square pad 1 is the cathode
    'pot': {'1': 'ccw', '2': 'wiper', '3': 'cw', '4': 'tab', '5': 'tab'},                                                  # PTV09A drawing
    'trim': {'1': 'ccw', '2': 'wiper', '3': 'cw'},                                                                         # TC33X drawing
    **dict.fromkeys(('toggle2', 'toggle3'), {'1': 'down', '2': 'common', '3': 'up'}),                                      # 2MS drawing; lever direction is a hold
    'button': {'1': 'a', '2': 'a', '3': 'b', '4': 'b'},                                                                    # PTS645 drawing: 1-2 and 3-4 are joined
    'jack': {'T': 'tip', 'TN': 'switch', 'S': 'sleeve'},
}
SECTIONS = '1234'


def kicad(*args) -> str:
    r = subprocess.run(['kicad-cli', *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(f'kicad-cli {" ".join(map(str, args))} failed: {r.stdout}{r.stderr}')
    return r.stdout.strip()


def read_netlist(path: Path):
    """({net name: set of (ref, pin)}, {ref: (MPN, manufacturer, LCSC code, footprint)})."""
    root = ET.parse(path).getroot()
    nets = {n.get('name'): {(x.get('ref'), x.get('pin')) for x in n.iter('node')} for n in root.iter('net')}
    parts = {c.get('ref'): (*(c.findtext(f'fields/field[@name="{f}"]') or '' for f in FIELDS), c.findtext('footprint').split(':')[-1])
             for c in root.iter('comp')}
    return nets, parts


class Trace:
    """Follows nets through parts, and collects findings instead of stopping.

    A terminal is written kind.pin, such as pot10k.cw, or only the kind for a part without polarity. Op amp and LM13700 terminals
    leave out the section, because any section may do any job."""

    def __init__(self, nets, kinds):
        self.nets, self.kinds, self.errors = nets, kinds, []
        self.at = {node: name for name, nodes in nets.items() for node in nodes}

    def need(self, ok, message):
        if not ok:
            self.errors.append(message)
        return ok

    def terminal(self, node):
        ref, pin = node
        kind = self.kinds.get(ref, '?')
        return f'{kind}.{re.sub("[1-4]", "", PINS[kind].get(pin, pin))}' if kind in PINS else kind

    def pin(self, ref, name):
        """The net of a named pin."""
        return next((self.at.get((ref, p)) for p, n in PINS[self.kinds[ref]].items() if n == name), None)

    def holds(self, net, want, label):
        """The net has exactly these terminals, written as '2*kind.pin kind'."""
        expected = []
        for item in want.split():
            count, _, name = item.rpartition('*')
            expected += [name] * int(count or 1)
        have = sorted(map(self.terminal, self.nets.get(net, ())))
        self.need(have == sorted(expected), f'{label}: {net} holds {", ".join(have)}, expected {", ".join(sorted(expected))}')

    def across(self, net, kind, label):
        """Far net of the only unpolarized part of a kind on a net."""
        found = sorted({r for r, _ in self.nets.get(net, ()) if self.kinds.get(r) == kind})
        if not self.need(len(found) == 1, f'{label}: expected one {kind} on {net}, found {found}'):
            return None
        a, b = (self.at.get((found[0], p)) for p in '12')
        return b if a == net else a

    def between(self, a, b, kind, label):
        """At least one part of a kind joins two nets."""
        self.need(any(self.kinds.get(r) == kind and {self.at.get((r, '1')), self.at.get((r, '2'))} == {a, b} for r, _ in self.nets.get(a, ())),
                  f'{label}: no {kind} between {a} and {b}')

    def owner(self, net, terminal, label):
        """(reference, section) of the only such terminal on a net."""
        found = [(r, PINS[self.kinds[r]][p]) for r, p in self.nets.get(net, ()) if self.terminal((r, p)) == terminal]
        if not self.need(len(found) == 1, f'{label}: expected one {terminal} on {net}, found {len(found)}'):
            return None, ''
        ref, name = found[0]
        return ref, ''.join(c for c in name if c in SECTIONS)

    def amp(self, net, side, label):
        """(output net, net of the other input) of the amplifier that has one input on a net."""
        ref, n = self.owner(net, f'opamp.in{side}', label)
        return (self.pin(ref, f'out{n}'), self.pin(ref, f'in{n}{"+" if side == "-" else "-"}')) if ref else (None, None)

    def pull_down(self, net, lows, label):
        """The common-anode pairs on a net reach exactly these nets with their cathodes."""
        pairs = {r for r, p in self.nets.get(net, ()) if self.kinds.get(r) == 'pull-down' and p == '3'}
        have = {self.at.get((r, p)) for r in pairs for p in '12' if not self.loose((r, p))}
        self.need(pairs and have == set(lows), f'{label}: diodes from {net} go to {sorted(map(str, have))}, expected {sorted(map(str, lows))}')

    def gate(self, label, *inputs):
        """Output net of the only NAND gate with exactly these input nets."""
        found = [(ref, n) for ref, kind in self.kinds.items() if kind == 'nand' for n in SECTIONS
                 if {self.at.get((ref, p)) for p, name in PINS['nand'].items() if name == f'in{n}'} == set(inputs)]
        if not self.need(len(found) == 1, f'{label}: {len(found)} gates have the inputs {" and ".join(map(str, inputs))}'):
            return None
        return self.pin(found[0][0], f'out{found[0][1]}')

    def only(self, kind):
        return next((r for r, k in self.kinds.items() if k == kind), None)

    def loose(self, node):
        net = self.at.get(node)
        return net is None or (len(self.nets[net]) == 1 and net.startswith('unconnected-'))


def _power(t: Trace) -> None:
    gnd, vcc, vee, p5 = spec.GND, spec.VCC, spec.VEE, spec.P5V
    header = next((r for r, k in t.kinds.items() if k == 'power'), None)
    rail = {name: {t.at.get((header, p)) for p, n in PINS['power'].items() if n == name} for name in ('neg', 'gnd', 'pos')}
    t.need(rail['gnd'] == {gnd}, f'power header: ground pins are on {rail["gnd"]}')
    for name, supply, first, second, want in (('pos', vcc, 'a', 'k', 6), ('neg', vee, 'k', 'a', 4)):
        label = f'{"+12" if name == "pos" else "-12"} V entry'
        if not t.need(len(rail[name]) == 1, f'{label}: header pins are on {rail[name]}'):
            continue
        raw = next(iter(rail[name]))
        t.holds(raw, f'2*power.{name} schottky.{first}', label)
        middle = t.pin(t.owner(raw, f'schottky.{first}', label)[0] or header, second)
        t.holds(middle, f'schottky.{second} fuse', label)
        t.need(t.across(middle, 'fuse', label) == supply, f'{label}: the fuse does not feed {supply}')
        t.between(supply, gnd, '10u', f'{label}, bulk')
        near = sum(1 for r in {r for r, _ in t.nets.get(supply, ())} if t.kinds[r] == '100n' and {t.at.get((r, p)) for p in '12'} == {supply, gnd})
        t.need(near == want, f'{supply} has {near} decoupling capacitors, needs {want}')
    t.holds(vcc, 'fuse 10u 6*100n 2*opamp.v+ ota.v+ 2*comparator.v+ switch.v+ clamp.k 100R', 'VCC')
    t.holds(vee, 'fuse 10u 4*100n 2*opamp.v- ota.v- switch.v- ota.bias 620k', 'VEE')
    feed = t.across(vcc, '100R', '+5 V supply')
    t.holds(feed, '100R 1u regulator.in', '+5 V supply, regulator input')
    t.between(feed, gnd, '1u', '+5 V supply, regulator input')
    t.between(p5, gnd, '10u', '+5 V supply, output')
    t.holds(p5, 'regulator.out 10u 5*100n 3*nand.v+ flipflop.v+ oneshot.v+ 2*pot.cw trim.cw 2*button.a toggle3.common 2*clamp.k clamp.mid 20k 3*4.7k 2.2k 10k '
            '3*100k 47k 14.7k 30k 2.8k0.1 100k flipflop.d flipflop.clear flipflop.preset oneshot.r oneshot.a oneshot.rc', '+5 V loads')
    for ref, kind in t.kinds.items():
        if kind in ('nand', 'flipflop', 'oneshot', 'comparator', 'switch'):
            low = 'gnd' if kind == 'switch' else 'v-'
            t.need(t.pin(ref, low) == gnd, f'{ref}: the ground pin is on {t.pin(ref, low)}')
    for ref, kind in t.kinds.items():
        if kind == 'regulator':
            t.need(all(t.at.get((ref, p)) == gnd for p in '2367') and all(t.loose((ref, p)) for p in '45'), f'{ref}: ground or unused pins are wrong')


def check_nets(board: str, nets: dict[str, set], kinds: dict[str, str] | None = None) -> list[str]:
    """Findings of the circuit rules on {net name: {(ref, pin)}}, from a schematic or from board pads."""
    kinds = kinds or {ref: KINDS[p['MPN']] for ref, p in spec.placed(board).items()}
    t = Trace(nets, kinds)
    gnd, p5 = spec.GND, spec.P5V
    _power(t)

    tip = {}
    for ref, (name, _) in spec.JACKS.items():
        tip[name] = t.at.get((ref, 'T'))
        t.need(t.at.get((ref, 'S')) == gnd, f'{name} jack: sleeve is on {t.at.get((ref, "S"))}')
        if name in ('SIG', 'RISE CV', 'FALL CV'):
            t.need(t.at.get((ref, 'TN')) == gnd, f'{name} jack: switch contact is on {t.at.get((ref, "TN"))}, not GND')
        else:
            t.need(t.loose((ref, 'TN')), f'{name} jack: switch contact is on {t.at.get((ref, "TN"))}')
    pot = {}
    for ref, (name, *_) in spec.POTS.items():
        pot[name] = {n: t.pin(ref, n) for n in ('ccw', 'wiper', 'cw')}
        t.need((pot[name]['ccw'], pot[name]['cw']) == (gnd, p5), f'{name} pot: clockwise is not +5 V')
        t.need(all(t.at.get((ref, p)) == gnd for p in '45'), f'{name} pot: a mounting tab is not on GND')
    lever = {name: {n: t.pin(ref, n) for n in ('down', 'common', 'up')} for ref, (name, *_) in spec.TOGGLES.items()}

    # Gate comparator with SIG and the button, reset comparator
    t.holds(tip['SIG'], 'jack.tip 2*100k', 'SIG')
    t.between(tip['SIG'], gnd, '100k', 'SIG load')
    level = next((t.at.get((r, p)) for r, k in kinds.items() if k == '100k' for p, q in ('12', '21')
                  if t.at.get((r, q)) == tip['SIG'] and t.at.get((r, p)) not in (gnd, tip['SIG'])), None)
    t.holds(level, '100k clamp.mid 2*pull-down.k 1M comparator.in+', 'gate input')
    clamp, _ = t.owner(level, 'clamp.mid', 'gate input')
    t.need(clamp and (t.pin(clamp, 'a'), t.pin(clamp, 'k')) == (gnd, spec.VCC), 'gate input: the clamp is not GND to VCC')
    lift = next((r for r, p in nets.get(level, ()) if kinds[r] == 'pull-down'), None)
    pressed = t.pin(lift, 'a') if lift else None
    t.holds(pressed, 'pull-down.a 1k 100k 100n', 'button')
    t.between(pressed, gnd, '100k', 'button'), t.between(pressed, gnd, '100n', 'button')
    button = t.only('button')
    t.need({t.at.get((button, p)) for p in '12'} == {p5}, 'button: not from +5 V')
    t.holds(t.pin(button, 'b'), '2*button.b 1k', 'button')
    t.between(t.pin(button, 'b'), pressed, '1k', 'button')
    ref, n = t.owner(level, 'comparator.in+', 'gate comparator')
    gate, threshold = (t.pin(ref, f'out{n}'), t.pin(ref, f'in{n}-')) if ref else (None, None)
    t.holds(gate, 'comparator.out 1M 4.7k nand.in', 'gate comparator')
    t.between(gate, p5, '4.7k', 'gate comparator'), t.between(gate, level, '1M', 'gate comparator')
    t.holds(threshold, '20k 10k 100n 2*comparator.in-', 'threshold 1.67 V')
    t.between(threshold, p5, '20k', 'threshold 1.67 V'), t.between(threshold, gnd, '10k', 'threshold 1.67 V')
    other = {'1': '2', '2': '1'}.get(n)
    ready, slow = (t.pin(ref, f'out{other}'), t.pin(ref, f'in{other}+')) if ref else (None, None)
    t.holds(slow, '100k 1u clamp.a comparator.in+', 'reset')
    t.between(slow, p5, '100k', 'reset'), t.between(slow, gnd, '1u', 'reset')
    drain, _ = t.owner(slow, 'clamp.a', 'reset')
    t.need(drain and t.pin(drain, 'k') == t.pin(drain, 'mid') == p5, 'reset: the discharge diode does not go to +5 V')
    t.holds(ready, 'comparator.out 10k nand.in 4*pull-down.k', 'READY')
    t.between(ready, p5, '10k', 'READY')

    # Envelope: the state drives the target, the capacitor follows
    asr, loop = lever['MODE']['up'], lever['MODE']['down']
    t.need(lever['MODE']['common'] == p5, 'MODE: the common contact is not +5 V')
    t.holds(asr, 'toggle3.up 10k 3*nand.in', 'ASR'), t.holds(loop, 'toggle3.down 10k nand.in', 'LOOP')
    t.between(asr, gnd, '10k', 'ASR'), t.between(loop, gnd, '10k', 'LOOP')
    flop = t.only('flipflop')
    up, up_n = t.pin(flop, 'q1'), t.pin(flop, 'qn1')
    ota = t.only('ota')
    target, feedback, cap = t.pin(ota, 'in1+'), t.pin(ota, 'in1-'), t.pin(ota, 'out1')
    t.holds(target, '6.2k0.1 7.15k0.1 ota.in+', 'target on the non-inverting input')
    t.between(target, up, '6.2k0.1', 'target'), t.between(target, gnd, '7.15k0.1', 'target')
    t.holds(cap, 'ota.out 100n-c0g opamp.in+', 'timing capacitor')
    t.between(cap, gnd, '100n-c0g', 'timing capacitor')
    env, minus = t.amp(cap, '+', 'envelope amplifier')
    t.holds(minus, '2*10k 22p opamp.in-', 'envelope amplifier')
    t.between(minus, env, '10k', 'envelope amplifier'), t.between(minus, gnd, '10k', 'envelope amplifier'), t.between(minus, env, '22p', 'envelope amplifier')
    t.holds(feedback, '10k0.1 4.99k0.1 ota.in-', 'feedback on the inverting input')
    t.between(feedback, env, '10k0.1', 'feedback'), t.between(feedback, gnd, '4.99k0.1', 'feedback')
    t.holds(env, 'opamp.out 10k 22p 2*10k0.1 40.2k 1k-out 2*5.6k', 'ENV')
    t.holds(tip['ENV'], 'jack.tip 1k-out', 'ENV jack'), t.between(env, tip['ENV'], '1k-out', 'ENV jack')
    t.need(all(t.pin(ota, name) == gnd for name in ('in2+', 'in2-', 'out2', 'buffer-in1', 'buffer-in2')) and t.pin(ota, 'bias2') == spec.VEE, 'LM13700: the unused half is not tied off')
    t.need(all(t.loose((ota, p)) for p in ('2', '15', '8', '9')), 'LM13700: a diode bias or buffer output pin is connected')

    # Comparators at half of ENV: the one with the signal on the non-inverting input is the top
    half = next((x for r, k in kinds.items() if k == '10k0.1' for x in {t.at.get((r, '1')), t.at.get((r, '2'))} - {env}
                 if env in (t.at.get((r, '1')), t.at.get((r, '2'))) and x != feedback), None)
    t.holds(half, '2*10k0.1 2.49M comparator.in+ comparator.in-', 'half of ENV')
    t.between(half, gnd, '10k0.1', 'half of ENV')
    ref, n = t.owner(half, 'comparator.in+', 'top comparator')
    top, high = (t.pin(ref, f'out{n}'), t.pin(ref, f'in{n}-')) if ref else (None, None)
    t.holds(high, '2.8k0.1 10k0.1 comparator.in-', 'top level')
    t.between(high, p5, '2.8k0.1', 'top level'), t.between(high, gnd, '10k0.1', 'top level')
    t.holds(top, 'comparator.out 2.49M 4.7k 3*nand.in', 'TOP')
    t.between(top, half, '2.49M', 'TOP'), t.between(top, p5, '4.7k', 'TOP')
    ref, n = t.owner(half, 'comparator.in-', 'bottom comparator')
    bottom, low = (t.pin(ref, f'out{n}'), t.pin(ref, f'in{n}+')) if ref else (None, None)
    t.holds(low, '100k 1k 499k comparator.in+', 'bottom level')
    t.between(low, p5, '100k', 'bottom level'), t.between(low, gnd, '1k', 'bottom level')
    t.holds(bottom, 'comparator.out 499k 4.7k 2*nand.in 10k oneshot.b', 'BOT')
    t.between(bottom, low, '499k', 'BOT'), t.between(bottom, p5, '4.7k', 'BOT')

    # Gates a to f, both delay networks, flip-flop
    gate_n = t.gate('gate a', gate, ready)
    t.holds(gate_n, 'nand.out nand.in 10k', 'GATE_N')
    delayed = t.across(gate_n, '10k', 'clock delay')
    t.holds(delayed, '10k 1n 2*nand.in', 'clock delay')
    t.between(delayed, gnd, '1n', 'clock delay')
    clock = t.gate('gate b', delayed)
    release, asr_n = t.gate('gate c', asr, gate_n), t.gate('gate e', asr)
    t.holds(asr_n, 'nand.out nand.in', 'ASR_N')
    peak = t.gate('gate d', top, asr_n)
    clear, preset = t.pin(flop, 'clear1'), t.pin(flop, 'preset1')
    t.holds(clear, '2.2k 2*pull-down.a flipflop.clear', 'flip-flop clear')
    t.between(clear, p5, '2.2k', 'flip-flop clear')
    t.pull_down(clear, {release, peak, ready}, 'flip-flop clear')
    for net, label in ((release, 'release'), (peak, 'peak')):
        t.holds(net, 'nand.out pull-down.k', label)
    idle = t.across(bottom, '10k', 'restart delay')
    t.holds(idle, '10k 1n pull-down.a nand.in', 'restart delay')
    t.between(idle, gnd, '1n', 'restart delay')
    shot = t.only('oneshot')
    eoc, eoc_n = t.pin(shot, 'q1'), t.pin(shot, 'qn1')
    t.pull_down(idle, {eoc_n, ready}, 'restart delay')
    t.need(preset is not None and preset == t.gate('gate f', loop, idle), 'flip-flop preset: not driven by gate f')
    t.holds(preset, 'nand.out flipflop.preset', 'flip-flop preset')
    t.need(clock is not None and t.pin(flop, 'clock1') == clock, 'flip-flop clock: not driven by gate b')
    t.holds(clock, 'nand.out flipflop.clock', 'flip-flop clock')
    t.need(t.pin(flop, 'd1') == p5, 'flip-flop: D is not +5 V')
    t.need((t.pin(flop, 'clear2'), t.pin(flop, 'preset2'), t.pin(flop, 'd2'), t.pin(flop, 'clock2')) == (p5, p5, gnd, gnd) and t.loose((flop, '9')) and t.loose((flop, '8')),
           'flip-flop: the unused half is not tied off')
    t.holds(up, 'flipflop.q nand.in oneshot.a switch.select 6.2k0.1', 'UP')
    t.holds(up_n, 'flipflop.qn nand.in switch.select', 'UP_N')

    # One-shot
    t.need(t.pin(shot, 'a1') == up, 'one-shot: A is not UP')
    t.need(t.pin(shot, 'b1') == bottom, 'one-shot: B is not BOT')
    t.need(t.pin(shot, 'r1') == p5, 'one-shot: R is not +5 V')
    t.holds(eoc, 'oneshot.q 20k', 'EOC'), t.holds(eoc_n, 'oneshot.qn pull-down.k', 'EOC_N')
    timing = t.pin(shot, 'rc1')
    t.holds(timing, 'oneshot.rc 47k 100n-c0g', 'EOC width'), t.holds(t.pin(shot, 'c1'), 'oneshot.c 100n-c0g', 'EOC width')
    t.between(timing, p5, '47k', 'EOC width'), t.between(timing, t.pin(shot, 'c1'), '100n-c0g', 'EOC width')
    t.need((t.pin(shot, 'a2'), t.pin(shot, 'b2'), t.pin(shot, 'r2'), t.pin(shot, 'rc2')) == (p5, gnd, gnd, p5) and all(t.loose((shot, p)) for p in ('5', '12', '6')),
           'one-shot: the unused half is not tied off')

    # Stage signals and lamps
    rise_n, fall_n = t.gate('gate g', up, t.gate('gate i', top)), t.gate('gate h', up_n, t.gate('gate j', bottom))
    t.holds(rise_n, 'nand.out toggle2.up fet.g', 'RISE_N'), t.holds(fall_n, 'nand.out toggle2.down fet.g', 'FALL_N')
    t.need((lever['STAGE']['up'], lever['STAGE']['down']) == (rise_n, fall_n), 'STAGE: lever up is not RISE')
    stage_n = lever['STAGE']['common']
    t.holds(stage_n, 'toggle2.common 100k 2*nand.in', 'STAGE'), t.between(stage_n, p5, '100k', 'STAGE')
    stg = t.gate('gate k', stage_n)
    t.holds(stg, 'nand.out 20k', 'STG')
    unused = t.gate('unused gate', gnd)
    t.need(unused is not None and unused.startswith('unconnected-'), 'unused gate: its output is connected')
    for ref, name in spec.LAMPS.items():
        lit = t.pin(ref, 'a')
        t.holds(lit, 'lamp.a 5.6k fet.d', f'{name} lamp'), t.between(lit, env, '5.6k', f'{name} lamp')
        t.need(t.pin(ref, 'k') == gnd, f'{name} lamp: the cathode is not on GND')
        shunt, _ = t.owner(lit, 'fet.d', f'{name} lamp')
        t.need(shunt and (t.pin(shunt, 'g'), t.pin(shunt, 's')) == ({'RISE': rise_n, 'FALL': fall_n}[name], gnd), f'{name} lamp: wrong shunt transistor')

    # EOC and STG outputs
    for name, source in (('EOC', eoc), ('STG', stg)):
        masked = t.across(source, '20k', f'{name} output')
        t.holds(masked, '20k pull-down.a opamp.in+', f'{name} output'), t.pull_down(masked, {ready}, f'{name} output')
        out, minus = t.amp(masked, '+', f'{name} output')
        t.holds(out, 'opamp.out opamp.in- 1k-out', f'{name} output'), t.need(minus == out, f'{name} output: not a follower')
        t.holds(tip[name], 'jack.tip 1k-out', f'{name} jack'), t.between(out, tip[name], '1k-out', f'{name} jack')

    # BIP = 1.25 ENV - 5 V
    plus = t.across(env, '40.2k', 'BIP')
    t.holds(plus, '40.2k 49.9k opamp.in+', 'BIP'), t.between(plus, gnd, '49.9k', 'BIP')
    bip, minus = t.amp(plus, '+', 'BIP')
    t.holds(minus, '2*100k 402k 22p opamp.in-', 'BIP')
    t.between(minus, p5, '100k', 'BIP'), t.between(minus, gnd, '402k', 'BIP'), t.between(minus, bip, '100k', 'BIP'), t.between(minus, bip, '22p', 'BIP')
    t.holds(bip, 'opamp.out 100k 22p 1k-out toggle2.up', 'BIP')
    t.holds(tip['BIP'], 'jack.tip 1k-out', 'BIP jack'), t.between(bip, tip['BIP'], '1k-out', 'BIP jack')

    # Curve: the same signal lengthens the rise and, inverted, the fall
    t.need((lever['SHAPE']['up'], lever['SHAPE']['down']) == (bip, gnd), 'SHAPE: lever up is not BIP')
    curve = lever['SHAPE']['common']
    t.holds(curve, 'toggle2.common 1M 100k', 'curve')
    inner = t.across(curve, '100k', 'curve inverter')
    t.holds(inner, '2*100k 22p opamp.in-', 'curve inverter')
    inverted, plus = t.amp(inner, '-', 'curve inverter')
    t.need(plus == gnd, 'curve inverter: the non-inverting input is not on GND')
    t.between(inner, inverted, '100k', 'curve inverter'), t.between(inner, inverted, '22p', 'curve inverter')
    t.holds(inverted, 'opamp.out 100k 22p 1M', 'curve inverter')

    # Summing amplifiers and stage switch
    switch = t.only('switch')
    path = {}
    for n in SECTIONS:
        path[t.pin(switch, f'select{n}')] = (t.pin(switch, f's{n}'), t.pin(switch, f'd{n}'))
    selected = path.get(up, (None, None))[1]
    for name, bend, select in (('RISE', curve, up), ('FALL', inverted, up_n)):
        node = t.across(bend, '1M', f'{name} curve')
        t.holds(node, '130k 357k 1M 100k 22p opamp.in-', f'{name} speed')
        out, level = t.amp(node, '-', f'{name} speed')
        t.between(node, pot[name]['wiper'], '130k', f'{name} knob'), t.holds(pot[name]['wiper'], 'pot.wiper 130k', f'{name} knob')
        t.between(node, tip[f'{name} CV'], '357k', f'{name} CV'), t.holds(tip[f'{name} CV'], 'jack.tip 357k', f'{name} CV')
        t.between(node, out, '100k', f'{name} speed'), t.between(node, out, '22p', f'{name} speed')
        t.holds(out, 'opamp.out 100k 22p switch.s', f'{name} speed')
        t.holds(level, '14.7k 10k 2*opamp.in+', f'{name} speed level'), t.between(level, p5, '14.7k', 'speed level'), t.between(level, gnd, '10k', 'speed level')
        t.need(path.get(select) == (out, selected), f'stage switch: {name} is not selected by {select}')
    t.holds(selected, '2*switch.d 4.7k', 'stage switch')
    t.need(sum(path_end == (gnd, gnd) for path_end in path.values()) == 1 and
           sum(t.at.get((switch, p)) == gnd for p in ('11', '9', '10', '6', '8', '7')) == 6 and t.loose((switch, '12')), 'stage switch: an unused channel is not tied off')

    # Limits and exponential converter
    limited = t.across(selected, '4.7k', 'speed limits')
    t.holds(limited, '4.7k 10k clamp.mid', 'speed limits')
    clamp, _ = t.owner(limited, 'clamp.mid', 'speed limits')
    t.need(clamp and (t.pin(clamp, 'a'), t.pin(clamp, 'k')) == (gnd, p5), 'speed limits: the clamp is not GND to +5 V')
    base = t.across(limited, '10k', 'speed divider')
    t.holds(base, '10k 1k pair.b', 'converter base'), t.between(base, gnd, '1k', 'converter base')
    pair, first = t.owner(base, 'pair.b', 'converter base')
    second = {'1': '2', '2': '1'}.get(first, '')
    held, emitters, output = t.pin(pair, f'c{first}') if pair else None, t.pin(pair, f'e{first}') if pair else None, t.pin(pair, f'c{second}') if pair else None
    t.holds(held, '620k 1n pair.c opamp.in-', 'converter reference'), t.between(held, spec.VEE, '620k', 'converter reference')
    drive, plus = t.amp(held, '-', 'converter amplifier')
    t.need(plus == gnd, 'converter amplifier: the non-inverting input is not on GND')
    t.holds(drive, 'opamp.out 1n 2.2k', 'converter amplifier'), t.between(drive, held, '1n', 'converter amplifier')
    t.holds(emitters, '2.2k 2*pair.e', 'converter emitters'), t.between(drive, emitters, '2.2k', 'converter emitters')
    level = t.pin(pair, f'b{second}') if pair else None
    t.holds(level, '30k 1k 62k pair.b', 'converter level'), t.between(level, p5, '30k', 'converter level'), t.between(level, gnd, '1k', 'converter level')
    wiper = t.across(level, '62k', 'TIME trimmer')
    t.holds(wiper, '62k trim.wiper', 'TIME trimmer')
    trimmer = t.only('trim')
    t.need((t.pin(trimmer, 'ccw'), t.pin(trimmer, 'cw')) == (gnd, p5), 'TIME trimmer: clockwise is not longer')
    t.holds(output, 'pair.c 6.8k', 'converter output')
    bias = t.across(output, '6.8k', 'LM13700 bias')
    t.holds(bias, '6.8k ota.bias', 'LM13700 bias'), t.need(bias == t.pin(ota, 'bias1'), 'LM13700 bias: not pin 1')
    return [f'{board}: {e}' for e in t.errors]


def inventory(board: str) -> dict[str, tuple]:
    out = {}
    for line in json.loads(INVENTORY.read_text())['lines']:
        out |= {p['refdes']: (line['mpn'], line['manufacturer'], line['lcsc']) for p in line['placements'] if p['board'] == board and not p['dnp']}
    return out


def check(root: Path, board: str, erc=True) -> list[str]:
    sch = root / spec.FOLDER[board] / 'cad' / f'{board}.kicad_sch'
    errors = []
    with tempfile.TemporaryDirectory() as d:
        if erc:
            kicad('sch', 'erc', '--severity-all', '--format', 'json', '-o', f'{d}/erc.json', sch)
            report = json.loads(Path(f'{d}/erc.json').read_text())
            errors += [f'{board}: ERC {v["type"]}: {v["description"]}' for s in report['sheets'] for v in s['violations']]
        kicad('sch', 'export', 'netlist', '--format', 'kicadxml', '-o', f'{d}/net.xml', sch)
        nets, parts = read_netlist(Path(f'{d}/net.xml'))
    unknown = {r: p[0] for r, p in parts.items() if p[0] not in KINDS}
    if unknown:
        return errors + [f'{board}: unknown parts {unknown}']
    errors += check_nets(board, nets, {r: KINDS[p[0]] for r, p in parts.items()})
    at = {node: name for name, nodes in nets.items() for node in nodes}
    for pin, want in spec.nets(board).items():
        have = at.pop(pin, None)
        if have != want and not (want is None and (have or '').startswith('unconnected-')):
            errors.append(f'{board}: {pin} is on {have}, the specification says {want}')
    errors += [f'{board}: unexpected pin {pin}' for pin in at]
    if (want := {r: (p['MPN'], p['Manufacturer'], p['LCSC'], p['footprint']) for r, p in spec.placed(board).items()}) != parts:
        errors.append(f'{board}: parts differ from the specification: {sorted(set(parts.items()) ^ set(want.items()))}')
    if (listed := inventory(board)) != (have := {r: p[:3] for r, p in parts.items()}):
        errors.append(f'{board}: parts differ from the inventory: {sorted(set(have.items()) ^ set(listed.items()))}')
    return errors


def netlist(board: str) -> dict[str, set]:
    out: dict[str, set] = {}
    for pin, net in spec.nets(board).items():
        out.setdefault(net or f'unconnected-({pin[0]}-{pin[1]})', set()).add(pin)
    return out


def move(*steps):
    """Mutation: put pins on other nets. Pins are written U1.3; a target is a pin or a net name."""
    def change(nets):
        for pin, target in steps:
            node, goal = tuple(pin.split('.')), tuple(target.split('.'))
            net = next(k for k, v in nets.items() if goal in v or k == target)
            for nodes in nets.values():
                nodes.discard(node)
            nets[net].add(node)
    return change


def swap(a, b):
    """Mutation: exchange two pins."""
    def change(nets):
        one, two = tuple(a.split('.')), tuple(b.split('.'))
        x, y = (next(k for k, v in nets.items() if n in v) for n in (one, two))
        nets[x].remove(one), nets[y].remove(two), nets[x].add(two), nets[y].add(one)
    return change


# rule: (expected finding, change to the netlist)
MUTATIONS = {
    # Supplies
    'a reversed Schottky on +12 V': (r'\+12 V entry', swap('D1.1', 'D1.2')),
    'a reversed Schottky on -12 V': (r'-12 V entry', swap('D2.1', 'D2.2')),
    'a header turned round': (r'power header|V entry: header pins', move(('P1.1', 'D1.2'), ('P1.9', 'D2.1'))),
    'a header ground pin on a rail': (r'power header: ground pins', move(('P1.3', 'P1.1'))),
    'swapped op amp supplies': (r'VCC holds', swap('U2.4', 'U2.11')),
    'swapped LM13700 supplies': (r'VCC holds', swap('U3.11', 'U3.6')),
    'swapped switch supplies': (r'VCC holds', swap('U12.13', 'U12.4')),
    'swapped logic supplies': (r'U10: the ground pin', swap('U10.14', 'U10.7')),
    'logic on +12 V': (r'VCC holds', move(('U9.14', 'VCC'))),
    'a missing decoupling capacitor': (r'VEE has 3 decoupling', move(('C88.2', 'GND'))),
    'swapped regulator pins': (r'\+5 V supply', swap('U4.1', 'U4.8')),
    'a regulator ground pin off ground': (r'U4: ground', move(('U4.6', 'U4.8'))),
    'an extra load on +5 V': (r'\+5 V loads', move(('R87.2', '+5V'))),
    # Gate, button and reset
    'a reversed input clamp': (r'gate input: the clamp', swap('D11.1', 'D11.2')),
    'a button diode the wrong way': (r'gate input|button', move(('D12.3', 'R12.2'), ('D12.1', 'C11.1'), ('D12.2', 'C11.1'))),
    'a button from ground': (r'button: not from', move(('SW4.1', 'GND'), ('SW4.2', 'GND'))),
    'swapped inputs of the gate comparator': (r'gate input', swap('U5.2', 'U5.3')),
    'swapped inputs of the reset comparator': (r'threshold|reset', swap('U5.5', 'U5.6')),
    'swapped outputs of the first comparator': (r'gate comparator', swap('U5.1', 'U5.7')),
    'a reversed reset diode': (r'reset', swap('D13.1', 'D13.2')),
    # State
    'no clock delay': (r'clock delay', move(('C15.1', 'GND'))),
    'a clock taken before its delay': (r'GATE_N|clock delay', move(('U7.4', 'R21.1'), ('U7.5', 'R21.1'))),
    'no restart delay': (r'restart delay', move(('C16.1', 'GND'))),
    'a restart that does not wait for EOC': (r'restart delay: diodes', move(('D16.1', 'D16.2'))),
    'a clear without READY': (r'flip-flop clear: diodes', move(('D15.1', 'D15.2'))),
    'a clear diode with swapped pins': (r'flip-flop clear', swap('D14.1', 'D14.3')),
    'exchanged clear and preset': (r'flip-flop', swap('U10.1', 'U10.4')),
    'exchanged D and clock': (r'flip-flop', swap('U10.2', 'U10.3')),
    'exchanged flip-flop outputs': (r'UP|one-shot', swap('U10.5', 'U10.6')),
    'an unused flip-flop half left open': (r'flip-flop: the unused half', move(('U10.12', 'U10.9'))),
    'exchanged ASR and LOOP contacts': (r'gate c|ASR', swap('SW1.1', 'SW1.3')),
    'a MODE switch without +5 V': (r'MODE: the common', swap('SW1.2', 'SW1.3')),
    'peak detection from the inverted TOP': (r'gate d|TOP', swap('U7.12', 'U9.2')),
    'the release gate from GATE': (r'gate c|gate comparator', swap('U7.10', 'U7.1')),
    # One-shot
    'EOC from the inverted output': (r'EOC', swap('U11.13', 'U11.4')),
    'EOC from the output of the original draft': (r'one-shot: the unused half|EOC', swap('U11.13', 'U11.12')),
    'A and B exchanged': (r'one-shot: A', swap('U11.1', 'U11.2')),
    'a one-shot reset driven by READY': (r'one-shot: R', move(('U11.3', 'U5.7'))),
    'exchanged timing pins': (r'EOC width', swap('U11.14', 'U11.15')),
    'an unused one-shot half that can start': (r'one-shot: the unused half', move(('U11.9', 'GND'))),
    # Envelope
    'target and feedback exchanged': (r'target|feedback', swap('U3.3', 'U3.4')),
    'the target from the inverted state': (r'UP|target', move(('R81.1', 'U10.6'))),
    'a bias current into the wrong half': (r'LM13700', swap('U3.1', 'U3.16')),
    'an open LM13700 buffer input': (r'LM13700: the unused half', move(('U3.10', 'U3.9'))),
    'a connected diode bias pin': (r'LM13700: a diode bias', move(('U3.2', 'VCC'))),
    'swapped envelope amplifier inputs': (r'timing capacitor|envelope amplifier', swap('U2.2', 'U2.3')),
    'swapped inputs of the top comparator': (r'half of ENV|top', swap('U6.2', 'U6.3')),
    'swapped inputs of the bottom comparator': (r'half of ENV|bottom', swap('U6.5', 'U6.6')),
    'exchanged top and bottom outputs': (r'TOP|BOT', swap('U6.1', 'U6.7')),
    'top hysteresis on the wrong side': (r'top level|TOP|half of ENV', move(('R92.2', 'U6.2'))),
    # Speed
    'a reversed RISE pot': (r'RISE pot: clockwise', swap('RV1.1', 'RV1.3')),
    'a reversed FALL pot': (r'FALL pot: clockwise', swap('RV2.1', 'RV2.3')),
    'a wiper swapped with an end': (r'RISE', swap('RV1.2', 'RV1.3')),
    'swapped CV jacks': (r'(RISE|FALL) CV', swap('J2.T', 'J3.T')),
    'the curve with the same sign on both stages': (r'curve', move(('R59.1', 'SW2.2'))),
    'curve signs exchanged': (r'stage switch: RISE', swap('R55.1', 'R59.1')),
    'a stage switch with exchanged selects': (r'stage switch', swap('U12.1', 'U12.16')),
    'a stage switch with exchanged sources': (r'stage switch|speed', swap('U12.3', 'U12.14')),
    'an open unused switch channel': (r'stage switch: an unused', move(('U12.9', 'U12.12'))),
    'swapped inputs of a summing amplifier': (r'RISE', swap('U1.2', 'U1.3')),
    'a limit to the wrong supply': (r'speed limits', move(('D51.2', 'VCC'))),
    'exchanged converter bases': (r'converter', swap('Q1.2', 'Q1.5')),
    'exchanged converter collectors': (r'converter', swap('Q1.6', 'Q1.3')),
    'exchanged emitter and collector': (r'converter', swap('Q1.1', 'Q1.6')),
    'the pin map of the NPN pair turned round': (r'converter', lambda n: (swap('Q1.1', 'Q1.2')(n), swap('Q1.4', 'Q1.5')(n))),
    'swapped inputs of the converter amplifier': (r'converter', swap('U1.12', 'U1.13')),
    'a TIME trimmer that works backwards': (r'TIME trimmer', swap('RV3.1', 'RV3.3')),
    # Outputs and panel
    'exchanged STAGE contacts': (r'STAGE', swap('SW3.1', 'SW3.3')),
    'exchanged SHAPE contacts': (r'SHAPE', swap('SW2.1', 'SW2.3')),
    'exchanged lamps': (r'lamp', swap('D21.2', 'D22.2')),
    'a reversed lamp': (r'RISE lamp', swap('D21.1', 'D21.2')),
    'a lamp transistor of the other stage': (r'lamp|RISE_N', swap('Q2.1', 'Q3.1')),
    'a lamp transistor with exchanged drain and source': (r'lamp', swap('Q2.2', 'Q2.3')),
    'exchanged EOC and STG outputs': (r'EOC|STG', swap('R105.1', 'R107.1')),
    'an EOC output without its mask': (r'EOC output', move(('D81.1', 'D81.2'))),
    'an output without its resistor': (r'ENV', move(('J6.T', 'U2.1'))),
    'exchanged BIP inputs': (r'BIP', swap('U2.6', 'U2.5')),
    'an input switch contact left open': (r'SIG jack: switch contact', move(('J1.TN', 'J4.TN'))),
    'a connected output switch contact': (r'ENV jack: switch contact', move(('J6.TN', 'GND'))),
    'a sleeve off ground': (r'FALL CV jack: sleeve', move(('J3.S', 'J3.T'))),
}


def mutate() -> int:
    clean = netlist(spec.BOARD)
    if found := check_nets(spec.BOARD, clean):
        print('FAIL the clean netlist has findings', found)
        return 1
    failed = 0
    for label, (pattern, change) in MUTATIONS.items():
        nets = {k: set(v) for k, v in clean.items()}
        change(nets)
        errors = check_nets(spec.BOARD, nets)
        found = [e for e in errors if re.search(pattern, e)]
        failed += not found
        print(f'PASS rejects {label}: {found[0][:170]}' if found else f'FAIL accepts {label}: {errors}')
    # The same rules on edited schematic files, to prove that the KiCad export path reaches them.
    files = {
        'a schematic with an open net': (r'converter', 'speed', '(label "VB1"', '(label "OPEN"'),
        'a schematic with another resistor': (r'differ from the inventory', 'envelope', '"RC1206FR-7W1KL"', '"RC0603FR-0710KL"'),
    }
    for label, (pattern, sheet, old, new) in files.items():
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(REPO / 'hardware', Path(d) / 'hardware', ignore=shutil.ignore_patterns('fab', 'assembly', 'drawings', '*.glb'))
            path = Path(d) / spec.FOLDER[spec.BOARD] / f'cad/{sheet}.kicad_sch'
            text = path.read_text()
            assert old in text, (sheet, old)
            path.write_text(text.replace(old, new, 1))
            found = [e for e in check(Path(d), spec.BOARD, erc=False) if re.search(pattern, e)]
        failed += not found
        print(f'PASS rejects {label}: {found[0][:170]}' if found else f'FAIL accepts {label}')
    return int(failed > 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--mutate', action='store_true')
    options = parser.parse_args()
    if (version := kicad('version')) != KICAD:
        raise SystemExit(f'requires KiCad {KICAD}, found {version}')
    errors = [e for board in spec.BOARDS for e in check(REPO, board)]
    for e in errors:
        print('FAIL', e)
    if errors:
        return 1
    print('PASS schematics: ERC empty, circuit rules, specification and inventory agree')
    return mutate() if options.mutate else 0


if __name__ == '__main__':
    raise SystemExit(main())
