"""Plays the same scenarios through the Nitro MODAL (Bitwig's compiler, run offline by
tools/offline/harness.c) and the Rust MODAL (tools/rust-ref), and compares them.

Pass bar: the dossier's own golden tolerances (modal.md §9): within 1e-4 of the peak over the
attack (first 10 ms) and 3e-3 of the peak around 200 ms; and no NaN or infinity anywhere.

usage: python3 tools/offline/compare.py   (after tools/offline/build.sh)
"""
import math
import subprocess
import sys
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
WORK = ROOT / 'build' / 'compare'
RUST = ROOT / 'tools' / 'rust-ref' / 'target' / 'release' / 'modal-ref'
RATES = (44100, 48000, 96000)

# object pitch(MIDI note) decay(0…1) material position drive(dB) level(dB) mix transpose
DEFAULT = [6.0, 57.0, 0.6153846, -1.0, 0.2, 0.0, 0.0, 1.0, 0.0]
NAMES = ['object', 'pitch', 'decay', 'material', 'position', 'drive', 'level', 'mix', 'transpose']


def with_(**changes):
    c = list(DEFAULT)
    for k, v in changes.items():
        c[NAMES.index(k)] = v
    return c


def noise(seed):
    state = seed
    while True:
        state = (state * 1664525 + 1013904223) & 0xFFFFFFFF
        yield state / 2147483648.0 - 1.0


def impulses(frames, every, left_only=False):
    x = array('f', bytes(8 * frames))
    for i in range(0, frames, every):
        x[2 * i] = 1.0
        if not left_only:
            x[2 * i + 1] = 0.5
    return x


def burst(frames, sr, amp, length_s, seed=1):
    x = array('f', bytes(8 * frames))
    n = noise(seed)
    for i in range(min(frames, int(length_s * sr))):
        x[2 * i] = amp * next(n)
        x[2 * i + 1] = amp * next(n)
    return x


def scenarios(sr):
    s = sr
    one = int(1.0 * sr)
    out = []

    def add(name, x, events):
        out.append((name, x, events))

    # stereo: an impulse on the left at 0, the right gets its own a little later
    x = impulses(one, one)
    x[2 * 100 + 1] = 1.0
    add('default', x, [(0, DEFAULT)])
    for obj in (0.0, 2.0, 3.0, 4.0, 7.0, 7.5, 8.0, 10.0):
        add(f'object {obj:g}', impulses(one, one), [(0, with_(object=obj))])
    add('decay min, material -3', impulses(one, one), [(0, with_(decay=0.0, material=-3.0))])
    add('material +1, position 0.5', impulses(one, one), [(0, with_(material=1.0, position=0.5))])
    add('low pitch (10 Hz)', impulses(one, one), [(0, with_(pitch=3.4936))])
    add('high pitch, transpose +24', impulses(one, one), [(0, with_(pitch=110.0, transpose=24.0))])
    add('decay ∞, drive +24', burst(one, s, 0.8, 0.01), [(0, with_(decay=1.0, drive=24.0))])
    add('noise, drive +12, level -6', burst(one, s, 0.5, 1.0, seed=7),
        [(0, with_(drive=12.0, level=-6.0, material=0.8, position=0.45, pitch=30.0))])
    add('mix 0.5', burst(one, s, 0.3, 0.05, seed=3), [(0, with_(mix=0.5))])
    # every control moves while it rings: the glides, the 16-sample control reads, ∞ on and off
    t = lambda sec: int(sec * s)
    add('glides', impulses(one, t(0.1)), [
        (0, DEFAULT),
        (t(0.12), with_(pitch=69.0)),
        (t(0.25), with_(pitch=69.0, object=9.0)),
        (t(0.37), with_(pitch=69.0, object=9.0, decay=0.9, material=0.3)),
        (t(0.5), with_(pitch=69.0, object=9.0, decay=1.0, material=0.3, position=0.4)),
        (t(0.62), with_(pitch=69.0, object=1.0, decay=0.4, drive=10.0, level=-10.0)),
        (t(0.75), with_(pitch=69.0, object=1.0, decay=0.4, mix=0.3, transpose=7.0)),
        (t(0.87), with_(pitch=40.0, object=5.0, decay=0.7, mix=0.8, transpose=-5.4)),
    ])
    return out


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f'{cmd[0]} failed: {r.stderr}')


def read(path):
    a = array('f')
    a.frombytes(path.read_bytes())
    return a


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    failed = 0
    print(f'{"scenario":34} {"sr":>6} {"peak":>9} {"attack":>9} {"200 ms":>9} {"worst":>9}')
    for sr in RATES:
        nitro = ROOT / 'build' / f'modal-nitro-{sr}'
        for name, x, events in scenarios(sr):
            tag = f'{sr}-' + ''.join(ch if ch.isalnum() else '_' for ch in name)
            inp, ev = WORK / f'{tag}.in.f32', WORK / f'{tag}.events.txt'
            inp.write_bytes(x.tobytes())
            ev.write_text(''.join(f'{f} ' + ' '.join(repr(v) for v in c) + '\n' for f, c in events))
            a_out, b_out = WORK / f'{tag}.rust.f32', WORK / f'{tag}.nitro.f32'
            run([str(RUST), str(sr), str(inp), str(ev), str(a_out)])
            run([str(nitro), str(inp), str(ev), str(b_out)])
            a, b = read(a_out), read(b_out)
            bad = [i for i in range(len(b)) if not math.isfinite(b[i])]
            peak = max(abs(v) for v in a) or 1.0
            att_end = 2 * int(0.01 * sr)
            w0, w1 = 2 * int(0.19 * sr), 2 * int(0.21 * sr)
            diff = lambda lo, hi: max((abs(a[i] - b[i]) for i in range(lo, hi)), default=0.0) / peak
            attack, mid, worst = diff(0, att_end), diff(w0, w1), diff(0, len(a))
            ok = not bad and attack <= 1e-4 and mid <= 3e-3
            failed += not ok
            print(f'{name:34} {sr:>6} {peak:9.4f} {attack:9.2e} {mid:9.2e} {worst:9.2e}'
                  f'{"" if ok else "  FAIL"}{f"  {len(bad)} non-finite" if bad else ""}')
    print('all within the dossier tolerances' if not failed else f'{failed} scenario(s) out of tolerance')
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
