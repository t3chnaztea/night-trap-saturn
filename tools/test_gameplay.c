/* Fixture for game-state transitions. Input, BIOS and scanout have their
 * own emulator gates. This program never loads or runs a generated image. */
#include "../src/gameplay.c"
#include <assert.h>
#include <stdio.h>

static unsigned source_disc, chosen, accepted, sound_effect;
static disc_file_t file;
static hud_state_t screen;
static game_save_t checkpoint;
static bool has_checkpoint;
static unsigned backup_calls;
static uint8_t directions[4 * 11 * 2];

unsigned hud_room_step(unsigned room, int dx, int dy)
{
    assert(room >= 2 && room <= 9);
    if (dx) room=be16(directions+2*(room+(dx>0?0:11)));
    if (dy) room=be16(directions+2*(room+(dy>0?22:33)));
    return room;
}
static uint8_t bytes[65536];
static void set_disc(unsigned n)
{
    char name[16];
    snprintf(name,sizeof name,"disc%u.tbl",n);
    FILE *fp=fopen(name,"rb");
    assert(fp);
    file.bytes=fread(bytes,1,sizeof bytes,fp);
    assert(!ferror(fp) && !fclose(fp));
    source_disc=n;
    assert(load_game());
}
bool game_room_table(unsigned *first,unsigned *stop)
{
    *first=source_disc==1?0:48360;
    *stop=source_disc==1?48360:93600;
    return true;
}
const disc_file_t *disc_find(const char *name) { (void)name; return &file; }
int cd_block_sectors_read(unsigned fad,void *dst,unsigned n)
{
    (void)fad;
    memcpy(dst,bytes,n);
    return 0;
}
bool movie_voice(const disc_file_t *f) { return f==&file; }
void hud_draw(const hud_state_t *s) {screen=*s;}
void movie_resume_voice(void) {}
bool movie_finished(void) {return false;}
int cd_block_cmd_status_get(cd_block_status_t *status) {status->cd_status=0;return 0;}
bool disc_mount(void) {return true;}
void movie_cancel(void) {}
void movie_pause_voice(void) {}
void movie_stop_effects(void) {}
void movie_prompt(bool swap) { (void)swap; }
void movie_ambience(unsigned room) { (void)room; }
bool movie_enter_linear(const disc_file_t *f,unsigned first,unsigned start,unsigned stop)
{
    (void)first; (void)start; (void)stop;
    return f==&file;
}
bool movie_enter(const disc_file_t *f,unsigned first,unsigned start,unsigned stop,bool still,unsigned now)
{
    (void)still; (void)now;
    return movie_enter_linear(f,first,start,stop);
}
const game_scene_t *game_base_scene(unsigned room,unsigned tick)
{
    (void)room; (void)tick;
    return NULL;
}
int backup_write(uint16_t schema,const void *data,size_t size)
{
    assert(schema==SAVE_SCHEMA && size==sizeof checkpoint);
    memcpy(&checkpoint,data,size);
    has_checkpoint=true;
    ++backup_calls;
    return 0;
}
int backup_load(uint16_t schema,void *dst,size_t cap,size_t *size)
{
    assert(schema==SAVE_SCHEMA && cap==sizeof checkpoint);
    if (!has_checkpoint) return 1;
    memcpy(dst,&checkpoint,sizeof checkpoint);
    *size=sizeof checkpoint;
    return 0;
}
void movie_effect(unsigned n) { sound_effect=n; }

static void step(unsigned field,uint16_t keys)
{
    fields=field;
    update(field,keys);
}

static void run(unsigned skip,unsigned extra,unsigned stop)
{
    set_disc(1);
    reset_game();
    chosen=accepted=0;
    for (unsigned now=0;now<=stop;now+=4) {
        if (now==48360) set_disc(2);
        unsigned keys=0, choice=MAX_TRAPS;
        for (unsigned i=0;i<num_traps;++i) {
            const trap_t *t=&traps[i];
            if (now+20!=t->cut || t->cut==skip) continue;
            bool aim=t->kind!=CONDITIONAL && t->kind!=DETRIMENTAL;
            if (extra==t->cut) aim=true;
            if (t->cut==90664) aim=t->branch==game.final_branch;
            if (aim) {
                keys=PERIPHERAL_DIGITAL_B;
                game.room=t->room;
                choice=i;
                ++chosen;
                break;
            }
        }
        game.selected=game.required;
        if (keys && choice!=MAX_TRAPS && available(&traps[choice]) && !game.forced_room)
            assert(meter(now)==4);
        advance_clock(now,keys);
        if (choice!=MAX_TRAPS && game.results[choice]==1) ++accepted;
    }
}

static void test_shutdown(unsigned skip,unsigned loss,unsigned reason,bool control_film)
{
    run(skip,0,loss);
    assert(game.loss_tick==loss && game.loss_reason==reason);
    fields=loss;
    epoch=0;
    mode=PLAY;
    current=NULL;
    step(loss,0);
    if (control_film) {
        assert(mode==LOSS_FILM && current && current->room==1);
        step(film_end-1,0);
        assert(mode==LOSS_FILM);
        step(film_end,0);
    }
    assert(mode==OUTRO_WAIT && disconnect==control_film);
    assert(screen.mode==(control_film?HUD_DISCONNECT:HUD_FILM));
    unsigned start=fields+384;
    step(start-1,0);assert(mode==OUTRO_WAIT);
    step(start,0);assert(mode==WIN_FILM);
    unsigned stamp=END_GAME;
    for (unsigned reel=0;reel<4;++reel) {
        step(start+stamp-END_GAME,0);
        assert(current && current->room==1 && current->start==stamp);
        assert(screen.mode==HUD_FILM && current->stop>stamp);
        stamp=current->stop;
    }
    assert(stamp==108948);
    step(start+stamp-END_GAME,0);
    assert(mode==WON && screen.mode==HUD_WON);
}

static void test_disc_change(bool before_start)
{
    run(0,0,DISC_BREAK-4);
    assert(source_disc==1 && !game.loss_tick);
    fields=DISC_BREAK;epoch=0;mode=PLAY;current=NULL;base_ready=true;
    unsigned calls=backup_calls;
    step(DISC_BREAK,0);
    assert(mode==SWAP && screen.mode==HUD_REMOVE && backup_calls==calls+1);
    if (!before_start) {
        step(DISC_BREAK+60,PERIPHERAL_DIGITAL_START);
        assert(mode==SWAP && screen.mode==HUD_SWAP);
    }
    set_disc(2);
    step(DISC_BREAK+120,PERIPHERAL_DIGITAL_START);
    assert(mode==PLAY && fields-epoch==DISC_BREAK && backup_calls==calls+1);
    assert(!memcmp(&checkpoint,&game,sizeof game));
}

int main(void)
{
    FILE *fp=fopen("directions.bin","rb");
    assert(fp && fread(directions,1,sizeof directions,fp)==sizeof directions && !fclose(fp));
    run(0,0,93240);
    assert(chosen==79 && accepted==79 && game.caught==95 && game.possible==95 &&
           !game.loss_tick && game.final_taken==4 && captured_at(92312));
    unsigned stamp=93600;
    while (stamp<108948) {
        const game_scene_t *s=segment(1,0,stamp);
        assert(s && s->start==stamp && s->stop>stamp);
        stamp=s->stop;
    }
    assert(stamp==108948);
    puts("PASS: host game rules accepted all 79 perfect trap actions for 95 of 95 and traversed all credits films");

    run(45496,0,45916);
    assert(game.forced_room==9 && game.loss_tick==47392 && game.loss_reason==2);
    run(62032,0,63632);
    assert(game.forced_room==7 && game.branches[7]==3 && game.loss_tick==64228);
    run(66896,0,84060);
    assert(game.forced_room==4 && game.branches[4]==2 && game.loss_tick==84480);
    run(68952,0,69876);
    assert(game.loss_reason==14 && game.loss_tick==69876);
    run(68952,68844,69876);
    assert(game.loss_reason==5 && game.loss_tick==69876);
    run(71836,0,73880);
    assert(game.forced_room==2 && game.branches[2]==2 && game.loss_tick==76740);
    run(71836,0,74272);
    assert(game.forced_room==3 && game.loss_tick==76740);
    run(90664,0,91980);
    assert(game.forced_room==7 && game.loss_reason==9 && game.loss_tick==91980);
    puts("PASS: host game rules reproduced seven mandatory failure paths and their forced camera cuts");

    run(788,0,92340);
    assert(game.final_taken==6 && !game.loss_tick);
    run(89696,0,92760);
    assert(game.final_taken==3 && game.loss_reason==10);
    run(88264,89456,92760);
    assert(game.final_taken==7 && game.loss_reason==11);
    puts("PASS: host game rules distinguished perfect, imperfect and both partial hallway rescues");

    run(2604,3284,3284);
    assert(game.caught==7 && game.possible==7 && captured_at(3284) && !game.suppress);
    run(0,3284,3284);
    assert(game.caught==7 && game.possible==7 && !captured_at(3284));
    puts("PASS: host alternate trap recovered an escaped Auger without counting the same encounter twice");
    set_disc(1); reset_game();
    game.room=2; game.selected=RED; sound_effect=255;
    advance_clock(760,PERIPHERAL_DIGITAL_B);
    assert(sound_effect==EFFECT_DENIED && !game.results[0]);
    game.selected=BLUE; sound_effect=255;
    advance_clock(770,PERIPHERAL_DIGITAL_B);
    assert(game.results[0]==1 && game.inhibit==850);
    advance_clock(788,0);
    assert(game.caught==2 && game.possible==2 && game.tick==788);
    reset_game(); game.room=2; sound_effect=255;
    advance_clock(10,PERIPHERAL_DIGITAL_B);
    assert(sound_effect==EFFECT_DENIED && !game.results[0] && game.inhibit==74);
    sound_effect=255;
    advance_clock(72,PERIPHERAL_DIGITAL_B);
    assert(sound_effect==255 && game.inhibit==74);
    for (unsigned tick=76; tick<=788; tick+=4) advance_clock(tick,0);
    assert(sound_effect==EFFECT_MISS && game.caught==0 && game.possible==2);
    for (unsigned tick=792; tick<=31644; tick+=4) advance_clock(tick,0);
    assert(game.loss_reason==1 && game.loss_tick==31644);
    reset_game();
    mode=PLAY; current=NULL; sound_effect=255;
    assert(game.room==5 && cursor==5 && game.selected==BLUE);
    playing(4,PERIPHERAL_DIGITAL_RIGHT);
    assert(cursor==9 && game.room==5 && sound_effect==255);
    playing(8,PERIPHERAL_DIGITAL_A);
    assert(cursor==9 && game.room==9);
    playing(12,PERIPHERAL_DIGITAL_LEFT|PERIPHERAL_DIGITAL_A);
    assert(cursor==5 && game.room==5);
    playing(16,PERIPHERAL_DIGITAL_C);
    assert(game.selected==GREEN && game.required==BLUE && code_until==80 && sound_effect==EFFECT_CHANGE);
    playing(20,0);
    assert(game.selected==GREEN && code_until==80);
    playing(24,PERIPHERAL_DIGITAL_START);
    assert(mode==PAUSE && paused==24 && game.tick==20);
    step(28,PERIPHERAL_DIGITAL_RIGHT);
    assert(screen.mode==HUD_PAUSE && game.room==5 && cursor==9);
    step(32,PERIPHERAL_DIGITAL_A);
    assert(mode==PLAY && game.room==9 && fields-epoch==24);
    puts("PASS: host controls moved the cursor, tuned with A, cycled the code with C and paused with Start");
    puts("PASS: host game rules rejected wrong codes and early trap input and enforced the first score cutoff");

    test_shutdown(45496,47392,2,true);
    test_shutdown(71836,76740,7,false);
    test_shutdown(89696,92760,10,false);
    puts("PASS: host verified the disc-one loss film, disconnect, and all four credits on early and late loss paths");
    test_disc_change(false);
    test_disc_change(true);
    puts("PASS: host verified remove and insert prompts, one-press disc-two acceptance, and a single checkpoint write");
    set_disc(1);fields=0;enter_title(false);
    step(15,PERIPHERAL_DIGITAL_START);assert(title_index==2 && screen.mode==HUD_FILM);
    step(30,PERIPHERAL_DIGITAL_START);assert(mode==TITLE);
    for (unsigned f=35;f<820;f+=4) step(f,0);
    step(820,PERIPHERAL_DIGITAL_A);
    assert(mode==PLAY && game.room==5 && game.tick==805 && game.possible==2);
    enter_title(false);
    step(835,PERIPHERAL_DIGITAL_START);
    for (unsigned f=839;f<835+8388;f+=4) step(f,0);
    step(835+8388,0);assert(mode==ATTRACT_END && screen.mode==HUD_DISCONNECT);
    step(835+8388+512,0);assert(mode==TITLE && title_index==0);
    puts("PASS: host verified the briefing clock, missed encounter count and unattended disconnect");
}
