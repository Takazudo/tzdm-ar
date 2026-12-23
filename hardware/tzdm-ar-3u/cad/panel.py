"""Names and signal path printed on the panel. The positions come from layout.py; panel_art.py draws the rest."""
from __future__ import annotations

import layout as L
import panel_art as A

NAMES = {'J1': 'SIG', 'J2': 'RISE CV', 'J3': 'FALL CV', 'J4': 'EOC', 'J5': 'STG', 'J6': 'ENV', 'J7': 'BIP', 'RV1': 'RISE', 'RV2': 'FALL'}
SWITCHES = {'SW1': dict(name='MODE', ends=('ASR', 'LOOP'), middle=('AR', 4.75, -3.3)), 'SW2': dict(name='SHAPE', ends=('CURVE', 'LINEAR')),
            'SW3': dict(name='STAGE', ends=('RISE', 'FALL'))}
MID, (Y1, _, Y3, Y4) = L.CENTRE, L.ROWS
PANEL = A.Panel(
    'ar', L.PANEL_W, L.PANEL_H,
    [A.Part(r, 'lamp', x, y, bore=L.LAMP_BORE_D) for r, (x, y, _) in L.LAMPS.items()]
    + [A.Part(r, 'knob', x, y, NAMES[r], L.POT_BORE_D, dy=6.85) for r, (x, y, _) in L.POTS.items()]
    + [A.Part(r, 'toggle', x, y, bore=L.TOGGLE_BORE_D, **SWITCHES[r]) for r, (x, y, _) in L.TOGGLES.items()]
    + [A.Part('SW4', 'button', *L.BUTTON['SW4'][:2], 'TRIG', L.BUTTON_BORE_D, dy=-4.4)]
    + [A.Part(r, 'in' if r in ('J1', 'J2', 'J3') else 'out', x, y, NAMES[r], L.JACK_BORE_D) for r, (x, y, _) in L.JACKS.items()],
    [['J1', (MID, Y1), (MID, Y4), 'J6'], ['SW4', (MID, L.BUTTON['SW4'][1]), (MID, Y1)], [(MID, Y4), 'J7'], [(MID, Y3), 'J4'], [(MID, Y3), 'J5']])
