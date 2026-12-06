#ifndef NIGHT_TRAP_SGA_H
#define NIGHT_TRAP_SGA_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Start each clip with palette and framebuffer filled with 0x8000. Decode
 * the $81 payload (starting at the four-byte timecode). Palette and pixels
 * persist across frames. A false result means abort the clip: a partial frame
 * may already have been drawn. Stride is the destination width in pixels. */
bool sga_decode_video(uint16_t palette[256], uint16_t *pixels, unsigned stride,
    unsigned width, unsigned height, const uint8_t *data, size_t size);

/* The three credit clips use the Mega CD raw 4bpp tile format. */
bool sga_decode_c1(uint16_t *pixels, unsigned stride, unsigned width,
    unsigned height, const uint8_t *data, size_t size);

/* Convert raw Sega CD RF5C164 PCM to signed 8-bit SCSP PCM. The caller
 * removes the $A1 metadata and alignment padding before calling. */
void sga_decode_pcm(int8_t *dst, const uint8_t *samples, size_t count);

#endif
