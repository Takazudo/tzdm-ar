# tzdm-ar

Attack-release envelope for Takazudo Modular (tzdm): Eurorack 3U, 6HP, one board. Three modes (ASR, AR, LOOP), voltage control of RISE and FALL, linear or curved shape, end-of-cycle and stage outputs.

The circuit is designed and simulated. The board is not laid out yet. Nothing is ordered, built or measured.

- [Documentation source](doc/src/content/docs/project/index.mdx). The site is not published yet ([deployment](circuit/WORKFLOW.md#deployment)).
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
