#ifndef NIGHT_TRAP_HUD_H
#define NIGHT_TRAP_HUD_H
#include <stdint.h>
#include <yaul.h>

typedef enum {
    HUD_TITLE, HUD_PLAY, HUD_MAP, HUD_PAUSE, HUD_SWAP, HUD_SWAP_UNSAVED, HUD_LOST, HUD_WON, HUD_NEED_SAVE, HUD_FILM, HUD_DISCONNECT, HUD_OVERRIDE, HUD_TEAM, HUD_REMOVE, HUD_REMOVE_UNSAVED
} hud_mode_t;
typedef enum {
    HUD_RED, HUD_ORANGE, HUD_YELLOW, HUD_GREEN, HUD_BLUE, HUD_PURPLE
} hud_color_t;
typedef struct {
    uint32_t tick; /* Master game clock in 60 Hz fields. */
    uint8_t snow, cursor, room, caught, possible, meter; /* Meter range 0..4; red at 4. */
    bool denied, code_blank;
    hud_color_t code;
    hud_mode_t mode;
} hud_state_t;

void hud_init(void);
bool hud_load_map(void);
void hud_draw(const hud_state_t *state);
/* Rising edges use Yaul's PERIPHERAL_DIGITAL_* bits. */
uint16_t hud_input(const smpc_peripheral_digital_t *pad);
unsigned hud_room_step(unsigned room, int dx, int dy);
#endif
