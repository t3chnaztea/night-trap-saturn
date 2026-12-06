#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
milestone=${1:-m1}
disc=${2:-1}
case "$milestone" in
    m1) dest=dist/Night-Trap-M1-v001; iso=build/iso/night-trap.iso ;;
    m2) dest=dist/Night-Trap-M2-v002; iso=build/m2/iso/night-trap.iso ;;
    m3) dest=dist/Night-Trap-M3-v003; iso=build/m3/iso/night-trap.iso ;;
    m4) dest="dist/Night-Trap-M4-v004/Disc $disc"; iso=build/m4/iso/night-trap.iso ;;
    m5|m6) dest="dist/Night-Trap-M${milestone#m}-v00${milestone#m}/Disc $disc"; iso="build/$milestone/iso/night-trap.iso" ;;
    *) echo "Usage: $0 [m1|m2|m3|m4|m5|m6] [disc]" >&2; exit 2 ;;
esac
if [[ -n ${NIGHT_TRAP_DISC_SET:-} ]]; then
    [[ $milestone == m5 || $milestone == m6 ]] || { echo 'Disc set output needs a full game build.' >&2; exit 2; }
    dest="$NIGHT_TRAP_DISC_SET/Disc $disc"
fi
stage_flags=()
if [[ "${3:-}" == "--swap-probe" ]]; then
    [[ "$milestone" == m4 && "$disc" == 1 ]] || exit 2
    stage_flags+=(--swap-probe)
    dest=build/m4/swap-probe
fi
source tools/env.sh
renice -n 10 -p $$ >/dev/null
for input in src/main.c tools/iso_to_raw.c .deps/beetle-saturn/mednafen/cdrom/{lec.c,lec.h} .toolchain/share/build.pre.mk; do
    [[ -s "$input" ]] || { echo "Missing build input: $input" >&2; exit 1; }
done
stat --version >/dev/null   # Yaul make-ip needs GNU stat
export TZ=UTC LC_ALL=C
# Use an empty staging area. Yaul includes every file in the CD directory.
stage=$(mktemp -d "$TMPDIR/$milestone.XXXXXXXX")
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1])" "$stage"' EXIT
if [[ "$milestone" != m1 ]]; then
    mkdir -p "$stage/cd"
    if [[ "$milestone" == m2 ]]; then
        python3 tools/stage_m2.py "$stage/cd/MOVIE.SGA"
    else
        profile=$milestone
        if [[ $milestone == m5 || $milestone == m6 ]]; then
            profile=m4
            stage_flags+=(--game)
        fi
        python3 tools/stage_rooms.py "$stage/cd" "$profile" "$disc" ${stage_flags[@]+"${stage_flags[@]}"}
    fi
    python3 tools/prepare_cd_block.py
fi
gmake -B -j2 all MILESTONE="$milestone" IMAGE_DIRECTORY="$stage/cd" AUDIO_TRACKS_DIRECTORY="$stage/audio"
case "$milestone" in
    m1) boot=build/saturn/night-trap.bin; name=A.BIN ;;
    m2) boot=build/m2/saturn/night-trap.bin; name=A.BIN ;;
    *) boot="build/$milestone/saturn/night-trap.bin"; name=0.BIN ;;
esac
if [[ $milestone == m5 || $milestone == m6 ]]; then
    python3 tools/set_disc_id.py "$iso" "$disc"
fi
python3 tools/check_boot.py "$iso" "$boot" "$name"
core=.deps/beetle-saturn
clang -O2 -Wall -Wextra -I"$core/libretro-common/include" -I"$core/mednafen/cdrom" \
    tools/iso_to_raw.c "$core/mednafen/cdrom/lec.c" -o build/iso_to_raw
build/iso_to_raw "$iso" "$stage/night-trap.bin"
build/iso_to_raw --check-data "$iso" "$stage/night-trap.bin"
python3 tools/check_ring_cap.py "$stage/night-trap.bin"
cat > "$stage/night-trap.cue" <<'CUE'
FILE "night-trap.bin" BINARY
  TRACK 01 MODE1/2352
    INDEX 01 00:00:00
CUE
mkdir -p "$dest"
mv "$stage/night-trap.bin" "$stage/night-trap.cue" "$dest/"
shasum -a 256 "$dest/night-trap.bin" "$dest/night-trap.cue"
