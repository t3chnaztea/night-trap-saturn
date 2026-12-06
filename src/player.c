#include "disc.h"
#include "sga.h"
#include "sound.h"
#include <string.h>
#include <yaul.h>

enum {
    WIDTH = 288, HEIGHT = 160, STRIDE = 512,
    LEFT = 16, TOP = 32, SECTORS = 5, PACKET_BYTES = SECTORS * 2048,
    AUDIO_SAMPLES = 1261, QUEUE = 8
};
struct movie_frame {
    uint8_t video[PACKET_BYTES] __aligned(4);
    unsigned size;
};
static struct movie_frame frames[QUEUE];
static uint8_t packet[PACKET_BYTES] __aligned(4);
static uint16_t palette[256];
static uint16_t picture[HEIGHT][STRIDE] __aligned(16);
static uint8_t audio[1280];
static int8_t pcm[1280];
static unsigned total, loaded, decoded;
static volatile unsigned fields, shown;
static volatile int ready_page = -1;
static volatile bool finished;

/* VBlank alone changes the visible bitmap. The foreground writes a hidden
 * page before publishing its number. The SCSP is the playback clock. */
static void vblank(void *unused)
{
    (void)unused;
    ++fields;
    if (finished)
        return;
    unsigned position = shown ? sound_position() : 0;
    if (shown && shown == total && position >= shown * AUDIO_SAMPLES) {
        sound_stop();
        finished = true;
        return;
    }
    /* Present at the closest NTSC field to the target audio position. */
    int page = ready_page;
    if (page >= 0 && position + 157 >= shown * AUDIO_SAMPLES) {
        MEMORY_WRITE(16, VDP2(MPOFN), (unsigned)page * 2);
        if (!shown)
            sound_start();
        ++shown;
        ready_page = -1;
    }
}

static void display_init(void)
{
    const vdp2_scrn_bitmap_format_t format = {
        .scroll_screen = VDP2_SCRN_NBG0, .ccc = VDP2_SCRN_CCC_RGB_32768,
        .bitmap_size = VDP2_SCRN_BITMAP_SIZE_512X256,
        .bitmap_base = VDP2_VRAM_ADDR(0, 0)
    };
    volatile uint32_t *ram = (volatile uint32_t *)format.bitmap_base;
    for (unsigned i = 0; i < 512 * 1024 / 4; ++i)
        ram[i] = 0x80008000;
    vdp2_vram_cycp_t cycles = {0};
    for (unsigned b = 0; b < 4; ++b) {
        cycles.pt[b].t0 = cycles.pt[b].t1 = VDP2_VRAM_CYCP_CHPNDR_NBG0;
        cycles.pt[b].t2 = cycles.pt[b].t3 = VDP2_VRAM_CYCP_CHPNDR_NBG0;
        cycles.pt[b].t4 = cycles.pt[b].t5 = VDP2_VRAM_CYCP_CPU_RW;
        cycles.pt[b].t6 = cycles.pt[b].t7 = VDP2_VRAM_CYCP_CPU_RW;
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
    for (unsigned i = 0; i < 256; ++i)
        palette[i] = 0x8000;
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < STRIDE; ++x)
            picture[y][x] = 0x8000;
}

static unsigned be16(const uint8_t *p)
{
    return (unsigned)p[0] << 8 | p[1];
}

/* The five-sector frame packets contain one video and one audio chunk.
 * Every sector continuation has its own two-byte payload length. */
static bool unpack(unsigned *cursor, unsigned kind, uint8_t *out,
                   unsigned capacity, unsigned *size)
{
    unsigned pos = *cursor;
    if (pos + 4 > PACKET_BYTES || (pos & 2047) > 2044 || packet[pos] != kind)
        return false;
    *size = be16(packet + pos + 2);
    if (*size < 8 || *size > capacity)
        return false;
    pos += 4;
    unsigned done = 0;
    while (done < *size) {
        unsigned left = *size - done;
        if (!(pos & 2047)) {
            unsigned expect = left < 2046 ? left : 2046;
            if (pos + 2 > PACKET_BYTES || be16(packet + pos) != expect)
                return false;
            pos += 2;
        }
        unsigned room = 2048 - (pos & 2047);
        unsigned n = left < room ? left : room;
        if (pos + n > PACKET_BYTES)
            return false;
        memcpy(out + done, packet + pos, n);
        pos += n;
        done += n;
    }
    *cursor = (pos + 1) & ~1u;
    return true;
}

static int read_frame(void)
{
    int available = disc_read_ready(packet, SECTORS);
    if (available <= 0)
        return available;
    unsigned cursor = 0, size = 0;
    struct movie_frame *frame = &frames[loaded % QUEUE];
    if (!unpack(&cursor, 0x81, frame->video, sizeof frame->video, &frame->size) ||
        !unpack(&cursor, 0xa1, audio, sizeof audio, &size) ||
        size != 8 + AUDIO_SAMPLES + 1 || be16(audio + 4) != 0x04a4 ||
        audio[size - 1] != 0)
        return -1;
    sga_decode_pcm(pcm, audio + 8, AUDIO_SAMPLES);
    sound_append(pcm, AUDIO_SAMPLES);
    ++loaded;
    if (loaded == total) {
        /* A partial final field must read silence after the last sample. */
        memset(pcm, 0, sizeof pcm);
        sound_append(pcm, sizeof pcm);
    }
    return 1;
}

static bool prepare(void)
{
    const struct movie_frame *frame = &frames[decoded % QUEUE];
    if (!sga_decode_video(palette, &picture[0][LEFT], STRIDE, WIDTH, HEIGHT,
                          frame->video, frame->size))
        return false;
    unsigned page = (decoded + 1) & 1;
    uintptr_t dst = VDP2_VRAM_ADDR(page * 2, TOP * STRIDE * 2);
    scu_dma_transfer(0, (void *)dst, picture, sizeof picture);
    scu_dma_transfer_wait(0);
    ++decoded;
    ready_page = (int)page;
    return true;
}

static void fail(unsigned code)
{
    vdp_sync_vblank_in_clear();
    sound_stop();
    vdp2_scrn_display_set(VDP2_SCRN_DISPTP_NONE);
    vdp2_scrn_back_color_set(VDP2_VRAM_ADDR(3, 0x1fffe), RGB1555(1, 31, code * 4, 0));
    vdp2_sync();
    vdp2_sync_wait();
    for (;;) {}
}

int main(void)
{
    display_init();
    sound_init();
    uint32_t bytes;
    if (!disc_open("MOVIE.SGA", &bytes) || bytes % PACKET_BYTES)
        fail(1);
    total = bytes / PACKET_BYTES;
    vdp_sync_vblank_in_set(vblank, NULL);
    unsigned last_read_field = fields;
    while (loaded < total && loaded < QUEUE) {
        int result = read_frame();
        if (result < 0 || fields - last_read_field > 600)
            fail(2);
        if (result)
            last_read_field = fields;
    }
    while (!finished) {
        if (ready_page < 0 && decoded < loaded && !prepare())
            fail(3);
        if (loaded < total && loaded - decoded < QUEUE) {
            int result = read_frame();
            if (result < 0 || (!result && fields - last_read_field > 600))
                fail(4);
            if (result)
                last_read_field = fields;
        }
    }
    disc_close();
    for (;;) {}
}
