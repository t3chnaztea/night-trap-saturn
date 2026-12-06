#include "hud.h"
#include "disc.h"
#include "sga.h"
#include <string.h>

enum { WIDTH = 320, BAND = 24, TEXTURE = 0x10000,
       MAP_WIDTH = 272, MAP_HEIGHT = 136, MAP_TEXTURE = 0x20000, EMPTY_TEXTURE = 0x34000 };
static uint16_t pixels[2 * BAND][WIDTH] __aligned(16);
static vdp1_cmdt_t commands[6] __aligned(32);
static hud_state_t previous;
static uint16_t previous_buttons;
static bool painted;

/* Original 5x7 lettering. Draw the room grid and console instruments in two
 * 24-line RGB sprites. The largest video occupies lines 24 through 199. */
static const uint8_t font[][7] = {
    {14,17,17,31,17,17,17},{30,17,17,30,17,17,30},{14,17,16,16,16,17,14},
    {30,17,17,17,17,17,30},{31,16,16,30,16,16,31},{31,16,16,30,16,16,16},
    {14,17,16,23,17,17,15},{17,17,17,31,17,17,17},{14,4,4,4,4,4,14},
    {7,2,2,2,2,18,12},{17,18,20,24,20,18,17},{16,16,16,16,16,16,31},
    {17,27,21,21,17,17,17},{17,25,25,21,19,19,17},{14,17,17,17,17,17,14},
    {30,17,17,30,16,16,16},{14,17,17,17,21,18,13},{30,17,17,30,20,18,17},
    {15,16,16,14,1,1,30},{31,4,4,4,4,4,4},{17,17,17,17,17,17,14},
    {17,17,17,17,17,10,4},{17,17,17,21,21,21,10},{17,17,10,4,10,17,17},
    {17,17,10,4,4,4,4},{31,1,2,4,8,16,31},
    {14,17,19,21,25,17,14},{4,12,4,4,4,4,14},{14,17,1,2,4,8,31},
    {30,1,1,14,1,1,30},{2,6,10,18,31,2,2},{31,16,16,30,1,1,30},
    {14,16,16,30,17,17,14},{31,1,2,4,8,8,8},{14,17,17,14,17,17,14},
    {14,17,17,15,1,1,14},{0,4,4,0,4,4,0}
};
enum { WHITE = 0xffff, DIM = 0xc210, AQUA = 0xf7e8, PANEL = 0x9462 };
static const uint16_t colors[] = {0x8cff,0x825f,0x83ff,0x93e4,0xfd48,0xe99f};
static const char *const color_names[] = {"RED","ORANGE","YELLOW","GREEN","BLUE","PURPLE"};
static const char *const rooms[] = {"DOWN HALL", "KITCHEN", "LIVING ROOM", "DRIVEWAY",
                                    "ENTRYWAY", "UP HALL", "GUEST BEDROOM", "BATHROOM"};

static void fill(unsigned x, unsigned y, unsigned w, unsigned h, uint16_t color)
{
    for (unsigned row = y; row < y + h; ++row)
        for (unsigned col = x; col < x + w; ++col)
            pixels[row][col] = color;
}

static void label(unsigned x, unsigned y, const char *text, uint16_t color)
{
    for (; *text && x + 5 <= WIDTH; ++text, x += 6) {
        int ch = *text;
        unsigned id;
        if (ch >= 'A' && ch <= 'Z') id = ch - 'A';
        else if (ch >= '0' && ch <= '9') id = 26 + ch - '0';
        else if (ch == ':') id = 36;
        else continue;
        for (unsigned r = 0; r < 7; ++r)
            for (unsigned c = 0; c < 5; ++c)
                if (font[id][r] & (16 >> c))
                    pixels[y+r][x+c] = color;
    }
}

static void number(unsigned x, unsigned y, unsigned value)
{
    char digits[3] = {'0' + (value / 10) % 10, '0' + value % 10, 0};
    label(x, y, digits, WHITE);
}

uint16_t hud_input(const smpc_peripheral_digital_t *pad)
{
    uint16_t held = pad->connected ? pad->pressed.raw : 0;
    uint16_t edges = held & ~previous_buttons;
    previous_buttons = held;
    return edges;
}

unsigned hud_room_step(unsigned room, int dx, int dy)
{
    if (room < 2 || room > 9) return 8;
    unsigned col = (room - 2) % 4, row = (room - 2) / 4;
    if (dx) col = (col + (dx > 0 ? 1 : 3)) % 4;
    if (dy) row ^= 1;
    return 2 + row * 4 + col;
}

/* The original floor plan is a single linear C1 packet with word padding.
 * Decode into VDP1 once. The game clock and camera audio continue under it. */
bool hud_load_map(void)
{
    static uint8_t file_data[20480] __aligned(4);
    const disc_file_t *file = disc_find("FLORPLAN.BIN");
    if (!file || file->bytes != sizeof file_data ||
        cd_block_sectors_read(file->fad, file_data, sizeof file_data) ||
        file_data[0] != 0xc1)
        return false;
    unsigned length = (unsigned)file_data[2] * 256 + file_data[3];
    if (length > sizeof file_data - 4) return false;
    volatile uint16_t *blank = (volatile uint16_t *)VDP1_VRAM(EMPTY_TEXTURE);
    for (unsigned i = 0; i < MAP_WIDTH * MAP_HEIGHT; ++i)
        blank[i] = 0;
    return sga_decode_c1((uint16_t *)VDP1_VRAM(MAP_TEXTURE), MAP_WIDTH,
                         MAP_WIDTH, MAP_HEIGHT, file_data + 4, length);
}

void hud_init(void)
{
    vdp1_env_t env;
    vdp1_env_default_init(&env);
    env.erase_color.raw = 0;
    vdp1_env_set(&env);
    vdp2_sprite_priority_set(0, 7);
    vdp1_sync_interval_set(-1);
    vdp2_sync();
    vdp2_sync_wait();

    vdp1_cmdt_system_clip_coord_set(commands);
    vdp1_cmdt_vtx_system_clip_coord_set(commands, INT16_VEC2(319,223));
    vdp1_cmdt_local_coord_set(commands + 1);
    vdp1_cmdt_vtx_local_coord_set(commands + 1, INT16_VEC2(0,0));
    const vdp1_cmdt_draw_mode_t mode = {
        .color_mode = VDP1_CMDT_CM_RGB_32768, .end_code_disable = true
    };
    for (unsigned i = 0; i < 2; ++i) {
        vdp1_cmdt_t *c = commands + 2 + i;
        vdp1_cmdt_normal_sprite_set(c);
        vdp1_cmdt_draw_mode_set(c, mode);
        vdp1_cmdt_char_size_set(c, WIDTH, BAND);
        vdp1_cmdt_char_base_set(c, VDP1_VRAM(TEXTURE + i * WIDTH * BAND * 2));
        c->cmd_xa = 0;
        c->cmd_ya = i ? 224 - BAND : 0;
    }
    vdp1_cmdt_t *map = commands + 4;
    vdp1_cmdt_normal_sprite_set(map);
    vdp1_cmdt_draw_mode_t map_mode = mode;
    map_mode.trans_pixel_disable = true;
    vdp1_cmdt_draw_mode_set(map, map_mode);
    vdp1_cmdt_char_size_set(map, MAP_WIDTH, MAP_HEIGHT);
    vdp1_cmdt_char_base_set(map, VDP1_VRAM(EMPTY_TEXTURE));
    map->cmd_xa = (WIDTH - MAP_WIDTH) / 2;
    map->cmd_ya = (224 - MAP_HEIGHT) / 2;
    vdp1_cmdt_end_set(commands + 5);
    previous_buttons = 0;
    painted = false;
}

void hud_draw(const hud_state_t *s)
{
    hud_state_t state = *s;
    state.tick /= 60;
    if (painted && previous.tick == state.tick && previous.room == state.room &&
        previous.caught == state.caught && previous.possible == state.possible &&
        previous.meter == state.meter && previous.code == state.code &&
        previous.mode == state.mode)
        return;
    if (vdp1_sync_busy()) return;
    previous = state;
    painted = true;
    /* RGB black repaints the old glyphs in both VDP1 framebuffers.
     * Transparent texels leave their previous contents in manual swap mode. */
    fill(0, 0, WIDTH, 2 * BAND, 0x8000);
    for (unsigned i = 0; i < 8; ++i) {
        unsigned x = (i % 4) * 80, y = (i / 4) * 11 + 1;
        bool selected = s->room == i + 2;
        fill(x + 1, y, 78, 10, selected ? AQUA : PANEL);
        label(x + (80 - strlen(rooms[i]) * 6) / 2, y + 2, rooms[i], selected ? PANEL : WHITE);
    }
    unsigned y = BAND + 2;
    number(4,y,state.tick / 60);
    label(16,y,":",WHITE);
    number(22,y,state.tick % 60);
    label(46,y,"CODE",DIM);
    if ((unsigned)s->code < sizeof colors / sizeof colors[0]) {
        fill(74,y,7,7,colors[s->code]);
        label(85,y,color_names[s->code],WHITE);
    }
    label(135,y,"CAUGHT",DIM);
    number(175,y,s->caught);
    label(200,y,"POSSIBLE",DIM);
    number(252,y,s->possible);
    label(4,y+11,"TRAP",DIM);
    for (unsigned i = 0; i < 4; ++i)
        fill(33 + 8*i, y+11, 6, 7, i < s->meter ? (i == 3 ? colors[HUD_RED] : AQUA) : PANEL);
    const char *prompt;
    switch (s->mode) {
    case HUD_NEED_SAVE: prompt = "NO CHECKPOINT   START WITH DISC 1"; break;
    case HUD_TITLE: prompt = "START TO PLAY"; break;
    case HUD_MAP: prompt = "D PAD CAMERA   A CLOSE MAP"; break;
    case HUD_PAUSE: prompt = "PAUSED   START TO RESUME"; break;
    case HUD_SWAP_UNSAVED: prompt = "SAVE FAILED   DISC 2 THEN START"; break;
    case HUD_SWAP: prompt = "INSERT DISC 2   PRESS START"; break;
    case HUD_LOST: prompt = "GAME OVER   START TO RETRY"; break;
    case HUD_WON: prompt = "MISSION COMPLETE"; break;
    default: prompt = "A MAP   B TRAP   C CODE   START PAUSE"; break;
    }
    label(82,y+11,prompt,WHITE);
    scu_dma_transfer(0, (void *)VDP1_VRAM(TEXTURE), pixels, sizeof pixels);
    scu_dma_transfer_wait(0);
    vdp1_cmdt_char_base_set(commands + 4, VDP1_VRAM(s->mode == HUD_MAP ? MAP_TEXTURE : EMPTY_TEXTURE));
    vdp1_sync_cmdt_put(commands, 6, 0);
    vdp1_sync_render();
    while (!vdp1_transfer_status_get().cef) {}
    vdp1_sync();
}
