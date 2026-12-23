---
name: component-ti-sn74hc74pwr
description: "Resolve the exact Texas Instruments SN74HC74PWR dual D-type flip-flop (LCSC C6761): identity, order codes, pins, limits, project nets and open checks. Use whenever SN74HC74PWR, its footprint, a substitution or bring-up is relevant."
---

# SN74HC74PWR evidence owner

Run `pnpm circuit:check`, read every local JSON record, and cite fact/source IDs with conditions and exact locators. Keep each record aligned with its inventory line and direct-routing fixture. Preserve `SOURCE UNAVAILABLE`, `UNSOURCED` and `NEEDS BENCH`; never replace exact-orderable evidence with memory, family data or same-name vendor data. A datasheet does not qualify procurement, physical fit or the circuit.

## Human component reference

- [rec-sn74hc74pwr](/docs/components/records/sn74hc74pwr/): Texas Instruments SN74HC74PWR (TSSOP-14 (PW))

See the [component catalog](/docs/components/catalog/) and [cross-component rules](/docs/components/integration/). The generated pages project only records selected in `circuit/publication/selection.json`; these JSON files remain the evidence source.

## Open review points

- CLR and PRE both low is a forbidden state. It can last only for the time of a few gates, because the logic never asks for both.
