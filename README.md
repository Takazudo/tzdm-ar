# tzdm-ar

**Look at [tzdm-central](https://github.com/Takazudo/tzdm-central#readme) first.** It has the index of all tzdm modules, the shared parts and circuits, the common dimensions and rules, and the combined holds. This repository holds only what belongs to tzdm-ar.

Attack-release envelope for Takazudo Modular (tzdm): Eurorack 3U, 6HP, one board. Three modes (ASR, AR, LOOP), voltage control of RISE and FALL, linear or curved shape, end-of-cycle and stage outputs.

The circuit and the board are designed and pass their digital checks. Nothing is ordered, built or measured.

- [Documentation site with 3D viewer](https://tzdm-ar.zudolab.dev/) ([source](doc/src/content/docs/project/index.mdx), [deployment](circuit/WORKFLOW.md#deployment))
- [Board](hardware/tzdm-ar-3u/README.md)
- [Shared hardware and tools](hardware/shared/README.md), with the exponential converter that other modules can copy
- [Workflow](circuit/WORKFLOW.md)

```sh
pnpm install
pnpm dev                       # documentation site
bash verification/validate.sh  # offline checks
bash verification/kicad.sh     # KiCad 10.0.9 checks
python3 hardware/shared/sim/run.py  # simulation: ngspice 42 and numpy, downloads three models
node verification/browser.mjs  # 3D viewer and page screenshots, after pnpm build; needs Playwright
```
