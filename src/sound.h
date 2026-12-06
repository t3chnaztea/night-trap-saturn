#ifndef NIGHT_TRAP_SOUND_H
#define NIGHT_TRAP_SOUND_H

#include <stdint.h>

void sound_init(void);
void sound_append(const int8_t *samples, unsigned count);
void sound_rewind(void);
void sound_start(void);
unsigned sound_position(void);
void sound_stop(void);

#endif
