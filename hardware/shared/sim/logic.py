#!/usr/bin/env python3
"""Truth table against the gates of the netlist, with standard Python only.

    python3 hardware/shared/sim/logic.py [--runs N] [--mutate]

Reference is the owner's truth table written as a state machine, without looking at the circuit. Gates is an event simulation of the
parts in gen/spec.py: the NAND gates, the flip-flop, the one-shot, the pull-down diodes and both delay networks are read from the
netlist; the comparators and the envelope are ideal ramps with hysteresis. Random runs change gate, button and MODE at any time,
with part delays between nothing and the data sheet limits. RISE, FALL and EOC of both must agree within the tolerance of the run, and after every
run a trigger in AR must give one full contour. --mutate breaks the netlist and requires a disagreement.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import heapq
import math
from pathlib import Path
import random
import sys

sys.dont_write_bytecode = True
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'gen')]
import spec  # noqa: E402

JOBS = 4
DELAY = 40e-6                      # both delay networks, the comparators and the logic together
TOP_UP, TOP_DOWN, BOT_DOWN, BOT_UP, PEAK = 7.83, 7.808, 0.099, 0.119, 8.0


class Conditions:
    """Part values of one run. extreme: 'short' or 'long' delays of every part, or None for random ones."""

    def __init__(self, rng: random.Random, extreme: str | None = None):
        pick = lambda low, high: {'short': low, 'long': high}.get(extreme) or rng.uniform(low, high)
        self.pick = pick
        self.nand = lambda: pick(2e-9, 37e-9)               # SN74HC132 at 4.5 V, -40 to 85 C and the longest of both tables
        self.flop = lambda: pick(3e-9, 58e-9)               # SN74HC74, clear and preset
        self.shot = lambda: pick(5e-9, 80e-9)               # CD74HC221, trigger to output
        self.comparator = lambda: pick(0.1e-6, 3e-6)        # LM393B with small overdrive
        self.release = pick(0.05e-6, 0.4e-6)                # pull-up of the diode-AND node, 2.2 k and 25 to 80 pF
        self.rise_level, self.fall_level = pick(1.55, 3.15) / 4.5, pick(0.9, 2.45) / 4.5        # Schmitt thresholds as a share of +5 V
        if self.rise_level - self.fall_level < 0.4 / 4.5:
            self.fall_level = self.rise_level - 0.4 / 4.5
        self.rc = pick(0.94, 1.06)
        self.width = pick(2.5e-3, 4.4e-3)                   # EOC
        self.ready = pick(30e-3, 50e-3)
        self.rise = 10 ** rng.uniform(-3, -1.5)             # 1 to 30 ms for 0 to 8 V, the other stage up to 10 times faster or slower
        self.fall = min(max(self.rise * 10 ** rng.uniform(-1, 1), 1e-3), 30e-3)
        self.tolerance = DELAY * (1 + max(self.rise / self.fall, self.fall / self.rise))   # a late reversal of the fast stage costs that much more in the slow one


# An input event is (time, name, value) with the names sig, button, asr and loop.

def reference(c: Conditions, events: list, stop: float) -> tuple[dict[str, list], bool, set]:
    """{signal: [(time, value)]} of RISE, FALL and EOC by the truth table, and whether an input changed so close to a threshold or
    to the end of the pulse that the table leaves the order open. Last, the (mode, state, change) that occurred."""
    level, state, eoc_end = 0.0, 'idle', -1.0
    held = {'sig': 0, 'button': 0, 'asr': 0, 'loop': 0}
    at_top, at_bottom, gate = False, True, False
    out = {'rise': [(0.0, 0)], 'fall': [(0.0, 0)], 'eoc': [(0.0, 0)]}
    queue = sorted([*events, (c.ready, 'ready', 1), (stop, 'stop', 1)])
    now, ready, stages = 0.0, False, 0
    allowed, own_times, open_order, seen = c.tolerance, [], False, set()

    def show():
        for name, on in (('rise', state == 'rise'), ('fall', state == 'fall'), ('eoc', now < eoc_end)):
            if out[name][-1][1] != on:
                out[name].append((now, int(on)))
        return state != 'idle' or now < eoc_end

    while True:
        # The next thing that the envelope or the EOC pulse does by itself.
        going = {'rise': 1, 'sustain': 1, 'fall': -1, 'idle': -1}[state]
        speed = 8 / c.rise if going > 0 else -8 / c.fall
        due = []
        if state == 'rise' and not at_top:
            due.append((now + max(TOP_UP - level, 0) / speed, 'top'))
        if going < 0 and at_top:
            due.append((now + max(level - TOP_DOWN, 0) / -speed, 'below top'))
        if going > 0 and at_bottom:
            due.append((now + max(BOT_UP - level, 0) / speed, 'left bottom'))
        if state == 'fall' and not at_bottom:
            due.append((now + max(level - BOT_DOWN, 0) / -speed, 'bottom'))
        if now < eoc_end:
            due.append((eoc_end, 'eoc over'))
        when, what, value = queue[0]
        own = min(due, default=(math.inf, ''))
        if own[0] <= when:
            when, what = own
            own_times.append((when, what))
        else:
            queue.pop(0)
            # Leaving the bottom only matters for a release in ASR, and leaving the top only for a gate edge.
            harmless = {'left bottom'} if not held['asr'] else set()
            harmless |= {'below top'} if what not in ('sig', 'button') else set()
            changes = what in held and value != held[what] and (what not in ('sig', 'button') or held['sig'] + held['button'] - held[what] == 0)
            open_order |= changes and any(when != t and abs(when - t) < 2 * allowed for t, own_event in [*own_times[-4:], *due] if own_event not in harmless)
        level = min(max(level + speed * (when - now), 0.0), PEAK)
        now = when
        if what == 'stop':
            return out, open_order, seen
        if what in held:
            if changes and ready:
                mode = 'ASR' if held['asr'] else 'LOOP' if held['loop'] else 'AR'
                place = state if state != 'idle' else 'EOC' if now < eoc_end else 'rest'
                seen.add((mode, place, f"{'gate' if what in ('sig', 'button') else what} {'on' if value else 'off'}"))
            held[what] = value
        if what == 'ready':
            ready = True
        at_top = {'top': True, 'below top': False}.get(what, at_top)
        at_bottom = {'bottom': True, 'left bottom': False}.get(what, at_bottom)
        before, gate = gate, ready and bool(held['sig'] or held['button'])
        asr, loop = held['asr'], held['loop']
        if gate and not before and state in ('fall', 'idle') and (asr or not at_top):       # an edge at the peak is ignored in AR and LOOP
            state = 'rise'
        if state == 'rise' and at_top:
            state = 'sustain'
        if state in ('rise', 'sustain') and asr and not gate:
            state = 'fall'
        if state == 'sustain' and not asr:
            state = 'fall'
        if state == 'fall' and at_bottom:
            state = 'idle'
            eoc_end = max(eoc_end, now + c.width) if now >= eoc_end else eoc_end
        if state == 'idle' and loop and ready and now >= eoc_end:
            state = 'rise'
        stages = stages + 1 if show() else 0
        allowed = c.tolerance + DELAY / 2 * stages


class Gates:
    """Event simulation of the netlist {(reference, pin): net}."""

    def __init__(self, c: Conditions, nets: dict, events: list, stop: float):
        self.c, self.now, self.queue, self.serial = c, 0.0, [], 0
        plain = {k: spec.plain(n) if n else None for k, n in nets.items()}
        kinds = {r: p['MPN'] for r, p in spec.placed().items()}
        values = {r: p['value'] for r, p in spec.placed().items()}
        pins = lambda ref, table: [plain[ref, p] for p in table]
        self.value = {n: 0 for n in plain.values() if n} | {spec.P5V: 1, spec.GND: 0, 'GATE_D': 1, 'GATE_N': 1, 'EOC_N': 1}
        self.gates, self.wired, self.flop, self.shot = [], {}, None, None
        for ref, kind in kinds.items():
            if kind == 'SN74HC132PWR':
                self.gates += [(*pins(ref, g), c.nand()) for g in spec.GATES.values() if plain[ref, g[2]]]
            elif kind == 'BAT54A,215' and plain[ref, '3'] in ('CLR_N', 'IDLE_D'):
                self.wired.setdefault(plain[ref, '3'], set()).update(plain[ref, p] for p in '12' if plain[ref, p])
            elif kind == 'SN74HC74PWR':
                self.flop = pins(ref, spec.FLOPS[1])
            elif kind == 'CD74HC221M96':
                self.shot = pins(ref, spec.SHOTS[1])
        # Delay networks: resistor from the source, 1 nF at the node.
        self.delays = {}
        for node in ('GATE_D', 'IDLE_D'):
            caps = [r for r in kinds if r[0] == 'C' and {plain[r, '1'], plain[r, '2']} == {node, spec.GND}]
            sources = [(r, next(plain[r, p] for p in '12' if plain[r, p] != node)) for r in kinds if r[0] == 'R' and r[:2] != 'RV' and node in (plain[r, '1'], plain[r, '2'])]
            farad = 1e-9 if caps and values[caps[0]].startswith('1n') else 10e-12
            if sources:
                self.delays[node] = {'source': sources[0][1], 'tau': 10e3 * farad * c.rc, 'v': 1.0 if node == 'GATE_D' else 0.0, 'since': 0.0, 'to': 1.0 if node == 'GATE_D' else 0.0, 'fast': False}
        self.delay = {n: c.flop() for n in ('flop',)} | {'shot': c.shot(), 'top': c.comparator(), 'bot': c.comparator(), 'gate': c.comparator()}
        self.pending: dict[str, tuple[int, int]] = {}
        self.level, self.moved = 0.0, 0.0
        self.held = {'sig': 0, 'button': 0}
        self.busy = False
        self.out = {'rise': [(0.0, 0)], 'fall': [(0.0, 0)], 'eoc': [(0.0, 0)]}
        self.value['BOT'] = 1
        for time, name, value in [*events, (c.ready, 'READY', 1), (stop, 'stop', 1)]:
            self.push(time, name, value)
        for net in list(self.value):
            self.changed(net, first=True)
        self.ramp()

    def push(self, time, name, value):
        self.serial += 1
        heapq.heappush(self.queue, (time, self.serial, name, value))
        return self.serial

    def drive(self, net, value, delay):
        """Inertial output: a new target cancels one that has not come out yet."""
        if net is None:
            return
        want = self.pending.get(net, (None, self.value[net]))[1]
        if want == value:
            return
        if value == self.value[net]:
            self.pending.pop(net)
        else:
            self.pending[net] = (self.push(self.now + delay, net, value), value)

    # --- envelope ---
    def ramp(self):
        """Move the envelope to now and plan its next threshold."""
        up = self.value['UP']
        speed = 8 / self.c.rise if self.heading else -8 / self.c.fall
        self.level = min(max(self.level + speed * (self.now - self.moved), 0.0), PEAK)
        self.moved, self.heading = self.now, up
        speed = 8 / self.c.rise if up else -8 / self.c.fall
        for name, level_up, level_down, inverted in (('TOP', TOP_UP, TOP_DOWN, False), ('BOT', BOT_UP, BOT_DOWN, True)):
            goal = level_up if up else level_down
            self.plan.pop(name, None)
            active = self.sensed[name]
            if active == (bool(up) != inverted):
                continue
            distance = (goal - self.level) / speed
            self.plan[name] = self.push(self.now + max(distance, 0), f'cross {name}', int(bool(up) != inverted))

    heading = 0

    # --- delay networks ---
    def slope(self, node):
        d = self.delays[node]
        d['v'] = d['to'] + (d['v'] - d['to']) * math.exp(-(self.now - d['since']) / (0.1e-6 if d['fast'] else d['tau']))
        d['since'] = self.now
        d['fast'] = any(not self.value[n] for n in self.wired.get(node, ()))
        d['to'] = 0.1 if d['fast'] else float(self.value[d['source']])
        level = self.c.rise_level if d['to'] > d['v'] else self.c.fall_level
        self.plan.pop(node, None)
        high = self.value[node]
        if (d['to'] > level) == bool(high) or (d['to'] > d['v'] and high) or (d['to'] < d['v'] and not high):
            return
        ratio = (level - d['to']) / (d['v'] - d['to']) if d['v'] != d['to'] else 1
        after = -math.log(ratio) * (0.1e-6 if d['fast'] else d['tau']) if 0 < ratio < 1 else 0.0
        self.plan[node] = self.push(self.now + after, f'cross {node}', int(d['to'] > d['v']))

    plan: dict
    sensed: dict

    def changed(self, net, first=False):
        v = self.value
        if first and not hasattr(self, 'ready_made'):
            self.plan, self.sensed, self.ready_made = {}, {'TOP': False, 'BOT': True}, True
        for a, b, y, delay in self.gates:
            if net in (a, b):
                self.drive(y, int(not (v[a] and v[b])), delay)
        for node, lows in self.wired.items():
            if node == 'CLR_N' and net in lows:
                high = int(all(v[n] for n in lows))
                self.drive(node, high, self.c.release if high else 20e-9)
        for node, d in self.delays.items():
            if net == d['source'] or net in self.wired.get(node, ()):
                self.slope(node)
        clear, data, clock, preset, q, qn = self.flop
        if net in (clear, preset) or net == clock and v[clock] and not first:
            state = None
            if not v[clear] or not v[preset]:
                state = (int(v[clear]), int(v[preset])) if v[clear] != v[preset] else (1, 1)
            elif net == clock:
                state = (v[data], 1 - v[data])
            if state:
                self.drive(q, state[0], self.delay['flop']), self.drive(qn, state[1], self.delay['flop'])
        a, b, reset, shot, shot_n, *_ = self.shot
        if not first and v[reset] and (net == a and not v[a] and v[b] or net == b and v[b] and not v[a]) and not self.busy:
            self.busy = True
            self.push(self.now + self.delay['shot'], 'shot', 1)
            self.push(self.now + self.delay['shot'] + self.c.width, 'shot', 0)
        if net == 'UP' and not first:
            self.ramp()

    def run(self) -> dict[str, list]:
        while True:
            self.now, serial, name, value = heapq.heappop(self.queue)
            if name == 'stop':
                return self.out
            if name in self.held:
                self.held[name] = value
                self.drive('GATE', int(any(self.held.values())), self.delay['gate'])
                continue
            if name == 'shot':
                self.busy = bool(value)
                *_, shot, shot_n, _, _ = self.shot
                for net, level in ((shot, value), (shot_n, 1 - value)):
                    if net:
                        self.value[net] = level
                        self.changed(net)
            elif name.startswith('cross '):
                node = name[6:]
                if self.plan.get(node) != serial:
                    continue
                del self.plan[node]
                if node in self.sensed:
                    self.sensed[node] = bool(value)
                    self.drive(node, value, self.delay[node.lower()])
                    continue
                self.value[node] = value
                self.changed(node)
            else:
                name = name.upper() if name in ('asr', 'loop') else name
                if name in self.pending:
                    if self.pending[name][0] != serial:
                        continue
                    del self.pending[name]
                elif name not in ('ASR', 'LOOP', 'READY'):
                    continue
                if self.value[name] == value:
                    continue
                self.value[name] = value
                self.changed(name)
            for signal, on in (('rise', not self.value['RISE_N']), ('fall', not self.value['FALL_N']), ('eoc', self.value['EOC'])):
                if self.out[signal][-1][1] != int(on):
                    self.out[signal].append((self.now, int(on)))


def allowance(c: Conditions, track: dict):
    """The accepted time difference at t: the tolerance of the run, and more for every stage since the module last rested."""
    level = lambda signal, t: next(v for when, v in reversed(signal) if when <= t)
    changes = sorted({t for signal in track.values() for t, _ in signal})
    counts, count = [], 0
    for t in changes:
        counts.append((t, count := count + 1))
        if not any(level(signal, t) for signal in track.values()):
            count = 0
    return lambda t: c.tolerance + DELAY / 2 * next(n for when, n in reversed(counts) if when <= t)


def compare(want: dict, have: dict, begin: float, stop: float, allowed) -> list[str]:
    """Every interval longer than allowed in which a signal differs."""
    errors = []
    level = lambda track, t: next(v for when, v in reversed(track) if when <= t)
    for name in want:
        times = sorted({t for track in (want[name], have[name]) for t, _ in track if t >= begin} | {begin, stop})
        start = None
        for t in times:
            differs = t < stop and level(want[name], t) != level(have[name], t)
            if differs and start is None:
                start = t
            elif not differs and start is not None:
                if t - start > allowed(t):
                    errors.append(f'{name} should be {level(want[name], start)} from {start * 1e3:.3f} to {t * 1e3:.3f} ms')
                start = None
    return errors


def scenario(rng: random.Random, c: Conditions) -> tuple[list, float]:
    """Random events: gates from 20 us, button and SIG overlapping, and MODE changes through the open middle position."""
    events, now, mode = [], 0.0, rng.choice(('AR', 'ASR', 'LOOP'))
    if mode != 'AR':
        events.append((0.0, mode.lower(), 1))
    if rng.random() < 0.3:
        events.append((rng.uniform(0, 1e-3), 'sig', 1))
    span = c.rise + c.fall + c.width
    now, held = c.ready + 2 * c.tolerance if rng.random() < 0.7 else rng.uniform(2e-3, c.ready), {'sig': bool(events) and events[-1][1] == 'sig', 'button': False}
    for _ in range(rng.randint(4, 14)):
        now += max(rng.choice((rng.uniform(0, 0.2), rng.uniform(0, 1.2))) * span, 2.5 * c.tolerance)
        kind = rng.random()
        if kind < 0.3:
            new = rng.choice([m for m in ('AR', 'ASR', 'LOOP') if m != mode])
            if mode != 'AR':
                events.append((now, mode.lower(), 0))
                now += rng.uniform(0.2e-3, 3e-3)
            if new != 'AR':
                events.append((now, new.lower(), 1))
            mode = new
        else:
            who = 'sig' if kind < 0.75 else 'button'
            if not held[who] and rng.random() < 0.25 and not any(held.values()):
                events += [(now, who, 1), (now + rng.uniform(20e-6, 60e-6), who, 0)]
                now += 60e-6
            else:
                held[who] = not held[who]
                events.append((now, who, int(held[who])))
    # Afterwards: AR, gate released, and one trigger.
    now = max(now, c.ready) + 3 * c.tolerance
    events += [(now, 'asr', 0), (now, 'loop', 0), (now, 'sig', 0), (now, 'button', 0)]
    now += 1.1 * (c.rise + c.fall) + 2 * c.width
    events += [(now, 'sig', 1), (now + 0.3e-3, 'sig', 0)]
    return events, now


CASES = {('AR', state, change) for state in ('rise', 'fall', 'EOC', 'rest') for change in ('gate on', 'gate off', 'asr on', 'loop on')}
CASES |= {('ASR', state, change) for state in ('rise', 'sustain') for change in ('gate off', 'asr off')}       # both states hold the gate
CASES |= {('ASR', state, change) for state in ('fall', 'EOC', 'rest') for change in ('gate on', 'gate off', 'asr off')}
CASES |= {('LOOP', state, change) for state in ('rise', 'fall', 'EOC') for change in ('gate on', 'gate off', 'loop off')}


def run_once(seed: int, nets: dict) -> tuple[bool, set, list[str]]:
    """(compared with the truth table, cases seen, findings). Ties are only checked for getting stuck."""
    rng = random.Random(seed)
    c = Conditions(rng, (None, None, 'short', 'long')[seed % 4])
    events, last = scenario(rng, c)
    stop = last + 1.05 * (c.rise + c.fall) + 1.2 * c.width + 1e-3
    (want, open_order, seen), have = reference(c, events, stop), Gates(c, nets, events, stop).run()
    errors = [] if open_order else compare(want, have, c.ready + c.tolerance, stop, allowance(c, want))
    for name in ('rise', 'fall', 'eoc'):
        starts = [t for t, v in have[name] if v and t > last]
        if len(starts) != 1 or have[name][-1][1]:
            errors.append(f'{name} comes {len(starts)} times after the last trigger')
    return not open_order, set() if open_order else seen, [f'run {seed}: {e}' for e in errors]


def check(seeds: range, nets: dict, limit: int = 5) -> tuple[int, set, list[str]]:
    compared, cases, errors = 0, set(), []
    for seed in seeds:
        full, seen, found = run_once(seed, nets)
        compared += full
        cases |= seen
        errors += found
        if len(errors) >= limit:
            break
    return compared, cases, errors


def exchange(nets: dict, one: str, two: str) -> dict:
    return {k: {one: two, two: one}.get(spec.plain(n), n) if n else n for k, n in nets.items()}


def rewire(nets: dict, *pins: tuple[str, str]) -> dict:
    """The nets of two pins exchanged."""
    first, second = pins
    return nets | {first: nets[second], second: nets[first]}


def gate_inputs(nets: dict, output: str, old: str, new: str) -> dict:
    """The NAND gate with this output gets another net at the inputs that carry the old one."""
    changed = dict(nets)
    for ref, part in spec.placed().items():
        for a, b, y in spec.GATES.values() if part['MPN'] == 'SN74HC132PWR' else ():
            if nets[ref, y] and spec.plain(nets[ref, y]) == output:
                changed |= {(ref, p): new for p in (a, b) if spec.plain(nets[ref, p]) == old}
    return changed


def without(nets: dict, letter: str, node: str) -> dict:
    """Parts with this reference letter leave the node."""
    return {k: None if n and spec.plain(n) == node and k[0][0] == letter else n for k, n in nets.items()}


MUTATIONS = {
    'clear and preset exchanged': lambda n: rewire(n, ('U10', '1'), ('U10', '4')),
    'one-shot triggered from the wrong edge': lambda n: rewire(n, ('U11', '1'), ('U11', '2')),
    'EOC taken from the inverted output': lambda n: exchange(n, 'EOC', 'EOC_N') | {k: v for k, v in n.items() if k[0] == 'U11'},
    'RISE and FALL gates exchanged': lambda n: exchange(n, 'RISE_N', 'FALL_N'),
    'ASR and LOOP exchanged': lambda n: exchange(n, 'ASR', 'LOOP'),
    'peak falls in ASR too': lambda n: gate_inputs(n, 'PEAK_N', 'ASR_N', spec.P5V),
    'release works in AR too': lambda n: gate_inputs(n, 'REL_N', 'ASR', spec.P5V),
    'restart without waiting for EOC': lambda n: {k: None if v and spec.plain(v) == 'EOC_N' and k[0][0] == 'D' else v for k, v in n.items()},
    'no clock delay': lambda n: without(n, 'C', 'GATE_D'),
    'no clear at the peak': lambda n: {k: None if v and spec.plain(v) == 'PEAK_N' and k[0][0] == 'D' else v for k, v in n.items()},
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--runs', type=int, default=20000)
    parser.add_argument('--mutate', action='store_true')
    options = parser.parse_args()
    if options.mutate:
        missed = [label for label, change in MUTATIONS.items() if not check(range(1000), change(spec.nets()), 1)[2]]
        for label in missed:
            print('MISSED', label)
        print(f'{len(MUTATIONS) - len(missed)} of {len(MUTATIONS)} faults found')
        return bool(missed)
    with ProcessPoolExecutor(JOBS) as pool:
        parts = [pool.submit(check, range(n, options.runs, JOBS), spec.nets()) for n in range(JOBS)]
        results = [part.result() for part in parts]
    compared = sum(result[0] for result in results)
    errors = [e for result in results for e in result[2]]
    errors += [f'never compared: {" / ".join(case)}' for case in sorted(CASES - set().union(*(result[1] for result in results)))]
    for e in errors:
        print('FAIL', e)
    if not errors:
        print(f'PASS {options.runs} random runs: {compared} agree with the truth table in all {len(CASES)} cases, the others have a tie; none is stuck')
    return bool(errors)


if __name__ == '__main__':
    raise SystemExit(main())
