# Shared hardware

| Path | Purpose |
| --- | --- |
| `gen/spec.py` | Parts, sheets and nets: the only circuit source |
| `gen/generate.py` | Writes the schematics and project file (`--check` compares) |
| `gen/library.py` | Symbols, footprints and package models (`--check` compares with the receipt; `--sources DIR` rebuilds from checkouts of tzdm-osc, tzdm-sh and tzdm-mix5 below DIR) |
| `gen/verify.py` | ERC and circuit rules (`--mutate` proves that faults are rejected) |
| `gen/board_tools.py` | Board building: part placement on both sides, tracks, vias, ground pour, silk, panel holes, stable save, DRC |
| `panel/` | Panel generator, an unchanged copy from [tzdm-central](https://github.com/Takazudo/tzdm-central/tree/main/panels). `python3 hardware/shared/panel/sync.py --check` compares it. Change it in central, not here |
| `gen/exports.py` | Review Gerbers, parts list, placement file, assembly drawing, layer SVG, render |
| `gen/model_geometry.py` | Jack, pot, toggle, button, lamp, header, socket and cable shapes from their drawings, clearance and conflict helpers, assembly GLB, CAD receipts |
| `sim/run.py` | ngspice gates of the whole circuit; writes `sim/results.json`. Name gates to run only those |
| `sim/logic.py` | Compares the gates of the netlist with the truth table in random runs (`--mutate` proves that faults are found) |
| `sim/plots.py` | The simulated curves of the docs (`--check` compares the circuit) |

Run with KiCad 10.0.9, `/usr/bin/python3` (for `pcbnew`), numpy 2.5.3 and trimesh 5.2.6. The simulation needs ngspice 42.

## The exponential converter

The [converter page](../../doc/src/content/docs/architecture/exponential-converter.mdx) has its law, limits, drift and the files to copy.

`exponential_converter()` in `gen/spec.py` draws the converter alone: one op amp, a matched PNP pair and four passive parts. Another
module can copy it. Its base voltages and its load are described there, and its loop, range and spread are in `sim/run.py`.

## Frame and sides

Front view, millimetres, X right, Y down, origin at the top left corner of the panel. Board files are shifted by
`board_tools.ORIGIN` (100, 100). Jacks, pots, toggles, the button and the lamps are on the front, every
other part is on the rear. A rear part mirrors its local Y
before it turns, as KiCad stores it: `model_geometry.xform()`.

## Simulation

`sim/run.py --check` runs offline and fails when the circuit has changed after the recorded run. The full run downloads the
OPAx197 model from TI and the LM13700 model from a pinned commit of zudo-osc-hole-field, and checks their hashes. TI does not
allow its models to be redistributed, so never commit them here.

- With the TI op amp model everywhere the circuit finds no operating point. The TI model is used for the amplifier under test in
  the phase margin gate, and a simple 10 MHz model everywhere else.
- The LM13700 model is typical and has no spread. The spread of the output current and the input offset from the data sheet are
  added as sources. Leakage is a current source at the timing capacitor.
- Nexperia's models could not be fetched. The PNP pair is a fit to the data sheet of the BCM857BS, which gives 60 mV for ten times
  the current. onsemi's model of the similar BC857BDW1 is fetched too, and one gate repeats the time range with it.

`sim/logic.py` needs only standard Python. Its reference is the truth table of the module written as a state machine, and its device
under test is read from the netlist, so an error in one of them shows as a difference.

## Holds

The jack pad drills are held until jacks are measured on the
[tzdm-ao fit coupon](https://github.com/Takazudo/tzdm-ao/tree/ba6106f16a77505a587bb8daa672a2745f8407d5/hardware/coupons/wqp518ma-fit).
Do not change them here. Nut, washer, knob, plug and cable bend sizes without a drawing are trial values.
