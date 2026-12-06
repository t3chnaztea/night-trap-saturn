/* Fixture for game-state transitions. Input, BIOS and scanout have their
 * own emulator gates. This program never loads or runs a generated image. */
#include "../src/gameplay.c"
#include <assert.h>
#include <stdio.h>

static unsigned source_disc, chosen, accepted, sound_effect;
static disc_file_t file;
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
void movie_cancel(void) {}
void movie_effect(unsigned n) { sound_effect=n; }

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

int main(void)
{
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
    assert(game.results[0]==1);
    advance_clock(788,0);
    assert(game.caught==2 && game.possible==2 && game.tick==788);
    reset_game(); game.room=2; sound_effect=255;
    advance_clock(10,PERIPHERAL_DIGITAL_B);
    assert(sound_effect==EFFECT_MISS && !game.results[0]);
    for (unsigned tick=12; tick<=31644; tick+=4) advance_clock(tick,0);
    assert(game.loss_reason==1 && game.loss_tick==31644);
    puts("PASS: host game rules rejected wrong codes and early trap input and enforced the first score cutoff");
}
