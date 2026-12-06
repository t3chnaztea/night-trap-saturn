#ifndef NIGHT_TRAP_GAMEPLAY_H
#define NIGHT_TRAP_GAMEPLAY_H
#include "disc.h"
typedef struct {
    uint32_t start, stop;
    const disc_file_t *file;
    uint16_t first;
    uint8_t room, still;
} game_scene_t;
bool game_room_table(unsigned *first_tick, unsigned *stop_tick);
const game_scene_t *game_base_scene(unsigned room, unsigned tick);
int gameplay_run(void);
#endif
