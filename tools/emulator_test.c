/* Headless Beetle Saturn host adapted from the Sonic CD Saturn test host.
 * Run in a fresh evidence directory. Core-generated saves stay there. */
#include <libretro.h>
#include <CommonCrypto/CommonDigest.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char *system_dir;
static const char *save_dir;
static FILE *pcm, *fields;
static bool game_route, record_voice;
static FILE *voice;
static size_t audio_pairs;
static bool video_seen;
static unsigned *route_masks;
static unsigned requested_buttons;
static struct retro_disk_control_callback disc_control;
static unsigned frame, frames, capture_from, mask;
static bool pad_read, capture_video;
static unsigned pad_frames;
static unsigned char *video_pixels;
static unsigned video_width, video_height;

static void fail(const char *reason)
{
    fprintf(stderr, "%s\n", reason);
    exit(1);
}

static void logger(enum retro_log_level level, const char *fmt, ...)
{
    (void)level;
    va_list args;
    va_start(args, fmt);
    vfprintf(stderr, fmt, args);
    va_end(args);
}

static bool environment(unsigned cmd, void *data)
{
    switch (cmd) {
    case RETRO_ENVIRONMENT_SET_DISK_CONTROL_INTERFACE:
        disc_control = *(const struct retro_disk_control_callback *)data;
        return true;
    case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY:
        *(const char **)data = system_dir;
        return true;
    case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY:
        *(const char **)data = save_dir;
        return true;
    case RETRO_ENVIRONMENT_GET_LOG_INTERFACE:
        ((struct retro_log_callback *)data)->log = logger;
        return true;
    case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
        return *(enum retro_pixel_format *)data == RETRO_PIXEL_FORMAT_XRGB8888;
    case RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION:
        *(unsigned *)data = 0;
        return true;
    case RETRO_ENVIRONMENT_GET_CAN_DUPE:
        *(bool *)data = false;
        return true;
    case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE:
        *(bool *)data = false;
        return true;
    case RETRO_ENVIRONMENT_GET_VARIABLE: {
        struct retro_variable *v = data;
        const char *key = v->key;
        if (strcmp(key, "beetle_saturn_region") == 0) v->value = "North America";
        else if (strcmp(key, "beetle_saturn_cart") == 0) v->value = "None";
        else if (strcmp(key, "beetle_saturn_initial_scanline") == 0) v->value = "8";
        else if (strcmp(key, "beetle_saturn_last_scanline") == 0) v->value = "231";
        else if (strcmp(key, "beetle_saturn_horizontal_overscan") == 0) v->value = "0";
        else if (strcmp(key, "beetle_saturn_horizontal_blend") == 0 || strstr(key, "jit")) v->value = "disabled";
        else { v->value = NULL; return false; }
        return true;
    }
    case RETRO_ENVIRONMENT_SET_VARIABLES:
    case RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS:
    case RETRO_ENVIRONMENT_SET_CONTROLLER_INFO:
    case RETRO_ENVIRONMENT_SET_GEOMETRY:
    case RETRO_ENVIRONMENT_SET_SYSTEM_AV_INFO:
        return true;
    default:
        return false;
    }
}

static void video(const void *data, unsigned width, unsigned height, size_t pitch)
{
    if ((!capture_video && !fields) || !data || data == RETRO_HW_FRAME_BUFFER_VALID) return;
    if (width == 0 || width > 704 || height == 0 || height > 576 || pitch < width * 4)
        fail("Unexpected core video geometry");
    if (fields && video_seen) fail("More than one picture in one field");
    video_seen = true;
    if (width != video_width || height != video_height) {
        video_width = width;
        video_height = height;
        free(video_pixels);
        video_pixels = malloc((size_t)width * height * 3);
        if (!video_pixels) fail("Frame allocation failed");
    }
    unsigned char *out = video_pixels;
    for (unsigned y = 0; y < height; y++) {
        const uint32_t *row = (const uint32_t *)((const uint8_t *)data + y * pitch);
        for (unsigned x = 0; x < width; x++) {
            *out++ = row[x] >> 16;
            *out++ = row[x] >> 8;
            *out++ = row[x];
        }
    }
    if (fields) {
        /* Hash the full native raster including its border. Exclude the
         * horizontal blanking that Beetle adds around the 320 active pixels. */
        fprintf(fields, "%u %zu %u %u ", frame, audio_pairs, width, height);
        if ((width == 330 || width == 352) && height == 224) {
            CC_SHA256_CTX ctx;
            CC_SHA256_Init(&ctx);
            for (unsigned y = 0; y < height; y++) {
                const size_t x = (width - 320) / 2;
                CC_SHA256_Update(&ctx, video_pixels + (y * width + x) * 3, 320 * 3);
            }
            unsigned char digest[CC_SHA256_DIGEST_LENGTH];
            CC_SHA256_Final(digest, &ctx);
            for (unsigned i = 0; i < sizeof(digest); i++)
                fprintf(fields, "%02x", digest[i]);
        } else {
            fputs("other-geometry", fields);
        }
        fputc('\n', fields);
    }
}

static size_t audio_batch(const int16_t *samples, size_t pairs)
{
    if (pcm && frame >= capture_from && fwrite(samples, sizeof(int16_t) * 2, pairs, pcm) != pairs)
        fail("PCM write failed");
    if (record_voice && pairs) {
        uint32_t h[] = {frame, (uint32_t)pairs};
        if (fwrite(h,sizeof(h),1,voice)!=1 || fwrite(samples,4,pairs,voice)!=pairs)
            fail("Cannot write captured voice");
    }
    if (frame >= capture_from) audio_pairs += pairs;
    return pairs;
}

static void audio(int16_t left, int16_t right)
{
    const int16_t samples[] = {left, right};
    audio_batch(samples, 1);
}

static void input_poll(void) {}

static int16_t input_state(unsigned port, unsigned device, unsigned index, unsigned id)
{
    if (port != 0 || device != RETRO_DEVICE_JOYPAD || index != 0 || id >= 16) return 0;
    pad_read = true;
    requested_buttons |= 1u << id;
    return (mask >> id) & 1;
}

/* Each row selects an absolute first field, duration and libretro pad mask.
 * Refuse overlapping events so a malformed script cannot silently drop input. */
static void read_route(const char *name)
{
    FILE *file = fopen(name, "r");
    if (!file) fail("Cannot open controller route");
    route_masks = calloc(frames, sizeof(*route_masks));
    if (!route_masks) fail("Cannot allocate controller route");
    char line[96], extra;
    unsigned last_end = 0;
    while (fgets(line, sizeof(line), file)) {
        unsigned start, duration, value;
        if (sscanf(line, "%u %u %x %c", &start, &duration, &value, &extra) != 3 ||
            start < last_end || !duration || !value || value > 65535 ||
            start >= frames || duration > frames - start)
            fail("Invalid controller route event");
        last_end = start + duration;
        for (unsigned i = start; i < last_end; i++)
            route_masks[i] = value;
    }
    if (ferror(file) || !last_end) fail("Controller route unreadable or empty");
    fclose(file);
}

static void swap_media(unsigned eject_at)
{
    if (!eject_at) return;
    if (frame == eject_at) {
        if (!disc_control.get_num_images || disc_control.get_num_images() != 2 ||
            disc_control.get_image_index() != 0 || disc_control.get_eject_state() ||
            !disc_control.set_eject_state(true) || !disc_control.get_eject_state())
            fail("Two-disc tray eject failed");
        fprintf(game_route ? stderr : stdout, "tray opened field=%u\n", frame);
    }
    if (frame == eject_at + 60) {
        if (!disc_control.get_eject_state() || !disc_control.set_image_index(1) ||
            disc_control.get_image_index() != 1 || !disc_control.set_eject_state(false) ||
            disc_control.get_eject_state())
            fail("Disc 2 insert failed");
        fprintf(game_route ? stderr : stdout, "tray closed field=%u disc=2\n", frame);
    }
}

/* Snapshot the same displayed raster already acknowledged by report_hud().
 * This command never polls the controller or advances emulated time. */
static void snapshot(unsigned observed_field)
{
    char path[64];
    if ((video_width != 330 && video_width != 352) || video_height != 224)
        fail("Snapshot requested outside the active 320x224 display");
    snprintf(path, sizeof(path), "snapshot-%u.ppm", observed_field);
    FILE *out = fopen(path, "wb");
    if (!out) fail("Cannot create snapshot");
    if (fprintf(out, "P6\n320 224\n255\n") < 0) fail("Cannot write snapshot header");
    for (unsigned y = 0; y < 224; y++) {
        size_t offset = 3 * (y * video_width + (video_width - 320) / 2);
        if (fwrite(video_pixels + offset, 3, 320, out) != 320)
            fail("Cannot write snapshot pixels");
    }
    if (fclose(out)) fail("Cannot finish snapshot");
    printf("snapshot %u\n", observed_field);
    fflush(stdout);
}

/* Observe the emulated display. No game RAM addresses enter this protocol. */
static unsigned char *display;
#define DISPLAY_SIZE (320 * 224 * 3)

static void report_hud(void)
{
    printf("hud %u %x", frame, mask);
    if ((video_width == 330 || video_width == 352) && video_height == 224) {
        for (unsigned y = 0; y < 224; y++) {
            size_t offset = (y * video_width + (video_width - 320) / 2) * 3;
            memcpy(display + y * 320 * 3, video_pixels + offset, 320 * 3);
        }
        puts(" display");
    } else {
        puts(" boot");
    }
    fflush(stdout);
}

static void backup_image(void *ram, size_t size, bool write_out)
{
    if (!ram || !size) fail("libretro backup RAM is unavailable");
    const char *name = write_out ? "backup-out.srm" : "backup-in.srm";
    FILE *fp = fopen(name, write_out ? "wb" : "rb");
    if (!fp && !write_out && errno == ENOENT) return;
    if (!fp) fail("Cannot open backup RAM image");
    size_t n = write_out ? fwrite(ram,1,size,fp) : fread(ram,1,size,fp);
    if (n != size || (!write_out && fgetc(fp) != EOF) || fclose(fp))
        fail("Incomplete backup RAM image");
}

int main(int argc, char **argv)
{
    game_route = argc == 9 && strcmp(argv[8], "game") == 0;
    bool rooms = (argc == 10 || argc == 11) && strcmp(argv[8], "rooms") == 0;
    if (!rooms && !game_route && argc != 8 && (argc != 9 || strcmp(argv[8], "m2") != 0)) fail("Usage: emulator_test CORE CUE BIOS_DIR SAVE_DIR FRAMES CAPTURE_FROM PAD_MASK [game | m2 | rooms ROUTE [EJECT_FIELD]]");
    system_dir = argv[3];
    save_dir = argv[4];
    frames = (unsigned)strtoul(argv[5], NULL, 10);
    capture_from = (unsigned)strtoul(argv[6], NULL, 10);
    mask = (unsigned)strtoul(argv[7], NULL, 0);
    if (capture_from >= frames || mask > 65535) fail("Invalid route");
    void *core = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!core) fail(dlerror());
#define LOAD(name) __typeof__(&name) p_##name = dlsym(core, #name); if (!p_##name) fail(#name)
    LOAD(retro_set_environment);
    LOAD(retro_set_video_refresh);
    LOAD(retro_set_audio_sample);
    LOAD(retro_set_audio_sample_batch);
    LOAD(retro_set_input_poll);
    LOAD(retro_set_input_state);
    LOAD(retro_init);
    LOAD(retro_load_game);
    LOAD(retro_get_system_av_info);
    LOAD(retro_run);
    LOAD(retro_get_memory_data);
    LOAD(retro_get_memory_size);
    LOAD(retro_unload_game);
    LOAD(retro_deinit);

    unsigned eject_at = 0;
    if (rooms) {
        read_route(argv[9]);
        if (argc == 11) {
            eject_at = (unsigned)strtoul(argv[10], NULL, 10);
            if (!eject_at || eject_at >= frames || frames - eject_at <= 60)
                fail("Invalid tray eject field");
        }
    }
    if ((!game_route && argc == 9) || rooms) {
        if (capture_from != 0) fail("Field tracing requires the complete audio timeline");
        fields = fopen("fields.txt", "w");
        if (!fields) fail("Cannot open fields.txt");
    }
    if (!rooms && !game_route) {
        pcm = fopen("audio.raw", "wb");
        if (!pcm) fail("Cannot open audio.raw");
    }
    p_retro_set_environment(environment);
    p_retro_set_video_refresh(video);
    p_retro_set_audio_sample(audio);
    p_retro_set_audio_sample_batch(audio_batch);
    p_retro_set_input_poll(input_poll);
    p_retro_set_input_state(input_state);
    p_retro_init();
    struct retro_game_info game = {.path = argv[2]};
    if (!p_retro_load_game(&game)) fail("Core could not load the disc");
    struct retro_system_av_info av;
    p_retro_get_system_av_info(&av);
    if (av.timing.sample_rate != 44100.0) fail("Expected 44100 Hz audio");
    void *bram = NULL;
    size_t bram_size = 0;
    if (game_route) {
        int fd = open("display.rgb", O_RDWR);
        if (fd < 0) fail("Missing QA framebuffer");
        display = mmap(NULL, DISPLAY_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        close(fd);
        if (display == MAP_FAILED) fail("Cannot map QA framebuffer");
        voice = fopen("voices.raw", "wb");
        if (!voice) fail("Cannot open voice capture");
        bram = p_retro_get_memory_data(RETRO_MEMORY_SAVE_RAM);
        bram_size = p_retro_get_memory_size(RETRO_MEMORY_SAVE_RAM);
        backup_image(bram, bram_size, false);
    }
    for (frame = 0; frame < frames; frame++) {
        unsigned flags = 0;
        if (game_route) {
            char command[64], extra;
            do {
                if (!fgets(command, sizeof(command), stdin) ||
                    sscanf(command, "%x %u %c", &mask, &flags, &extra) != 2 ||
                    mask > 65535 || flags > 64)
                    fail("Invalid game route command");
                if (flags == 64) {
                    if (!frame || mask || !video_seen) fail("No displayed frame to save");
                    snapshot(frame - 1);
                }
            } while (flags == 64);
            if (record_voice && !(flags & 16) && fflush(voice)) fail("Cannot flush sampled audio");
            record_voice = flags & 16;
            if (flags & 2) backup_image(bram, bram_size, true);
            if (flags & 4) { frames = frame; break; }
            if (flags & 8) eject_at = frame;
        }
        capture_video = game_route || frame == frames - 1;
        swap_media(eject_at);
        if (rooms) mask = route_masks[frame];
        requested_buttons = 0;
        pad_read = false;
        video_seen = false;
        p_retro_run();
        if ((fields || game_route) && !video_seen) fail("No fresh core video for a traced field");
        if (pad_read) pad_frames++;
        if (game_route) {
            if ((requested_buttons & mask) != mask) fail("Core did not query the requested pad action");
            report_hud();
        }
        if (rooms && mask) {
            if ((requested_buttons & mask) != mask) fail("Core did not request a scripted button");
            printf("route field=%u mask=%x\n", frame, mask);
        }
    }
    p_retro_unload_game();
    p_retro_deinit();
    if (fields && (ferror(fields) || fclose(fields) != 0)) fail("Cannot finish fields.txt");
    if (voice && fclose(voice)) fail("Cannot finish voice capture");
    if (pcm && fclose(pcm) != 0) fail("Cannot finish audio.raw");
    if (pad_frames != frames) fail("Core did not read the scripted pad on every frame");
    if (!video_pixels) fail("No fresh video at capture frame");
    FILE *ppm = fopen("still.ppm", "wb");
    if (!ppm) fail("Cannot open still.ppm");
    fprintf(ppm, "P6\n%u %u\n255\n", video_width, video_height);
    size_t pixels = (size_t)video_width * video_height;
    if (fwrite(video_pixels, 3, pixels, ppm) != pixels || fclose(ppm) != 0)
        fail("Cannot finish still.ppm");
    printf("Read pad on %u frames. Captured frame %u.\n", pad_frames, frames - 1);
    free(video_pixels);
    free(route_masks);
    return 0;
}
