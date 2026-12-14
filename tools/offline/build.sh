#!/bin/sh
# Builds everything the offline comparison needs:
#   build/modal.code_storage    (tools/build_device.py: the Nitro exactly as the device stores it)
#   build/modal-nitro-<sr>      those bytes compiled by Bitwig's own Nitro compiler (via our
#                               NitroCheck), linked to tools/offline/harness.c
#   tools/rust-ref              the Rust MODAL, softsystems-fx as it is
# Then: python3 tools/offline/compare.py
# Needs Bitwig Studio 6.1.10 installed; reads its jars, changes nothing in it.
set -eu
cd "$(dirname "$0")/../.."
APP="/Applications/Bitwig Studio.app"
BW="$APP/Contents/Java"
J="$APP/Contents/PlugIns/JavaVM-arm64.bundle/Contents/Home/bin/java"

mkdir -p local/hostscan
javac --release 22 -cp "$BW/bitwig.jar:$BW/libs.jar" -d local/hostscan tools/hostscan/NitroCheck.java
python3 tools/build_device.py
for sr in 44100 48000 96000; do
    rm -rf "build/ll$sr"; mkdir -p "build/ll$sr"
    "$J" -DinstallationRoot="$APP" -Dnitro.sampleRate=$sr -Dnitro.llvm.output="build/ll$sr" \
        -cp "local/hostscan:$BW/bitwig.jar:$BW/libs.jar" NitroCheck "$BW/bitwig.jar" build/modal.code_storage \
        | grep -q '^OK' || { echo "Nitro compile failed at $sr"; exit 1; }
    python3 tools/offline/modernize_ll.py "build/ll$sr/0.ll" "build/ll$sr/modal_m.ll"
    clang -O2 -Wno-override-module -c "build/ll$sr/modal_m.ll" -o "build/ll$sr/modal.o"
    clang -O2 -Wno-override-module tools/offline/harness.c "build/ll$sr/modal.o" -o "build/modal-nitro-$sr"
done
(cd tools/rust-ref && cargo build --release -q)
echo "built; now: python3 tools/offline/compare.py"
