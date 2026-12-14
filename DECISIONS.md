# Decisions

The design dossier (`cumulus-*/docs/research/modal.md`) is the source of truth for MODAL. Its
deviations D1–D7 and the crate's decisions M1–M2 (`nice-plug/docs/softsystems-fx.md` §8) apply
here too. This file records only what the Nitro device decides on top of them.

## N1. A second MODAL, in Nitro, ported from the Rust one (2026-12-14)

The owner: "rewrite everything in nitro based on our work! its okay to have 2 versions".
`src/modal.nitro.in` is a line-for-line port of `softsystems-fx/src/modal/mod.rs` and
`map.rs`. It keeps the same structure, constants and order of operations, and computes
coefficients in f64 as the Rust does. The tables are copied from the crate's generated
`tables.rs` at build time and never edited.

The Nitro version is held to the Rust one: `tools/offline/compare.py` runs Bitwig's own
compiled code against the Rust engine and needs the dossier's golden tolerances (1e-4 of
peak over the attack, 3e-3 at 200 ms). First run: every scenario at 44.1, 48 and 96 kHz
within 7.8e-6 of peak, which is float rounding (Bitwig compiles with fast-math).

Nitro has no `tan`: `g = sin(x)/cos(x)` in f64, the same value to well under float
precision. It has no exponent literals: 1e-22 is written out in full.

## N2. Controls in the panel's units, with the Rust MODAL's laws (2026-12-14)

Bitwig hands a decimal parameter's value to Nitro in the parameter's own units. Each
control's range is chosen so that a linear knob gives the Rust plug-in's law:

| Control | Range (units) | Law in the DSP | Default |
|---|---|---|---|
| OBJECT | 0…10 | as is (an object every 2) | 6 (STRING) |
| PITCH | MIDI note 3.49…123.08 (10 Hz…10 kHz), semitones | 440·2^((n−69)/12): linear in note is the Rust `10·1000^v` | 57 (220 Hz) |
| DECAY | 0…100 % | 2^(13·v); ∞ from 99.9 % | 61.5 % (256) |
| MATERIAL | −3…+1 | as is | −1 |
| POSITION | 5…50 % | as is | 20 % |
| DRIVE, LEVEL | ±24 dB | 10^(dB/20) | 0 dB |
| MIX | 0…100 % | equal power | 100 % (N3) |
| TRANSPOSE | ±24 semitones | rounded to whole semitones | 0 |

The played pitch is held inside 10 Hz…10 kHz after TRANSPOSE, as `map::played_hz`.
DECAY shows a percentage, not a time. PITCH shows Hz since N8.

The DSP reads the controls every 16 samples. That is finer than the Rust plug-in, which
reads them once per host block. Changes glide as in the Rust engine (20 ms, coefficients
every 16 samples), so modulation is smoothed the same way.

## N3. MIX starts at 100 % (deviation from the dossier's 0 %) (2026-12-14)

The dossier's default is 0 % because "a new slot starts dry", which is a Cumulus FX-slot
rule. A Bitwig device has no slots: one that starts dry would sound broken when it is
inserted. Cheap to reverse: one number in `tools/build_device.py`.

## N4. No TRACK in v1 (2026-12-14)

TRACK lets the last note played set the pitch. It needs a note input and a voice of note
handling. v1 is an audio FX with no note input. In Bitwig, PITCH can be modulated by the
note modulators (Keytrack and others) in the meantime. To do: TASKS.md.

## N5. Device format facts we rely on (2026-12-14)

These are learned from decoded published devices and checked against Bitwig 6.1.10's own
classes by reflection. Nothing is copied from either.

- **Compiled Nitro** in `code_storage`: one 0x00 byte, then the raw-DEFLATE binary AST.
  Checked: Bitwig's binary loader compiles this form and rejects the bare stream.
  `build_device.py` stops if the bytes it stores don't compile there.
- **Decimal parameter `unit#296`**, Bitwig's own codes: none 0, percent 1, decibel 2,
  seconds 3, hertz 4, semitones 5, octaves 6, bpm 7, beat time 8, cents 9, relative
  semitones 10, ratio 11, inverted ratio 12, MIDI 13, meter 14, degrees 15, percentage of
  range 16, module semitones 17, milliseconds 18.
- **`domain#294` / `engine_domain#295`** (the knob's curve, and the value the engine
  gets): linear 0, decibel 1, pitch 2, log10 3, reciprocal 4, cube root 5, relative pitch 6,
  log 7, damping coefficient 8. MODAL uses linear for both, the path that passes the
  value through as it is. A published device uses decibel for both and names its Nitro
  input `…_db`.
- **`value_origin#3014`**: min 0, max 1, center 2, default 3.
- **`#297`** (unnamed in the codec): the number of decimals shown.
- **Document version** 207 and application version "6.1.3": the schema of the documents we
  learned from. Bitwig 6.1.10 should read older documents (live test pending).
- **References**: objects are numbered depth-first from 1 per section. An object is written
  in full where it first appears and as a reference after that.

## N6. The engine never puts MODAL to sleep (2026-12-14)

Set with `prevent_sleep`. ∞ DECAY rings on after the input stops. It is not known whether
Bitwig's sleep check looks at the input, so it could cut the ring. The cost is small: 34
filters per sample while idle. Revisit after the live test (TASKS.md).

## N7. Release gate unchanged (2026-12-14)

The four marimba ratios are still the only numbers copied from the original (dossier §8).
They come with the tables. The owner decides before any public build.

## N8. PITCH shown in Hz through Bitwig's pitch domain (2026-12-14)

PITCH keeps its range in MIDI notes (3.49…123.08) and now uses Bitwig's pitch domain and
Hz unit (domain and engine domain 2, unit 4), the way Multiband FX-4's display shows notes
as Hz. The assumption: in the pitch domain the stored value stays a note number, and the
engine hands Nitro that same number, as FILAR's dB parameter (both domains 1) hands its
input dB. No published device uses the pitch domain on a parameter, so this is unverified
until the live test. If PITCH plays far off tune, the engine converts: set the engine
domain back to linear (0) in `tools/build_device.py` and rebuild. TRANSPOSE now uses
Bitwig's relative-semitone unit (10).

## N9. A native panel in the style of Bitwig's own devices (2026-12-14)

The panel (170 × 53) is built only from Bitwig's own widgets, each wired as in a published,
unencrypted device. Bitwig's factory devices (Polymer, Freq Shifter, Freq Split) are
encrypted and were not opened.

- A display, 10 Hz…20 kHz shown in Hz and −96…+6 dB: the output's live spectrum (a
  spectrum analyser fed by the Nitro output, as in Multiband FX-4), axes, one line per mode,
  and PITCH as a line to drag (bound to the parameter, as Stutter's lines).
- The mode lines are placed by panel expressions (as FILAR's), generated from the Rust
  ratio table: the DSP's morph (w² between STRING and BAR), TRANSPOSE rounded half away
  from zero, the played pitch held in 10 Hz…10 kHz. Lines above 20 kHz are hidden. The
  build checks every expression against a Python model (`tools/panel_expr.py`). Offline,
  every line sat within 0.06 cents of a peak of the compiled DSP, 7 cases at 48 kHz.
- The lines show where each mode is tuned, not how loud: the loudness comes from the
  6×64×17 amplitude table, too large for expressions. The spectrum shows what rings.
- The controls' layout is N10 (it replaced a first one: a 170-wide panel with an OBJECT
  slider and two titled sections, which the owner found ugly).

## N10. The panel laid out like Bitwig's own devices (2026-12-14)

The first panel was laid out without seeing Bitwig render it, and the owner found it ugly.
This one copies what Bitwig's own devices do, from Bitwig's official Bitwig 6 screenshots of
Polymer and Freq Shifter+, and uses only widget settings seen rendered in published devices
(polarity/bitwig-devices previews of Orbit, FILAR and Rivet):

- 124 × 53, about Orbit's width (128), instead of 170.
- The display on the left, tall (58 × 47), with the nearest object's name over it in orange
  (six labels, one shown by OBJECT, as Stutter shows labels) and TRANSPOSE as a number
  field beside it, as Polymer shows "0.00 st" under its oscillator.
- A column of two large knobs, Pitch and Decay (knob size 3 in a 25 × 18 cell, Orbit's),
  and two columns of three small ones (size 2, 17 × 13): Object, Material, Position, then
  Drive, Level, Mix, as Freq Shifter+ stacks its knobs in columns.
- Each knob's name is a label under it, in normal case, as in Orbit's render and
  Polymer; no knob titles, no boxed sections.
- One arc color per group, as Polymer colors its sections: tuning orange (1), the body
  teal (11), the output red (0). The palette numbers were matched to rendered previews:
  0 red, 1 orange, 6 light gray, 8 dim gray, 11 teal.
- Unverified until seen in Bitwig: how a size-2 knob fills a 13-high cell, and the
  spectrum's color 8 (the palette was checked on labels, arcs and lines, not spectra).
