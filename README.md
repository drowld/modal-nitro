# MODAL for Bitwig (Nitro)

MODAL, the modal resonator, as a native Bitwig Studio device: its DSP is written in
Bitwig's Nitro language, its panel is made of Bitwig's own widgets (a display with the live
spectrum and the 17 modes, knobs, a slider), and it lives in the device chain like Bitwig's
own devices. It is the second version of MODAL. The first is the Rust one in
`softsystems-fx` (feature `modal`). Both follow the design dossier,
`cumulus-*/docs/research/modal.md`, which is the source of truth.

- Six objects (MEMBRANE, DRUM, PLATE, STRING, BAR, MARIMBA), morphable; 17 modes per channel.
- Controls: OBJECT, PITCH, DECAY (∞ at the top), MATERIAL, POSITION, DRIVE, LEVEL, MIX,
  TRANSPOSE. Their laws and units are in [DECISIONS.md](DECISIONS.md) (N2–N4, N8); the
  panel is N9.
- Built for Bitwig Studio 6.1.10 on macOS (arm64).

## Install (needs Patchbay)

From this repository, with the Patchbay Launcher (it keeps MODAL up to date):

1. The repository is private, so the Launcher needs a GitHub token that can read it:
   Launcher › Settings › GitHub tokens › Add token (one token per GitHub account).
2. Launcher › Sources › Active › add your own: group **devices**, repository
   `drowld/modal-nitro`.
3. Launcher › Devices: tick MODAL and **Download ticked**, with Bitwig closed. The Launcher
   picks the `Bitwig-6.1.10` build and adds it to Patchbay's Device Folders.
4. Start Bitwig. MODAL is in the browser under Audio FX.

By hand: put `MODAL.bwdevice` in a folder, then in Patchbay's own window select
**Framework: Nitro Devices**, click **Device folders…** and add that folder.

## Build

Needs Bitwig Studio 6.1.10 in `/Applications`, a JDK (22 or later) for `javac`, Python 3,
Rust (cargo) and clang. Nothing in Bitwig's folders is changed: its jars are only read.

```bash
./tools/offline/build.sh
```

```bash
python3 tools/offline/compare.py
```

`build.sh` builds the device (`tools/build_device.py` → `dist/MODAL.bwdevice`). It then
compiles the Nitro the device stores with Bitwig's own compiler, at 44.1, 48 and 96 kHz, and
builds the Rust reference. `compare.py` plays the same 17 scenarios through both (every
object, the extremes, ∞ DECAY with DRIVE, noise, the glides) and fails unless the outputs
agree within the dossier's golden tolerances.

The first build also needs the local tools in `local/` (see [TASKS.md](TASKS.md), "Setup").

To publish a build to the Launcher, copy it into the folder of the Bitwig version it was
tested on, then commit and push:

```bash
cp dist/MODAL.bwdevice Bitwig-6.1.10/
```

The Launcher reads every `.bwdevice` in the repository and groups them by their
`Bitwig-<version>` folder, so no other `.bwdevice` may be committed anywhere else.

## How it is made

| Part | File | Ours? |
|---|---|---|
| The DSP, a line-for-line port of the Rust MODAL | `src/modal.nitro.in` | ours |
| The tables, copied from the Rust crate's generated `tables.rs` | `tools/gen_modal_nitro.py` | ours |
| The device: graph, parameters, panel, document | `tools/build_device.py` | ours |
| Panel-expression evaluator (the build's check of the mode lines) | `tools/panel_expr.py` | ours |
| Finding Bitwig's Nitro compiler; compiling offline | `tools/hostscan/` | ours |
| Running Bitwig's compiled LLVM outside Bitwig, comparing with Rust | `tools/offline/`, `tools/rust-ref/` | ours |
| Reading and writing Bitwig's document format | `tools/vendor/document_codec/` | vendored, GPL-3.0 |
| Nitro text → binary AST (Bitwig's own parser, by reflection) | `tools/vendor/host_compiler/NitroBridge.java` | vendored, GPL-3.0 |

The vendored tools come from polarity/bitwig-devices-blueprint, with their licences. They
run only at build time and nothing of them is in the device file. No other code from
Polarity's projects is used. Their published devices were decoded only to learn the
document format, and nothing of them is copied.
