#include "disc.h"
#include "gameplay.h"
#include "movie.h"
#include "sound.h"
#include <string.h>
#include <yaul.h>

enum { MAX_ROWS = 512 };
static game_scene_t scenes[MAX_ROWS];
static uint8_t table[8 + MAX_ROWS * 24] __aligned(4);
static unsigned count, mask, disc_start, disc_stop;
#ifndef NIGHT_TRAP_GAME
enum { DISC_BREAK = (13 * 60 + 26) * 60 };
static volatile unsigned fields;
static unsigned origin;
#endif

static unsigned be16(const uint8_t *p) { return (unsigned)p[0] << 8 | p[1]; }
static uint32_t be32(const uint8_t *p) { return (uint32_t)be16(p) << 16 | be16(p + 2); }

static bool load_table(void)
{
    const disc_file_t *file = disc_find("ROOMS.TBL");
    if (!file || file->bytes < 8 || file->bytes > sizeof table ||
        cd_block_sectors_read(file->fad, table, file->bytes) || memcmp(table, "NTR1", 4))
        return false;
    count = be16(table + 4);
    mask = be16(table + 6);
    if (!count || count > MAX_ROWS || file->bytes != 8 + count * 24 ||
        !(mask & (1u << 8)) || (mask & ~0x3fcu))
        return false;
    disc_start = be32(table + 8);
    disc_stop = 0;
    for (unsigned i = 0; i < count; ++i) {
        const uint8_t *p = table + 8 + i * 24;
        char name[13];
        memcpy(name, p + 12, 12);
        name[12] = 0;
        game_scene_t *s = &scenes[i];
        *s = (game_scene_t){be32(p), be32(p + 4), disc_find(name), be16(p + 8), p[10], p[11]};
        if (!s->file || s->room < 2 || s->room > 9 || s->stop <= s->start ||
            s->still > 1 || (i && s->start < scenes[i - 1].start))
            return false;
        if (s->stop > disc_stop)
            disc_stop = s->stop;
    }
    return true;
}

static const game_scene_t *at_time(unsigned room, unsigned now)
{
    const game_scene_t *active = NULL, *fallback = NULL;
    for (unsigned i = 0; i < count && scenes[i].start <= now; ++i) {
        const game_scene_t *s = &scenes[i];
        if (s->room != room || now >= s->stop)
            continue;
        if (s->still)
            fallback = s;
        else
            active = s;
    }
    return active ? active : fallback;
}

#ifdef NIGHT_TRAP_GAME
bool game_room_table(unsigned *first_tick, unsigned *stop_tick)
{
    if (!load_table())
        return false;
    *first_tick = disc_start;
    *stop_tick = disc_stop;
    return true;
}

const game_scene_t *game_base_scene(unsigned room, unsigned tick)
{
    return at_time(room, tick);
}

int main(void) { return gameplay_run(); }
#else
static void field(void *unused)
{
    (void)unused;
    ++fields;
    movie_vblank(fields - origin);
}

static void poll(void *unused)
{
    (void)unused;
    smpc_peripheral_intback_issue();
}

static void fail(unsigned code)
{
    vdp_sync_vblank_in_clear();
    sound_stop();
    vdp2_scrn_display_set(VDP2_SCRN_DISPTP_NONE);
    vdp2_scrn_back_color_set(VDP2_VRAM_ADDR(3, 0x1fffe), RGB1555(1,31,code*4,0));
    vdp2_sync();
    vdp2_sync_wait();
    for (;;) {}
}

int main(void)
{
    movie_init();
    sound_init();
    if (!disc_mount() || !load_table())
        fail(1);
    movie_prompt(false);
    smpc_peripheral_init();
    vdp_sync_vblank_in_set(field, NULL);
    vdp_sync_vblank_out_set(poll, NULL);
    unsigned last_field = ~0u, room = 8;
    uint16_t previous_buttons = 0;
    const game_scene_t *current = NULL;
    bool started = false, swap = false;
    for (;;) {
        unsigned f = fields;
        if (f != last_field) {
            last_field = f;
            smpc_peripheral_process();
            smpc_peripheral_digital_t pad;
            smpc_peripheral_digital_port(1, &pad);
            /* INTBACK can finish after our VBlank poll. Consume each newly
             * pressed bit once even when the same sample spans two fields. */
            pad.held.raw = pad.pressed.raw & ~previous_buttons;
            previous_buttons = pad.pressed.raw;
            if (!started && pad.held.button.start) {
                if (swap) {
                    cd_block_status_t status;
                    if (cd_block_cmd_status_get(&status) ||
                        (status.cd_status & 15) >= CD_STATUS_OPEN ||
                        !disc_mount() || !load_table() || disc_start != DISC_BREAK)
                        continue;
                    swap = false;
                }
                origin = fields - disc_start;
                f = fields;
                started = true;
            }
            if (started && (pad.held.button.right || pad.held.button.left)) {
                do {
                    if (pad.held.button.right)
                        room = room == 9 ? 2 : room + 1;
                    else
                        room = room == 2 ? 9 : room - 1;
                } while (!(mask & (1u << room)));
            }
            if (started) {
                unsigned now = f - origin;
                if (now >= disc_stop) {
                    movie_cancel();
                    current = NULL;
                    started = false;
                    swap = disc_stop == DISC_BREAK;
                    movie_prompt(swap);
                    continue;
                }
                const game_scene_t *next = at_time(room, now);
                if (current != next) {
                    if (next && !movie_enter(next->file, next->first, next->start,
                                             next->stop, next->still, now))
                        fail(2);
                    if (!next)
                        movie_cancel();
                    current = next;
                }
            }
        }
        if (current && !movie_service(fields - origin))
            fail(3);
    }
}

#endif
