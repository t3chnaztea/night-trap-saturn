#!/bin/bash
# Host prerequisites: Apple Silicon macOS, Python 3.12+, Xcode command line
# tools and Homebrew make, coreutils, xorriso, gmp, mpfr, libmpc and isl.
set -euo pipefail
cd "$(dirname "$0")/.."
source tools/env.sh
renice -n 10 -p $$ >/dev/null
python3 tools/fetch_sources.py
bash tools/build-toolchain.sh
gmake -C .deps/libyaul clean-release > build/yaul.log 2>&1
gmake -C .deps/libyaul -j2 install-release >> build/yaul.log 2>&1
gmake -C .deps/libyaul -j2 install-tools STRIP=true > build/yaul-tools.log 2>&1
if [[ "${1:-}" == --emulator ]]; then
    gmake -C .deps/beetle-saturn -j2 platform=osx ARCH=arm64 > build/beetle-build.log 2>&1
fi
