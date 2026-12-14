//! Renders the Rust MODAL as the Nitro device runs it: the controls in the device's units
//! (DECISIONS.md N2), read every 16 samples, one stereo frame at a time.
//!
//! usage: modal-ref <sample-rate> <input.f32> <events.txt> <output.f32>
//! input/output: interleaved stereo f32 (native endian); events: one line per change,
//! "<frame> object pitch decay material position drive level mix transpose".
use softsystems_fx::modal::{Modal, Settings};
use std::{env, fs};

const UPDATE: usize = 16;

/// The device's control values → the Rust engine's settings, with the Nitro source's own
/// f32 arithmetic (apply_settings in modal.nitro.in).
fn settings(c: &[f32; 9]) -> Settings {
    let [object, pitch, decay, material, position, drive, level, mix, transpose] = *c;
    let base = 440.0f32 * ((pitch - 69.0) / 12.0).exp2();
    let t = transpose.clamp(-24.0, 24.0).round();
    let played = (base * (t / 12.0).exp2()).clamp(10.0, 10_000.0);
    let dv = decay.clamp(0.0, 1.0);
    let decay = if dv >= 0.999 { f32::INFINITY } else { (13.0 * dv).exp2() };
    Settings {
        object,
        pitch_hz: played,
        decay,
        material,
        position,
        drive_db: drive,
        level_db: level,
        mix,
    }
}

fn main() {
    let a: Vec<String> = env::args().collect();
    let sr: f32 = a[1].parse().unwrap();
    let raw = fs::read(&a[2]).unwrap();
    let input: Vec<f32> = raw.chunks_exact(4).map(|b| f32::from_ne_bytes(b.try_into().unwrap())).collect();
    let mut events: Vec<(usize, [f32; 9])> = Vec::new();
    for line in fs::read_to_string(&a[3]).unwrap().lines() {
        let v: Vec<f32> = line.split_whitespace().map(|s| s.parse().unwrap()).collect();
        if v.len() == 10 {
            events.push((v[0] as usize, v[1..].try_into().unwrap()));
        }
    }
    let frames = input.len() / 2;
    let mut m = Modal::<2>::new(sr);
    let mut out = Vec::with_capacity(input.len());
    let mut current = events[0].1;
    let mut next = 0;
    for i in 0..frames {
        while next < events.len() && events[next].0 <= i {
            current = events[next].1;
            next += 1;
        }
        if i % UPDATE == 0 {
            m.set(&settings(&current));
        }
        let (mut l, mut r) = (input[2 * i], input[2 * i + 1]);
        m.process_stereo(&mut l, &mut r);
        out.push(l);
        out.push(r);
    }
    let bytes: Vec<u8> = out.iter().flat_map(|v| v.to_ne_bytes()).collect();
    fs::write(&a[4], bytes).unwrap();
}
