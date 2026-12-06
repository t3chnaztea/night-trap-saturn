#include "backup.h"
#include <bup.h>
#include <string.h>
#include <yaul.h>

/* The BIOS descriptor stride, extra work space and INTBACK exclusion follow
 * the hardware-tested Sonic CD Saturn and Snatcher Saturn save drivers. */
struct bios_unit { uint16_t unit, partitions; };
static struct { uint32_t library[4096], work[2048 + 30]; } bios;
_Static_assert(sizeof(struct bios_unit) == 4, "BIOS unit stride");
_Static_assert(sizeof(bup_directory_t) == 36, "BIOS directory stride");
extern bup_stub_t *__bup_stub;
static bool connected;
static volatile bool busy;
static const char names[2][12] = {"NIGHTTRAP0A", "NIGHTTRAP0B"};

struct record {
    uint32_t magic, generation;
    uint16_t schema, size;
    uint32_t checksum;
    uint8_t bytes[BACKUP_MAX_BYTES];
};
enum { MAGIC = 0x4e545301, HEADER = offsetof(struct record, bytes) };
_Static_assert(HEADER == 16, "save record header");
static struct record banks[2], check;

bool backup_busy(void) { return busy; }

int backup_init(void)
{
    struct bios_unit config[3] = {{0}};
    typedef void (*init_fn)(void *, void *, struct bios_unit *);
    busy = true;
    smpc_smc_resdisa_call();
    ((init_fn)MEMORY_READ(32, 0x06000358))(bios.library, bios.work, config);
    __bup_stub = (bup_stub_t *)MEMORY_READ(32, 0x06000354);
    smpc_smc_resenab_call();
    int rc = BUP_NON;
    if (config[0].unit == 1 && config[0].partitions)
        rc = bup_partition_select(BUP_DEVICE_INTERNAL, 0);
    connected = rc == BUP_OK;
    busy = false;
    return rc;
}

static uint32_t digest(const struct record *r)
{
    const uint8_t *header = (const uint8_t *)r;
    uint32_t hash = 2166136261u;
    for (size_t i = 0; i < offsetof(struct record, checksum); ++i)
        hash = (hash ^ header[i]) * 16777619u;
    for (size_t i = 0; i < r->size; ++i)
        hash = (hash ^ r->bytes[i]) * 16777619u;
    return hash;
}

static int read_bank(unsigned n, struct record *r)
{
    bup_directory_t dir = {0};
    int count = bup_dir(BUP_DEVICE_INTERNAL, names[n], 1, &dir);
    if (!count)
        return BUP_NOT_FOUND;
    /* BUP_Read takes no length. Check the exact name and bounds first. */
    if (count != 1 || memcmp(dir.filename, names[n], 12) ||
        dir.data_size <= HEADER || dir.data_size > sizeof *r)
        return BUP_BROKEN;
    int rc = bup_read(BUP_DEVICE_INTERNAL, names[n], r);
    if (rc)
        return rc;
    if (r->magic != MAGIC || !r->schema || HEADER + (unsigned)r->size != dir.data_size ||
        digest(r) != r->checksum)
        return BUP_BROKEN;
    return BUP_OK;
}

static int newest(bool a, bool b)
{
    if (b && (!a || (int32_t)(banks[1].generation - banks[0].generation) > 0))
        return 1;
    return a ? 0 : -1;
}

int backup_load(uint16_t schema, void *data, size_t capacity, size_t *actual)
{
    if (actual) *actual = 0;
    if (!connected) return BUP_NON;
    if (!schema || !data) return BUP_BROKEN;
    busy = true;
    int a = read_bank(0, &banks[0]);
    int b = read_bank(1, &banks[1]);
    busy = false;
    int n = newest(!a && banks[0].schema == schema, !b && banks[1].schema == schema);
    if (n < 0) {
        if (a && a != BUP_NOT_FOUND) return a;
        if (b && b != BUP_NOT_FOUND) return b;
        return BUP_NOT_FOUND;
    }
    if (banks[n].size > capacity)
        return BUP_BROKEN;
    memcpy(data, banks[n].bytes, banks[n].size);
    if (actual) *actual = banks[n].size;
    return BUP_OK;
}

static int write_bank(unsigned n, const struct record *r)
{
    bup_directory_t dir = {0};
    memcpy(dir.filename, names[n], 12);
    memcpy(dir.comment, "NIGHT TRAP", 10);
    dir.language = BUP_LANG_ENGLISH;
    dir.data_size = HEADER + r->size;
    smpc_time_dec_t rtc;
    smpc_rtc_time_bcd_from(smpc_rtc_time_get(), &rtc);
    bup_date_t date = {
        .year = rtc.year >= 1980 && rtc.year <= 2235 ? rtc.year - 1980 : 0,
        .month = rtc.month >= 1 && rtc.month <= 12 ? rtc.month : 1,
        .day = rtc.day >= 1 && rtc.day <= 31 ? rtc.day : 1,
        .hour = rtc.hours < 24 ? rtc.hours : 0, .minute = rtc.minutes < 60 ? rtc.minutes : 0
    };
    dir.date = bup_date_set(&date);
    int rc = bup_write(BUP_DEVICE_INTERNAL, &dir, r, BUP_WRITE_MODE_OVERWRITE);
    if (!rc) rc = bup_verify(BUP_DEVICE_INTERNAL, dir.filename, r);
    if (!rc) rc = read_bank(n, &check);
    if (!rc && memcmp(&check, r, dir.data_size)) rc = BUP_NO_MATCH;
    return rc;
}

int backup_write(uint16_t schema, const void *data, size_t size)
{
    if (!connected) return BUP_NON;
    if (!data || !schema || !size || size > BACKUP_MAX_BYTES) return BUP_BROKEN;
    busy = true;
    int rc[2] = {0};
    for (unsigned i = 0; i < 2; ++i) {
        rc[i] = read_bank(i, &banks[i]);
        if (rc[i] != BUP_OK && rc[i] != BUP_NOT_FOUND && rc[i] != BUP_BROKEN) {
            busy = false;
            return rc[i];
        }
    }
    int latest = newest(!rc[0], !rc[1]);
    unsigned dest = latest == 0 ? 1 : 0;
    struct record *r = &banks[dest];
    r->magic = MAGIC;
    r->generation = latest < 0 ? 1 : banks[latest].generation + 1;
    r->schema = schema;
    r->size = (uint16_t)size;
    memcpy(r->bytes, data, size);
    r->checksum = digest(r);
    int status = write_bank(dest, r);
    busy = false;
    return status;
}
