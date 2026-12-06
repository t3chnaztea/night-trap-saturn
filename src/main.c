#include <yaul.h>

enum {
    BITMAP_WIDTH = 512, BITMAP_HEIGHT = 256,
    LEFT = 16, TOP = 32, BAR_WIDTH = 36, PICTURE_HEIGHT = 160,
    WAVE_OFFSET = 0x10000, SAMPLE_RATE = 44100
};

static void show_test_picture(void)
{
    const vdp2_scrn_bitmap_format_t format = {
        .scroll_screen = VDP2_SCRN_NBG0,
        .ccc = VDP2_SCRN_CCC_PALETTE_256,
        .bitmap_size = VDP2_SCRN_BITMAP_SIZE_512X256,
        .bitmap_base = VDP2_VRAM_ADDR(0, 0),
        .palette_base = VDP2_CRAM_ADDR(0)
    };
    /* Two indexed pixels per word on the VDP2 bus. */
    volatile uint16_t *bitmap = (volatile uint16_t *)format.bitmap_base;
    for (unsigned i = 0; i < BITMAP_WIDTH * BITMAP_HEIGHT / 2; ++i)
        bitmap[i] = 0;
    for (unsigned y = TOP; y < TOP + PICTURE_HEIGHT; ++y) {
        volatile uint16_t *out = bitmap + (y * BITMAP_WIDTH + LEFT) / 2;
        for (unsigned bar = 1; bar <= 8; ++bar) {
            for (unsigned i = 0; i < BAR_WIDTH / 2; ++i)
                *out++ = (uint16_t)(bar * 0x0101);
        }
    }

    static const uint16_t colors[] = {
        0x8000, 0xffff, 0x83ff, 0xffe0, 0x83e0, 0xfc1f, 0x801f, 0xfc00, 0xffff
    };
    volatile uint16_t *palette = (volatile uint16_t *)format.palette_base;
    for (unsigned i = 0; i < sizeof(colors) / sizeof(colors[0]); ++i)
        palette[i] = colors[i];

    vdp2_vram_cycp_t cycles = {0};
    for (unsigned bank = 0; bank < 4; ++bank) {
        cycles.pt[bank].t0 = cycles.pt[bank].t1 = VDP2_VRAM_CYCP_CHPNDR_NBG0;
        cycles.pt[bank].t2 = cycles.pt[bank].t3 = VDP2_VRAM_CYCP_CHPNDR_NBG0;
        cycles.pt[bank].t4 = cycles.pt[bank].t5 = VDP2_VRAM_CYCP_NO_ACCESS;
        cycles.pt[bank].t6 = cycles.pt[bank].t7 = VDP2_VRAM_CYCP_NO_ACCESS;
    }
    vdp2_vram_cycp_set(&cycles);
    vdp2_scrn_bitmap_format_set(&format);
    vdp2_scrn_priority_set(VDP2_SCRN_NBG0, 6);
    vdp2_scrn_back_color_set(VDP2_VRAM_ADDR(3, 0x1fffe), RGB1555(1, 0, 0, 0));
    vdp2_scrn_display_set(VDP2_SCRN_DISP_NBG0);
    vdp2_tvmd_display_res_set(VDP2_TVMD_INTERLACE_NONE, VDP2_TVMD_HORZ_NORMAL_A,
                              VDP2_TVMD_VERT_224);
    vdp2_tvmd_display_set();
    vdp2_sync();
    vdp2_sync_wait();
}

static void start_test_tone(void)
{
    /* The SH-2 drives the SCSP directly. Stop the BIOS sound CPU first. */
    smpc_smc_sndoff_call();
    volatile uint16_t *slot = (volatile uint16_t *)SCSP(0);
    for (unsigned i = 0; i < 32; ++i)
        slot[i * 16] = 0;
    slot[0] = 0x1000; /* Apply key-off to all slots. */
    MEMORY_WRITE(16, SCSP(0x400), 0x020f); /* 512 KiB RAM, full master gain. */

    volatile int16_t *wave = (volatile int16_t *)(0x25a00000UL + WAVE_OFFSET);
    unsigned phase = 25;
    for (unsigned i = 0; i < SAMPLE_RATE; ++i) {
        int level = (phase < 50) ? (int)phase - 25 : 75 - (int)phase;
        wave[i] = (i < SAMPLE_RATE / 2) ? (int16_t)(level * 256) : 0;
        if (++phase == 100)
            phase = 0;
    }
    slot[1] = WAVE_OFFSET & 0xffff;
    slot[2] = 0;           /* Loop start, in samples. */
    slot[3] = SAMPLE_RATE; /* Loop end, in samples. */
    slot[4] = 31;          /* Fast attack, no decay. */
    slot[5] = 31;
    slot[6] = 0;
    slot[7] = 0;
    slot[8] = 0;           /* Native 44.1 kHz. */
    slot[9] = slot[10] = 0;
    slot[11] = 0xe000;     /* Direct output on both channels. */
    slot[0] = 0x1820 | (WAVE_OFFSET >> 16); /* Key on, forward loop, PCM16. */
}

int main(void)
{
    show_test_picture();
    start_test_tone();
    for (;;) {
        vdp2_sync();
        vdp2_sync_wait();
    }
}
