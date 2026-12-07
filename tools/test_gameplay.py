#!/usr/bin/env python3
"""Exercise the Saturn game-state code against both owner-supplied RE-1 discs."""
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from owned_disc import open_disc
from timeline_stage import compile_game

ROOT = Path(__file__).resolve().parents[1]
# The test includes the real C implementation. The linker removes its unused
# console entry point. These declarations stand in for the hardware headers.
ABI = r"""
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdlib.h>
typedef struct {bool connected; struct {uint16_t raw;} pressed;} smpc_peripheral_digital_t;
typedef struct {uint8_t cd_status;} cd_block_status_t;
#define CD_STATUS_OPEN 6
#define PERIPHERAL_DIGITAL_B 0x100
#define PERIPHERAL_DIGITAL_C 0x200
#define PERIPHERAL_DIGITAL_A 0x400
#define PERIPHERAL_DIGITAL_START 0x800
#define PERIPHERAL_DIGITAL_LEFT 0x4000
#define PERIPHERAL_DIGITAL_RIGHT 0x8000
#define PERIPHERAL_DIGITAL_UP 0x1000
#define PERIPHERAL_DIGITAL_DOWN 0x2000
#define __aligned(n) __attribute__((aligned(n)))
#define VDP2_SCRN_DISPTP_NONE 0
#define VDP2_VRAM_ADDR(a,b) 0
#define RGB1555(a,b,c,d) (c)
#define vdp2_scrn_display_set(a) ((void)0)
#define vdp2_scrn_back_color_set(a,b) ((void)(b),abort())
#define vdp2_sync() ((void)0)
#define vdp2_sync_wait() ((void)0)
#define vdp_sync_vblank_in_clear() ((void)0)
void vdp_sync_vblank_in_set(void (*f)(void*),void *p);
void vdp_sync_vblank_out_set(void (*f)(void*),void *p);
void smpc_peripheral_intback_issue(void);
void smpc_peripheral_init(void);
void smpc_peripheral_process(void);
void smpc_peripheral_digital_port(unsigned n,smpc_peripheral_digital_t *p);
int cd_block_sectors_read(unsigned,void*,unsigned);
int cd_block_cmd_status_get(cd_block_status_t*);
"""

def main():
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=build) as tmp, ExitStack() as stack:
        folder = Path(tmp)
        discs = [stack.enter_context(open_disc(n)) for n in (1, 2)]
        first, files = discs[0]
        ntts = first.read(*files["NTTS.BIN"])
        program = first.read(*files["NT.BIN"])
        # The HUD uses four 11-word direction tables from the original panel.
        (folder / "directions.bin").write_bytes(program[0x7f38:0x7f90])
        index = {"discs": [{"clips": [{"path": name, "lba": lba, "bytes": size}
                   for name, (lba, size) in names.items() if name.endswith(".SGA")]}
                   for _, names in discs]}
        for n, start, stop in ((1, 0, 48360), (2, 48360, 108948)):
            blob, _ = compile_game(ntts, program, index, n, start, stop)
            (folder / f"disc{n}.tbl").write_bytes(blob)
        (folder / "yaul.h").write_text(ABI)
        linker = "-Wl,-dead_strip" if sys.platform == "darwin" else "-Wl,--gc-sections"
        subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-ffunction-sections", "-fdata-sections", linker, "-DNIGHT_TRAP_GAME",
                        "-I", tmp, ROOT / "tools/test_gameplay.c", "-o", folder / "check"],
                       check=True, env={**os.environ, "TMPDIR": tmp})
        subprocess.run([folder / "check"], cwd=folder, check=True)


if __name__ == "__main__":
    main()
