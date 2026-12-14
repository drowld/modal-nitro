# Tasks

## In Progress

- [ ] Live test in Bitwig 6.1.10 (needs the owner): load `dist/MODAL.bwdevice` through
      Patchbay's Device Folders, then check:
      - it appears under Audio FX and inserts on an audio track;
      - the knobs edit, show sensible values and units, and automate;
      - it sounds like the Rust MODAL with the same settings (a plug-in A/B);
      - ∞ DECAY keeps ringing after the input stops (N6);
      - a saved project with non-default settings reopens with them, after a restart.
      The panel (N9), in a fresh instance (the build installed in Patchbay's devices folder;
      the knobs-only build is in `local/previous/`):
      - PITCH reads 220 Hz at its default and the sound is at 220 Hz (N8: if far off tune,
        the engine converts the pitch domain);
      - the display shows the spectrum, Hz axes and the mode lines on its peaks, and they
        move with OBJECT, PITCH and TRANSPOSE;
      - dragging the PITCH line sets PITCH;
      - the layout of N10 and N11: the tiles show, the display's tile is near-black (N11's
        assumption); knobs gray with colored arcs; names gray, just under their knobs;
        object name over the display changes with OBJECT; TRANSPOSE shows "0 st" and edits;
      - colors and sizes look right next to Polymer and Freq Shifter+.

## Next

- [ ] DECAY as a time: try Bitwig's log domain (N2, N5), and find what the engine hands
      Nitro with it.
- [ ] TRACK: the last note played sets the pitch; needs a note input (N4).
- [ ] Linear: no "MODAL" project in Softsystems for now (owner, 2026-12-14: "Not now"); TASKS.md only until the owner asks.
- [ ] Licence for our own code (the vendored tools are GPL-3.0, build-time only).
- [ ] Release gate: the marimba ratios (N7), before any public build.

## Setup (once per machine)

The tools in `local/` are built from this repo's sources, against the installed Bitwig:

```bash
BW="/Applications/Bitwig Studio.app/Contents/Java"
cargo build --release --manifest-path tools/vendor/document_codec/Cargo.toml
mkdir -p local/bin local/bridge local/hostscan
cp tools/vendor/document_codec/target/release/bwmodule-parser local/bin/
javac --release 22 -cp "$BW/bitwig.jar:$BW/libs.jar" -d local/bridge tools/vendor/host_compiler/NitroBridge.java
javac --release 22 -cp "$BW/bitwig.jar:$BW/libs.jar" -d local/hostscan tools/hostscan/NitroCheck.java tools/hostscan/NitroScan.java
```

## Done

- [x] 2026-12-14: file tools for Bitwig 6.1.10: document codec, Nitro text → binary AST, and
      our own compiler front end (NitroCheck) with LLVM output.
- [x] 2026-12-14: MODAL ported to Nitro (`src/modal.nitro.in`, tables from `tables.rs`).
- [x] 2026-12-14: offline check: Bitwig's compiled MODAL against the Rust MODAL, 17 scenarios
      × 3 sample rates, all within the dossier tolerances.
- [x] 2026-12-14: our own device builder → `dist/MODAL.bwdevice`: 9 parameters, native
      knobs and labels, document read back and checked against published schemas.
- [x] 2026-12-14: native panel (N9): display with live spectrum, 17 mode lines and a
      draggable PITCH line; PITCH in Hz (N8). Layout redone as Bitwig's own devices (N10).
      Expressions checked against the model; lines on the compiled DSP's peaks (≤ 0.06 cents).
- [x] 2026-12-14: private GitHub repository `drowld/modal-nitro`, a devices source for the
      Patchbay Launcher (build in `Bitwig-6.1.10/`; README, "Install").
