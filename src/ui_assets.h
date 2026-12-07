#ifndef NIGHT_TRAP_UI_ASSETS_H
#define NIGHT_TRAP_UI_ASSETS_H
#include <stdbool.h>
#include <stdint.h>

/* Decode the original control-panel sprite sheet directly to a caller-owned
 * 320 by 224 RGB555 texture. Stride is measured in pixels. */
bool ui_assets_load_panel(uint16_t *pixels, unsigned stride);

/* Decode a mutable FLORPLAN C1 payload using the previously loaded console
 * palette. The caller provides 272 by 136 contiguous pixels. */
bool ui_assets_decode_map(uint16_t *pixels, uint8_t *packet, unsigned length);

/* These accessors use offsets relative to the RE-1 NT.BIN file. */
uint16_t ui_assets_word(unsigned offset);
uint8_t ui_assets_byte(unsigned offset);
void ui_assets_draw_tile(uint16_t *pixels, unsigned stride, int x, int y,
    const uint16_t *atlas, uint16_t word);
void ui_assets_draw_layout(uint16_t *pixels, unsigned stride,
    const uint16_t *atlas, unsigned id);

#endif
