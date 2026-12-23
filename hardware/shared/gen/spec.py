"""The circuit: the only maintained electrical source.

exponential_converter() is kept apart from the rest so that another module can copy it. Every pin of every part is listed; None is a
deliberate no-connect. Orderable identities live here once; the evidence for them is in the component owner bundles.
"""
from __future__ import annotations

from core import Part, Sheet

LIB = 'tzdm-ar'
BOARD = 'tzdm-ar-3u'
FOLDER = {BOARD: f'hardware/{BOARD}'}
GND, VCC, VEE, P5V = 'GND', 'VCC', 'VEE', '+5V'

R0603, R1206, C0603, C1206 = 'R_0603_1608Metric', 'R_1206_3216Metric', 'C_0603_1608Metric', 'C_1206_3216Metric'
SOT23, TSSOP14 = 'SOT-23', 'TSSOP-14_4.4x5mm_P0.65mm'
JACK_FP, POT_FP, TOGGLE_FP = 'Jack_3.5mm_QingPu_WQP518MA', 'PTV09A-4020F', 'Toggle_Dailywell_2MS_T1B1M2'
BUTTON_FP, LAMP_FP = 'SW_CK_PTS645_SMTR92', 'LED_D3.0mm_Everlight_204-10SURD'
TRIM_FP, POWER_FP = 'Potentiometer_Bourns_TC33X_Vertical', 'IDC-Header_2x05_XUNPU_Vertical'

# Parts that stand on the front of the board. Everything else stands on the rear.
FRONT_FP = {JACK_FP, POT_FP, TOGGLE_FP, BUTTON_FP, LAMP_FP}
THROUGH_FP = (FRONT_FP - {BUTTON_FP}) | {POWER_FP}


def _r(value, mpn, lcsc, fp=R0603):
    return ('R', value, fp, mpn, 'YAGEO', lcsc)


# kind: (symbol, value, footprint, MPN, manufacturer, LCSC code; empty = none adopted)
LINES = {
    'jack': ('WQP518MA', 'WQP518MA', JACK_FP, 'WQP518MA', 'Qingpu', ''),
    'pot': ('PTV09A', '10k linear', POT_FP, 'PTV09A-4025F-B103', 'Bourns', 'C7262626'),
    'toggle2': ('Toggle_SPDT', 'ON-ON', TOGGLE_FP, '2MS1T1B1M2QES-5', 'Dailywell', 'C908280'),
    'toggle3': ('Toggle_SPDT', 'ON-OFF-ON', TOGGLE_FP, '2MS3T1B1M2QES', 'Dailywell', ''),
    'button': ('PTS645_SMT', 'PTS645SM13SMTR92', BUTTON_FP, 'PTS645SM13SMTR92 LFS', 'C&K', 'C285488'),
    'lamp': ('LED', 'red 3 mm', LAMP_FP, '204-10SURD/S530-A3', 'Everlight', 'C99772'),
    'power': ('Conn_02x05_Odd_Even', 'IDC2.54-01-05PZS', POWER_FP, 'IDC2.54-01-05PZS', 'XUNPU', 'C7501626'),
    'ota': ('LM13700', 'LM13700MX/NOPB', 'SOIC-16_3.9x9.9mm_P1.27mm', 'LM13700MX/NOPB', 'Texas Instruments', 'C174050'),
    'opamp': ('OPA4197IPWR', 'OPA4197IPWR', TSSOP14, 'OPA4197IPWR', 'Texas Instruments', 'C2057327'),
    'comparator': ('LM393BIPWR', 'LM393BIPWR', 'TSSOP-8_4.4x3mm_P0.65mm', 'LM393BIPWR', 'Texas Instruments', 'C2869777'),
    'nand': ('SN74HC132', 'SN74HC132PWR', TSSOP14, 'SN74HC132PWR', 'Texas Instruments', 'C132995'),
    'flipflop': ('SN74HC74', 'SN74HC74PWR', TSSOP14, 'SN74HC74PWR', 'Texas Instruments', 'C6761'),
    'oneshot': ('CD74HC221', 'CD74HC221M96', 'SOIC-16_3.9x9.9mm_P1.27mm', 'CD74HC221M96', 'Texas Instruments', 'C133954'),
    'switch': ('TMUX6112PWR', 'TMUX6112PWR', 'TSSOP-16_4.4x5mm_P0.65mm', 'TMUX6112PWR', 'Texas Instruments', 'C2673384'),
    'regulator': ('UA78L05ACDR', 'UA78L05ACDR', 'SOIC-8_3.9x4.9mm_P1.27mm', 'UA78L05ACDR', 'Texas Instruments', 'C87360'),
    'pair': ('BCM857BS', 'BCM857BS,115', 'SOT-363_SC-70-6', 'BCM857BS,115', 'Nexperia', 'C105887'),
    'fet': ('2N7002', '2N7002,215', SOT23, '2N7002,215', 'Nexperia', 'C65189'),
    'pull-down': ('BAT54A', 'BAT54A,215', SOT23, 'BAT54A,215', 'Nexperia', 'C130910'),
    'clamp': ('BAT54S', 'BAT54S,215', SOT23, 'BAT54S,215', 'Nexperia', 'C47546'),
    'schottky': ('D_Schottky', 'SS14', 'D_SMA', 'SS14-E3/61T', 'Vishay', 'C47460'),
    'fuse': ('Polyfuse', '160mA 30V PTC', R1206, '1206L016WR', 'Littelfuse', 'C151161'),
    'trim': ('TC33X', '10k', TRIM_FP, 'TC33X-2-103E', 'Bourns', 'C719176'),
    # 0.1 %, 25 ppm/K: the levels that decide whether a stage reaches its end
    '2.8k0.1': _r('2.8k 0.1%', 'RT0603BRD072K8L', 'C861306'), '4.99k0.1': _r('4.99k 0.1%', 'RT0603BRD074K99L', 'C723532'),
    '6.2k0.1': _r('6.2k 0.1%', 'RT0603BRD076K2L', 'C136960'), '7.15k0.1': _r('7.15k 0.1%', 'RT0603BRD077K15L', 'C861562'),
    '10k0.1': _r('10k 0.1%', 'RT0603BRD0710KL', 'C95204'),
    # 1 %, 100 ppm/K
    '100R': _r('100 1%', 'RC0603FR-07100RL', 'C105588'), '1k': _r('1k 1%', 'RC0603FR-071KL', 'C22548'),
    '2.2k': _r('2.2k 1%', 'RC0603FR-072K2L', 'C114662'), '4.7k': _r('4.7k 1%', 'RC0603FR-074K7L', 'C99782'),
    '5.6k': _r('5.6k 1%', 'RC0603FR-075K6L', 'C114627'), '6.8k': _r('6.8k 1%', 'RC0603FR-076K8L', 'C114632'),
    '10k': _r('10k 1%', 'RC0603FR-0710KL', 'C98220'), '14.7k': _r('14.7k 1%', 'RC0603FR-0714K7L', 'C245912'),
    '20k': _r('20k 1%', 'RC0603FR-0720KL', 'C105575'), '30k': _r('30k 1%', 'RC0603FR-0730KL', 'C100001'),
    '40.2k': _r('40.2k 1%', 'RC0603FR-0740K2L', 'C137723'), '47k': _r('47k 1%', 'RC0603FR-0747KL', 'C105579'),
    '49.9k': _r('49.9k 1%', 'RC0603FR-0749K9L', 'C114624'), '62k': _r('62k 1%', 'RC0603FR-0762KL', 'C137694'),
    '100k': _r('100k 1%', 'RC0603FR-07100KL', 'C14675'),
    '130k': _r('130k 1%', 'RC0603FR-07130KL', 'C163432'), '357k': _r('357k 1%', 'RC0603FR-07357KL', 'C273760'),
    '402k': _r('402k 1%', 'RC0603FR-07402KL', 'C874662'), '499k': _r('499k 1%', 'RC0603FR-07499KL', 'C131054'),
    '620k': _r('620k 1%', 'RC0603FR-07620KL', 'C68737'), '1M': _r('1M 1%', 'RC0603FR-071ML', 'C105578'),
    '2.49M': _r('2.49M 1%', 'RC0603FR-072M49L', 'C482797'),
    '1k-out': _r('1k 1% 0.5W', 'RC1206FR-7W1KL', 'C859155', R1206),
    '22p': ('C', '22p 50V C0G', C0603, 'CC0603JRNPO9BN220', 'YAGEO', 'C105620'),
    '1n': ('C', '1n 50V C0G', C0603, 'CL10C102JB8NNNC', 'Samsung Electro-Mechanics', 'C163508'),
    '100n': ('C', '100n 50V X7R', C0603, 'CC0603KRX7R9BB104', 'YAGEO', 'C14663'),
    '100n-c0g': ('C', '100n 50V C0G', C1206, 'CGA5L2C0G1H104JT0Y0N', 'TDK', 'C338082'),
    '1u': ('C', '1u 50V X5R', C0603, 'CL10A105KB8NNNC', 'Samsung Electro-Mechanics', 'C15849'),
    '10u': ('C', '10u 50V X5R', C1206, 'CL31A106KBHNNNE', 'Samsung Electro-Mechanics', 'C13585'),
}

# Panel: reference: (name, net of the tip); inputs have their switch contact on GND, so an unpatched input reads 0 V.
JACKS = {'J1': ('SIG', 'SIG'), 'J2': ('RISE CV', 'RISE_CV'), 'J3': ('FALL CV', 'FALL_CV'), 'J4': ('EOC', 'EOC_J'), 'J5': ('STG', 'STG_J'),
         'J6': ('ENV', 'ENV_J'), 'J7': ('BIP', 'BIP_J')}
INPUTS = ('J1', 'J2', 'J3')
# reference: (name, kind, counter-clockwise end, wiper, clockwise end); clockwise is longer
POTS = {'RV1': ('RISE', 'pot', GND, 'RISE_W', P5V), 'RV2': ('FALL', 'pot', GND, 'FALL_W', P5V)}
# reference: (name, kind, contact 1, common 2, contact 3). Contact 1 is closed with the lever down, contact 3 with the lever up; see layout.py.
TOGGLES = {'SW1': ('MODE', 'toggle3', 'LOOP', P5V, 'ASR'), 'SW2': ('SHAPE', 'toggle2', GND, 'CRV', 'BIP_CORE'),
           'SW3': ('STAGE', 'toggle2', 'FALL_N', 'STAGE_N', 'RISE_N')}
BUTTON = {'SW4': 'TRIG'}
LAMPS = {'D21': 'RISE', 'D22': 'FALL'}

# OPA4197 TSSOP-14 sections: (output, inverting, non-inverting); section 5 is the supply pair 4 and 11.
QUAD = {1: ('1', '2', '3'), 2: ('7', '6', '5'), 3: ('8', '9', '10'), 4: ('14', '13', '12')}
# LM393 sections: (output, inverting, non-inverting); section 3 is the supply pair 8 and 4.
DUAL = {1: ('1', '2', '3'), 2: ('7', '6', '5')}
# SN74HC132 gates: (input, input, output); section 5 is the supply pair 14 and 7.
GATES = {1: ('1', '2', '3'), 2: ('4', '5', '6'), 3: ('9', '10', '8'), 4: ('12', '13', '11')}
# SN74HC74 halves: (clear, data, clock, preset, output, inverted output); section 3 is the supply pair 14 and 7.
FLOPS = {1: ('1', '2', '3', '4', '5', '6'), 2: ('13', '12', '11', '10', '9', '8')}
# CD74HC221 halves: (A, B, reset, output, inverted output, capacitor, resistor and capacitor); section 3 is the supply pair 16 and 8.
SHOTS = {1: ('1', '2', '3', '13', '4', '14', '15'), 2: ('9', '10', '11', '5', '12', '6', '7')}
# TMUX6112 channels: (source, select, drain); section 5 holds VDD 13, VSS 4, GND 5 and the unused pin 12.
CHANNELS = {1: ('3', '1', '2'), 2: ('14', '16', '15'), 3: ('11', '9', '10'), 4: ('6', '8', '7')}
# LM13700 halves: (bias, diode bias, non-inverting, inverting, output, buffer in, buffer out); section 3 is the supply pair 11 and 6.
OTA = {1: ('1', '2', '3', '4', '5', '7', '8'), 2: ('16', '15', '14', '13', '12', '10', '9')}
# BCM857BS transistors: (base, emitter, collector)
PAIR = {1: ('2', '1', '6'), 2: ('5', '4', '3')}


class _Builder:
    """Collects the parts of one sheet on a grid and numbers resistors, capacitors and diodes from a base."""

    def __init__(self, base: int):
        self.base, self.count, self.parts, self.spot = base, {}, [], 0

    def _place(self):
        column, row = self.spot % 10, self.spot // 10
        self.spot += 1
        return round(38.1 + 55.88 * column, 4), round(43.18 + 50.8 * row, 4)

    def add(self, kind, pins, role, ref=None, unit=1):
        symbol, value, fp, mpn, maker, lcsc = LINES[kind]
        if ref is None:
            prefix = {'R': 'R', 'C': 'C', 'Polyfuse': 'F'}.get(symbol, 'D')
            self.count[prefix] = self.count.get(prefix, 0) + 1
            ref = f'{prefix}{self.base + self.count[prefix]}'
        if not isinstance(pins, dict):
            pins = {str(n): net for n, net in enumerate(pins, 1)}
        self.parts.append(Part(symbol, ref, *self._place(), pins, value, f'{LIB}:{fp}', {'MPN': mpn, 'Manufacturer': maker, 'LCSC': lcsc, 'Role': role}, unit))
        return ref

    def amp(self, section, out, minus, plus, role):
        ref, unit = section
        self.add('opamp', dict(zip(QUAD[unit], (out, minus, plus))), role, ref, unit)

    def section(self, kind, table, ref, unit, nets, role):
        self.add(kind, dict(zip(table[unit], nets)), role, ref, unit)

    def supply(self, kind, ref, unit, pins, extra=None):
        """Supply pins of a chip, {pin: net}, with a 100 nF capacitor from each supply to GND."""
        self.add(kind, pins | (extra or {}), 'supply pins', ref, unit)
        for net in pins.values():
            if net != GND:
                self.add('100n', (GND, net) if net == VEE else (net, GND), f'{ref} {net} decoupling')

    def pull_down(self, node, *lows, role):
        """node falls with any of the nets in lows, through a common-anode Schottky pair."""
        self.add('pull-down', dict(zip('12', (*lows, None)[:2])) | {'3': node}, role)

    def panel(self, *refs):
        for ref in refs:
            if ref in JACKS:
                name, net = JACKS[ref]
                self.add('jack', {'T': net, 'S': GND, 'TN': GND if ref in INPUTS else None}, name, ref)
            elif ref in TOGGLES:
                name, kind, *contacts = TOGGLES[ref]
                self.add(kind, contacts, name, ref)
            else:
                name, kind, low, wiper, high = POTS[ref]
                self.add(kind, {'1': low, '2': wiper, '3': high, '4': GND, '5': GND}, name, ref)

    def flags(self, *nets):
        for net in nets:
            self.parts.append(Part('PWR_FLAG', f'#FLG{self.base + len(self.parts)}', *self._place(), {'1': net}, 'PWR_FLAG', flag=True))

    def sheet(self, name, title):
        return Sheet(name, title, tuple(self.parts))


# --- the exponential converter ------------------------------------------------------------------------------------------------------

def exponential_converter(b: _Builder, amp, pair: str, base: str, reference: str, out: str) -> None:
    """Collector current of the second transistor: 19 uA x exp((base - reference) / 26 mV), out of the net `out`.

    amp: (reference, section) of the op amp. It holds the first transistor at the current of the resistor to -12 V. base and reference
    are low-impedance voltages between 0 and about 0.35 V. The load of `out` must stay below about 0.4 V; its series resistor sets the ceiling."""
    drive, held, emitters = f'{out}_DRV', f'{out}_REF', f'{out}_E'
    b.amp(amp, drive, held, GND, 'converter: holds the reference transistor at its current')
    b.add('620k', (held, VEE), 'reference current, 19 uA')
    b.add('1n', (drive, held), 'converter compensation')
    b.add('2.2k', (drive, emitters), 'converter emitter current limit')
    b.section('pair', PAIR, pair, 1, (base, emitters, held), 'converter: reference transistor')
    b.section('pair', PAIR, pair, 2, (reference, emitters, out), 'converter: output transistor')


# --- sheets -------------------------------------------------------------------------------------------------------------------------

def _power() -> Sheet:
    b = _Builder(0)
    b.add('power', ('NEG_RAW',) * 2 + (GND,) * 6 + ('POS_RAW',) * 2, 'Eurorack 10-pin: 1-2 -12 V (red stripe), 3-8 GND, 9-10 +12 V', 'P1')
    b.add('schottky', ('POS_D', 'POS_RAW'), '+12 V reverse polarity')
    b.add('fuse', ('POS_D', VCC), '+12 V resettable fuse')
    b.add('10u', (VCC, GND), 'VCC bulk')
    b.add('schottky', ('NEG_RAW', 'NEG_D'), '-12 V reverse polarity')
    b.add('fuse', ('NEG_D', VEE), '-12 V resettable fuse')
    b.add('10u', (GND, VEE), 'VEE bulk')
    b.add('100R', (VCC, 'REG_IN'), '+5 V supply filter')
    b.add('1u', ('REG_IN', GND), 'regulator input')
    b.add('regulator', {'8': 'REG_IN', **{p: GND for p in '2367'}, '1': P5V, '4': None, '5': None}, '+5 V for logic, knobs and levels', 'U4')
    b.add('10u', (P5V, GND), '+5 V bulk')
    b.flags(GND, VCC, VEE, 'REG_IN')
    return b.sheet('power', 'Power entry and +5 V')


def _logic() -> Sheet:
    b = _Builder(10)

    def nand(ref, unit, one, two, out, role):
        b.section('nand', GATES, ref, unit, (one, two, out), role)

    def compare(ref, unit, out, minus, plus, role):
        b.section('comparator', DUAL, ref, unit, (out, minus, plus), role)
    # Gate: SIG or the button
    b.panel('J1')
    b.add('100k', ('SIG', GND), 'SIG load')
    b.add('100k', ('SIG', 'GATE_P'), 'SIG series')
    b.add('clamp', (GND, VCC, 'GATE_P'), 'SIG clamp, 0 V to VCC')
    b.add('button', (P5V, P5V, 'BTN_C', 'BTN_C'), 'TRIG', 'SW4')
    b.add('1k', ('BTN_C', 'BTN'), 'button charge, 0.1 ms')
    b.add('100k', ('BTN', GND), 'button discharge, 10 ms')
    b.add('100n', ('BTN', GND), 'button debounce')
    b.add('pull-down', {'1': 'GATE_P', '2': 'GATE_P', '3': 'BTN'}, 'the button lifts the comparator input')
    b.add('20k', (P5V, 'CREF'), 'threshold 1.67 V')
    b.add('10k', ('CREF', GND), 'threshold 1.67 V')
    b.add('100n', ('CREF', GND), 'threshold filter')
    compare('U5', 1, 'GATE', 'CREF', 'GATE_P', 'gate comparator')
    b.add('1M', ('GATE', 'GATE_P'), 'gate hysteresis')
    b.add('4.7k', (P5V, 'GATE'), 'comparator pull-up')
    # Reset: READY is low for about 40 ms
    b.add('100k', (P5V, 'POR'), 'reset time')
    b.add('1u', ('POR', GND), 'reset time')
    b.add('clamp', ('POR', P5V, P5V), 'empties the reset capacitor when +5 V falls; the second diode is shorted')
    compare('U5', 2, 'READY', 'CREF', 'POR', 'reset comparator')
    b.add('10k', (P5V, 'READY'), 'comparator pull-up; READY sinks 4 mA with it')
    b.supply('comparator', 'U5', 3, {'8': VCC, '4': GND})
    # Gate edge, clear and preset of the one flip-flop
    nand('U7', 1, 'GATE', 'READY', 'GATE_N', 'a: gate, blocked until READY')
    b.add('10k', ('GATE_N', 'GATE_D'), 'clock delay: lets the clear input release first')
    b.add('1n', ('GATE_D', GND), 'clock delay')
    nand('U7', 2, 'GATE_D', 'GATE_D', 'CLK', 'b: rising edge of the gate')
    nand('U7', 3, 'ASR', 'GATE_N', 'REL_N', 'c: ASR falls when the gate is low')
    nand('U7', 4, 'TOP', 'ASR_N', 'PEAK_N', 'd: AR and LOOP fall at the top')
    nand('U8', 1, 'ASR', 'ASR', 'ASR_N', 'e: not ASR')
    b.add('2.2k', (P5V, 'CLR_N'), 'clear pull-up')
    b.pull_down('CLR_N', 'REL_N', 'PEAK_N', role='clear: release or peak')
    b.pull_down('CLR_N', 'READY', role='clear until READY')
    b.add('10k', ('BOT', 'IDLE_D'), 'restart delay: lets the EOC pulse start first')
    b.add('1n', ('IDLE_D', GND), 'restart delay')
    b.pull_down('IDLE_D', 'EOC_N', 'READY', role='no restart during EOC or before READY')
    nand('U8', 2, 'LOOP', 'IDLE_D', 'PRE_N', 'f: LOOP starts from idle')
    b.section('flipflop', FLOPS, 'U10', 1, ('CLR_N', P5V, 'CLK', 'PRE_N', 'UP', 'UP_N'), 'the state: up or down')
    b.section('flipflop', FLOPS, 'U10', 2, (P5V, GND, GND, P5V, None, None), 'unused half')
    b.panel('SW1')
    b.add('10k', ('ASR', GND), 'MODE pull-down')
    b.add('10k', ('LOOP', GND), 'MODE pull-down')
    # Stage signals and EOC
    nand('U8', 3, 'TOP', 'TOP', 'TOP_N', 'i: not at the top')
    nand('U8', 4, 'BOT', 'BOT', 'BOT_N', 'j: not at the bottom')
    nand('U9', 1, 'UP', 'TOP_N', 'RISE_N', 'g: rising')
    nand('U9', 2, 'UP_N', 'BOT_N', 'FALL_N', 'h: falling')
    b.panel('SW3')
    b.add('100k', (P5V, 'STAGE_N'), 'STAGE pull-up while the contact moves')
    nand('U9', 3, 'STAGE_N', 'STAGE_N', 'STG', 'k: selected stage')
    nand('U9', 4, GND, GND, None, 'unused gate')
    b.section('oneshot', SHOTS, 'U11', 1, ('UP', 'BOT', P5V, 'EOC', 'EOC_N', 'EOC_C', 'EOC_RC'), 'EOC pulse, 3.3 ms')
    b.add('47k', (P5V, 'EOC_RC'), 'EOC width')
    b.add('100n-c0g', ('EOC_C', 'EOC_RC'), 'EOC width')
    b.section('oneshot', SHOTS, 'U11', 2, (P5V, GND, GND, None, None, None, P5V), 'unused half')
    for ref in ('U7', 'U8', 'U9'):
        b.supply('nand', ref, 5, {'14': P5V, '7': GND})
    b.supply('flipflop', 'U10', 3, {'14': P5V, '7': GND})
    b.supply('oneshot', 'U11', 3, {'16': P5V, '8': GND})
    return b.sheet('logic', 'Gate input, reset, state and EOC pulse')


def _speed() -> Sheet:
    b = _Builder(50)
    b.panel('RV1', 'J2', 'RV2', 'J3', 'SW2')
    b.add('14.7k', (P5V, 'SPAN'), 'level of the summing amplifiers, 2.02 V')
    b.add('10k', ('SPAN', GND), 'level of the summing amplifiers')
    for n, stage, curve in ((1, 'RISE', 'CRV'), (2, 'FALL', 'CRV_INV')):
        node, out = f'{stage}_S', f'V_{stage}'
        b.add('130k', (f'{stage}_W', node), f'{stage} knob')
        b.add('357k', (f'{stage}_CV', node), f'{stage} CV, one octave per volt')
        b.add('1M', (curve, node), f'{stage} curve')
        b.amp(('U1', n), out, node, 'SPAN', f'{stage} speed voltage: falls as the time grows')
        b.add('100k', (out, node), f'{stage} feedback')
        b.add('22p', (out, node), f'{stage} compensation')
    b.add('100k', ('CRV', 'CRV_S'), 'curve inverter')
    b.add('100k', ('CRV_INV', 'CRV_S'), 'curve inverter')
    b.add('22p', ('CRV_INV', 'CRV_S'), 'curve inverter compensation')
    b.amp(('U1', 3), 'CRV_INV', 'CRV_S', GND, 'curve inverter for FALL')
    for unit, nets in enumerate((('V_RISE', 'UP', 'V_SEL'), ('V_FALL', 'UP_N', 'V_SEL'), (GND,) * 3, (GND,) * 3), 1):
        b.section('switch', CHANNELS, 'U12', unit, nets, 'stage switch: 1 RISE, 2 FALL, 3 and 4 unused')
    b.add('4.7k', ('V_SEL', 'V_LIM'), 'speed limits')
    b.add('clamp', (GND, P5V, 'V_LIM'), 'speed limits, 0 V to +5 V')
    b.add('10k', ('V_LIM', 'VB1'), 'speed divider')
    b.add('1k', ('VB1', GND), 'speed divider')
    b.add('30k', (P5V, 'VB2'), 'converter reference, 0.2 V')
    b.add('1k', ('VB2', GND), 'converter reference')
    b.add('trim', (GND, 'TIME_W', P5V), 'TIME: clockwise is longer', 'RV3')
    b.add('62k', ('TIME_W', 'VB2'), 'TIME trimmer range')
    exponential_converter(b, ('U1', 4), 'Q1', 'VB1', 'VB2', 'I_EXP')
    b.add('6.8k', ('I_EXP', 'IABC'), 'LM13700 bias current ceiling')
    b.supply('opamp', 'U1', 5, {'4': VCC, '11': VEE})
    b.supply('switch', 'U12', 5, {'13': VCC, '4': VEE}, {'5': GND, '12': None})
    return b.sheet('speed', 'Knobs, CV, curve and exponential converter')


def _envelope() -> Sheet:
    b = _Builder(80)
    b.add('6.2k0.1', ('UP', 'TARGET'), 'target: 8/15 of the logic level')
    b.add('7.15k0.1', ('TARGET', GND), 'target')
    b.add('10k0.1', ('ENV_CORE', 'ENV_3'), 'feedback, a third of ENV')
    b.add('4.99k0.1', ('ENV_3', GND), 'feedback')
    b.section('ota', OTA, 'U3', 1, ('IABC', None, 'TARGET', 'ENV_3', 'CAP', GND, None), 'charges the timing capacitor towards the target')
    b.section('ota', OTA, 'U3', 2, (VEE, None, GND, GND, GND, GND, None), 'unused half')
    b.add('100n-c0g', ('CAP', GND), 'timing capacitor')
    b.amp(('U2', 1), 'ENV_CORE', 'ENV_FB', 'CAP', 'envelope amplifier, gain 2')
    b.add('10k', ('ENV_CORE', 'ENV_FB'), 'envelope amplifier gain')
    b.add('10k', ('ENV_FB', GND), 'envelope amplifier gain')
    b.add('22p', ('ENV_CORE', 'ENV_FB'), 'envelope amplifier compensation')
    b.add('1k-out', ('ENV_CORE', 'ENV_J'), 'ENV short protection')
    b.panel('J6')
    # Comparators at half of ENV
    b.add('10k0.1', ('ENV_CORE', 'ENV_2'), 'half of ENV')
    b.add('10k0.1', ('ENV_2', GND), 'half of ENV')
    b.add('2.8k0.1', (P5V, 'TOP_REF'), 'top at 7.8 V')
    b.add('10k0.1', ('TOP_REF', GND), 'top at 7.8 V')
    b.section('comparator', DUAL, 'U6', 1, ('TOP', 'TOP_REF', 'ENV_2'), 'top comparator')
    b.add('2.49M', ('TOP', 'ENV_2'), 'top hysteresis')
    b.add('4.7k', (P5V, 'TOP'), 'comparator pull-up')
    b.add('100k', (P5V, 'BOT_REF'), 'bottom at 0.1 V')
    b.add('1k', ('BOT_REF', GND), 'bottom at 0.1 V')
    b.section('comparator', DUAL, 'U6', 2, ('BOT', 'ENV_2', 'BOT_REF'), 'bottom comparator')
    b.add('499k', ('BOT', 'BOT_REF'), 'bottom hysteresis')
    b.add('4.7k', (P5V, 'BOT'), 'comparator pull-up')
    b.supply('comparator', 'U6', 3, {'8': VCC, '4': GND})
    # BIP = 1.25 ENV - 5 V
    b.add('40.2k', ('ENV_CORE', 'BIP_P'), 'BIP scale')
    b.add('49.9k', ('BIP_P', GND), 'BIP scale')
    b.add('100k', (P5V, 'BIP_S'), 'BIP offset')
    b.add('402k', ('BIP_S', GND), 'BIP scale')
    b.add('100k', ('BIP_CORE', 'BIP_S'), 'BIP feedback')
    b.add('22p', ('BIP_CORE', 'BIP_S'), 'BIP compensation')
    b.amp(('U2', 2), 'BIP_CORE', 'BIP_S', 'BIP_P', 'BIP amplifier')
    b.add('1k-out', ('BIP_CORE', 'BIP_J'), 'BIP short protection')
    b.panel('J7')
    # Logic outputs, held low until READY
    for section, name in ((3, 'EOC'), (4, 'STG')):
        b.add('20k', (name, f'{name}_P'), f'{name} mask')
        b.pull_down(f'{name}_P', 'READY', role=f'{name} stays low until READY')
        b.amp(('U2', section), f'{name}_DRV', f'{name}_DRV', f'{name}_P', f'{name} output amplifier')
        b.add('1k-out', (f'{name}_DRV', f'{name}_J'), f'{name} short protection')
        b.panel('J4' if name == 'EOC' else 'J5')
    # Lamps: ENV strength, shorted outside their own stage
    for ref, fet, stage in (('D21', 'Q2', 'RISE'), ('D22', 'Q3', 'FALL')):
        b.add('5.6k', ('ENV_CORE', f'{stage}_L'), f'{stage} lamp current')
        b.add('lamp', (GND, f'{stage}_L'), f'{stage} lamp', ref)
        b.add('fet', (f'{stage}_N', GND, f'{stage}_L'), f'{stage} lamp off outside its stage', fet)
    b.supply('opamp', 'U2', 5, {'4': VCC, '11': VEE})
    b.supply('ota', 'U3', 3, {'11': VCC, '6': VEE})
    return b.sheet('envelope', 'Speed-limited follower, comparators, outputs and lamps')


BOARDS = {BOARD: ('tzdm-ar-3u: attack-release envelope', (_power(), _logic(), _speed(), _envelope()))}


def parts(board: str) -> list[tuple[str, Part]]:
    """(sheet name, part) of every real part; a multi-unit part appears once per unit."""
    return [(s.name, p) for s in BOARDS[board][1] for p in s.parts if not p.flag]


def global_nets(board: str) -> set[str]:
    """Nets that more than one sheet uses."""
    where: dict[str, set[str]] = {}
    for sheet, p in parts(board):
        for net in p.pins.values():
            where.setdefault(net, set()).add(sheet)
    return {net for net, sheets in where.items() if net and len(sheets) > 1}


def placed(board: str = BOARD) -> dict[str, dict]:
    """{reference: {kind fields}} of every real part, for boards, parts lists and checks."""
    out: dict[str, dict] = {}
    for _, p in parts(board):
        out.setdefault(p.ref, dict(value=p.value, footprint=p.footprint.split(':')[1], **p.attributes))
    return out


def nets(board: str = BOARD) -> dict[tuple[str, str], str | None]:
    """(reference, pin) to KiCad net name; None is unconnected."""
    shared = global_nets(board)
    return {(p.ref, pin): net if net is None or net in shared else f'/{sheet}/{net}' for sheet, p in parts(board) for pin, net in p.pins.items()}


def plain(net: str) -> str:
    """Net name without its sheet path. The specification never uses one name for two nets."""
    return net.rsplit('/', 1)[-1]
