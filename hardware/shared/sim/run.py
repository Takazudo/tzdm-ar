#!/usr/bin/env python3
"""Simulate the envelope and write results.json.

    python3 hardware/shared/sim/run.py            # fetch the models if needed, run every gate, write results.json
    python3 hardware/shared/sim/run.py --check    # offline: the recorded results belong to the current circuit

Decks are built from gen/spec.py. The makers do not allow their models to be redistributed: they stay in the git-ignored cache and
only their URLs and hashes are recorded here. The LM13700 model is typical and knows neither the spread of the output current nor
offset, so the spread is a current gain behind the output and the offset a source at the input. The truth table is checked in
logic.py. Needs ngspice 42 with XSPICE, and numpy.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / 'gen')]
import spec  # noqa: E402

if '--check' not in sys.argv:  # the offline check runs in CI without numpy
    import numpy as np

RESULTS = HERE / 'results.json'
CACHE = ROOT / '.circuit-cache/models'
OPAMP = {'part': 'OPA4197IPWR (the model covers OPAx197)', 'title': 'TI OPAx197 PSpice Model (Rev. D), Final 1.3',
         'url': 'https://www.ti.com/lit/zip/SBOMA34',
         'sha256': '9e55fcaa23d54cee025dda3fa9872b11c41c531f82e0802c2b93d51e943666e5',
         'file': 'OPAx197.LIB', 'file_sha256': 'fc5b020e63346e511bd808bf41c856b0150b000bcf8a41fe00eeececb1f422a5'}
OTA = {'part': 'LM13700MX/NOPB', 'title': 'National Semiconductor LM13700 model, copy in Takazudo/zudo-osc-hole-field',
       'url': 'https://raw.githubusercontent.com/Takazudo/zudo-osc-hole-field/f0d2a768dd39ee04a81b7d758b6b84bf25c6390f/design/spec/modules/spice/filter-model/LM13700.MOD',
       'sha256': '666df501773da5e65f7fd3b3c806b2c1ae7770784685dd8191a9df33b382f390'}
# Nexperia does not serve its BCM857BS model to scripts. The runs use a fit to its data sheet curves in diodes.lib. This model of
# another maker's PNP pair is only a comparison: its emission coefficient of 1.11 contradicts the 60 mV per decade of the Nexperia curve.
PNP = {'part': 'BC857BDW1T1, a PNP pair of the same type family, for comparison with BCM857BS,115', 'title': 'onsemi BC857BDW1T1 model, 21 February 2001',
       'url': 'https://www.onsemi.com/download/models/lib/bc857bdw1t1.lib',
       'sha256': 'd60c9b26f80dfca65e5925ff6fba7f1fe89c62f34a46258e1acd6f1bcb911cbb'}
# The op amp model's noise generators have zero DC, AC and transient output but stall ngspice's operating point search.
NOISE = re.compile(r'(?s)\.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0\.1 GLF=0\.1352 RNV=35\.8\n.*?\.ENDS  VNSE_OPAx197')
NOISELESS = '.SUBCKT VNSE_OPAx197 1 2 PARAMS: FLW=0.1 GLF=0.1352 RNV=35.8\nVNOISELESS 1 2 0\n.ENDS  VNSE_OPAx197'

# OPA4197 data sheet: 10 MHz, 120 dB, 20 V/us, output to 0.2 V from the rails, 65 mA, 1.6 pF differential and 6.4 pF common-mode input capacitance.
SIMPLE = '''.subckt SIMPLE p n vp vm o
CD p n 1.6p
CP p 0 6.4p
CN n 0 6.4p
G1 0 x value={limit(1e-3*(v(p)-v(n))*62.83, 1.99e-2, -1.99e-2)}
R1 x 0 15.9Meg
C1 x 0 1n
D1 x hi DCL
D2 lo x DCL
BH hi 0 V=max(v(vp)-0.9,(v(vp)+v(vm))/2)
BL lo 0 V=min(v(vm)+0.9,(v(vp)+v(vm))/2)
.model DCL D (IS=1e-14 N=1)
B2 y 0 V=v(x)
R2 y o 50
.ends'''
# Logic works on levels relative to +5 V: a Schmitt trigger reads a pin (typical HC132 thresholds of the data sheet at 4.5 V),
# XSPICE gates do the logic, and an output is a source of +5 V or 0 V behind the typical 50 ohm (0.2 V at 4 mA).
LOGIC = '''.model SCHMITT hyst(in_low=0.43 in_high=0.45 hyst=0.10 out_lower_limit=0 out_upper_limit=1 input_domain=0.005 fraction=FALSE)
.model CMOS hyst(in_low=0.49 in_high=0.51 hyst=0.02 out_lower_limit=0 out_upper_limit=1 input_domain=0.005 fraction=FALSE)
.model COMPARE adc_bridge(in_low=-1u in_high=1u rise_delay=300n fall_delay=300n)
.model CONTACT SW (VT=0.50 VH=0.05 RON=1 ROFF=1e9)
.model ANALOG SW (VT=1.6 VH=0.2 RON=120 ROFF=1e11)
.model ADC adc_bridge(in_low=0.4 in_high=0.6 rise_delay=5n fall_delay=5n)
.model DAC dac_bridge(out_low=0 out_high=1 out_undef=0 t_rise=10n t_fall=10n)
.model NAND d_nand(rise_delay=15n fall_delay=15n)
.model INVERT d_inverter(rise_delay=10n fall_delay=10n)
.model AND2 d_and(rise_delay=10n fall_delay=10n)
.model FLOP d_dff(clk_delay=20n set_delay=20n reset_delay=20n ic=0 rise_delay=5n fall_delay=5n)
.model HIGH d_pullup(load=1p)
.model LOW d_pulldown(load=1p)
VONE one 0 1
AHIGH dhigh HIGH
ALOW dlow LOW'''
FUSE_R = 4.5                       # 1206L016 R1max, one hour after reflow or a trip
REG_A = 6e-3 + 10e-3               # UA78L05 bias current maximum, and the logic, pull-ups, sliders and lamp shunts
END = 0.01                         # end resistance of a slider as a share of its value
HFE = 200                          # BCM857BS data sheet minimum


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def value(text: str) -> float:
    number, unit = re.match(r'([\d.]+)([pnukM]?)', text).groups()
    return float(number) * {'p': 1e-12, 'n': 1e-9, 'u': 1e-6, 'k': 1e3, 'M': 1e6, '': 1}[unit]


def circuit_digest() -> str:
    """Hash of everything the results are built from: values, nets, models and these scripts."""
    parts = {r: p['value'] for r, p in spec.placed().items()}
    nets = sorted((r, p, n or '') for (r, p), n in spec.nets().items())
    return sha(json.dumps([parts, nets, *(sha((HERE / f).read_bytes()) for f in ('diodes.lib', 'run.py'))]).encode())


def fetch(model: dict) -> bytes:
    path = CACHE / model['sha256'][:16]
    stored = path.exists()
    if stored:
        data = path.read_bytes()
    else:
        request = urllib.request.Request(model['url'], headers={'User-Agent': 'Mozilla/5.0'})
        data = urllib.request.urlopen(request, timeout=60).read()
    if sha(data) != model['sha256']:
        raise SystemExit(f'{model["part"]}: the file differs from the recorded hash; review the new revision')
    if not stored:
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return data


def models() -> list[Path]:
    text = zipfile.ZipFile(io.BytesIO(fetch(OPAMP))).read(OPAMP['file'])
    if sha(text) != OPAMP['file_sha256']:
        raise SystemExit('the TI op amp model file differs from the recorded hash')
    patched, count = NOISE.subn(NOISELESS, text.decode('latin-1').replace('\r\n', '\n'))
    if count != 1:
        raise SystemExit('the noise generator patch does not apply')
    ota, pnp = (fetch(m).decode('latin-1').replace('\r\n', '\n') for m in (OTA, PNP))
    pnp, count = re.subn(r'BF=\S+', 'BF={HFE}', pnp)
    if count != 1 or 'Qbc857bdw1t1' not in pnp:
        raise SystemExit('the current gain of the PNP model cannot be set')
    out = {'opamp.lib': patched, 'ota.lib': ota, 'pnp.lib': pnp}
    for name, content in out.items():
        (CACHE / name).write_text(content, encoding='latin-1')
    return [CACHE / name for name in out]


LIBRARIES: list[Path] = []
PLACED, NETS = spec.placed(), spec.nets()


def node(net: str | None) -> str:
    return '0' if net == spec.GND else 'p5v' if net == spec.P5V else spec.plain(net).lower() if net else 'nc'


def at(ref: str, pin: str) -> str:
    return node(NETS[ref, pin]) if NETS[ref, pin] else f'nc_{ref}_{pin}'.lower()


def ohms(ref: str) -> float:
    return value(PLACED[ref]['value'])


def find(*nets: str) -> str:
    """The only two-pin part between two nets, so that no gate depends on a reference number."""
    found = [r for r in PLACED if r[0] in 'RC' and r[:2] != 'RV' and {at(r, '1'), at(r, '2')} == set(nets)]
    if len(found) != 1:
        raise SystemExit(f'{len(found)} parts between {nets}: {found}')
    return found[0]


JACK = {name: ref for ref, (name, _) in spec.JACKS.items()}
KNOBS = {**{name: ref for ref, (name, *_) in spec.POTS.items()}, 'TIME': 'RV3'}
TOGGLE = {name: ref for ref, (name, *_) in spec.TOGGLES.items()}
SLOW, FAST = 1.0, 0.0


QUIET = {'rise_n': 5, 'fall_n': 5, 'ready': 5, 'eoc': 0, 'eoc_n': 5, 'stg': 0, 'top': 0, 'bot': 0, 'gate': 0, 'gate_n': 5, 'rel_n': 5, 'peak_n': 5}



def around(lines: list[str], net: str, borders: set[str]) -> list[str]:
    """Only the elements that reach the net without crossing a supply or a forced net: the TI model converges far better in a small circuit."""
    def nodes(line):
        name, *rest = line.split()
        count = {'Q': 3, 'M': 4, 'S': 4, 'X': len(rest) - 1}.get(name[0], 2)
        return {*rest[:count], *re.findall(r'v\((\w+)\)', line)} - borders
    parts = {n: nodes(line) for n, line in enumerate(lines) if '\n' not in line and re.match(r'[A-Z]\w+ ', line)}
    supply = {n for n, found in parts.items() if not found or found & {'pos_raw', 'neg_raw', 'pos_d', 'neg_d', 'reg_in', 'reg'}}
    reached, kept = {net}, set()
    while new := {n for n, found in parts.items() if n not in kept and found & reached}:
        kept |= new
        reached |= set().union(*(parts[n] for n in new))
    return [line for n, line in enumerate(lines) if n not in parts or n in kept | supply]


def deck(control: str, knobs=None, sources=None, mode='AR', curved=False, stage='RISE', button=None, bus=12.0, p5=5.0, celsius=25.0, gm=1.0, vos=0.0,
         dvbe=0.0, hfe=HFE, pnp='Q_BCM857BS', leak=0.0, cable=0.0, load=100e3, loop=None, exact=(), tweaks=None, static=None, reset=False,
         ripple=None, forced=None, bare=False, strays=None) -> str:
    """knobs: travel 0 to 1 by name; sources: SPICE source text by input jack; mode: a name or the source texts of (ASR, LOOP).
    bus: volts, or a function of the sign that gives the source text. gm: factor on the LM13700 output current; vos: its input offset;
    dvbe: mismatch of the PNP pair; pnp: its model; leak: A drawn from the timing capacitor. loop: node whose driver gets the loop gain sources; exact:
    output nodes of the op amps that use the TI model. static: {net: V} replaces the logic, comparators and stage switch. reset: keep
    the 0.1 s reset time constant, which is otherwise shortened to 0.1 ms. ripple: source text added to the LM13700 offset; forced: volts
    on every output jack. bare: the LM13700 is its two bias diodes and, in a transient, an ideal current source with its tanh law, because its full
    model often keeps the TI model from an operating point and does not start from supplies at zero. strays: {(net, net): F}."""
    knobs = {'RISE': 0.5, 'FALL': 0.5, 'TIME': 0.5} | (knobs or {})
    sources, tweaks = {'SIG': 'DC 0', 'RISE CV': 'DC 0', 'FALL CV': 'DC 0'} | (sources or {}), tweaks or {}
    size = lambda ref: tweaks.get(ref, ohms(ref))
    rail = bus if callable(bus) else lambda sign: f'DC {sign * bus:g}'
    lines = ['* tzdm-ar', f'.param HFE={hfe:g}', *(f'.include "{f}"' for f in LIBRARIES), f'.include "{HERE / "diodes.lib"}"', SIMPLE, LOGIC,
             # Gear: trapezoidal integration collapses on the op amp model's 1 F internal nodes (found in tzdm-ao).
             # 1 fF at every node keeps the LM13700 model from stalling. Not with the TI model, whose internal nodes are scaled.
             f'.options method=gear {"" if exact else "cshunt=1e-15 rshunt=1e13 "}abstol=1e-10 temp={celsius:g}', f'VBUSP pos_raw 0 {rail(1)}', f'VBUSM neg_raw 0 {rail(-1)}']
    count = iter(range(10 ** 6))

    def read(net, kind='SCHMITT'):
        """Digital node of an input pin."""
        n = next(count)
        lines.extend([f'BIN{n} rel{n} 0 V=v({net})/max(v(p5v),0.5)' if net != '0' else f'VIN{n} rel{n} 0 0', f'ASIN{n} rel{n} lev{n} {kind}',
                      f'CIN{n} {net} 0 5p', f'AIN{n} [lev{n}] [din{n}] ADC'])
        return f'din{n}'

    def drive(digital, net):
        n = next(count)
        lines.extend([f'AOUT{n} [{digital}] [dig{n}] DAC', f'BOUT{n} raw{n} 0 V=v(dig{n})*v(p5v)', f'ROUT{n} raw{n} {net} 50', f'COUT{n} {net} 0 10p'])

    if static is not None:
        static = QUIET | static
        lines += [f'VSTATIC{n} {net} 0 DC {volt:g}' for n, (net, volt) in enumerate(static.items())]
    for ref, p in PLACED.items():
        kind, one, two = p['MPN'], at(ref, '1') if (ref, '1') in NETS else '', at(ref, '2') if (ref, '2') in NETS else ''
        if ref in spec.JACKS:
            name = spec.JACKS[ref][0]
            if name in sources:
                lines.append(f'VJ{ref} {at(ref, "T")} 0 {sources[name]}')
            else:
                if forced is not None:
                    lines.append(f'VF{ref} {at(ref, "T")} 0 DC {forced:g}')
                    continue
                shown = load.get(name, 100e3) if isinstance(load, dict) else load
                lines.append(f'RL{ref} {at(ref, "T")} 0 {shown:g}')
                if cable:
                    lines.append(f'CL{ref} {at(ref, "T")} 0 {cable:g}')
        elif ref[:2] == 'RV':
            travel = min(max(knobs[next(k for k, r in KNOBS.items() if r == ref)], 0), 1)
            lines += [f'R{ref}A {one} {two} {size(ref) * max(travel, END):g}', f'R{ref}B {two} {at(ref, "3")} {size(ref) * max(1 - travel, END):g}']
            if ref in spec.POTS:
                lines.append(f'D{ref} {at(ref, "L")} {at(ref, "E")} D_LAMP')
        elif ref == 'P1':
            continue
        elif ref == TOGGLE['MODE']:
            if static is None:
                texts = [f'DC {int(mode == at(ref, pin).upper())}' for pin in '13'] if isinstance(mode, str) else [mode[('ASR', 'LOOP').index(at(ref, pin).upper())] for pin in '13']
                for pin, text in zip('13', texts):
                    lines += [f'VMODE{pin} mode{pin} 0 {text}', f'SMODE{pin} {at(ref, "2")} {at(ref, pin)} mode{pin} 0 CONTACT']
        elif ref in (TOGGLE['SHAPE'], TOGGLE['STAGE']):
            closed = next(pin for pin in '13' if at(ref, pin) == (('bip_core' if curved else '0') if ref == TOGGLE['SHAPE'] else f'{stage}_n'.lower()))
            if static is None or ref == TOGGLE['SHAPE']:
                lines.append(f'R{ref} {two} {at(ref, closed)} 0.02')
        elif ref == 'SW4':
            lines += [f'VBUTTON press 0 {button or "DC 0"}', f'SBUTTON {one} {at(ref, "3")} press 0 CONTACT']
        elif ref[0] == 'R':
            lines.append(f'{ref} {one} {two} {size(ref):g}')
        elif ref[0] == 'C':
            farad = size(ref) * (1e-3 if not reset and {one, two} == {'por', '0'} else 1)
            if {one, two} != {'eoc_c', 'eoc_rc'}:
                lines.append(f'{ref} {one} {two} {farad:g}')
        elif ref[0] == 'F':
            lines.append(f'R{ref} {one} {two} {FUSE_R}')
        elif kind == 'SS14-E3/61T':
            lines.append(f'D{ref} {two} {one} D_SS14_TYP')
        elif kind == 'BAT54S,215':
            lines += [f'D{ref}A {one} {at(ref, "3")} D_BAT54', f'D{ref}B {at(ref, "3")} {two} D_BAT54']
        elif kind == 'BAT54A,215':
            lines += [f'D{ref}{pin} {at(ref, "3")} {at(ref, pin)} D_BAT54' for pin in '12' if NETS[ref, pin]]
        elif kind == '2N7002,215':
            lines.append(f'M{ref} {at(ref, "3")} {one} {two} {two} M_2N7002')
        elif kind == 'BCM857BS,115':
            for unit, pins in spec.PAIR.items():
                b, e, c = (at(ref, x) for x in pins)
                lines += [f'VBE{unit} {b} {b}_q DC {-dvbe if unit == 2 else 0:g}', f'Q{ref}{unit} {c} {b}_q {e} {pnp}']
        elif kind == 'UA78L05ACDR':
            lines += [f'BREG reg 0 V=max(0,min({p5:g},v({at(ref, "8")})-1.7))', f'RREG reg {one} 0.2',
                      f'BREGI {at(ref, "8")} 0 I={REG_A:g}*max(0,min(1,v({at(ref, "8")})/7))']
        elif kind == 'OPA4197IPWR':
            for unit, pins in spec.QUAD.items():
                o, i, q = (at(ref, x) for x in pins)
                own = f'{o}_drive' if loop == o else o
                lines.append(f'X{ref}{unit} {q} {i} vcc vee {own} {"OPAx197" if o in exact else "SIMPLE"}')
        elif kind == 'LM13700MX/NOPB':
            for half, pins in spec.OTA.items():
                b, d, p_, m, o, i, e = (at(ref, x) for x in pins)
                if half == 2:                       # tied off
                    continue
                if bare:
                    lines += ['.model DBIAS D (IS=1e-14 N=1 CJO=5p)', f'VIABC {b} {b}_x DC 0', f'DB1 {b}_x {b}_y DBIAS', f'DB2 {b}_y vee DBIAS'] + ([f'RBARE {o} 0 1G'] if static is not None else [
                              f'BOTA 0 {o} I=i(VIABC)*tanh((v({p_})-v({m}))/0.0514)', f'DO1 {o} vcc DBIAS', f'DO2 vee {o} DBIAS'])
                    continue
                own = f'{o}_drive' if loop == o else o
                lines += [f'VOS {p_} {p_}_x {ripple or f"DC {-vos:g}"}', f'VGM {o}_x {own} DC 0', f'FGM 0 {own} VGM {gm - 1:g}', f'VIABC {b} {b}_x DC 0', f'RBIAS {b} vee 10G',
                          f'ILEAK {o} 0 DC {leak:g}', f'X{ref} {b}_x {d} {p_}_x {m} {o}_x vee {i} {e} vcc LM13700/NS', f'RNCD {d} 0 1G', f'RNCE {e} 0 1G']
        elif static is not None:                    # logic, comparators and stage switch
            if kind == 'TMUX6112PWR':
                a, _, b = (at(ref, x) for x in spec.CHANNELS[1 if static.get('up', 0) > 2.5 else 2])
                lines.append(f'R{ref} {a} {b} 120')
        elif kind == 'LM393BIPWR':
            for unit, pins in spec.DUAL.items():
                o, i, q = (at(ref, x) for x in pins)
                # The decision is digital: in a long step a purely analog one may jump to the other state inside its hysteresis.
                lines += [f'BCMP{ref}{unit} cmp{ref}{unit} 0 V=v({i})-v({q})', f'ACMP{ref}{unit} [cmp{ref}{unit}] [low{ref}{unit}] COMPARE',
                          f'ALOW{ref}{unit} [low{ref}{unit}] [pull{ref}{unit}] DAC', f'BOC{ref}{unit} {o} 0 I=v({o})/46*v(pull{ref}{unit})', f'C{ref}{unit} {o} 0 20p']
        elif kind == 'SN74HC132PWR':
            for unit, (a, b, y) in spec.GATES.items():
                if NETS[ref, y]:
                    lines.append(f'A{ref}{unit} [{read(at(ref, a))} {read(at(ref, b))}] dy{ref}{unit} NAND')
                    drive(f'dy{ref}{unit}', at(ref, y))
        elif kind == 'SN74HC74PWR':
            clear, d, clock, preset, q, qn = (at(ref, x) for x in spec.FLOPS[1])
            din = [read(x, 'CMOS') for x in (d, clock, preset, clear)]
            lines += [f'APRE {din[2]} dset INVERT', f'ACLR {din[3]} dreset INVERT', f'A{ref} {din[0]} {din[1]} dset dreset dq dqn FLOP']
            drive('dq', q), drive('dqn', qn)
        elif kind == 'CD74HC221M96':
            a, b, r, q, qn, *_ = (at(ref, x) for x in spec.SHOTS[1])
            width = K_WIDTH * size(find('p5v', 'eoc_rc')) * size(find('eoc_c', 'eoc_rc'))
            # A trigger sets the flip-flop, a ramp of 1 V in the pulse width resets it. Triggers during a pulse do nothing.
            lines += [f'ANA {read(a)} dna INVERT', f'ATRIG [dna {read(b)}] dtrig AND2', 'ASHOT dhigh dtrig dlow dend deoc deocn FLOP', 'ASHOTN [deocn] [idle] DAC',
                      'BSHOT 0 shot I=v(idle)>0.5 ? -v(shot)*1m : 1n', f'CSHOT shot 0 {width * 1e-9:g}', 'SEND one end shot 0 SHOT', 'REND end 0 1k',
                      '.model SHOT SW (VT=0.6 VH=0.4 RON=1 ROFF=1e6)', 'AEND [end] [dend] ADC']
            drive('deoc', q), drive('deocn', qn)
        elif kind == 'TMUX6112PWR':
            for unit, pins in spec.CHANNELS.items():
                s, sel, d = (at(ref, x) for x in pins)
                if sel != '0':
                    lines.append(f'S{ref}{unit} {s} {d} {sel} 0 ANALOG')
        else:
            raise SystemExit(f'no model for {ref} {kind}')
    lines += [f'CSTRAY{n} {a} {b} {farad:g}' for n, ((a, b), farad) in enumerate((strays or {}).items())]
    if loop:
        lines += [f'VINJ {loop}_drive {loop} DC 0 AC 1', f'IINJ 0 {loop} DC 0 AC 0']
    if exact:
        lines = around(lines, loop, {'0', 'p5v', 'vcc', 'vee', *static})
    return '\n'.join([*lines, '.control', 'set numdgt=10', control, '.endc', '.end']) + '\n'


def spice(text: str, limit: float = 300) -> list:
    """Rows of numbers of every out* file that the deck wrote with wrdata."""
    with tempfile.TemporaryDirectory() as d:
        # optran: the last resort of the operating point search. Its default of 10 us ends before the op amps have settled.
        (Path(d) / '.spiceinit').write_text('set ngbehavior=psa\nset num_threads=1\nset noaskquit\noptran 1 1 1 1u 5m 0\n')
        (Path(d) / 'deck.cir').write_text(text)
        r = subprocess.run(['ngspice', '-b', 'deck.cir'], cwd=d, capture_output=True, text=True, timeout=limit, env=dict(os.environ, HOME=d))
        files = sorted(Path(d).glob('out*'))
        if not files or re.search(r'(?m)^Error|Timestep too small|aborted', r.stdout + r.stderr):
            raise RuntimeError('ngspice failed:\n' + (r.stdout + r.stderr)[-2500:])
        return [np.loadtxt(f, ndmin=2) for f in files]


# --- measurements -------------------------------------------------------------------------------------------------------------------

K_WIDTH = 0.7                      # CD74HC221: width = K R C


def tran(stop: float, what: str, step: float | None = None, **kw):
    """(time, {node: volts}). what: node names, or i(source)."""
    names = what.split()
    vectors = ' '.join(n if '(' in n else f'v({n})' for n in names)
    d = spice(deck(f'tran {step or stop / 1000:g} {stop:g} 0 {step or stop / 1000:g}\nwrdata out {vectors}', **kw))[0]
    return d[:, 0], dict(zip(names, d[:, 1::2].T))


def point(what: str, **kw) -> dict:
    """Operating point: {node: volts}, i(source) in A."""
    names = what.split()
    d = spice(deck('op\nwrdata out ' + ' '.join(n if '(' in n else f'v({n})' for n in names), **kw))[0]
    return dict(zip(names, map(float, d[0, 1::2])))


def edges(t, y, level=2.5) -> list[tuple[float, bool]]:
    high = y > level
    return [(float(t[i + 1]), bool(high[i + 1])) for i in np.where(high[1:] != high[:-1])[0]]


def pulses(t, y, level=2.5) -> list[tuple[float, float]]:
    """(start, end) of every high time, also one that is not over."""
    out, start = [], float(t[0]) if y[0] > level else None
    for when, up in edges(t, y, level):
        if up:
            start = when
        else:
            out.append((start, when))
            start = None
    return out + ([(start, math.inf)] if start is not None else [])


ON = {'up': 5.0, 'up_n': 0.0}
OFF = {'up': 0.0, 'up_n': 5.0}


def stage_guess(stage: str, **kw) -> float:
    """Length of a linear stage from the bias current at rest."""
    kw = {k: v for k, v in kw.items() if k != 'curved'}
    amps = abs(point('i(viabc)', static=ON if stage == 'RISE' else OFF, **kw)['i(viabc)']) * kw.get('gm', 1)
    return ohms_c() * 4 / max(amps, 1e-12)


def ohms_c() -> float:
    return ohms(find('cap', '0'))


START = 1e-3


# LOOP has no operating point: the contact closes a little later.
LOOP_LATER = ('DC 0', 'PULSE(0 1 0.5m 1u 1u 1e6 2e6)')


def times(**kw) -> dict:
    """Length of the rise and the fall of one AR contour, its peak and the time up to the EOC pulse."""
    guess = [stage_guess(s, **kw) for s in ('RISE', 'FALL')]
    stop = START + 1.9 * sum(guess) + 5e-3
    t, d = tran(stop, 'env_core rise_n fall_n eoc', step=max(min(guess) / 300, 2e-6), sources=kw.pop('sources', {}) | {'SIG': f'PULSE(0 5 {START:g} 1u 1u 0.2m 1e6)'}, **kw)
    rise, fall = ([(b - a) for a, b in pulses(t, 5 - d[n]) if a > START / 2] for n in ('rise_n', 'fall_n'))
    if len(rise) != 1 or len(fall) != 1 or not math.isfinite(rise[0] + fall[0]) or len(edges(t, d['eoc'])) < 1:
        raise RuntimeError(f'incomplete contour with {kw}: rise {rise}, fall {fall}, guess {guess}')
    return {'rise': rise[0], 'fall': fall[0], 'peak': float(d['env_core'].max())}


def margin(out: str, **kw) -> float:
    """Phase margin in degrees at the node out, by Middlebrook's double injection behind the part that drives it."""
    control = (f'ac dec 60 10 100meg\nlet tv=-v({out}_drive)/v({out})\nwrdata out1 tv\nalter vinj ac=0\nalter iinj ac=1\n'
               'ac dec 60 10 100meg\nlet ti=-i(vinj)/(i(vinj)+1)\nwrdata out2 ti')
    exact = () if out == 'cap' else {out}
    # The TI model often misses its operating point in a large circuit, so the low-impedance nodes around the loop are held at the
    # voltages of a run with simple op amps. A slightly different supply helps in the remaining cases and leaves the loop as it is.
    base = {'static': OFF, 'bare': out != 'cap'} | kw
    if exact:
        held = {at(ref, pins[0]) for ref in PLACED if PLACED[ref]['MPN'] == 'OPA4197IPWR' for pins in spec.QUAD.values()} | {'i_exp_e'}
        held -= {out, 'i_exp_e' if out == 'i_exp_drv' else out}
        base['static'] = base['static'] | point(' '.join(sorted(held)), **base)
    for shift in (0, 0.05, -0.05, 0.1, -0.1, 0.2, -0.2):
        try:
            a, b = spice(deck(control, loop=out, exact=exact, bus=12 + shift, **base), limit=10)
            break
        except (RuntimeError, subprocess.TimeoutExpired):
            continue
    else:
        raise RuntimeError(f'loop at {out} with {kw}')
    tv, ti = a[:, 1] + 1j * a[:, 2], b[:, 1] + 1j * b[:, 2]
    loop = (tv * ti - 1) / (tv + ti + 2)
    phase = np.degrees(np.unwrap(np.angle(loop)))
    phase -= 360 * round(phase[0] / 360)
    below = np.where(np.abs(loop) < 1)[0]
    if not len(below) or not below[0]:
        raise RuntimeError(f'{out}: no crossover')
    return float(phase[below[0]] + 180)


def bisect(rises, low=0.0, high=1.0, steps=12) -> float:
    for _ in range(steps):
        middle = (low + high) / 2
        low, high = (low, middle) if rises(middle) else (middle, high)
    return (low + high) / 2


SHORTEST = 0.95e-3                 # the TIME trimmer is set for this rise with RISE at the left, linear


def trimmed(**kw) -> float:
    """Travel of the TIME trimmer; 0 or 1 when the target is out of reach."""
    knobs = {'RISE': FAST, 'FALL': FAST} | kw.pop('knobs', {})
    return bisect(lambda t: stage_guess('RISE', knobs=knobs | {'TIME': t}, **kw) > SHORTEST)


# LM13700 data sheet, 25 C: peak output current 350, 500 and 650 uA at 500 uA of bias current; 300 uA over temperature.
OTA_PEAK = (0.70, 1.30)
OTA_OFFSET, OTA_IOS, OTA_IB = 4e-3, 0.6e-6, 5e-6
OTA_LEAK = {'typical': 0.2e-9, 'data sheet limit': 100e-9}
PAIR_MATCH = 2e-3                  # BCM857BS: VBE1 - VBE2
COMPARATOR = 4e-3                  # LM393B offset over temperature
FLOP_DROP = (0.2 / 4e-3, 0.66 / 4e-3)      # SN74HC74 at 4.5 V and 4 mA: 4.3 V typical, 3.84 V minimum
OPAMP_ERROR = 0.25e-3              # OPA4197 offset over temperature
TOLERANCE = {'0.1': 1e-3, '1': 1e-2}
CAP_TOLERANCE = 0.05


def tolerance(ref: str) -> float:
    return TOLERANCE[re.search(r'([\d.]+)%', PLACED[ref]['value'])[1]]


# --- gates --------------------------------------------------------------------------------------------------------------------------

GATES: list = []


def gate(limit: str):
    def add(function):
        GATES.append((function.__name__, limit, function))
        return function
    return add


ms = lambda s: round(1e3 * s, 3)


@gate('1.2 ms or less for both stages, linear and curved, with TIME trimmed for a rise of 0.95 ms')
def shortest(trim, run):
    knobs = {'RISE': FAST, 'FALL': FAST, 'TIME': trim}
    found = dict(zip(('linear', 'curved'), run(lambda c: times(knobs=knobs, curved=c), (False, True))))
    return max(max(f['rise'], f['fall']) for f in found.values()) <= 1.2e-3, {k: {'rise, ms': ms(f['rise']), 'fall, ms': ms(f['fall'])} for k, f in found.items()}


@gate('5 to 20 s with the slider at the top over part tolerances, TIME trimmed at the bottom; the drift from 5 to 45 C is reported')
def longest(trim, run):
    """The tolerance of every 1 % resistor moves the ratio of the longest to the shortest stage; all of them are added up."""
    refs = [r for r in PLACED if r[0] == 'R' and r[:2] != 'RV' and int(r[1:]) in range(51, 80)]

    def ratio(tweaks, **kw):
        ends = [stage_guess('RISE', knobs={'RISE': e, 'TIME': trim}, tweaks=tweaks, **kw) for e in (FAST, SLOW)]
        return math.log(ends[1] / ends[0])
    base = ratio({})
    moves = run(lambda r: abs(ratio({r: ohms(r) * (1 + tolerance(r))}) - base), refs)
    moves += run(lambda kw: abs(ratio({}, **kw) - base), [{'hfe': 450}, {'dvbe': PAIR_MATCH}, {'bus': 11.4}])
    slow = {'RISE': SLOW, 'FALL': SLOW, 'TIME': trim}
    found = dict(zip(('linear', 'curved'), run(lambda c: times(knobs=slow, curved=c), (False, True))))
    spread = math.exp(sum(moves))
    low, high = min(f[s] for f in found.values() for s in ('rise', 'fall')) / spread, max(f[s] for f in found.values() for s in ('rise', 'fall')) * spread
    drift = {f'{end}, {c} C': round(t, 2) for end, knobs in (('left', {'RISE': FAST}), ('middle', {'RISE': 0.5}), ('right', {'RISE': SLOW}))
             for c, t in zip((5, 45), run(lambda c: stage_guess('RISE', knobs=knobs | {'TIME': trim}, celsius=c) / stage_guess('RISE', knobs=knobs | {'TIME': trim}), (5, 45)))}
    return 5 <= low and high <= 20, {**{f'{k}, s': [round(f['rise'], 2), round(f['fall'], 2)] for k, f in found.items()}, 'over tolerances, s': [round(low, 2), round(high, 2)],
                                    'length against 25 C': drift}


@gate('+1 V changes the time by 1.9 to 2.1 times with the slider at 25, 50 and 75 %')
def cv_law(trim, run):
    jobs = [(k, v) for k in (0.25, 0.5, 0.75) for v in (0, 1)]
    got = run(lambda c: times(knobs={'RISE': c[0], 'FALL': c[0], 'TIME': trim}, sources={'RISE CV': f'DC {c[1]}', 'FALL CV': f'DC {c[1]}'}), jobs)
    found = {f'{jobs[i][0]:.0%}': [round(got[i + 1][s] / got[i][s], 3) for s in ('rise', 'fall')] for i in range(0, 6, 2)}
    return all(1.9 <= x <= 2.1 for v in found.values() for x in v), found


@gate('RISE and FALL within 10 % at equal settings with typical parts; the 1 % resistor corners are reported')
def equal_stages(trim, run):
    knobs = (0, 0.25, 0.5, 0.75, 1)
    got = run(lambda k: times(knobs={'RISE': k, 'FALL': k, 'TIME': trim}), knobs)
    ratios = {f'{k:.0%}': round(g['fall'] / g['rise'], 3) for k, g in zip(knobs, got)}
    refs = [r for r in PLACED if r[0] == 'R' and any(n in ('rise_s', 'fall_s') for n in (at(r, '1') if (r, '1') in NETS else '', at(r, '2') if (r, '2') in NETS else ''))]
    centre = {'RISE': 0.5, 'FALL': 0.5, 'TIME': trim}
    ratio = lambda tweaks: math.log(stage_guess('FALL', knobs=centre, tweaks=tweaks) / stage_guess('RISE', knobs=centre, tweaks=tweaks))
    corner = math.exp(sum(run(lambda r: abs(ratio({r: ohms(r) * 1.01}) - ratio({})), refs)))
    return all(0.9 <= r <= 1.1 for r in ratios.values()), {'fall / rise': ratios, 'all 1 % corners together, factor': round(corner, 2)}


@gate('curved and linear durations within 40 %')
def curve_length(trim, run):
    jobs = [(k, c) for k in (0, 0.5, 1) for c in (False, True)]
    got = run(lambda j: times(knobs={'RISE': j[0], 'FALL': j[0], 'TIME': trim}, curved=j[1]), jobs)
    found = {f'{jobs[i][0]:.0%}': [round(got[i + 1][s] / got[i][s], 3) for s in ('rise', 'fall')] for i in range(0, 6, 2)}
    return all(1 / 1.4 <= x <= 1.4 for v in found.values() for x in v), found


@gate('TIME reaches 0.95 ms inside 3 to 97 % of its travel over the LM13700 output current, the transistor matching, the capacitor, hFE and the resistors')
def trim_range(trim, run):
    cap = find('cap', '0')
    # Resistors that shift the converter: the sum of their 1 % errors as an equivalent base voltage.
    refs = [r for r in PLACED if r[0] == 'R' and r[:2] != 'RV' and int(r[1:]) in range(51, 80)]
    knobs = {'RISE': FAST, 'FALL': FAST, 'TIME': trim}
    base = stage_guess('RISE', knobs=knobs)
    shift = 0.02569 * sum(run(lambda r: abs(math.log(stage_guess('RISE', knobs=knobs, tweaks={r: ohms(r) * (1 + tolerance(r))}) / base)), refs))
    corners = [dict(gm=g, dvbe=s * (PAIR_MATCH + shift), hfe=h, tweaks={cap: ohms(cap) * (1 + s * CAP_TOLERANCE)}) for s, g in ((1, OTA_PEAK[0]), (-1, OTA_PEAK[1])) for h in (HFE, 450)]
    got = run(lambda c: trimmed(**c), corners)
    return 0.03 <= min(got) and max(got) <= 0.97, {'typical': round(trim, 3), 'travel': [round(min(got), 3), round(max(got), 3)], 'resistors as base voltage, mV': round(1e3 * shift, 1)}


def divider(supply: str, middle: str) -> tuple[float, float]:
    """(ratio, largest relative error) of a two-resistor divider to GND."""
    a, b = find(supply, middle), find(middle, '0')
    ratio = ohms(b) / (ohms(a) + ohms(b))
    return ratio, (1 - ratio) * (tolerance(a) + tolerance(b))


@gate('30 mV or more at ENV between the resting level and the comparator, over resistors, offsets, bias currents and the logic level')
def thresholds(trim, run):
    """Worst case by addition, in volts at ENV. +5 V cancels."""
    target, e_target = divider('up', 'target')
    third, e_third = divider('env_core', 'env_3')
    half, e_half = divider('env_core', 'env_2')
    top, e_top = divider('p5v', 'top_ref')
    load = 5 / (ohms(find('up', 'target')) + ohms(find('target', '0')))
    source = ohms(find('env_core', 'env_3')) * third
    ota = (OTA_OFFSET + OTA_IOS * source) / third + OPAMP_ERROR * 2
    # A comparator changes when its hysteresis resistor pulls the other way: rising for TOP, falling for BOT.
    pull = ohms(find('env_core', 'env_2')) * half / ohms(find('top', 'env_2'))
    top_high = 5 * top * (1 + pull) / half
    peak = 5 * target / third
    typical, worst = (peak * (1 - load * r / 5) for r in FLOP_DROP)
    low_peak = worst * (1 - e_target - e_third) - ota
    high_top = top_high * (1 + e_top + e_half) + COMPARATOR / half
    bot, e_bot = divider('p5v', 'bot_ref')
    low_bot = 5 * bot * (1 - e_bot - e_half) / half - COMPARATOR / half - 0.1e-3 / half
    found = {'peak typical, V': round(typical, 3), 'peak worst, V': round(low_peak, 3), 'TOP rising worst, V': round(high_top, 3), 'margin at TOP, mV': round(1e3 * (low_peak - high_top)),
             'idle worst, mV': round(1e3 * ota), 'BOT falling worst, mV': round(1e3 * low_bot), 'margin at BOT, mV': round(1e3 * (low_bot - ota))}
    # The same at both ends of the speed range in the full circuit, with the offset at its limit against each stage.
    contours = run(lambda c: times(knobs={'RISE': c[0], 'FALL': c[0], 'TIME': trim}, vos=c[1]), [(k, v) for k in (0, 1) for v in (-OTA_OFFSET, OTA_OFFSET)])
    found['contours with the offset limit, s'] = [round(c[s], 4) for c in contours for s in ('rise', 'fall')]
    return low_peak - high_top >= 0.03 and low_bot - ota >= 0.03, found


@gate('peak reached at 11.4 V bus and +5 V at its upper limit of 5.25 V, inside the guaranteed LM13700 output range')
def headroom(trim, run):
    p = point('vcc cap env_core', static={**ON, 'up': 5.25}, p5=5.25, bus=11.4)
    room = p['vcc'] - p['cap']
    return room >= 3.0 and p['env_core'] > 8.3, {'VCC, V': round(p['vcc'], 2), 'capacitor, V': round(p['cap'], 3), 'ENV, V': round(p['env_core'], 3), 'room, V': round(room, 2),
                                                 'room the data sheet needs, V': 3.0}


@gate('8.0 V within 1 % of 1.6 x +5 V while ASR holds, typical parts')
def sustain(trim, run):
    t, d = tran(60e-3, 'env_core env_j', mode='ASR', knobs={'RISE': 0.2, 'FALL': 0.2, 'TIME': trim}, sources={'SIG': 'PULSE(0 5 1m 1u 1u 1 2)'})
    level = float(d['env_core'][-1])
    return abs(level / 8 - 1) <= 0.01, {'ENV, V': round(level, 3)}


@gate('the longest contour completes with the typical leakage; the longest stage that completes at the data sheet limit is reported')
def leakage(trim, run):
    slow = {'RISE': SLOW, 'FALL': SLOW, 'TIME': trim}
    typical = times(knobs=slow, leak=OTA_LEAK['typical'])

    def completes(knob, amps):
        try:
            return times(knobs={'RISE': knob, 'FALL': knob, 'TIME': trim}, leak=amps)
        except RuntimeError:
            return None
    tolerated = [a for a, ok in zip((5, 10, 20, 30, 40), run(lambda a: completes(SLOW, a * 1e-9), (5, 10, 20, 30, 40))) if ok]
    knobs = (0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.65)
    limit = next(((k, stage_guess('RISE', knobs={'RISE': k, 'TIME': trim}), r) for k, r in zip(knobs, run(lambda k: completes(k, OTA_LEAK['data sheet limit']), knobs)) if r), None)
    held = point('env_core', static=ON, knobs=slow, leak=OTA_LEAK['typical'])['env_core'] - point('env_core', static=ON, knobs=slow)['env_core']
    return bool(typical and tolerated and limit), {
        'typical 0.2 nA, s': [round(typical['rise'], 2), round(typical['fall'], 2)], 'shift of the held level, mV': round(1e3 * held, 2),
        'leakage that the longest setting tolerates, nA': max(tolerated, default=0),
        'data sheet limit 100 nA: highest slider position that completes': f'{limit[0]:.0%}, {limit[1]:.1f} s without leakage' if limit else 'none'}


@gate('EOC between 2 and 5 ms over tolerances')
def eoc_width(trim, run):
    # tzdm-sh read K = 0.64 to 0.795 from the four curves of data sheet figure 6, which do not name their capacitors; the table adds 10 %.
    rc = ohms(find('p5v', 'eoc_rc')) * ohms(find('eoc_c', 'eoc_rc'))
    ends = [0.64 * 0.9 * rc * 0.99 * (1 - CAP_TOLERANCE), 0.795 * 1.1 * rc * 1.01 * (1 + CAP_TOLERANCE)]
    return 2e-3 <= ends[0] and ends[1] <= 5e-3, {'nominal, ms': ms(K_WIDTH * rc), 'range, ms': [ms(e) for e in ends]}


@gate('one EOC pulse for every completed fall, also with 2 mV of interference at 50 Hz on the envelope at the longest fall')
def eoc_count(trim, run):
    # The interference comes in through the LM13700 offset source, which moves ENV by three times as much near the end of a stage.
    knobs = {'RISE': 0.6, 'FALL': SLOW, 'TIME': trim}
    t, d = tran(14.0, 'env_core eoc fall_n', step=1e-3, knobs=knobs, sources={'SIG': 'PULSE(0 5 1m 1u 1u 1m 1e6)'}, ripple='SIN(0 2m 50)')
    found = {'EOC pulses': len(pulses(t, d['eoc'])), 'falls': len(pulses(t, 5 - d['fall_n']))}
    return found == {'EOC pulses': 1, 'falls': 1}, found


@gate('the fastest LOOP repeats without a missed cycle, one EOC pulse for each; the frequency is reported')
def fastest_loop(trim, run):
    def one(curved):
        t, d = tran(0.12, 'env_core up eoc', step=5e-6, mode=LOOP_LATER, curved=curved, knobs={'RISE': FAST, 'FALL': FAST, 'TIME': trim})
        starts = [a for a, _ in pulses(t, d['up'])][2:]
        return np.diff(starts), len([a for a, _ in pulses(t, d['eoc']) if starts[0] < a < starts[-1]]), float(d['env_core'].max())
    got = dict(zip(('linear', 'curved'), run(one, (False, True))))
    fine = all(len(p) > 10 and np.ptp(p) < 0.02 * p.mean() and n == len(p) and v > 7.7 for p, n, v in got.values())
    return fine, {k: {'Hz': round(1 / float(p.mean()), 1), 'cycles': len(p), 'EOC pulses': n} for k, (p, n, _) in got.items()}


def loop_margins(trim, run, strays=None) -> dict:
    left, middle, right = ({'RISE': k, 'FALL': k, 'TIME': trim} for k in (FAST, 0.5, SLOW))
    cases = {'RISE summing amplifier': ('v_rise', {}), 'FALL summing amplifier': ('v_fall', {}), 'curve inverter': ('crv_inv', {}), 'BIP amplifier': ('bip_core', {}),
             'converter, smallest current': ('i_exp_drv', {'knobs': right, 'sources': {'RISE CV': 'DC 5', 'FALL CV': 'DC 5'}}), 'converter, right': ('i_exp_drv', {'knobs': right}),
             'converter, middle': ('i_exp_drv', {'knobs': middle}), 'converter, left': ('i_exp_drv', {'knobs': left}),
             'converter, largest current': ('i_exp_drv', {'knobs': left, 'sources': {'RISE CV': 'DC -5', 'FALL CV': 'DC -5'}}),
             'follower, largest current': ('cap', {'knobs': left, 'sources': {'RISE CV': 'DC -5', 'FALL CV': 'DC -5'}}), 'follower, middle': ('cap', {'knobs': middle})}
    for name, out in (('ENV', 'env_core'), ('BIP', 'bip_core'), ('EOC', 'eoc_drv'), ('STG', 'stg_drv')):
        cases |= {f'{name}, {c * 1e9:g} nF': (out, {'cable': c}) for c in (0, 1e-10, 1e-9, 1e-8)}
    return dict(zip(cases, run(lambda c: round(margin(c[0], strays=strays, **c[1]), 1), cases.values())))


@gate('45 degrees or more in every loop; the op amp under test uses the TI model')
def phase_margin(trim, run):
    found = loop_margins(trim, run)
    return min(found.values()) >= 45, found


@gate('1.8 mA or less into the LM13700 bias pin with any input on a 12.6 V bus')
def bias_current(trim, run):
    jobs = [dict(bus=12.6, celsius=c, curved=True, static={**OFF, 'up': u, 'up_n': 5 - u}, knobs={'RISE': 0, 'FALL': 0, 'TIME': 0},
                 sources={'RISE CV': 'DC -12', 'FALL CV': 'DC -12'}, hfe=450) for c in (5, 45) for u in (0, 5)]
    amps = run(lambda j: abs(point('i(viabc)', **j)['i(viabc)']), jobs)
    return max(amps) <= 1.8e-3, {'largest, mA': round(1e3 * max(amps), 2)}


RAMPS = (1, 10, 100)


@gate('EOC and STG stay below 1 V until READY, and one trigger afterwards gives one full contour; supply ramps of 1 to 100 ms and interruptions of 5 and 50 ms')
def power_up(trim, run):
    """The logic is modelled at every supply voltage, which real logic below 2 V is not. Brownouts stay a bench item."""
    def one(job):
        kind, length, mode, held = job
        wave = {'both together': lambda s: f'PWL(0 0 {length}m {12 * s})', '+12 V first': lambda s: f'PWL(0 0 {5 if s < 0 else 0.01}m 0 {length + (5 if s < 0 else 0.01)}m {12 * s})',
                '-12 V first': lambda s: f'PWL(0 0 {5 if s > 0 else 0.01}m 0 {length + (5 if s > 0 else 0.01)}m {12 * s})',
                'interruption': lambda s: f'PWL(0 0 1m {12 * s} 200m {12 * s} 201m 0 {201 + length}m 0 {202 + length}m {12 * s})'}[kind]
        start = (202 + length if kind == 'interruption' else length + 5) / 1e3
        trigger = start + 0.25
        sig = 'DC 5' if held else f'PULSE(0 5 {trigger} 1u 1u 1m 1e6)'
        t, d = tran(trigger + 0.12, 'env_core eoc_j stg_j ready up eoc', step=1e-4, mode=mode, reset=True, bare=True, bus=wave, sources={'SIG': sig}, knobs={'RISE': 0.3, 'FALL': 0.3, 'TIME': trim})
        ready = [a for a, b in pulses(t, d['ready']) if b == math.inf]
        quiet = t < next(iter(edges(t, d['ready'])), (0, 0))[0] - 1e-4
        glitch = float(max(d['eoc_j'][quiet].max(), d['stg_j'][quiet].max()))
        begin = trigger if not held else 0
        rises = [a for a, _ in pulses(t, d['up']) if a > begin]
        ends = [a for a, _ in pulses(t, d['eoc']) if a > max(begin, *ready, 0)]
        fine = len(rises) >= 3 if mode == 'LOOP' else len(rises) == len(ends) == 1 and float(d['env_core'].max()) > 7.7
        return bool(ready) and fine, glitch
    jobs = [(k, n, m, h) for k in ('both together', '+12 V first', '-12 V first') for n in RAMPS for m, h in (('AR', False), ('AR', True), ('LOOP', False))]
    jobs += [('interruption', n, m, False) for n in (5, 50) for m in ('AR', 'LOOP')]
    got = run(one, jobs)
    stuck = [' / '.join(map(str, j)) for j, (ok, _) in zip(jobs, got) if not ok]
    worst = max(g for _, g in got)
    return not stuck and worst < 1.0, {'cases': len(jobs), 'wrong': stuck, 'largest voltage at EOC or STG before READY, V': round(worst, 2)}


# Forward voltages from the diode model and output levels from the data sheets at their limits.
VOL_HC132, VOL_LM393 = 0.33, 0.55  # 4 mA over temperature
VT_LOW, VIL_HC74 = 0.9, 1.35       # lowest negative-going threshold of the SN74HC132 and low level of the SN74HC74, both at 4.5 V


@gate('diode-AND nodes stay below the guaranteed low threshold from 0 to 50 C, +5 V at 5.25 V')
def diode_levels(trim, run):
    def node_level(ohm, low, c):
        d = spice('* diode\n' + f'.include "{HERE / "diodes.lib"}"\n.param HFE=200\n.temp {c}\nV1 p 0 5.25\nR1 p a {ohm}\nD1 a k D_BAT54\nV2 k 0 {low}\n.control\nop\nwrdata out v(a)\n.endc\n.end\n')[0]
        return float(d[0, 1])
    clear = ohms(find('p5v', 'clr_n')) * 0.99
    idle = (ohms(find('bot', 'idle_d')) + ohms(find('p5v', 'bot'))) * 0.99
    found = {}
    for name, ohm, low, limit in (('clear by a gate', clear, VOL_HC132, VIL_HC74), ('clear by READY', clear, VOL_LM393, VIL_HC74), ('restart by EOC', idle, VOL_HC132, VT_LOW), ('restart by READY', idle, VOL_LM393, VT_LOW)):
        found[name] = [round(max(run(lambda c: node_level(ohm, low, c), (0, 50))), 2), limit]
    sink = 5.25 / (ohms(find('p5v', 'ready')) * 0.99) + 4.9 / clear + 4.9 / idle + 2 * 4.9 / (ohms(find('eoc', 'eoc_p')) * 0.99)
    found['READY sinks, mA'] = round(1e3 * sink, 1)
    return all(v[0] < v[1] for v in found.values() if isinstance(v, list)) and sink <= 4e-3, found


@gate('outputs shorted, and 12 V of either sign on every jack with the module off and on: every part inside its ratings')
def faults(trim, run):
    knobs = {'RISE': 0.5, 'FALL': 0.5, 'TIME': trim}
    outputs = {'ENV': 'env_core', 'BIP': 'bip_core', 'EOC': 'eoc_drv', 'STG': 'stg_drv'}
    found, fine = {}, True
    level = point(' '.join(outputs.values()), static={**ON, 'eoc': 5, 'stg': 5}, knobs=knobs, load=1e-3)
    amps = max(abs(v) for v in level.values()) / 1e3
    found['shorted output, mA'] = round(1e3 * amps, 1)

    def one(job):
        bus, volt = job
        p = point('gate_p v_rise v_fall rise_s fall_s vcc vee p5v target env_3 ' + ' '.join(outputs.values()), bus=bus, static={**(ON if bus else {'up': 0, 'up_n': 0}), **({} if bus else dict.fromkeys(QUIET, 0))},
                  knobs=knobs, forced=volt, p5=5 if bus else 0, sources={k: f'DC {volt}' for k in ('SIG', 'RISE CV', 'FALL CV')})
        into = max(abs(volt - p[n]) / 1e3 for n in outputs.values())
        inputs = max(abs(volt - p['gate_p']) / 100e3, abs(volt - p['rise_s']) / 357e3, abs(volt - p['fall_s']) / 357e3)
        return into, inputs, p['gate_p'], abs(p['target'] - p['env_3'])
    rows = run(one, [(b, v) for b in (0.0, 12.0) for v in (-12, 12)])
    worst = max(r[0] for r in rows)
    found |= {'12 V into an output, mA': round(1e3 * worst, 1), 'output resistor, mW': round(1e3 * worst ** 2 * 1e3), 'input current, uA': round(1e6 * max(r[1] for r in rows)),
              'comparator input, V': [round(min(r[2] for r in rows), 2), round(max(r[2] for r in rows), 2)], 'LM13700 differential input, V': round(max(r[3] for r in rows), 2)}
    fine = amps < 65e-3 and worst < 65e-3 and worst ** 2 * 1e3 < 0.5 and max(r[3] for r in rows) < 5 and max(r[1] for r in rows) < 10e-3
    return fine, found


@gate('reported: the same times with the model of another maker for the PNP pair')
def other_pair(trim, run):
    kw = {'pnp': 'Qbc857bdw1t1'}
    own = trimmed(**kw)
    left, middle, right = run(lambda k: stage_guess('RISE', knobs={'RISE': k, 'TIME': own}, **kw), (FAST, 0.5, SLOW))
    return True, {'TIME': round(own, 3), 'left, ms': ms(left), 'middle, ms': ms(middle), 'right, s': round(right, 2)}


@gate('converter: 58 to 61 mV for ten times the current between a quarter and three quarters of the slider at 25 C; its range, drift and the times at the CV limits are reported')
def converter(trim, run):
    def current(item):
        knob, cv, celsius = item
        d = point('vb1 vb2 i_exp iabc', static=ON, knobs={'RISE': knob, 'TIME': trim}, sources={'RISE CV': f'DC {cv}'}, celsius=celsius)
        return 1e3 * (d['vb1'] - d['vb2']), (d['i_exp'] - d['iabc']) / ohms(find('i_exp', 'iabc'))
    marks = (FAST, 0.25, 0.5, 0.75, SLOW)
    cases = [(k, 0, c) for c in (5, 25, 45) for k in marks] + [(FAST, -5, 25), (SLOW, 5, 25)]
    got = dict(zip(cases, run(current, cases)))
    (v1, i1), (v2, i2), (v3, i3) = (got[k, 0, 25] for k in marks[1:4])
    slopes = [(v1 - v2) / math.log10(i1 / i2), (v2 - v3) / math.log10(i2 / i3)]
    short, long = run(lambda a: stage_guess('RISE', knobs={'RISE': a[0], 'TIME': trim}, sources={'RISE CV': f'DC {a[1]}'}), ((FAST, -5), (SLOW, 5)))
    return all(58 <= x <= 61 for x in slopes), {
        'mV for ten times': [round(float(x), 1) for x in slopes], 'current at equal bases, uA': round(1e6 * float(i2 * 10 ** (-v2 / slopes[0])), 1),
        **{f'current at {c} C, uA': {f'{k:.0%}': float(f'{1e6 * got[k, 0, c][1]:.3g}') for k in marks} for c in (5, 25, 45)},
        'current at the CV limits, uA': [float(f'{1e6 * got[k][1]:.3g}') for k in cases[-2:]], 'rise at the CV limits, s': [float(f'{x:.3g}') for x in (short, long)]}


def build(only: list[str]) -> dict:
    LIBRARIES[:] = models()
    with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
        def run(function, items):
            return list(pool.map(function, items))
        trim = trimmed()
        out = {}
        for name, limit, function in GATES:
            if only and name not in only:
                continue
            start = time.monotonic()
            ok, found = function(trim, run)
            out[name] = {'limit': limit, 'status': 'PASS' if ok else 'FAIL', 'found': found}
            print(f'{out[name]["status"]} {name}: {json.dumps(found)} ({time.monotonic() - start:.0f} s)', flush=True)
    return {'circuit_sha256': circuit_digest(),
            'models': [{k: m[k] for k in ('part', 'title', 'url', 'sha256')} for m in (OPAMP, OTA, PNP)],
            'conditions': 'Digital simulation with typical models; nothing was measured. The op amps are a simple 10 MHz model except in the phase margin gate. The logic is '
                          'XSPICE with data sheet levels. The diodes and the PNP pair are fits to the data sheets.', 'gates': out}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('gates', nargs='*', help='run only these gates and do not write results.json')
    options = parser.parse_args()
    if options.check:
        found = json.loads(RESULTS.read_text())
        failed = [k for k, v in found['gates'].items() if v['status'] != 'PASS']
        if found['circuit_sha256'] != circuit_digest() or failed:
            print(f'FAIL: failed gates {failed}, or the results belong to another circuit; run sim/run.py')
            return 1
        print(f'PASS: {len(found["gates"])} recorded gates belong to this circuit')
        return 0
    found = build(options.gates)
    if not options.gates:
        RESULTS.write_text(json.dumps(found, indent=1) + '\n')
    return any(g['status'] != 'PASS' for g in found['gates'].values())


if __name__ == '__main__':
    raise SystemExit(main())
