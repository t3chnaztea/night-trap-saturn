#ifndef NIGHT_TRAP_DISC_H
#define NIGHT_TRAP_DISC_H

#include <stdbool.h>
#include <stdint.h>

typedef struct { uint32_t fad, bytes; } disc_file_t;

bool disc_mount(void);
const disc_file_t *disc_find(const char *name);
bool disc_seek(const disc_file_t *file, unsigned sector_offset);
bool disc_open(const char *name, uint32_t *bytes);
int disc_sectors_read(uint32_t fad, void *buffer, uint32_t length);
int disc_read_ready(uint8_t *buffer, unsigned sectors);
int disc_read_at(uint8_t *buffer, unsigned sectors, uint32_t fad);
void disc_close(void);

#endif
