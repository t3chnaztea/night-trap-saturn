#include "gameplay.h"
#include "backup.h"
#include "hud.h"
#include "movie.h"
#include "sound.h"
#include <string.h>
#include <yaul.h>

enum { MAX_TRAPS = 128, MAX_SEGMENTS = 320, MAX_EVENTS = 512,
       DISC_BREAK = 48360, END_GAME = 93600, SAVE_SCHEMA = 1 };
enum { NORMAL, MANDATORY, DETRIMENTAL, OPTIONAL, CONDITIONAL };
enum { TITLE, PLAY, PAUSE, SWAP, LOSS_FILM, LOST, WIN_FILM, WON, ATTRACT_END, OUTRO_WAIT };
enum { GREEN, RED, YELLOW, PURPLE, ORANGE, BLUE };
typedef struct {
    uint32_t open, close, cut, end, failure;
    uint8_t room, branch, count, kind;
} trap_t;
typedef struct {uint32_t tick; uint8_t kind, a, b, c;} event_t;
typedef struct {game_scene_t scene; uint8_t branch;} segment_t;
static trap_t traps[MAX_TRAPS];
static segment_t segments[MAX_SEGMENTS];
static event_t events[MAX_EVENTS];
static uint8_t table[16 + MAX_TRAPS * 24 + MAX_SEGMENTS * 24 + MAX_EVENTS * 8] __aligned(4);
static unsigned num_traps, num_segments, num_events, disc, disc_start, disc_stop;

typedef struct {
    uint32_t tick, random, inhibit, loss_tick;
    uint16_t next_event;
    uint8_t room, selected, required, code[2], last_code, caught, possible;
    uint8_t branches[10], targets[4], locked[10], sheila_branch, final_branch;
    uint8_t forced_room, final_taken, loss_reason, suppress, aux_locked[10];
    uint8_t results[MAX_TRAPS]; /* 0 open, 1 armed, 2 caught, 3 missed, 4 ineligible */
} game_save_t;
_Static_assert(sizeof(game_save_t) <= BACKUP_MAX_BYTES, "checkpoint capacity");
static game_save_t game;
static unsigned mode, paused, film_end, outro_start;
static bool disconnect, painted_outro;
static volatile unsigned epoch;
static bool save_failed, base_ready, need_save, requested_insert;
static unsigned cursor, denied_until, code_until, paused_meter, tune_field;
static unsigned tune_length;
static volatile unsigned fields;
static const game_scene_t *current;
static game_scene_t title_films[3];
static bool retry_mount;
static unsigned title_index;
static const hud_color_t colors[] = {HUD_GREEN,HUD_RED,HUD_YELLOW,HUD_PURPLE,HUD_ORANGE,HUD_BLUE};
static const char *const color_names[] = {"GREEN","RED","YELLOW","PURPLE","ORANGE","BLUE"};

static unsigned be16(const uint8_t *p) {return (unsigned)p[0] << 8 | p[1];}
static uint32_t be32(const uint8_t *p) {return (uint32_t)be16(p) << 16 | be16(p + 2);}

static bool load_game(void)
{
    if (!game_room_table(&disc_start, &disc_stop))
        return false;
    const disc_file_t *f = disc_find("GAME.TBL");
    if (!f || f->bytes < 16 || f->bytes > sizeof table ||
        disc_sectors_read(f->fad, table, f->bytes) || memcmp(table, "NTG1", 4))
        return false;
    num_traps = be16(table+4); num_segments = be16(table+6); num_events = be16(table+8);
    disc = be16(table+10);
    if (num_traps > MAX_TRAPS || num_segments > MAX_SEGMENTS || num_events > MAX_EVENTS ||
        f->bytes != 16 + num_traps*24 + num_segments*24 + num_events*8 ||
        (disc != 1 && disc != 2) || be16(table+12) != BLUE)
        return false;
    const uint8_t *p = table + 16;
    for (unsigned i=0; i<num_traps; ++i, p+=24) {
        trap_t *t = &traps[i];
        *t = (trap_t){be32(p),be32(p+4),be32(p+8),be32(p+12),be32(p+16),p[20],p[21],p[22],p[23]};
        if (t->room<2 || t->room>9 || t->close<=t->open || t->end<=t->cut || t->kind>CONDITIONAL)
            return false;
    }
    for (unsigned i=0; i<num_segments; ++i, p+=24) {
        char name[13]; memcpy(name,p+12,12); name[12]=0;
        segments[i].scene=(game_scene_t){be32(p),be32(p+4),disc_find(name),be16(p+8),p[10],0};
        segments[i].branch=p[11];
        if (!segments[i].scene.file || segments[i].scene.stop<=segments[i].scene.start)
            return false;
    }
    for (unsigned i=0; i<num_events; ++i,p+=8) {
        events[i]=(event_t){be32(p),p[4],p[5],p[6],p[7]};
        if (i && events[i].tick<events[i-1].tick) return false;
    }
    return true;
}

static void reset_game(void)
{
    memset(&game,0,sizeof game);
    game.room=cursor=5; game.random=1;
    game.selected=game.required=game.last_code=BLUE;
    game.code[0]=game.code[1]=BLUE;
    memset(game.branches,1,sizeof game.branches);
    game.targets[0]=2; game.targets[1]=3; game.targets[2]=4; game.targets[3]=15;
    save_failed=need_save=false;
    denied_until=code_until=0;
    tune_length=0;
}

static const game_scene_t *segment(unsigned room, unsigned branch, unsigned now)
{
    for (unsigned i=0; i<num_segments; ++i) {
        const game_scene_t *s=&segments[i].scene;
        if (s->room==room && segments[i].branch==branch && s->start<=now && now<s->stop)
            return s;
    }
    return NULL;
}

static void stop_movie(void)
{
    movie_cancel();
    current=NULL;
}

static void fault(unsigned code)
{
    stop_movie();
    vdp_sync_vblank_in_clear();
    vdp2_scrn_display_set(VDP2_SCRN_DISPTP_NONE);
    vdp2_scrn_back_color_set(VDP2_VRAM_ADDR(3,0x1fffe),RGB1555(1,31,code*4,0));
    vdp2_sync(); vdp2_sync_wait();
    for (;;) {}
}

static void display_scene(const game_scene_t *s,unsigned now)
{
    if (s==current) return;
    if (s) {
        bool ok=s->room==1 ? movie_enter_linear(s->file,s->first,s->start,s->stop)
                           : movie_enter(s->file,s->first,s->start,s->stop,s->still,now);
        if (!ok) fault(2);
        if (s->still) movie_ambience(s->room);
    } else stop_movie();
    current=s;
}

static void field(void *unused)
{
    (void)unused; ++fields;
    movie_vblank(fields-epoch);
}
static void poll(void *unused)
{
    (void)unused;
    if (!backup_busy()) smpc_peripheral_intback_issue();
}

static unsigned bcd(unsigned n) {return (n/10)*16+n%10;}

static void schedule_loss(unsigned tick,unsigned reason)
{
    if (tick && (!game.loss_tick || tick<game.loss_tick)) {
        game.loss_tick=tick;
        game.loss_reason=reason;
    }
}

static bool captured_at(unsigned tick)
{
    for (unsigned i=0; i<num_traps; ++i)
        if (traps[i].cut==tick && game.results[i]==2) return true;
    return false;
}

static unsigned target(const trap_t *t)
{
    unsigned current_branch=game.branches[t->room];
    return current_branch>=1 && current_branch<=4 ? game.targets[current_branch-1] : 15;
}

static bool available(const trap_t *t)
{
    if (game.locked[t->room] || game.aux_locked[t->room]) return false;
    return target(t)==t->branch;
}

static unsigned meter(unsigned now)
{
    if (game.locked[game.room] || game.aux_locked[game.room] || game.forced_room) return 0;
    unsigned meter=1;
    for (unsigned i=0; i<num_traps; ++i) {
        const trap_t *t=&traps[i];
        if (game.results[i] || t->room!=game.room || !available(t) || now>=t->close)
            continue;
        unsigned lead=t->open>now?t->open-now:0;
        unsigned warning=t->cut>=90456?128:96;
        unsigned level=lead==0?4:lead<=warning?2:1;
        if (level>meter) meter=level;
    }
    return meter;
}

static void activate(unsigned now)
{
    if (now<game.inhibit || game.forced_room) return;
    if (game.selected!=game.required) {
        denied_until=now+128;
        movie_effect(EFFECT_DENIED);
        return;
    }
    unsigned choice=MAX_TRAPS;
    for (unsigned i=0; i<num_traps; ++i) {
        const trap_t *t=&traps[i];
        if (t->room!=game.room || game.results[i] || now<t->open || now>=t->close || !available(t))
            continue;
        if (t->kind==CONDITIONAL && choice!=MAX_TRAPS) continue;
        choice=i;
        if (t->kind!=CONDITIONAL) break;
    }
    if (choice!=MAX_TRAPS) {
        game.results[choice]=1;
        game.inhibit=now+80;
    } else {
        game.inhibit=now+64;
        movie_effect(EFFECT_DENIED);
    }
}

static void resolve_traps(unsigned now)
{
    for (unsigned i=0; i<num_traps; ++i) {
        const trap_t *t=&traps[i];
        if (game.results[i]>=2 || now<t->cut) continue;
        bool taken=game.results[i]==1;
        if (!taken && !available(t)) {game.results[i]=4;continue;}
        game.results[i]=taken?2:3;
        /* The script can exempt the first or second eligible exposure from
         * the possible count, including a second chance at an escaped Auger. */
        if (!game.suppress || --game.suppress!=0) {
            game.possible+=t->count;
            if (!taken && t->count && current!=&title_films[2] &&
                now>=game.inhibit && now>=code_until && now>=denied_until)
                movie_effect(EFFECT_MISS);
        }
        if (taken) {
            game.branches[t->room]=t->branch;
            if (t->cut==90664) game.final_taken=t->branch;
            if (t->kind!=DETRIMENTAL) game.caught+=t->count;
        }
    }
}

static void clock_event(const event_t *e)
{
    switch (e->kind) {
    case 1:
        if (e->a<2 && e->b && e->b<=6) {
            game.random=1664525u*game.random+1013904223u;
            unsigned c=(game.random>>16)%e->b;
            while (c==game.required || (e->a==1 && c==game.code[0])) c=(c+1)%e->b;
            game.code[e->a]=game.last_code=(uint8_t)c;
        }
        break;
    case 2:
        if (e->a<2) {
            game.required=game.code[e->a];
            if (!e->a) game.code[0]=255;
        }
        break;
    case 3: {
        unsigned possible=bcd(game.possible);
        unsigned threshold=e->a==1?possible>>2:e->a==2?possible>>1:(possible>>1)+(possible>>2);
        if ((e->a!=3 || captured_at(71836)) && bcd(game.caught)<threshold) schedule_loss(e->tick,e->a==1?1:e->a==2?3:6);
        break;
    }
    case 4:
        game.targets[0]=e->a>>4; game.targets[1]=e->a&15;
        game.targets[2]=e->b>>4; game.targets[3]=e->b&15;
        break;
    case 5:
        if (e->a<10) game.branches[e->a]=e->b;
        break;
    case 6: case 7:
        if (e->a<10) game.locked[e->a]=e->kind==6;
        break;
    case 9:
        if (e->a<2 && game.code[e->a]<6 && e->b>=2 && e->b<=5 && e->c==game.room) {
            char name[13];
            name[0]='0'+e->b; strcpy(name+1,color_names[game.code[e->a]]); strcat(name,".SGA");
            const disc_file_t *f=disc_find(name);
            if (!f) fault(3);
            stop_movie();
            if (!movie_voice(f)) fault(3);
        }
        break;
    case 10:
        game.suppress=e->a;
        if (e->b && e->b<10 && e->c<10 && game.branches[e->b]==2) {
            game.suppress=0;
            game.locked[e->c]=1;
        }
        break;
    case 11:
        if (e->a<10) game.aux_locked[e->a]=e->b;
        break;
    case 12:
        if (e->a<10 && e->c<10 && game.branches[e->a]==e->b)
            game.locked[e->c]=1;
        break;
    }
}

/* Branch state persists while any movie lane for the room is live. */
static void reset_idle_rooms(unsigned now)
{
    unsigned live=0;
    for (unsigned i=0; i<num_segments; ++i) {
        const game_scene_t *s=&segments[i].scene;
        if (s->start<=now && now<s->stop) live|=1u<<s->room;
    }
    for (unsigned r=2; r<=9; ++r)
        if (!(live&(1u<<r))) game.branches[r]=1;
}

static bool crossing(unsigned before,unsigned now,unsigned at)
{
    return before<at && at<=now;
}

/* The original script samples room branch state before deciding when to
 * take over the cameras. These controls are independent of the HUD room. */
static void story_controls(unsigned before,unsigned now)
{
    if (crossing(before,now,45916) && game.branches[9]==1) {
        schedule_loss(47392,2);
        game.forced_room=9;
    }
    if (crossing(before,now,62100) && game.branches[8]==1) {
        schedule_loss(64228,4);
        game.forced_room=8;
    }
    if (crossing(before,now,63632) && game.loss_reason==4) {
        game.forced_room=7;
        game.branches[7]=3;
    }
    if (crossing(before,now,67320) && game.branches[4]==1) schedule_loss(84480,8);
    if (crossing(before,now,69000) && game.branches[2]!=3)
        schedule_loss(69876,game.branches[2]==2?5:14);
    if (crossing(before,now,72060) && game.branches[6]==1) schedule_loss(76740,7);
    if (crossing(before,now,72990) && game.loss_reason!=7) game.locked[2]=game.locked[3]=1;
    if (game.loss_reason==7) {
        if (crossing(before,now,73028)) game.branches[2]=2;
        if (crossing(before,now,73878)) game.forced_room=2;
        if (crossing(before,now,74272)) game.forced_room=3;
    }
    if (game.loss_reason==8) {
        if (crossing(before,now,81900)) game.branches[4]=2;
        if (crossing(before,now,84060)) game.forced_room=4;
    }
    if (crossing(before,now,88560)) {
        game.sheila_branch=game.branches[8];
        if (game.sheila_branch==2) game.locked[8]=1;
    }
    if (crossing(before,now,88862)) game.branches[9]=game.sheila_branch;
    if (crossing(before,now,89760)) {
        unsigned branch=game.branches[9];
        if (branch==1 || branch==2) game.final_branch=3;
        else if (branch==3) game.final_branch=7;
        else {
            bool adverse=captured_at(55868) || captured_at(75828) || captured_at(84876);
            game.final_branch=(game.caught>=game.possible && !adverse)?4:6;
        }
    }
    if (crossing(before,now,89974)) game.branches[7]=1;
    if (crossing(before,now,90480)) game.targets[0]=game.targets[1]=game.final_branch;
    if (crossing(before,now,91200) && game.final_taken!=4 && game.final_taken!=6)
        game.forced_room=7;
    if (crossing(before,now,91980) && !game.final_taken) schedule_loss(91980,9);
    if (crossing(before,now,92760) && (game.final_taken==3 || game.final_taken==7))
        schedule_loss(92760,game.final_taken==3?10:11);
    if (game.forced_room) game.room=game.forced_room;
}

static void advance_clock(unsigned now, uint16_t keys)
{
    unsigned before=game.tick;
    while (game.next_event<num_events && events[game.next_event].tick<=now)
        clock_event(&events[game.next_event++]);
    reset_idle_rooms(now);
    story_controls(before,now);
    /* A successful edge chooses a branch during the red window. The
     * movie starts when its lane reaches the cut on the master clock. */
    if (keys&PERIPHERAL_DIGITAL_B) activate(now);
    resolve_traps(now);
    game.tick=now;
}

static void enter_title(bool retry)
{
    stop_movie();
    movie_stop_effects();
    reset_game();
    mode=TITLE;
    retry_mount=retry;
    title_index=0;
    if (!retry && disc==1) {
        const disc_file_t *logo=disc_find("DPWORLDD.SGA");
        const disc_file_t *titles=disc_find("59392800.SGA");
        const game_scene_t *briefing=segment(1,1,0);
        if (!logo || !titles || !briefing) fault(1);
        title_films[0]=(game_scene_t){0,(logo->bytes/10240)*4,logo,0,1,0};
        title_films[1]=(game_scene_t){0,(titles->bytes/10240)*4,titles,0,1,0};
        title_films[2]=*briefing;
    }
    epoch=fields;
    movie_prompt(false);
}

/* Every ending dispatch reaches the same four credit reels. An early
 * control-room loss displays the disconnect panel during the shutdown.
 * The forced Tony/Cindy and hallway routes omit that panel. */
static void outro(bool show_disconnect)
{
    stop_movie();
    disconnect=show_disconnect;
    painted_outro=false;
    if (show_disconnect) movie_prompt(false);
    outro_start=fields;
    mode=OUTRO_WAIT;
}

static void open_loss(unsigned now)
{
    if (game.loss_reason>=7 && game.loss_reason<=11) {
        outro(false);
        return;
    }
    stop_movie();
    /* Native score and mandatory checks precede their control films by
     * eight fields. Other failures use a room branch already on screen. */
    for (unsigned i=0; i<num_segments; ++i) {
        const game_scene_t *s=&segments[i].scene;
        if (s->room!=1 || s->start<game.loss_tick || s->start>game.loss_tick+8) continue;
        mode=LOSS_FILM;
        static const unsigned end_by_reason[]={0,32648,48336,50100,64800,70800,73632};
        film_end=game.loss_reason==14?70800:
            game.loss_reason<sizeof end_by_reason/sizeof end_by_reason[0]?end_by_reason[game.loss_reason]:s->stop;
        display_scene(s,now);
        return;
    }
    fault(2);
}

static void hud_update(unsigned now)
{
    hud_mode_t h=HUD_PLAY;
    switch(mode) {
    case ATTRACT_END: h=HUD_DISCONNECT;break;
    case OUTRO_WAIT: h=disconnect?HUD_DISCONNECT:HUD_FILM;break;
    case TITLE: h=need_save?HUD_NEED_SAVE:current?HUD_FILM:HUD_TITLE;break;
    case PAUSE: h=HUD_PAUSE;break;
    case SWAP:
        if (requested_insert) h=save_failed?HUD_SWAP_UNSAVED:HUD_SWAP;
        else h=save_failed?HUD_REMOVE_UNSAVED:HUD_REMOVE;
        break;
    case LOSS_FILM: case WIN_FILM: h=HUD_FILM;break;
    case LOST: h=game.loss_reason==1||game.loss_reason==3||game.loss_reason==6?HUD_DISCONNECT:HUD_LOST;break;
    case WON: h=HUD_WON;break;
    default:
        if (game.forced_room)
            h=game.loss_reason==7||game.loss_reason==8?HUD_OVERRIDE:HUD_TEAM;
        break;
    }
    unsigned elapsed=fields-tune_field;
    if (elapsed>=tune_length) tune_length=0;
    hud_state_t s={.snow=tune_length?1+elapsed/2:0,.tick=now,.room=game.room,.code=colors[game.selected],
        .cursor=cursor,.caught=game.caught,.possible=game.possible,
        .meter=mode==PAUSE?paused_meter:current && !current->still?meter(now):0,
        .denied=now<denied_until,
        .code_blank=(now<code_until || now<denied_until) && ((now/16)&1),.mode=h};
    hud_draw(&s);
}

static void start_disc(unsigned tick)
{
    mode=PLAY; epoch=fields-tick;
    tune_length=35; tune_field=fields;
    stop_movie();
}

static bool resume_checkpoint(void)
{
    game_save_t saved;
    size_t bytes=0;
    if (!base_ready || backup_load(SAVE_SCHEMA,&saved,sizeof saved,&bytes) ||
        bytes!=sizeof saved || saved.tick!=DISC_BREAK || saved.room<2 || saved.room>9 ||
        saved.selected>BLUE || saved.required>BLUE || saved.next_event>num_events)
        return false;
    game=saved;
    cursor=game.room;
    return true;
}

static bool remount(void)
{
    cd_block_status_t status;
    return !cd_block_cmd_status_get(&status) && (status.cd_status&15)<CD_STATUS_OPEN &&
           disc_mount() && load_game();
}

/* Read the head of the next capture clip for the room on screen, so a
 * trap cut on a real drive plays without a seek. */
static void prefetch_trap(unsigned now)
{
    const game_scene_t *best=NULL;
    unsigned at=~0u;
    if (!game.forced_room)
        for (unsigned i=0; i<num_traps; ++i) {
            const trap_t *t=&traps[i];
            if (t->room!=game.room || game.results[i]>1 || t->cut<=now || t->cut>=at || !available(t))
                continue;
            const game_scene_t *s=segment(t->room,t->branch,t->cut);
            if (s && !s->still) {best=s; at=t->cut;}
        }
    if (best) movie_prefetch(best->file,best->first,best->start,at,now);
    else movie_prefetch(NULL,0,0,0,now);
}

static void playing(unsigned now,uint16_t keys)
{
    if (keys&PERIPHERAL_DIGITAL_START) {
        tune_length=14; tune_field=fields;
        paused_meter=current && !current->still?meter(now):0;
        paused=now; mode=PAUSE; stop_movie(); movie_pause_voice(); return;
    }
    if (!game.forced_room) {
        cursor=hud_room_step(cursor,
            !!(keys&PERIPHERAL_DIGITAL_RIGHT)-!!(keys&PERIPHERAL_DIGITAL_LEFT),
            !!(keys&PERIPHERAL_DIGITAL_DOWN)-!!(keys&PERIPHERAL_DIGITAL_UP));
        if ((keys&PERIPHERAL_DIGITAL_A) && game.room!=cursor) {
            tune_length=35; tune_field=fields;
            movie_stop_effects();
            game.room=cursor;
        }
    } else cursor=game.room;
    if (keys&PERIPHERAL_DIGITAL_C) {
        game.selected=(game.selected+1)%6;
        code_until=now+64;
        movie_effect(EFFECT_CHANGE);
    }
    advance_clock(now, keys);
    if (game.loss_tick && now>=game.loss_tick) {
        open_loss(now);
        return;
    }
    if (now>=disc_stop && disc==1) {
        game.tick=DISC_BREAK;
        stop_movie();
        save_failed=!base_ready || backup_write(SAVE_SCHEMA,&game,sizeof game)!=0;
        mode=SWAP;
        requested_insert=false;
        movie_prompt(true);
        return;
    }
    unsigned ending=game.final_taken==6?92340:
                    game.final_taken==4?(captured_at(92312)?93240:92940):END_GAME;
    if (now>=ending) {
        outro(false);
        return;
    }
    const game_scene_t *s=segment(game.room,game.branches[game.room],now);
    if (!s) s=game_base_scene(game.room,now);
    display_scene(s,now);
    prefetch_trap(now);
}

/* RE-1 clock zero is the first briefing picture. The driveway and
 * seven other camera timelines are already live behind room one. */
static void begin_briefing(unsigned title_time)
{
    game.random=1+title_time/60;
    title_index=2;
    epoch=fields;
    display_scene(&title_films[2],0);
}

static void title_update(unsigned now,uint16_t keys)
{
    if (retry_mount || disc==2) {
        if (!(keys&PERIPHERAL_DIGITAL_START)) return;
        if (retry_mount) {
            stop_movie();
            if (!remount()) {need_save=true;return;}
            retry_mount=false;
        }
        if (disc==2 && !resume_checkpoint()) {
            retry_mount=need_save=true;
            return;
        }
        start_disc(disc_start);
        return;
    }
    if (title_index==2) {
        advance_clock(now,0);
        if (now>=8388) {
            /* The original unattended briefing dispatches the disconnect
             * sequence at 2:19.8 and then returns to its opening. */
            stop_movie();
            mode=ATTRACT_END;
            movie_prompt(false);
        } else if (keys && now>=20) start_disc(now);
        return;
    }
    if (keys&PERIPHERAL_DIGITAL_START) {
        begin_briefing(now);
        return;
    }
    if (current && movie_finished()) {
        if (title_index==1) {begin_briefing(now);return;}
        ++title_index;
        game_scene_t *film=&title_films[title_index];
        unsigned duration=film->stop-film->start;
        film->start=now;
        film->stop=now+duration;
    }
    display_scene(&title_films[title_index],now);
}

static void update(unsigned f,uint16_t keys)
{
    unsigned now=f-epoch;
    switch(mode) {
    case TITLE: title_update(now,keys);break;
    case ATTRACT_END:
        if (now>=8388+(32+96)*4) enter_title(false);
        break;
    case PLAY: playing(now,keys);break;
    case PAUSE:
        if (!game.forced_room)
            cursor=hud_room_step(cursor,
                !!(keys&PERIPHERAL_DIGITAL_RIGHT)-!!(keys&PERIPHERAL_DIGITAL_LEFT),
                !!(keys&PERIPHERAL_DIGITAL_DOWN)-!!(keys&PERIPHERAL_DIGITAL_UP));
        if (keys&(PERIPHERAL_DIGITAL_START|PERIPHERAL_DIGITAL_A)) {
            if ((keys&PERIPHERAL_DIGITAL_A) && game.room!=cursor) {
                game.room=cursor;
                movie_stop_effects();
            }
            start_disc(paused);
            movie_resume_voice();
        }
        break;
    case SWAP:
        if (keys&PERIPHERAL_DIGITAL_START) {
            /* SAROO can already have the next image mounted. A CD-R user
             * can press Start before opening the tray and again after. */
            if (remount() && disc==2 && disc_start==DISC_BREAK) start_disc(DISC_BREAK);
            else requested_insert=true;
        }
        break;
    case LOSS_FILM:
        if (now>=film_end) outro(true);
        break;
    case OUTRO_WAIT:
        /* The RE-1 shutdown scripts wait 32 updates before clearing the
         * picture and another 64 before starting the credits clock. */
        if (!disconnect && fields-outro_start>=32*4 && current==NULL && !painted_outro) {
            movie_prompt(false);
            painted_outro=true;
        }
        if (fields-outro_start>=(32+64)*4) {
            mode=WIN_FILM;
            epoch=fields-END_GAME;
            const game_scene_t *first=segment(1,0,END_GAME);
            if (!first) fault(2);
            display_scene(first,END_GAME);
        }
        break;
    case WIN_FILM: {
        const game_scene_t *s=segment(1,0,now);
        if (s) display_scene(s,now);
        else {stop_movie();mode=WON;}
        break;
    }
    case LOST: case WON:
        if (keys&PERIPHERAL_DIGITAL_START) enter_title(true);
        break;
    }
    hud_update(mode==TITLE?now:mode==PAUSE?paused:game.tick);
}

int gameplay_run(void)
{
    movie_init();sound_init();hud_init();
    if (!disc_mount() || !load_game() || !hud_load_map() || !movie_load_effects()) fault(1);
    base_ready=backup_init()==0;
    smpc_peripheral_init();
    vdp_sync_vblank_in_set(field,NULL);
    vdp_sync_vblank_out_set(poll,NULL);
    enter_title(false);
    unsigned previous=~0u;
    for (;;) {
        unsigned f=fields;
        if (f!=previous) {
            previous=f;
            smpc_peripheral_process();
            smpc_peripheral_digital_t pad;
            smpc_peripheral_digital_port(1,&pad);
            update(f,hud_input(&pad));
        }
        if (current && !movie_service(fields-epoch)) fault(4);
    }
}
