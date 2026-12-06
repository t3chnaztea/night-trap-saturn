#include "sga.h"

#include <string.h>

struct block_spec {
    uint8_t width, height, colors, masks;
    uint8_t layout[8];
};

#include "sga_tables.h"

struct block {
    const struct block_spec *spec;
    const uint8_t *operands;
    unsigned offset;
};

static inline void draw_wide(uint16_t *dst, unsigned stride,
    const uint8_t masks[8], uint16_t color0, uint16_t color1)
{
    uint16_t colors[2] = {color1, color0};
    for (unsigned y = 0; y < 8; ++y, dst += stride) {
        unsigned bits = masks[y];
        dst[0] = colors[bits & 1];
        dst[1] = colors[(bits >> 1) & 1];
        dst[2] = colors[(bits >> 2) & 1];
        dst[3] = colors[(bits >> 3) & 1];
        dst[4] = colors[(bits >> 4) & 1];
        dst[5] = colors[(bits >> 5) & 1];
        dst[6] = colors[(bits >> 6) & 1];
        dst[7] = colors[bits >> 7];
    }
}

static inline void draw_pair(uint16_t *dst, const uint16_t *colors, unsigned bits)
{
    dst[0] = colors[bits & 1];
    dst[1] = colors[(bits >> 1) & 1];
}

static void draw_block(uint16_t *dst, unsigned stride, const struct block *block,
    const uint16_t *palette)
{
    const struct block_spec *s = block->spec;
    const uint8_t *indices = block->operands;
    const uint8_t *masks = indices + s->colors;
    dst += block->offset;
    if (s->height == 8) {
        draw_wide(dst, stride, s->masks ? masks : s->layout,
            palette[indices[0]], palette[indices[1]]);
        return;
    }

    uint16_t colors[16];
    for (unsigned i = 0; i < s->colors; ++i)
        colors[i] = palette[indices[i]];
    for (unsigned y = 0; y < 4; ++y, dst += stride) {
        if (s->width == 8) {
            /* Eight color-pair cells in two rows of four 2x2 cells. */
            const uint8_t *row = s->layout + ((y >> 1) << 2);
            unsigned bits = (unsigned)~masks[y];
            draw_pair(dst, colors + row[0], bits);
            draw_pair(dst + 2, colors + row[1], bits >> 2);
            draw_pair(dst + 4, colors + row[2], bits >> 4);
            draw_pair(dst + 6, colors + row[3], bits >> 6);
        } else {
            /* Four rows of two 2x1 cells, with two rows per mask byte. */
            const uint8_t *row = s->layout + y * 2;
            unsigned bits = (unsigned)~masks[y >> 1] >> ((y & 1) * 4);
            draw_pair(dst, colors + row[0], bits);
            draw_pair(dst + 2, colors + row[1], bits >> 2);
        }
    }
}

static void advance_tile(unsigned *x, uint16_t **row, unsigned width, unsigned stride)
{
    *x += 8;
    if (*x == width) {
        *x = 0;
        *row += stride * 8;
    }
}

bool sga_decode_video(uint16_t palette[256], uint16_t *pixels, unsigned stride,
    unsigned width, unsigned height, const uint8_t *data, size_t size)
{
    if (!data || !palette || !pixels || size < 8 || width == 0 || height == 0 ||
        width != (unsigned)data[6] * 8 || height != (unsigned)data[7] * 8 ||
        stride < width || stride > SIZE_MAX / sizeof(*pixels) / height)
        return false;
    const uint8_t *end = data + size;
    unsigned count = data[5];
    if (size - 8 < count * 2)
        return false;
    data += 8;
    for (unsigned i = 0; i < count; ++i, data += 2) {
        unsigned word = (unsigned)data[0] << 8 | data[1];
        palette[i] = 0x8000 | ((word & 31) << 10) | (word & 0x03e0) | ((word >> 10) & 31);
    }

    unsigned left = (width / 8) * (height / 8);
    unsigned x = 0;
    uint16_t *row = pixels;
    while (data < end && *data != 0) {
        unsigned repeat = 1;
        if (*data >= 128)
            repeat = *data++ - 126;
        if (repeat > left)
            return false;

        struct block parts[4];
        unsigned used = 0, bx = 0, by = 0;
        while (by < 8) {
            if (data == end || *data == 0 || *data > 0x5d)
                return false;
            const struct block_spec *s = &specs[*data++];
            unsigned bytes = s->colors + s->masks;
            if ((size_t)(end - data) < bytes || bx + s->width > 8 || by + s->height > 8)
                return false;
            if (s->colors) {
                parts[used++] = (struct block){s, data, by * stride + bx};
            } else {
                /* A skip discards all prior subblocks in this tile. Subsequent
                 * subblocks paint over the destination's retained RGB pixels. */
                used = 0;
            }
            bx += s->width;
            if (bx == 8) {
                bx = 0;
                by += s->height;
            }
            data += bytes;
        }
        left -= repeat;
        for (unsigned i = 0; i < repeat; ++i) {
            for (unsigned j = 0; j < used; ++j)
                draw_block(row + x, stride, &parts[j], palette);
            advance_tile(&x, &row, width, stride);
        }
    }

    /* An early terminator leaves the remaining SCAT framebuffer indices at 0. */
    while (left-- != 0) {
        uint16_t *dst = row + x;
        for (unsigned y = 0; y < 8; ++y, dst += stride)
            for (unsigned i = 0; i < 8; ++i)
                dst[i] = palette[0];
        advance_tile(&x, &row, width, stride);
    }
    return true;
}

void sga_decode_pcm(int8_t *dst, const uint8_t *samples, size_t count)
{
    while (count--) {
        uint8_t sample = *samples++;
        int magnitude = sample & 0x7f;
        *dst++ = (int8_t)(sample & 0x80 ? magnitude : -magnitude);
    }
}

bool sga_decode_c1(uint16_t *pixels, unsigned stride, unsigned width,
    unsigned height, const uint8_t *data, size_t size)
{
    if (!pixels || !data || size < 8 || data[4] != 5 || !width || !height ||
        width != data[6] * 8u || height != data[7] * 8u || stride < width ||
        stride > SIZE_MAX / sizeof(*pixels) / height)
        return false;
    unsigned banks = data[5];
    if (banks != 1 && banks != 4)
        return false;
    unsigned tiles = data[6] * data[7];
    unsigned map_size = banks == 1 ? 0 : (tiles + 3) / 4;
    unsigned expected = 8 + tiles * 32 + banks * 18 + map_size;
    if (size != expected && (!(expected & 1) || size != expected + 1))
        return false;

    const uint8_t *patterns = data + 8;
    const uint8_t *colors = patterns + tiles * 32;
    const uint8_t *map = colors + banks * 18;
    uint16_t palette[64];
    for (unsigned bank = 0; bank < banks; ++bank) {
        for (unsigned index = 0; index < 16; ++index) {
            unsigned color = 0x8000;
            for (unsigned channel = 0; channel < 3; ++channel) {
                /* Three 16-bit bitplanes describe sixteen channel values. */
                const uint8_t *planes = colors + bank * 18 + channel * 6;
                unsigned level = 0;
                for (unsigned bit = 0; bit < 3; ++bit) {
                    unsigned plane = planes[bit * 2] * 256u + planes[bit * 2 + 1];
                    level |= ((plane >> index) & 1u) << bit;
                }
                color |= ((level * 36) >> 3) << (5 * channel);
            }
            palette[bank * 16 + index] = color;
        }
    }
    unsigned tile = 0;
    for (unsigned y = 0; y < height; y += 8) {
        for (unsigned x = 0; x < width; x += 8, ++tile) {
            unsigned bank = banks == 1 ? 0 : (map[tile / 4] >> (6 - 2 * (tile % 4))) & 3;
            const uint16_t *pal = palette + 16 * bank;
            uint16_t *dst = pixels + y * stride + x;
            for (unsigned row = 0; row < 8; ++row, dst += stride) {
                for (unsigned pair = 0; pair < 4; ++pair) {
                    unsigned indices = *patterns++;
                    dst[pair * 2] = pal[indices >> 4];
                    dst[pair * 2 + 1] = pal[indices & 15];
                }
            }
        }
    }
    return true;
}
