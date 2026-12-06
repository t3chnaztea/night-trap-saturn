#include "sound.h"
#include <yaul.h>

enum { WAVE_OFFSET = 0x10000, PITCH_FNS = 730 };
static volatile uint16_t *const slot = (volatile uint16_t *)SCSP(0);
static volatile uint16_t *const wave = (volatile uint16_t *)(0x25a00000UL + WAVE_OFFSET);
static unsigned written;
static uint8_t pending;
static uint16_t last_tick;
static unsigned position, fraction;
static unsigned blocks, last_block;

void sound_init(void)
{
    smpc_smc_sndoff_call();
    for (unsigned i = 0; i < 32; ++i)
        slot[i * 16] = 0;
    slot[0] = 0x1000;
    MEMORY_WRITE(16, SCSP(0x400), 0x020f);
    for (unsigned i = 0; i < 32768; ++i)
        wave[i] = 0;
    slot[1] = WAVE_OFFSET & 0xffff;
    slot[2] = 0;
    slot[3] = 0xffff;
    slot[4] = slot[5] = 31;
    slot[6] = slot[7] = 0;
    /* 0x04a4 in the Sega CD header specifies 18,882.75 Hz. */
    slot[8] = (14u << 11) | PITCH_FNS;
    slot[9] = slot[10] = 0;
    slot[11] = 0xe000;
    cpu_frt_init(CPU_FRT_CLOCK_DIV_128);
}

/* Only word-wide writes are reliable on the SH-2 sound RAM bus. */
void sound_append(const int8_t *samples, unsigned count)
{
    for (unsigned i = 0; i < count; ++i, ++written) {
        uint8_t byte = (uint8_t)samples[i];
        if (written & 1)
            wave[(written & 0xffff) >> 1] = ((unsigned)pending << 8) | byte;
        else
            pending = byte;
    }
}

void sound_rewind(void)
{
    sound_stop();
    written = 0;
    pending = 0;
}

void sound_start(void)
{
    MEMORY_WRITE(16, SCSP(0x400), 0x020f);
    last_tick = cpu_frt_count_get();
    position = fraction = 0;
    last_block = blocks = 0;
    slot[11] = 0xe000;
    slot[0] = 0x1830 | (WAVE_OFFSET >> 16);
}

/* The monitor reports which 4096-sample interval is playing. It cannot
 * say where a block crossing fell between two polls. Advance from key-on
 * with the FRT and correct only when the SCSP excludes our estimate. */
unsigned sound_position(void)
{
    uint16_t now = cpu_frt_count_get();
    unsigned elapsed = (uint16_t)(now - last_tick);
    last_tick = now;
    /* Q16 source samples per FRT tick in 320-pixel NTSC mode. Keep the
     * fractional remainder so rounding once per field introduces no drift. */
    fraction += elapsed * 5895u;
    position += fraction >> 16;
    fraction &= 0xffff;

    MEMORY_WRITE(16, SCSP(0x408), 0);
    unsigned block = (MEMORY_READ(16, SCSP(0x408)) >> 7) & 15;
    blocks += (block - last_block) & 15;
    last_block = block;
    unsigned first = blocks * 4096;
    if (position < first)
        position = first;
    if (position >= first + 4096)
        position = first + 4095;
    return position;
}

void sound_stop(void)
{
    slot[11] = 0;  /* Mute only the camera. Voice and effects use other slots. */
    slot[0] = 0x1000;
}
