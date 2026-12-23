---
name: component-ti-sn74hc132pwr
description: "Resolve the exact Texas Instruments SN74HC132PWR quad Schmitt NAND gate (LCSC C132995): identity, order codes, pins, limits, project nets and open checks. Use whenever SN74HC132PWR, its footprint, a substitution or bring-up is relevant."
---

# SN74HC132PWR evidence owner

Run `pnpm circuit:check`, read every local JSON record, and cite fact/source IDs with conditions and exact locators. Keep each record aligned with its inventory line and direct-routing fixture. Preserve `SOURCE UNAVAILABLE`, `UNSOURCED` and `NEEDS BENCH`; never replace exact-orderable evidence with memory, family data or same-name vendor data. A datasheet does not qualify procurement, physical fit or the circuit.

## Human component reference

- [rec-sn74hc132pwr](/docs/components/records/sn74hc132pwr/): Texas Instruments SN74HC132PWR (TSSOP-14 (PW))

See the [component catalog](/docs/components/catalog/) and [cross-component rules](/docs/components/integration/). The generated pages project only records selected in `circuit/publication/selection.json`; these JSON files remain the evidence source.

## Open review points

- The two diode-AND nodes must fall below the lowest negative threshold, 1.0 V at 5 V. The restart node has the smallest reserve, 30 mV at the limits.
