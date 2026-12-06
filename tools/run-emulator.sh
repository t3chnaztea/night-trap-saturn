#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v mednafen >/dev/null || { echo 'Install Mednafen with brew install mednafen.' >&2; exit 1; }
bios=${SATURN_BIOS_PATH:-"$PWD/assets/private/mpr-17933.bin"}
[[ -s $bios ]] || { echo 'Set SATURN_BIOS_PATH to your US/EU Saturn BIOS.' >&2; exit 1; }
export MEDNAFEN_HOME="$PWD/build/emulator"
mkdir -p "$MEDNAFEN_HOME"
if [[ $# == 0 ]]; then
    set -- "$PWD/dist/Night-Trap-M6-v006/Disc 1/night-trap.cue" "$PWD/dist/Night-Trap-M6-v006/Disc 2/night-trap.cue"
fi
for disc in "$@"; do
    [[ -s $disc ]] || { echo "Missing $disc" >&2; exit 1; }
done
if [[ $# == 1 ]]; then
    image=$1
else
    image="$MEDNAFEN_HOME/night-trap.m3u"
    python3 -c 'from pathlib import Path; import sys; Path(sys.argv[1]).write_text("".join(str(Path(p).resolve())+"\n" for p in sys.argv[2:]))' "$image" "$@"
fi
exec mednafen -ss.bios_na_eu "$bios" -ss.region_autodetect 0 -ss.region_default na -ss.cart none -sound 1 -ss.xscale 3 -ss.yscale 3 "$image"
