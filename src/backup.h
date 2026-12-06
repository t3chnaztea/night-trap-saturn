#ifndef NIGHT_TRAP_BACKUP_H
#define NIGHT_TRAP_BACKUP_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { BACKUP_MAX_BYTES = 512 };
/* The VBlank-out pad callback must skip INTBACK while this flag is true.
 * All three operations run in the foreground and return BIOS BUP_* codes. */
bool backup_busy(void);
int backup_init(void);
int backup_write(uint16_t schema, const void *data, size_t size);
int backup_load(uint16_t schema, void *data, size_t capacity, size_t *actual);

#endif
