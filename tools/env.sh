#!/bin/bash
# Sourced by bootstrap.sh and build.sh.
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export YAUL_INSTALL_ROOT="$root/.toolchain"
export YAUL_ARCH_SH_PREFIX=sh-elf YAUL_PROG_SH_PREFIX=sh-elf
export YAUL_ARCH_M68K_PREFIX=m68k-elf
export YAUL_BUILD_ROOT="$root/.deps/libyaul" YAUL_BUILD=build
export YAUL_OPTION_MALLOC_IMPL=tlsf SILENT=1 NOCOLOR=1 DEBUG_RELEASE=1
export PATH="$YAUL_INSTALL_ROOT/bin:$(brew --prefix coreutils)/libexec/gnubin:$PATH"
export MAKE_ISO_XORRISOFS="$root/tools/xorrisofs-reproducible.sh"
export TMPDIR="$root/build/tmp"
mkdir -p "$TMPDIR"
