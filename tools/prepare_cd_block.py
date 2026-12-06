"""Build a local Yaul CD command override using the verified Saturn status fix."""
import hashlib
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / '.deps/libyaul/libyaul/scu/bus/a/cs2/cd-block'
OUTPUT = ROOT / 'build/cd-block'

code = (SOURCE / 'cd-block_cmds.c').read_bytes()
if hashlib.sha256(code).hexdigest() != '99f9fadefe4604ae22883cbc541e21b403d95843015afec393cb47baca39e7e1':
    raise SystemExit('Unexpected Yaul CD command source. Check sources.lock.json.')
code = code.decode().replace('#include <cd-block.h>', '#include <yaul.h>').replace('#include <smpc/smc.h>', '')
# CR1 high byte holds the enumerated drive status. Its low byte is report data.
fixed = """static int
_return_status_check(cd_block_regs_t *response)
{
    unsigned status = response->cr1 >> 8;
    if (status & 0x80)
        return status;
    unsigned state = status & 15;
    switch (state) {
        case 0: case 1: case 2: case 3: case 4: case 5: case 8: return 0;
        default: return -(int)state;
    }
}"""
patched, count = re.subn(r'static int\n_return_status_check\(cd_block_regs_t \*status\)\n\{.*?\n\}', fixed, code, flags=re.S)
if count != 1:
    raise SystemExit('Could not apply Yaul CD command status fix')
OUTPUT.mkdir(parents=True, exist_ok=True)
(OUTPUT / 'cd-block_cmds.c').write_text(patched)
header = (SOURCE / 'cd-block-internal.h').read_text()
(OUTPUT / 'cd-block-internal.h').write_text(header.replace('#include <scu-internal.h>', ''))
