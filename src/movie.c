#include "movie.h"
#include "sga.h"
#include "sound.h"
#include <string.h>
#include <yaul.h>

enum { STRIDE = 512, HEIGHT = 224, SECTORS = 5, PACKET_BYTES = 10240,
       QUEUE = 4, SAMPLES = 1261 };
struct frame {
    uint8_t video[PACKET_BYTES] __aligned(4);
    unsigned size;
    uint8_t kind;
    int8_t pcm[SAMPLES];
};
static struct frame frames[QUEUE];
static const uint8_t *packet;
static uint8_t audio[1280];
static uint16_t picture[HEIGHT][STRIDE] __aligned(16), palette[256];
static unsigned source_first, timeline_start, next_read, next_decode, limit;
static bool stream_open, still, audio_primed, linear;
static volatile bool key_on;
static volatile int pending_page = -1;
static volatile unsigned visible_page, due;
#ifdef NIGHT_TRAP_GAME
static volatile unsigned audio_fields, last_picture;
#endif

/* A real 2x drive needs 300 ms or more for a seek. Low work RAM holds a
 * read-ahead ring for the clip on screen, the head of the next trap clip
 * and recent room stills, so a trap cut plays without waiting for a seek. */
enum { RING = 40, AHEAD = 16, STILLS = 8, AHEAD_START = 180, AHEAD_EARLY = 72 };
#define RING_RAM ((uint8_t *)LWRAM(0x60000))
#define AHEAD_RAM (RING_RAM + RING * PACKET_BYTES)
#define STILL_RAM (AHEAD_RAM + AHEAD * PACKET_BYTES)
static const disc_file_t *main_file;
static unsigned fetched;
static enum { DRIVE_IDLE, DRIVE_MAIN, DRIVE_AHEAD } drive;
static struct {
    const disc_file_t *file;
    unsigned first, count, at;
    enum { AHEAD_NONE, AHEAD_WAIT, AHEAD_FILL, AHEAD_READY } state;
    bool used;
} ahead;
static struct { const disc_file_t *file; unsigned packet, age; } stills[STILLS];
static unsigned still_clock;

static uint8_t *slot(unsigned index)
{
    if (ahead.used && index - ahead.first < ahead.count)
        return AHEAD_RAM + (index - ahead.first) * PACKET_BYTES;
    return RING_RAM + index % RING * PACKET_BYTES;
}

static unsigned buffered(void)
{
    unsigned base = next_read;
    if (ahead.used && base < ahead.first + ahead.count)
        base = ahead.first + ahead.count;
    return fetched - base;
}

static void return_to_main(void)
{
    if (ahead.state == AHEAD_FILL)
        ahead.state = AHEAD_READY;
    drive = main_file && fetched < limit && disc_seek(main_file, fetched * SECTORS) ? DRIVE_MAIN : DRIVE_IDLE;
}

static int still_slot(const disc_file_t *file, unsigned index)
{
    for (unsigned i = 0; i < STILLS; ++i)
        if (stills[i].file == file && stills[i].packet == index)
            return (int)i;
    return -1;
}

static void keep_still(const disc_file_t *file, unsigned index, const uint8_t *data)
{
    unsigned oldest = 0;
    for (unsigned i = 0; i < STILLS; ++i) {
        if (!stills[i].file) {
            oldest = i;
            break;
        }
        if (stills[i].age < stills[oldest].age)
            oldest = i;
    }
    memcpy(STILL_RAM + oldest * PACKET_BYTES, data, PACKET_BYTES);
    stills[oldest].file = file;
    stills[oldest].packet = index;
    stills[oldest].age = ++still_clock;
}

/* Move one packet from the CD block into RAM when it is ready. */
static int pump(void)
{
    if (drive == DRIVE_AHEAD) {
        if (ahead.count == AHEAD || ahead.first + ahead.count >= ahead.file->bytes / PACKET_BYTES) {
            return_to_main();
            return 0;
        }
        unsigned index = ahead.first + ahead.count;
        int result = disc_read_at(AHEAD_RAM + ahead.count * PACKET_BYTES, SECTORS,
                                  ahead.file->fad + index * SECTORS);
        if (result == 2)
            return disc_seek(ahead.file, index * SECTORS) ? 0 : -1;
        if (result > 0)
            ++ahead.count;
        return result;
    }
    if (drive != DRIVE_MAIN || fetched >= limit || buffered() >= RING)
        return 0;
    int result = disc_read_at(slot(fetched), SECTORS, main_file->fad + fetched * SECTORS);
    if (result == 2)
        return disc_seek(main_file, fetched * SECTORS) ? 0 : -1;
    if (result > 0) {
        if (still && still_slot(main_file, fetched) < 0)
            keep_still(main_file, fetched, slot(fetched));
        ++fetched;
    }
    return result;
}

void movie_init(void)
{
    const vdp2_scrn_bitmap_format_t format = {
        .scroll_screen = VDP2_SCRN_NBG0, .ccc = VDP2_SCRN_CCC_RGB_32768,
        .bitmap_size = VDP2_SCRN_BITMAP_SIZE_512X256,
        .bitmap_base = VDP2_VRAM_ADDR(0, 0)
    };
    volatile uint32_t *ram = (volatile uint32_t *)format.bitmap_base;
    for (unsigned i = 0; i < 512 * 1024 / 4; ++i)
        ram[i] = 0x80008000;
    vdp2_vram_cycp_t cycles = {0};
    for (unsigned b = 0; b < 4; ++b) {
        cycles.pt[b].t0 = cycles.pt[b].t1 = VDP2_VRAM_CYCP_CHPNDR_NBG0;
        cycles.pt[b].t2 = cycles.pt[b].t3 = VDP2_VRAM_CYCP_CHPNDR_NBG0;
        cycles.pt[b].t4 = cycles.pt[b].t5 = VDP2_VRAM_CYCP_CPU_RW;
        cycles.pt[b].t6 = cycles.pt[b].t7 = VDP2_VRAM_CYCP_CPU_RW;
    }
    vdp2_vram_cycp_set(&cycles);
    vdp2_scrn_bitmap_format_set(&format);
    vdp2_scrn_priority_set(VDP2_SCRN_NBG0, 6);
    vdp2_scrn_back_color_set(VDP2_VRAM_ADDR(3, 0x1fffe), RGB1555(1, 0, 0, 0));
    vdp2_scrn_display_set(VDP2_SCRN_DISP_NBG0);
    vdp2_tvmd_display_res_set(VDP2_TVMD_INTERLACE_NONE, VDP2_TVMD_HORZ_NORMAL_A,
                              VDP2_TVMD_VERT_224);
    vdp2_tvmd_display_set();
    vdp2_sync();
    vdp2_sync_wait();
}
static unsigned be16(const uint8_t *p)
{
    return (unsigned)p[0] << 8 | p[1];
}

/* The five-sector frame packets contain one video and one audio chunk.
 * Every sector continuation has its own two-byte payload length. */
static bool unpack(unsigned *cursor, unsigned kind, uint8_t *out,
                   unsigned capacity, unsigned *size)
{
    unsigned pos = *cursor;
    if (pos + 4 > PACKET_BYTES || (pos & 2047) > 2044 || packet[pos] != kind)
        return false;
    *size = be16(packet + pos + 2);
    if (*size < 8 || *size > capacity)
        return false;
    pos += 4;
    unsigned done = 0;
    while (done < *size) {
        unsigned left = *size - done;
        if (!(pos & 2047)) {
            unsigned expect = left < 2046 ? left : 2046;
            if (pos + 2 > PACKET_BYTES || be16(packet + pos) != expect)
                return false;
            pos += 2;
        }
        unsigned room = 2048 - (pos & 2047);
        unsigned n = left < room ? left : room;
        if (pos + n > PACKET_BYTES)
            return false;
        memcpy(out + done, packet + pos, n);
        pos += n;
        done += n;
    }
    *cursor = (pos + 1) & ~1u;
    return true;
}

#ifndef NIGHT_TRAP_GAME
static void draw_label(const char *label, unsigned top)
{
    static const char letters[] = "PRESTAINCD2";
    static const uint8_t glyphs[][7] = {
        {30,17,17,30,16,16,16}, {30,17,17,30,20,18,17},
        {31,16,16,30,16,16,31}, {15,16,16,14,1,1,30},
        {31,4,4,4,4,4,4}, {14,17,17,31,17,17,17},
        {14,4,4,4,4,4,14}, {17,25,25,21,19,19,17},
        {14,17,16,16,16,17,14}, {30,17,17,17,17,17,30},
        {14,17,1,2,4,8,31}
    };
    unsigned left = (320 - strlen(label) * 12) / 2;
    for (unsigned i = 0; label[i]; ++i) {
        const char *p = strchr(letters, label[i]);
        if (!p)
            continue;
        for (unsigned y = 0; y < 14; ++y)
            for (unsigned x = 0; x < 10; ++x)
                if (glyphs[p - letters][y / 2] & (16 >> (x / 2)))
                    picture[top + y][left + i * 12 + x] = 0xffff;
    }
}

#endif

void movie_prompt(bool swap)
{
    memset(picture, 0, sizeof picture);
#ifdef NIGHT_TRAP_GAME
    (void)swap;
#else
    if (swap)
        draw_label("INSERT DISC 2", 85);
    draw_label("PRESS START", swap ? 119 : 105);
#endif
    unsigned page = visible_page ^ 1;
    scu_dma_transfer(0, (void *)VDP2_VRAM_ADDR(page * 2, 0), picture, sizeof picture);
    scu_dma_transfer_wait(0);
    due = 0;
    pending_page = (int)page;
}

void movie_vblank(unsigned now)
{
#ifdef NIGHT_TRAP_GAME
    ++audio_fields;
#endif
    int page = pending_page;
    if (page < 0 || now < due)
        return;
    MEMORY_WRITE(16, VDP2(MPOFN), (unsigned)page * 2);
    visible_page = (unsigned)page;
#ifdef NIGHT_TRAP_GAME
    last_picture=audio_fields;
#endif
    if (key_on) {
        sound_start();
        key_on = false;
    }
    pending_page = -1;
}

void movie_cancel(void)
{
#ifdef NIGHT_TRAP_GAME
    MEMORY_WRITE(16,SCSP(3*32+22),0);
    MEMORY_WRITE(16,SCSP(3*32),0x1000);
#endif
    pending_page = -1;
    key_on = false;
    audio_primed = false;
    sound_rewind();
    if (drive != DRIVE_IDLE)
        disc_close();
    drive = DRIVE_IDLE;
    stream_open = false;
    main_file = NULL;
    ahead.state = AHEAD_NONE;
    ahead.file = NULL;
    ahead.used = false;
}

static bool enter(const disc_file_t *file, unsigned first, unsigned start,
                  unsigned stop, bool hold, unsigned now, bool sequential)
{
    /* A trap cut into the clip read ahead plays from RAM. */
    unsigned want = first + (now - start) / 4;
    bool reuse = file && !hold && !sequential && now >= start && file == ahead.file &&
                 (ahead.state == AHEAD_READY || ahead.state == AHEAD_FILL) &&
                 want >= ahead.first && want - ahead.first < ahead.count + (ahead.state == AHEAD_FILL);
    if (reuse) {
        bool streaming = drive == DRIVE_AHEAD;
        if (streaming)
            drive = DRIVE_IDLE;
        unsigned keep_first = ahead.first, keep_count = ahead.count;
        movie_cancel();
        ahead.file = file;
        ahead.first = keep_first;
        ahead.count = keep_count;
        ahead.state = AHEAD_READY;
        ahead.used = true;
        drive = streaming ? DRIVE_MAIN : DRIVE_IDLE;
    } else
        movie_cancel();
    linear=sequential;
    if (!file || file->bytes % PACKET_BYTES || first >= file->bytes / PACKET_BYTES)
        return false;
    still = hold;
    source_first = first;
    timeline_start = start;
    unsigned count = (stop - start + 3) / 4;
    limit = file->bytes / PACKET_BYTES;
    if (first + count < limit)
        limit = first + count;
    if (hold)
        limit = first + 1;
    /* Read ahead of a mid-scene switch. Both the transfer and the decode
     * must finish before its first frame reaches the master timeline. */
    unsigned entry = (hold || linear) ? first : first + (now - start) / 4 + 3;
    if (entry >= limit)
        entry = limit - 1;
    next_read = next_decode = entry;
    for (unsigned i = 0; i < 256; ++i)
        palette[i] = 0x8000;
    memset(picture, 0, sizeof picture);
    main_file = file;
    fetched = entry;
    if (reuse) {
        next_read = next_decode = want;
        fetched = ahead.first + ahead.count;
        stream_open = true;
        if (drive == DRIVE_IDLE && fetched < limit)
            return_to_main();
        return true;
    }
    int cached = hold ? still_slot(file, entry) : -1;
    if (cached >= 0) {
        memcpy(slot(entry), STILL_RAM + (unsigned)cached * PACKET_BYTES, PACKET_BYTES);
        stills[cached].age = ++still_clock;
        fetched = entry + 1;
        stream_open = true;
        return true;
    }
    stream_open = disc_seek(file, entry * SECTORS);
    drive = stream_open ? DRIVE_MAIN : DRIVE_IDLE;
    return stream_open;
}

/* Ask for the head of the clip a trap would cut to at tick at. The drive
 * leaves the clip on screen only when RAM covers the trip. */
void movie_prefetch(const disc_file_t *file, unsigned first, unsigned start, unsigned at, unsigned now)
{
    if (ahead.used)
        return;
    if (file && (file->bytes % PACKET_BYTES || at < start || at <= now ||
                 first + (at - start) / 4 >= file->bytes / PACKET_BYTES))
        file = NULL;
    unsigned entry = file ? first + (at - start) / 4 : 0;
    if (file != ahead.file || entry != ahead.first || at != ahead.at) {
        if (drive == DRIVE_AHEAD)
            return_to_main();
        ahead.file = file;
        ahead.first = entry;
        ahead.at = at;
        ahead.count = 0;
        ahead.state = file ? AHEAD_WAIT : AHEAD_NONE;
    }
    if (ahead.state != AHEAD_WAIT || at - now > AHEAD_START || linear)
        return;
    bool full = drive != DRIVE_MAIN || fetched >= limit || buffered() >= RING;
    if (!full && at - now > AHEAD_EARLY)
        return;
    if (!disc_seek(file, entry * SECTORS)) {
        ahead.state = AHEAD_NONE;
        return_to_main();
        return;
    }
    drive = DRIVE_AHEAD;
    ahead.state = AHEAD_FILL;
}

bool movie_enter(const disc_file_t *file, unsigned first, unsigned start,
                 unsigned stop, bool hold, unsigned now)
{
    return enter(file,first,start,stop,hold,now,false);
}

#ifdef NIGHT_TRAP_GAME
bool movie_finished(void)
{
    return next_decode>=limit && pending_page<0 && audio_fields-last_picture>=4;
}

/* Room-one cinematics include interframes. Start at the original first
 * picture and preserve every decoded reference until the film ends. */
bool movie_enter_linear(const disc_file_t *file, unsigned first, unsigned start, unsigned stop)
{
    return enter(file,first,start,stop,false,start,true);
}

/* The color announcement files are linear audio-only SGA chunks. The
 * second SCSP slot mixes spoken dialogue with the normal camera stream. */
struct sample { unsigned offset, length, pitch; };
static struct sample effects[3], ambience[2], voice;
static unsigned voice_start;

static bool load_sample(const disc_file_t *file, unsigned address, unsigned capacity,
                        struct sample *out)
{
    static uint8_t raw[38912] __aligned(4);
    int8_t samples[2048];
    volatile uint16_t *wave=(volatile uint16_t *)(0x25a00000UL+address);
    unsigned high=0;
    if (!file || !file->bytes || file->bytes>sizeof raw ||
        disc_sectors_read(file->fad,raw,file->bytes))
        return false;
    unsigned pos=0, count=0, rate=0;
    while (pos+4<=file->bytes && raw[pos]==0xa1) {
        unsigned length=be16(raw+pos+2);
        const uint8_t *data=raw+pos+4;
        if (length<8 || length>file->bytes-pos-4)
            return false;
        unsigned frequency=be16(data+4)&4095;
        if (rate && rate!=frequency) return false;
        rate=frequency;
        unsigned n=length-8;
        if (n && !data[length-1]) --n;
        if (n>sizeof samples || n>capacity-count) return false;
        sga_decode_pcm(samples,data+8,n);
        for (unsigned i=0;i<n;++i,++count) {
            if (count&1) wave[count/2]=(high<<8)|(uint8_t)samples[i];
            else high=(uint8_t)samples[i];
        }
        pos+=length+4;
    }
    if (!count || count>capacity || !rate) return false;
    while (pos<file->bytes) if (raw[pos++]) return false;
    if (count&1) wave[count/2]=high<<8;
    /* SCSP pitch at octave -2. 96750/65536 converts the source step
     * (12.5 MHz / 384 / 2048) to 1/1024 of a 11025 Hz octave. */
    unsigned step=(rate*96750u+32768u)>>16;
    unsigned octave=14;
    if (step>=2048) {step=(step+1)/2;octave=15;}
    if (step<1024 || step>=2048) return false;
    *out=(struct sample){address,count,(octave<<11)|(step-1024)};
    return true;
}

static void play_sample(const struct sample *sample,unsigned channel,bool loop)
{
    volatile uint16_t *slot=(volatile uint16_t *)SCSP(channel*32);
    slot[0]=0x1000;
    uint16_t key_off=cpu_frt_count_get();
    slot[1]=sample->offset;slot[2]=0;slot[3]=sample->length;slot[4]=slot[5]=31;
    slot[6]=slot[7]=0;slot[8]=sample->pitch;slot[9]=slot[10]=0;slot[11]=0xe000;
    MEMORY_WRITE(16,SCSP(0x400),0x020f);
    /* The SCSP samples key changes at 44.1 kHz. Keep the key off for
     * at least one sample before retriggering the same slot. */
    while ((uint16_t)(cpu_frt_count_get()-key_off)<8) {}
    slot[0]=(loop?0x1830:0x1810)|(sample->offset>>16);
}

bool movie_voice(const disc_file_t *file)
{
    voice.length=0;
    MEMORY_WRITE(16,SCSP(32),0x1000);
    if (!load_sample(file,0x20000,0x6000,&voice)) return false;
    movie_resume_voice();
    return true;
}

bool movie_load_effects(void)
{
    static const char *const names[]={"CHANGE.SGA","MISS.SGA","DENIED.SGA"};
    /* The boot DSP ring occupies 0x30000 through 0x3ffff.
     * Keep the three one-shot samples above the two room ambience banks. */
    for (unsigned i=0;i<3;++i)
        if (!load_sample(disc_find(names[i]),0x60000+i*0x4000,0x4000,&effects[i]))
            return false;
    return load_sample(disc_find("CRICK2.SGA"),0x40000,0x10000,&ambience[0]) &&
           load_sample(disc_find("FROG2.SGA"),0x50000,0x10000,&ambience[1]);
}

void movie_ambience(unsigned room)
{
    play_sample(&ambience[room==5],3,true);
}

void movie_effect(unsigned effect)
{
    if (effect<3) play_sample(&effects[effect],2,false);
}

static void mute_effects(void)
{
    MEMORY_WRITE(16,SCSP(32+22),0);
    MEMORY_WRITE(16,SCSP(64+22),0);
    MEMORY_WRITE(16,SCSP(32),0x1000);
    MEMORY_WRITE(16,SCSP(64),0x1000);
}

void movie_stop_effects(void)
{
    mute_effects();
    voice.length=0;
}

void movie_pause_voice(void)
{
    mute_effects();
    if (!voice.length) return;
    unsigned rate=44100u*(1024+(voice.pitch&1023)) >> (10+16-(voice.pitch>>11));
    unsigned elapsed=audio_fields-voice_start;
    unsigned played=elapsed>=(voice.length*60+rate-1)/rate ? voice.length : elapsed*rate/60;
    if (played>=voice.length) voice.length=0;
    else {
        voice.offset+=played;
        voice.length-=played;
    }
}

void movie_resume_voice(void)
{
    if (voice.length) {
        voice_start=audio_fields;
        play_sample(&voice,1,false);
    }
}

#endif

static int read_frame(void)
{
    if (next_read >= fetched)
        return 0;
    packet = slot(next_read);
    struct frame *f = &frames[next_read % QUEUE];
    unsigned cursor = 0, n;
    f->kind = packet[0];
#ifdef NIGHT_TRAP_GAME
    if (f->kind != 0x81 && f->kind != 0xc1) return -1;
#else
    if (f->kind != 0x81) return -1;
#endif
    if (!unpack(&cursor, f->kind, f->video, sizeof f->video, &f->size))
        return -1;
    memset(f->pcm, 0, sizeof f->pcm);
    if (cursor < PACKET_BYTES && packet[cursor] == 0xa1) {
        if (!unpack(&cursor, 0xa1, audio, sizeof audio, &n) || be16(audio + 4) != 0x04a4)
            return -1;
        n -= 8;
        if (n && audio[n + 7] == 0)
            --n;
        if (n > SAMPLES)
            return -1;
        sga_decode_pcm(f->pcm, audio + 8, n);
    }
    if (audio_primed)
        sound_append(f->pcm, SAMPLES);
    ++next_read;
    if (ahead.used && next_read >= ahead.first + ahead.count) {
        ahead.used = false;
        ahead.file = NULL;
        ahead.state = AHEAD_NONE;
    }
    return 1;
}

static bool prepare_frame(void)
{
    struct frame *f = &frames[next_decode % QUEUE];
    unsigned w = f->video[6] * 8u, h = f->video[7] * 8u;
    if (!w || !h || w > 320 || h > HEIGHT)
        return false;
    unsigned x = (320 - w) / 2, y = (HEIGHT - h) / 2;
#ifdef NIGHT_TRAP_GAME
    if (!linear && w==272 && h==136) y=8;
#endif
#ifdef NIGHT_TRAP_GAME
    if (f->kind==0xc1) {
        if (!sga_decode_c1(&picture[y][x],STRIDE,w,h,f->video,f->size)) return false;
    } else
#endif
    if (!sga_decode_video(palette, &picture[y][x], STRIDE, w, h, f->video, f->size))
        return false;
    unsigned page = visible_page ^ 1;
    scu_dma_transfer(0, (void *)VDP2_VRAM_ADDR(page * 2, 0), picture, sizeof picture);
    scu_dma_transfer_wait(0);
    if (!still && !audio_primed) {
        for (unsigned i = next_decode; i < next_read; ++i)
            sound_append(frames[i % QUEUE].pcm, SAMPLES);
        audio_primed = true;
        key_on = true;
    }
    due = still ? 0 : timeline_start + (next_decode - source_first) * 4;
    ++next_decode;
    pending_page = (int)page;
    return true;
}

bool movie_service(unsigned now)
{
    if (pump() < 0)
        return false;
    if (next_read < limit && next_read - next_decode < QUEUE && read_frame() < 0)
        return false;
    if (pending_page >= 0)
        return true;
    /* Cold frames can enter independently. If seeking took longer than the
     * three-frame lead, catch up without starting sound at an expired frame. */
    if (!linear && !still && !audio_primed)
        while (next_decode < next_read && next_decode + 1 < limit &&
               timeline_start + (next_decode + 1 - source_first) * 4 <= now)
            ++next_decode;
    return next_decode >= next_read || prepare_frame();
}
