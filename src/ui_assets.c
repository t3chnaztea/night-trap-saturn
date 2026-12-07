#include "ui_assets.h"
#include "disc.h"
#include "sga.h"

#include <string.h>
#include <yaul.h>

/* The final five sectors of NT.BIN contain interface data. Its executable
 * section ends before this sector-aligned range. */
#define TABLE_BASE 0x7800u
static uint8_t tables[0x2800] __aligned(4);

static uint8_t panel_palette[4 * 18];

bool ui_assets_load_panel(uint16_t *pixels, unsigned stride)
{
    /* CTLPANEL.BIN stores a single C1 picture with a four-byte header. */
    static uint8_t data[38912] __aligned(4);
    const disc_file_t *file = disc_find("CTLPANEL.BIN");
    if (!pixels || stride < 320 || !file || file->bytes != sizeof data ||
        cd_block_sectors_read(file->fad, data, sizeof data) != 0 ||
        data[0] != 0xc1)
        return false;
    unsigned length = (unsigned)data[2] * 256 + data[3];
    if (length != 8 + 40 * 28 * 32 + sizeof panel_palette + 40 * 28 / 4)
        return false;
    uint8_t *colors = data + 12 + 40 * 28 * 32;
    /* RE-1's display code sets bank-zero entries 0 and 2 to black and
     * entry 3 to Genesis CRAM $0ccc (three-bit intensity 6 per channel).
     * Each pair is a big-endian bitplane for sixteen palette entries. */
    for (unsigned pos = 1; pos < 18; pos += 2) {
        unsigned bit = (pos / 2) % 3;
        colors[pos] = (colors[pos] & 0xf2) | (bit ? 8 : 0);
    }
    memcpy(panel_palette, colors, sizeof panel_palette);
    if (!sga_decode_c1(pixels, stride, 320, 224, data + 4, length))
        return false;
    /* Genesis sprites reserve palette index zero in each bank. Preserve
     * opaque black from the other entries. */
    const uint8_t *patterns = data + 12;
    for (unsigned tile = 0; tile < 40 * 28; ++tile) {
        unsigned dst = (tile / 40) * 8 * stride + (tile % 40) * 8;
        for (unsigned row = 0; row < 8; ++row, dst += stride) {
            for (unsigned pair = 0; pair < 4; ++pair) {
                uint8_t indices = *patterns++;
                if (!(indices >> 4)) pixels[dst + 2*pair] = 0;
                if (!(indices & 15)) pixels[dst + 2*pair + 1] = 0;
            }
        }
    }
    file = disc_find("UIDATA.BIN");
    return file && file->bytes == sizeof tables &&
        cd_block_sectors_read(file->fad, tables, sizeof tables) == 0;
}

bool ui_assets_decode_map(uint16_t *pixels, uint8_t *packet, unsigned length)
{
    enum { width = 272, height = 136, tiles = (width / 8) * (height / 8) };
    if (!pixels || !packet || length < 8 + tiles * 32 + sizeof panel_palette ||
        packet[4] != 5 || packet[5] != 4 || packet[6] != width / 8 || packet[7] != height / 8)
        return false;
    /* The original video's floor-plan tiles share the console's active
     * palette. In each color bitplane, entry zero selects the backdrop. */
    uint8_t *colors = packet + 8 + tiles * 32;
    memcpy(colors, panel_palette, sizeof panel_palette);
    for (unsigned pos = 1; pos < sizeof panel_palette; pos += 2)
        colors[pos] &= 0xfe;
    return sga_decode_c1(pixels, width, width, height, packet, length);
}

uint8_t ui_assets_byte(unsigned offset)
{
    return offset - TABLE_BASE < sizeof tables ? tables[offset - TABLE_BASE] : 0;
}

uint16_t ui_assets_word(unsigned offset)
{
    if (offset - TABLE_BASE >= sizeof tables - 1) return 0;
    unsigned pos = offset - TABLE_BASE;
    return (uint16_t)((unsigned)tables[pos] << 8 | tables[pos+1]);
}

void ui_assets_draw_tile(uint16_t *pixels, unsigned stride, int x, int y,
    const uint16_t *atlas, uint16_t word)
{
    unsigned id = word & 0x7ff;
    if (id < 32 || id >= 768 || x <= -8 || y <= -8 || x >= 320 || y >= 224) return;
    unsigned col = 3 + (id - 32) % 32;
    unsigned row = 1 + (id - 32) / 32;
    const uint16_t *tile = atlas + row * 8 * 320 + col * 8;
    for (int dy = 0; dy < 8; ++dy) {
        if ((unsigned)(y + dy) >= 224) continue;
        const uint16_t *src = tile + ((word & 0x1000) ? 7-dy : dy) * 320;
        for (int dx = 0; dx < 8; ++dx) {
            if ((unsigned)(x + dx) >= 320) continue;
            uint16_t color = src[(word & 0x800) ? 7-dx : dx];
            if (color) pixels[(unsigned)(y + dy) * stride + (unsigned)(x + dx)] = color;
        }
    }
}

void ui_assets_draw_layout(uint16_t *pixels, unsigned stride,
    const uint16_t *atlas, unsigned id)
{
    if (id >= 11 || stride < 320) return;
    unsigned ptr = 0x85c0 + 4*id;
    unsigned offset = ((unsigned)ui_assets_word(ptr) << 16 | ui_assets_word(ptr+2)) - 0xff0800;
    unsigned x = ui_assets_word(offset), y = ui_assets_word(offset+2);
    unsigned w = ui_assets_word(offset+4), h = ui_assets_word(offset+6);
    if (x >= 40 || y >= 28 || !w || !h || w > 40-x || h > 28-y) return;
    /* Layouts 0-2 are the original 32X movie key. The Saturn video plane
     * shows through transparent pixels in these rectangles. */
    if (id < 3) {
        for (unsigned dy = 0; dy < h*8; ++dy)
            for (unsigned dx = 0; dx < w*8; ++dx)
                pixels[(8*y+dy)*stride+8*x+dx] = 0;
        return;
    }
    offset += 10;
    for (unsigned row = 0; row < h; ++row) {
        for (unsigned col = 0; col < w; ++col, offset += 2) {
            uint16_t word = ui_assets_word(offset);
            if (!(word & 0x8000))
                ui_assets_draw_tile(pixels, stride, (x+col)*8, (y+row)*8, atlas, word);
        }
    }
}
