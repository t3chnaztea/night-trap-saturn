#include "hud.h"
#include "disc.h"
#include "sga.h"
#include "ui_assets.h"
#include <string.h>

enum { WIDTH=320, HEIGHT=224, TEX=0x10000, MAP_W=272, MAP_H=136, BLACK=0x8000 };
/* SCU DMA cannot access low work RAM. Keep immutable CPU-side art there.
 * The display buffer lives in high work RAM so the SCU can upload it. */
static uint16_t *const atlas=(uint16_t *)LWRAM(0);
static uint16_t *const floorplan=(uint16_t *)LWRAM(0x24000);
static uint16_t *const panel=(uint16_t *)LWRAM(0x38000);
static uint16_t pixels[HEIGHT][WIDTH] __aligned(16);
static vdp1_cmdt_t commands[4] __aligned(32);
static hud_state_t previous;
static uint16_t previous_buttons;
static bool painted;

uint16_t hud_input(const smpc_peripheral_digital_t *pad)
{
    uint16_t held=pad->connected?pad->pressed.raw:0;
    uint16_t edges=held&~previous_buttons;
    previous_buttons=held;
    return edges;
}

/* These four RE-1 tables index the highlighted camera by room number. */
unsigned hud_room_step(unsigned room,int dx,int dy)
{
    if (room<2 || room>9) return 5;
    if (dx) room=ui_assets_word((dx>0?0x7f38:0x7f4e)+2*room);
    if (dy) room=ui_assets_word((dy>0?0x7f64:0x7f7a)+2*room);
    return room;
}

bool hud_load_map(void)
{
    static uint8_t data[20480] __aligned(4);
    const disc_file_t *file=disc_find("FLORPLAN.BIN");
    if (!file || file->bytes!=sizeof data ||
        cd_block_sectors_read(file->fad,data,sizeof data) || data[0]!=0xc1)
        return false;
    unsigned length=(unsigned)data[2]*256+data[3];
    if (length>sizeof data-4 ||
        !ui_assets_load_panel(atlas,WIDTH) ||
        !ui_assets_decode_map(floorplan,data+4,length)) return false;
    for (unsigned i=0;i<WIDTH*HEIGHT;++i) panel[i]=atlas[i]?atlas[i]:BLACK;
    ui_assets_draw_layout(panel,WIDTH,atlas,0);
    return true;
}

void hud_init(void)
{
    vdp1_env_t env;
    vdp1_env_default_init(&env);
    env.erase_color.raw=0;
    vdp1_env_set(&env);
    vdp2_sprite_priority_set(0,7);
    vdp1_sync_interval_set(-1);
    vdp2_sync(); vdp2_sync_wait();
    vdp1_cmdt_system_clip_coord_set(commands);
    vdp1_cmdt_vtx_system_clip_coord_set(commands,INT16_VEC2(319,223));
    vdp1_cmdt_local_coord_set(commands+1);
    vdp1_cmdt_vtx_local_coord_set(commands+1,INT16_VEC2(0,0));
    vdp1_cmdt_normal_sprite_set(commands+2);
    /* Zero writes a transparent framebuffer pixel, clearing the previous
     * sprite at that point even when manual framebuffer swaps are active. */
    vdp1_cmdt_draw_mode_t mode={.color_mode=VDP1_CMDT_CM_RGB_32768,
        .trans_pixel_disable=true,.end_code_disable=true};
    vdp1_cmdt_draw_mode_set(commands+2,mode);
    vdp1_cmdt_char_base_set(commands+2,VDP1_VRAM(TEX));
    vdp1_cmdt_char_size_set(commands+2,WIDTH,HEIGHT);
    vdp1_cmdt_end_set(commands+3);
    painted=false;
    previous_buttons=0;
}

static void tile(int x,int y,unsigned word)
{
    ui_assets_draw_tile(&pixels[0][0],WIDTH,x,y,atlas,word);
}

static unsigned pointer_at(unsigned offset)
{
    return (((unsigned)ui_assets_word(offset)<<16)|ui_assets_word(offset+2))-0xff0800;
}

/* Each word is a tile number. A zero ends a row, a second zero ends the
 * sprite, and a negative word leaves that cell transparent. */
static void sprite(unsigned offset,int x,int y)
{
    while (ui_assets_word(offset)) {
        int left=x;
        unsigned id;
        while ((id=ui_assets_word(offset))!=0) {
            if (!(id&0x8000)) tile(left,y,id);
            left+=8;
            offset+=2;
        }
        y+=8;
        offset+=2;
    }
}

static void marker(unsigned room,unsigned position,unsigned recipe,int dx,int dy)
{
    unsigned at=position+(room-2)*4;
    sprite(recipe,(int)ui_assets_word(at)-4+dx,219-(int)ui_assets_word(at+2)+dy);
}

static void text(int x,int y,const char *msg)
{
    for (;*msg;++msg,x+=8) tile(x,y,(unsigned)*msg);
}

static void clock_digits(unsigned seconds)
{
    unsigned minutes=seconds/60;
    seconds%=60;
    if (minutes>=10) tile(264,160,207+minutes/10%10);
    tile(272,160,207+minutes%10);
    /* The colon belongs to the base panel. */
    tile(288,160,207+seconds/10);
    tile(296,160,207+seconds%10);
}

static void score(unsigned value,int y)
{
    if (value>=100) tile(232,y,240+value/100);
    if (value>=10) tile(240,y,240+value/10%10);
    tile(248,y,240+value%10);
}

static unsigned meter_position, meter_field, meter_random=0x4af3;
static unsigned animate_meter(const hud_state_t *s)
{
    unsigned field=s->tick/4;
    unsigned band=s->meter==4?8:s->meter==2?4:s->meter?1:0;
    unsigned low=ui_assets_word(0x7848+2*band);
    unsigned high=ui_assets_word(0x784a+2*band);
    if (!painted || s->room!=previous.room || field<meter_field) {
        meter_position=low;
        meter_field=field;
    }
    if (field!=meter_field) {
        unsigned delta=(meter_position>low?meter_position-low:low-meter_position)/2;
        if (!delta) delta=1;
        meter_random=(meter_random>>1)^((meter_random&1)?0xb400:0);
        if (meter_position<low || (meter_position<high && (meter_random&1))) {
            if (meter_position<47) meter_position+=delta;
        } else if (meter_position) meter_position-=delta;
        meter_field=field;
    }
    return meter_position;
}

static void instruments(const hud_state_t *s,unsigned level)
{
    static const uint8_t color_id[]={1,4,2,0,5,3};
    unsigned code=s->code_blank?0x78c2:s->denied?0x786c:
        pointer_at(0x78d2+4*color_id[s->code]);
    for (unsigned i=0;i<5;++i)
        tile(216+8*i,160,ui_assets_word(code+2*i));
    clock_digits(s->tick/60);
    score(s->possible,192);
    score(s->caught,200);
    for (unsigned i=0;i<7;++i)
        tile(200+8*i,176,ui_assets_byte(0x7800+(level&~7u)+i));
    unsigned shades=level<24?0x7830:level<40?0x7838:0x7840;
    tile(208+(level&~7u),176,ui_assets_byte(shades+(level&7)));
    /* Forced cuts disable the original sprite pass before the modal appears. */
    if (s->mode==HUD_OVERRIDE || s->mode==HUD_TEAM) return;
    /* The names, thumbnail cursor and both map outlines are original sprites. */
    unsigned label_room=(s->mode==HUD_PAUSE || s->mode==HUD_MAP)?10:s->room;
    marker(s->room,0x7ef8,pointer_at(0x7aa0+4*(s->room-2)),0,0);
    marker(s->room,0x7ed8,0x7a74,-2,-2);
    marker(s->cursor,0x7eb8,0x7a6c,0,0);
    sprite(pointer_at(0x7994+4*(label_room-2)),136,199);
}

/* RE-1 generates sixteen 8x8 noise patterns and repeats them through
 * the camera window in the same tile order as layout zero. The source
 * updates the patterns every other video field ($3E0C, $64C0, $6516). */
static void snow(void)
{
    static struct { uint32_t a,b,carry; } lanes[64];
    static uint16_t mask_hi=0xb6b7,mask_lo=0x76ee;
    static bool seeded;
    static uint16_t patch[32][32];
    if (!seeded) {
        unsigned seed=0x4af3;
        for (unsigned i=0;i<64;++i) {
            uint32_t words[2]={0};
            for (unsigned j=0;j<4;++j) {
                seed=(seed>>1)^((seed&1)?0xb400:0);
                words[j/2]=words[j/2]<<16|seed;
            }
            lanes[i].a=words[0]; lanes[i].b=words[1];
        }
        seeded=true;
    }
    for (unsigned i=0;i<64;++i) {
        uint64_t sum=(uint64_t)lanes[i].a+lanes[i].b+lanes[i].carry;
        lanes[i].b=(uint32_t)sum;
        sum=(uint64_t)lanes[i].a+lanes[i].b+(sum>>32);
        lanes[i].a=(uint32_t)sum;
        lanes[i].carry=sum>>32;
        for (unsigned j=0;j<2;++j) {
            uint32_t bits=j?lanes[i].b:lanes[i].a;
            if (bits>>31) {
                mask_hi=(mask_hi>>1)|(mask_hi<<15);
                mask_lo=(mask_lo>>1)|(mask_lo<<15);
            }
            bits&=(uint32_t)mask_hi<<16|mask_lo;
            unsigned row=i*2+j,id=row/8;
            unsigned x=((id&1)+((id>>1)&2))*8;
            unsigned y=(((id>>1)&1)+((id>>2)&2))*8+(row&7);
            for (unsigned k=0;k<8;++k)
                patch[y][x+k]=(bits&(1u<<(28-k*4)))?0xe739:BLACK;
        }
    }
    for (unsigned y=0;y<MAP_H;++y) {
        uint16_t *dst=&pixels[8+y][24];
        for (unsigned x=0;x<256;x+=32)
            memcpy(dst+x,patch[y%32],sizeof patch[0]);
        memcpy(dst+256,patch[y%32],16*sizeof(uint16_t));
    }
}

static bool monitor(hud_mode_t mode)
{
    return mode==HUD_PLAY || mode==HUD_PAUSE || mode==HUD_MAP ||
        mode==HUD_OVERRIDE || mode==HUD_TEAM;
}

void hud_draw(const hud_state_t *s)
{
    bool active=monitor(s->mode);
    unsigned level=active?animate_meter(s):0;
    static unsigned last_level;
    bool new_screen=!painted || s->mode!=previous.mode;
    if (!new_screen && (!active || (s->tick/60==previous.tick/60 &&
        s->room==previous.room && s->cursor==previous.cursor &&
        s->possible==previous.possible && s->caught==previous.caught &&
        level==last_level && s->snow==previous.snow && s->code==previous.code &&
        s->denied==previous.denied && s->code_blank==previous.code_blank))) return;
    if (vdp1_sync_busy()) return;
    unsigned first=0;
    if (active) {
        if (!new_screen && s->mode==HUD_PLAY && !s->snow && !previous.snow) first=144;
        memcpy(pixels[first],panel+first*WIDTH,(HEIGHT-first)*WIDTH*2);
        if (s->snow) snow();
        else if (s->mode==HUD_PAUSE || s->mode==HUD_MAP) {
            for (unsigned y=0;y<MAP_H;++y) memcpy(&pixels[8+y][24],floorplan+y*MAP_W,MAP_W*2);
            marker(s->cursor,0x7f18,pointer_at(0x7b86+4*(s->cursor-2)),0,0);
        }
        instruments(s,level);
        if (s->mode==HUD_OVERRIDE || s->mode==HUD_TEAM)
            ui_assets_draw_layout(&pixels[0][0],WIDTH,atlas,s->mode==HUD_TEAM?6:5);
    } else {
        memset(pixels,0,sizeof pixels);
        unsigned layout=0;
        switch (s->mode) {
        case HUD_REMOVE: case HUD_REMOVE_UNSAVED: layout=9;break;
        case HUD_SWAP: case HUD_SWAP_UNSAVED: layout=8;break;
        case HUD_NEED_SAVE: layout=10;break;
        case HUD_LOST: case HUD_DISCONNECT: layout=3;break;
        default: break;
        }
        if (layout) ui_assets_draw_layout(&pixels[0][0],WIDTH,atlas,layout);
        if (s->mode==HUD_SWAP_UNSAVED || s->mode==HUD_REMOVE_UNSAVED)
            text(112,144,"SAVE FAILED");
        if (s->mode==HUD_TITLE || s->mode==HUD_WON)
            text(116,192,"PRESS START");
    }
    previous=*s;
    painted=true;
    last_level=level;
    scu_dma_transfer(0,(void *)VDP1_VRAM(TEX+first*WIDTH*2),pixels[first],(HEIGHT-first)*WIDTH*2);
    scu_dma_transfer_wait(0);
    vdp1_sync_cmdt_put(commands,4,0);
    vdp1_sync_render();
    while (!vdp1_transfer_status_get().cef) {}
    vdp1_sync();
}
