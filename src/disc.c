#include "disc.h"
#include <string.h>
#include <yaul.h>

static uint32_t sector[2048 / sizeof(uint32_t)];

static uint32_t little32(const uint8_t *p)
{
    return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* Read sector data through the 32-bit CD-block data port, the path retail
 * software uses. Yaul reads the 16-bit register at 0x25890000. SAROO and
 * Beetle return sector data there, but Yabause returns zeros, which leaves
 * disc_mount() without a volume descriptor (red screen). */
#define CD_HIRQ (*(volatile uint16_t *)0x25890008UL)
#define CD_DATA (*(volatile uint32_t *)0x25818000UL)

static int transfer(uint8_t *buffer, uint32_t length)
{
    uint32_t sectors = (length + 2047) / 2048;
    if (cd_block_cmd_sector_data_get_delete(0, 0, sectors))
        return -1;
    unsigned wait = 0;
    while (!(CD_HIRQ & 0x0002)) /* DRDY */
        if (++wait == 0x240000)
            return -1;
    bool aligned = !((uintptr_t)buffer & 3);
    for (uint32_t done = 0; done < length; done += 4) {
        uint32_t word = CD_DATA;
        if (aligned && length - done >= 4) {
            *(uint32_t *)(buffer + done) = word;
            continue;
        }
        for (unsigned i = 0; i < 4 && done + i < length; ++i)
            buffer[done + i] = (uint8_t)(word >> (24 - 8 * i));
    }
    return cd_block_cmd_data_transfer_end() ? -1 : 0;
}

/* Start reading sectors fad..fad+sectors-1 into buffer 0. After a selector
 * reset the drive can still deliver a sector or two from its old position
 * before the new seek starts, which would shift every five-sector packet.
 * The FAD range filter drops any sector outside the request. */
static bool play(uint32_t fad, uint32_t sectors)
{
    return !cd_block_cmd_selector_reset(0, 0) &&
           !cd_block_cmd_filter_range_set(0, fad, sectors) &&
           !cd_block_cmd_filter_mode_set(0x40, 0) &&
           !cd_block_cmd_cd_dev_connection_set(0) &&
           !cd_block_cmd_disk_play(0, fad, sectors);
}

/* Yaul's cd_block_sectors_read with the 32-bit transfer above. */
int disc_sectors_read(uint32_t fad, void *buffer, uint32_t length)
{
    uint8_t *out = buffer;
    uint32_t sectors = (length + 2047) / 2048;
    if (!play(fad, sectors))
        return -1;
    while (length) {
        uint32_t ready;
        while (!(ready = cd_block_cmd_sector_number_get(0))) {}
        uint32_t bytes = ready * 2048 < length ? ready * 2048 : length;
        if (transfer(out, bytes))
            return -1;
        out += bytes;
        length -= bytes;
    }
    return 0;
}

int cd_block_cmd_sector_info_get(uint16_t sec_offset, uint8_t buffer_number, uint32_t *fad);

static bool discard(unsigned sectors)
{
    if (cd_block_cmd_sector_data_delete(0, 0, sectors))
        return false;
    for (unsigned wait = 0; !(CD_HIRQ & 0x0080); ) /* EHST */
        if (++wait == 0x240000)
            return false;
    return true;
}

/* Transfer sectors fad..fad+sectors-1 once they are buffered. A drive that
 * lands past its target after an interrupted seek would shift every packet,
 * so the first and last buffered sectors must carry the expected FADs.
 * Returns 1 after a transfer, 0 while waiting, 2 when the drive skipped
 * ahead and the caller must seek again, and -1 on a CD block error. */
int disc_read_at(uint8_t *buffer, unsigned sectors, uint32_t fad)
{
    int ready = cd_block_cmd_sector_number_get(0);
    uint32_t first, last;
    if (ready <= 0 || cd_block_cmd_sector_info_get(0, 0, &first))
        return 0;
    if (first < fad)
        return discard(fad - first < (unsigned)ready ? fad - first : (unsigned)ready) ? 0 : -1;
    if (first > fad)
        return 2;
    if (ready < (int)sectors || cd_block_cmd_sector_info_get(sectors - 1, 0, &last))
        return 0;
    if (last != fad + sectors - 1)
        return 2;
    return transfer(buffer, sectors * 2048) ? -1 : 1;
}

enum { MAX_FILES = 512 };
static struct {
    char name[13];
    disc_file_t file;
} entries[MAX_FILES];
static unsigned entry_count;

/* The boot ROM authenticates the first disc. After a tray change the drive
 * must authenticate the newly inserted medium before sectors enter a filter. */
static bool disc_ready(void)
{
    uint16_t media = 0;
    if (cd_block_cmd_auth_check(&media) == 1 && (media == 2 || media == 4))
        return true;
    if (cd_block_cmd_disk_auth() != 0)
        return false;
    for (unsigned fields = 0; fields < 300; ++fields) {
        vdp2_tvmd_vblank_in_next_wait(1);
        if (cd_block_cmd_auth_check(&media) == 1 && (media == 2 || media == 4))
            return true;
    }
    return false;
}

bool disc_mount(void)
{
    uint8_t *block = (uint8_t *)sector;
    if (cd_block_init() || !disc_ready() || disc_sectors_read(166, block, sizeof sector) ||
        block[0] != 1 || memcmp(block + 1, "CD001", 5))
        return false;
    uint32_t root = 150 + little32(block + 158);
    uint32_t remaining = little32(block + 166);
    entry_count = 0;
    while (remaining) {
        if (disc_sectors_read(root++, block, sizeof sector))
            return false;
        unsigned limit = remaining < sizeof sector ? remaining : sizeof sector;
        for (unsigned i = 0; i < limit && block[i]; i += block[i]) {
            const uint8_t *rec = block + i;
            if (rec[0] < 34 || rec[0] > limit - i || rec[32] > rec[0] - 33)
                return false;
            if (rec[25] & 2)
                continue;
            unsigned len = rec[32];
            if (len > 2 && !memcmp(rec + 33 + len - 2, ";1", 2))
                len -= 2;
            if (!len || len > 12 || entry_count == MAX_FILES)
                return false;
            memcpy(entries[entry_count].name, rec + 33, len);
            entries[entry_count].name[len] = 0;
            entries[entry_count].file = (disc_file_t){150 + little32(rec + 2), little32(rec + 10)};
            ++entry_count;
        }
        remaining -= limit;
    }
    return true;
}

const disc_file_t *disc_find(const char *name)
{
    for (unsigned i = 0; i < entry_count; ++i)
        if (!strcmp(name, entries[i].name))
            return &entries[i].file;
    return NULL;
}

bool disc_seek(const disc_file_t *file, unsigned sector_offset)
{
    unsigned sectors = (file->bytes + 2047) / 2048;
    return sector_offset < sectors && play(file->fad + sector_offset, sectors - sector_offset);
}

bool disc_open(const char *name, uint32_t *bytes)
{
    if (!disc_mount())
        return false;
    const disc_file_t *file = disc_find(name);
    if (!file)
        return false;
    *bytes = file->bytes;
    return disc_seek(file, 0);
}

int disc_read_ready(uint8_t *buffer, unsigned sectors)
{
    if (cd_block_cmd_sector_number_get(0) < (int)sectors)
        return 0;
    return transfer(buffer, sectors * 2048) ? -1 : 1;
}

void disc_close(void)
{
    cd_block_cmd_disk_seek(0xffffff);
    cd_block_cmd_selector_reset(0, 0);
}
