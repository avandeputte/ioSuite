/* The wall display's screens on a PC: LVGL 9.3 drawing into memory as on the device (RGB565, partial refresh into a
 * whole-screen buffer), the firmware's own ui*.c, feed.c and alarm.c, and stand-ins for what the board gives. It
 * counts what each scripted touch costs: frames drawn, pixels filled, copied and blended, and the time LVGL took. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "lvgl.h"
#include "src/misc/lv_area_private.h"
#include "src/draw/lv_draw_private.h"
#include "src/draw/sw/blend/lv_draw_sw_blend_private.h"
#include "wall.h"
#include "wall_blend.h"
#include "ui_home.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "driver/jpeg_decode.h"

int sim_quiet = 1, sim_notified;
static uint32_t now_ms = 1000;
static lv_display_t *disp;
static lv_indev_t *indev;
static uint16_t *fb;            /* what the panel shows */
static uint16_t *seen[8];       /* each view as it was when first swiped to */
static int nseen;
static int touch_x, touch_y;
static bool touch_down;

/* ------------------------------------------------------------------ counters */

static int verbose;
static struct {
    uint64_t fill, copy, blend, flushed;
    int frames, flushes;
    double cpu;
    double worst;
} C;

void __real_lv_draw_sw_blend(lv_draw_task_t *t, const lv_draw_sw_blend_dsc_t *dsc);
void __wrap_lv_draw_sw_blend(lv_draw_task_t *t, const lv_draw_sw_blend_dsc_t *dsc)
{
    lv_area_t a;
    if (lv_area_intersect(&a, dsc->blend_area, &t->clip_area)) {
        uint64_t n = (uint64_t)lv_area_get_size(&a);
        bool plain = dsc->opa >= LV_OPA_MAX && !dsc->mask_buf;
        if (dsc->src_buf) {
            bool alpha = dsc->src_color_format != LV_COLOR_FORMAT_RGB565 && dsc->src_color_format != LV_COLOR_FORMAT_RGB888;
            /* the photo under one that fades in is not copied by the firmware's own drawing (wall_blend.h) */
            bool left = plain && wall_fade.on && (const uint8_t *)dsc->src_buf >= wall_fade.under && (const uint8_t *)dsc->src_buf < wall_fade.under + wall_fade.size;
            if (left) n = 0;
            if (plain && !alpha) C.copy += n; else C.blend += n;
        } else if (plain) C.fill += n;
        else C.blend += n;
    }
    __real_lv_draw_sw_blend(t, dsc);
}

static double not_lvgl;   /* time spent in here on the simulator's own checks, taken off what LVGL is said to take */

static double cpu_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
}

static void flush(lv_display_t *d, const lv_area_t *a, uint8_t *px)
{
    int w = lv_area_get_width(a), h = lv_area_get_height(a);
    const uint16_t *src = (const uint16_t *)px;
    for (int y = 0; y < h; y++) memcpy(fb + (size_t)(a->y1 + y) * WALL_W + a->x1, src + (size_t)y * w, (size_t)w * 2);
    C.flushed += (uint64_t)w * h;
    C.flushes++;
    if (verbose) printf("    %u ms: sent %d,%d %dx%d\n", now_ms, a->x1, a->y1, w, h);
    /* what the next area does not draw shows as magenta: nothing may be left undrawn */
    double t0 = cpu_now();
    uint16_t *poison = (uint16_t *)px;
    for (size_t i = 0; i < (size_t)w * h; i++) poison[i] = 0xF81F;
    not_lvgl += cpu_now() - t0;
    lv_display_flush_ready(d);
}

static void on_render(lv_event_t *e) { C.frames++; }

static void touch_read(lv_indev_t *i, lv_indev_data_t *d)
{
    d->point.x = touch_x;
    d->point.y = touch_y;
    d->state = touch_down ? LV_INDEV_STATE_PRESSED : LV_INDEV_STATE_RELEASED;
}

static uint32_t tick(void) { return now_ms; }
/* the time of day is the script's too (a Monday afternoon): the same pictures at every run, to compare two */
time_t time(time_t *t)
{
    time_t v = 1795446000 + now_ms / 1000;
    if (t) *t = v;
    return v;
}

/* ------------------------------------------------------------------ what the board gives */

bool bsp_display_lock(uint32_t t) { return true; }
void bsp_display_unlock(void) {}
static int backlight = -1;   /* what the firmware last set it to, in percent; 0: off */
void bsp_display_backlight_on(void) {}
void bsp_display_backlight_off(void) { backlight = 0; }
void bsp_display_brightness_set(int pct) { backlight = pct; }
void bsp_display_rotate(lv_display_t *d, lv_display_rotation_t r) {}
lv_indev_t *bsp_display_get_input_dev(void) { return indev; }
void *bsp_audio_codec_speaker_init(void) { return NULL; }
void *bsp_i2c_get_handle(void) { return NULL; }
int64_t esp_timer_get_time(void) { return (int64_t)now_ms * 1000; }
void vTaskDelay(TickType_t t) {}

/* the taps' queue: run from the main loop, as the taps' task does on the device */
typedef struct { void (*fn)(void *); void *arg; } sim_job_t;
static sim_job_t queue[32];
static int nqueue;
/* the taps' jobs are queue 1 (run in step()); any other queue is the sound's */
QueueHandle_t xQueueCreate(int n, int size) { return (QueueHandle_t)(intptr_t)(size == (int)sizeof(sim_job_t) ? 1 : 2); }
BaseType_t xQueueSend(QueueHandle_t q, const void *item, TickType_t t)
{
    if (q != (QueueHandle_t)1) return pdTRUE;   /* the sound's queue: nothing to play here */
    if (nqueue < 32) memcpy(&queue[nqueue++], item, sizeof(sim_job_t));
    return pdTRUE;
}
BaseType_t xQueueReceive(QueueHandle_t q, void *item, TickType_t t) { return pdFALSE; }

/* settings.c */
wall_settings_t S;
uint32_t VIEWS_OFF;
uint32_t ALARM_DAY[ALARMS];
int sim_saves;
void settings_load(void) {}
void settings_save(void) { sim_saves++; }
void settings_save_views(void) { sim_saves++; }
void settings_save_days(void) { sim_saves++; }
void settings_forget_sign_in(void) {}
void settings_reset(void) {}

/* voice.c: as on a board that listens, switched on */
uint8_t VOICE_ON = 1;
bool VOICE_STOPPED;
void settings_save_voice(void) { sim_saves++; }
uint8_t FRAME_MIN = 10, NIGHT_WALL;
void settings_save_rest(void) { sim_saves++; }
void voice_start(void) {}
bool voice_built(void) { return true; }
void voice_set(bool on) { VOICE_ON = on; }
void voice_ask(void) {}
void voice_text(char *out, size_t n) { snprintf(out, n, "Listening"); }

/* net.c */
net_state_t net_state(void) { return NET_UP; }
const char *net_ip(void) { return "192.168.1.57"; }
const char *net_why(void) { return ""; }
int net_scan(net_ap_t *out, int max) { return 0; }
void net_init(void) {}
void net_connect(const char *ssid, const char *pass) {}
bool clock_is_set(void) { return true; }
bool clock_from_network(void) { return true; }
void clock_set_zone(const char *posix) {}

/* ota.c */
void ota_start(void) {}
void ota_check_now(bool install) {}
ota_state_t ota_state(void) { return OTA_NONE; }
const char *ota_text(void) { return "Up to date (2.2)"; }
const char *wall_version(void) { return "2.2"; }

/* api.c: the start page's answers from files */
static char *slurp(const char *name, size_t *len)
{
    char path[256];
    snprintf(path, sizeof path, "data/%s", name);
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    char *b = malloc(n + 1);
    if (fread(b, 1, n, f) != (size_t)n) n = 0;
    b[n] = 0;
    fclose(f);
    *len = n;
    return b;
}

int sim_requests;
const char *sim_feed_file = "feed.json";
const char *sim_home_file = "ha-display.json";
const char *sim_timers_file;   /* the family's timers; NULL: a start page that has none to tell of */
api_resp_t api_request_auth(const char *method, const char *path, const char *body, size_t max, const char *base, const char *authorization)
{
    api_resp_t r = {0};
    sim_requests++;
    char name[64] = "";
    if (!strncmp(path, "/api/wall/feed", 14)) strcpy(name, sim_feed_file);
    else if (!strncmp(path, "/api/wall/photo/", 16)) strcpy(name, "feed.json");   /* any bytes: the decoder here makes its own picture */
    else if (!strcmp(path, "/api/trmnl")) strcpy(name, "trmnl.json");
    else if (!strcmp(path, "/api/weather")) strcpy(name, "weather-full.json");
    else if (!strcmp(path, "/api/news")) strcpy(name, "news-feeds.json");
    else if (!strncmp(path, "/api/news/items?", 16)) strcpy(name, "news.json");
    else if (!strncmp(path, "/api/news/items/", 16)) strcpy(name, "news-item.json");
    else if (!strncmp(path, "/api/trmnl/", 11)) {
        snprintf(name, sizeof name, "%s", path + 11);
        char *q = strchr(name, '?');
        if (q) *q = 0;
        strcat(name, ".json");
    }
    else if (!strcmp(path, "/api/timers") && !strcmp(method, "GET") && sim_timers_file) strcpy(name, sim_timers_file);
    /* six weeks of the calendar from a day: a file for the weeks the script turns to, and weeks with nothing on */
    else if (!strncmp(path, "/api/wall/days?start=", 21)) {
        snprintf(name, sizeof name, "days-%.10s.json", path + 21);
        r.body = slurp(name, &r.len);
        if (!r.body) { r.body = strdup("{\"days\":[],\"more\":0}"); r.len = strlen(r.body); }
        r.status = 200;
        return r;
    }
    /* the display's photos: what there is to choose from, with the choice as it was last sent */
    else if (!strcmp(path, "/api/wall/photos")) {
        static char chosen[320];
        if (!strcmp(method, "PUT")) {
            const char *v = body ? strstr(body, "\"photos\":\"") : NULL;
            chosen[0] = 0;
            if (v) snprintf(chosen, sizeof chosen, "%.*s", (int)strcspn(v + 10, "\""), v + 10);
        }
        size_t n;
        char *all = slurp("wall-photos.json", &n), *at = all ? strstr(all, "\"photos\": null") : NULL;
        if (at && chosen[0]) {
            r.body = malloc(n + sizeof chosen);
            r.len = (size_t)sprintf(r.body, "%.*s\"photos\": \"%s\"%s", (int)(at - all), all, chosen, at + 14);
            free(all);
        } else {
            r.body = all;
            r.len = n;
        }
        r.status = r.body ? 200 : 404;
        if (!r.body) r.body = strdup("");
        return r;
    }
    /* the house: what this display shows (the same after it is chosen anew), the rooms, one room */
    else if (!strcmp(path, "/api/ha/display")) strcpy(name, sim_home_file);
    else if (!strcmp(path, "/api/ha/rooms")) strcpy(name, "ha-rooms.json");
    else if (!strncmp(path, "/api/ha/rooms/", 14)) {
        snprintf(name, sizeof name, "ha-room-%s", path + 14);
        char *q = strchr(name, '?');
        if (q) *q = 0;
        strcat(name, ".json");
    }
    if (!strcmp(method, "PUT") && !strcmp(path, "/api/ha/display")) sim_home_file = "ha-display.json";
    if (!strcmp(method, "POST") || !strcmp(path, "/api/ha/taps")) { r.status = 200; r.body = strdup("{}"); r.len = 2; return r; }
    r.body = name[0] ? slurp(name, &r.len) : NULL;
    r.status = r.body ? 200 : 404;
    if (!r.body) { r.body = strdup(""); strcpy(r.why, "The start page answered 404"); }
    return r;
}
api_resp_t api_request(const char *method, const char *path, const char *body, size_t max, const char *base)
{
    return api_request_auth(method, path, body, max, base, NULL);
}
void api_free(api_resp_t *r) { free(r->body); r->body = NULL; }
bool api_normalize(const char *in, char *out, size_t n) { snprintf(out, n, "http://%s", in); return true; }

/* the JPEG engine: a picture made here, bright at the top, dark below, with detail in it */
static int photo_no;
int jpeg_new_decoder_engine(const jpeg_decode_engine_cfg_t *c, jpeg_decoder_handle_t *h) { *h = (void *)1; return 0; }
void *jpeg_alloc_decoder_mem(size_t n, const jpeg_decode_memory_alloc_cfg_t *c, size_t *got) { *got = n; return malloc(n); }
int jpeg_decoder_get_info(const uint8_t *in, size_t n, jpeg_decode_picture_info_t *info) { info->width = WALL_W; info->height = WALL_H; return 0; }
int jpeg_decoder_process(jpeg_decoder_handle_t h, const jpeg_decode_cfg_t *c, const uint8_t *in, size_t n, uint8_t *out, size_t outn, uint32_t *got)
{
    int w = (WALL_W + 15) & ~15;
    uint16_t *p = (uint16_t *)out;
    photo_no++;
    for (int y = 0; y < WALL_H; y++) {
        for (int x = 0; x < w; x++) {
            int r = 40 + (x * 150 / w) + ((x / 37 + y / 29 + photo_no) % 5) * 8;
            int g = 150 - y * 110 / WALL_H + ((x / 53) % 3) * 12 + (photo_no % 3) * 20;
            int b = 190 - y * 150 / WALL_H + ((y / 41) % 4) * 9;
            r = r > 255 ? 255 : r; g = g < 0 ? 0 : g > 255 ? 255 : g; b = b < 0 ? 0 : b;
            p[(size_t)y * w + x] = (uint16_t)((r >> 3) << 11 | (g >> 2) << 5 | (b >> 3));
        }
    }
    return 0;
}

/* the feed's own code, with its tasks left out: the script calls what they would */
#include "feed.c"

/* ------------------------------------------------------------------ the script's tools */

static void save(const char *name, const uint16_t *px)
{
    char path[256];
    snprintf(path, sizeof path, "out/%s.ppm", name);
    FILE *f = fopen(path, "wb");
    fprintf(f, "P6\n%d %d\n255\n", WALL_W, WALL_H);
    for (int i = 0; i < WALL_W * WALL_H; i++) {
        uint16_t p = px[i];
        uint8_t rgb[3] = {(uint8_t)((p >> 11) * 255 / 31), (uint8_t)(((p >> 5) & 63) * 255 / 63), (uint8_t)((p & 31) * 255 / 31)};
        fwrite(rgb, 1, 3, f);
    }
    fclose(f);
}

/* SIM_FRAMES=file: a line per frame drawn, the time and a sum over every pixel on the screen then, and the script
 * goes on with a few hundred touches all over the panels. Two runs that must show the same (run.sh check: a panel
 * with and without the picture it keeps of its rows, kit_panel) are compared by these lines; SIM_SHOT_AT=ms saves
 * the screen as it is at that time (out/at-<ms>.ppm), to look at a frame that differs. */
static FILE *frames_to;
static uint32_t shot_at;

static void frame_drawn(void)
{
    uint32_t h = 2166136261u;
    for (int i = 0; i < WALL_W * WALL_H; i++) h = (h ^ fb[i]) * 16777619u;
    fprintf(frames_to, "%u %08x\n", now_ms, h);
}

static int rnd(uint32_t *seed)
{
    *seed = *seed * 1664525u + 1013904223u;
    return (int)(*seed >> 8);
}

static void step(void)
{
    double t0 = cpu_now();
    not_lvgl = 0;
    int frames = C.frames;
    lv_timer_handler();
    double dt = cpu_now() - t0 - not_lvgl;
    C.cpu += dt;
    if (dt > C.worst) C.worst = dt;
    if (frames_to && C.frames != frames) frame_drawn();
    if (shot_at && now_ms >= shot_at) {
        char name[32];
        snprintf(name, sizeof name, "at-%u", now_ms);
        save(name, fb);
        shot_at = 0;
    }
    while (nqueue) {
        sim_job_t j = queue[0];
        memmove(queue, queue + 1, (size_t)(--nqueue) * sizeof j);
        j.fn(j.arg);
    }
    now_ms += 5;
}

static void run(int ms)
{
    for (int i = 0; i < ms / 5; i++) {
        step();
        if (reframe) photo_reframe();   /* the photos' task, here */
    }
}

static void tap(int x, int y)
{
    touch_x = x; touch_y = y; touch_down = true;
    run(80);
    touch_down = false;
    run(60);
}

static void drag(int x0, int y0, int x1, int y1, int ms)
{
    int n = ms / 5;
    touch_x = x0; touch_y = y0; touch_down = true;
    run(40);
    for (int i = 1; i <= n; i++) {
        touch_x = x0 + (x1 - x0) * i / n;
        touch_y = y0 + (y1 - y0) * i / n;
        step();
    }
    run(40);
    touch_down = false;
}

static void shot(const char *name)
{
    save(name, fb);
    int bad = 0;
    for (int i = 0; i < WALL_W * WALL_H; i++) bad += fb[i] == 0xF81F;
    if (bad) printf("!!! %s: %d pixels were never drawn\n", name, bad);
}

static void reset(void) { memset(&C, 0, sizeof C); }

/* what the stretch since reset() cost: frames, and per frame the pixels touched as a share of the screen */
static void report(const char *what)
{
    double scr = (double)WALL_W * WALL_H;
    int f = C.frames ? C.frames : 1;
    printf("%-44s %4d frames  %7.1f ms (%5.2f a frame, worst %5.1f)  per frame: fill %5.2f  copy %5.2f  blend %5.2f  sent %5.2f screens\n",
           what, C.frames, C.cpu, C.cpu / f, C.worst, C.fill / scr / f, C.copy / scr / f, C.blend / scr / f, C.flushed / scr / f);
}

static lv_obj_t *find_in(lv_obj_t *o, const lv_obj_class_t *cls, int *skip)
{
    if (lv_obj_has_flag(o, LV_OBJ_FLAG_HIDDEN)) return NULL;
    if (lv_obj_check_type(o, cls) && (*skip)-- == 0) return o;
    for (uint32_t i = 0; i < lv_obj_get_child_count(o); i++) {
        lv_obj_t *r = find_in(lv_obj_get_child(o, i), cls, skip);
        if (r) return r;
    }
    return NULL;
}

/* the nth object of a class on the screen or over it */
static lv_obj_t *find(const lv_obj_class_t *cls, int nth)
{
    int skip = nth;
    lv_obj_t *r = find_in(lv_screen_active(), cls, &skip);
    if (!r) r = find_in(lv_layer_top(), cls, &skip);
    return r;
}

static void center(lv_obj_t *o, int *x, int *y)
{
    lv_area_t a;
    lv_obj_get_coords(o, &a);
    *x = (a.x1 + a.x2) / 2;
    *y = (a.y1 + a.y2) / 2;
}

/* the label that says this, on the ringing screen, in a panel, then on the screen under it; nth: the one after that
 * many others */
static lv_obj_t *find_text(const char *text, int nth)
{
    lv_obj_t *tops[3] = {lv_layer_sys(), kit_panel_open() ? kit_panel_layer() : lv_layer_top(), lv_screen_active()};
    for (int t = 0; t < 3; t++) {
        lv_obj_t *l;
        for (int i = 0;; i++) {
            int skip = i;
            if (!(l = find_in(tops[t], &lv_label_class, &skip))) break;
            if (!strcmp(lv_label_get_text(l), text) && nth-- == 0) return l;
        }
    }
    return NULL;
}

/* a tap on it, or beside it by so much; said when there is no such label, for the script counts on it */
static bool tap_text(const char *text, int nth, int dx)
{
    lv_obj_t *l = find_text(text, nth);
    if (!l) {
        printf("!!! no \"%s\" to tap\n", text);
        return false;
    }
    int x, y;
    center(l, &x, &y);
    tap(x + dx, y);
    return true;
}

/* the corner of a Home tile, where the rest of its thing opens: to the right of its name, at the tile's edge */
static void tap_corner(const char *name)
{
    lv_obj_t *l = find_text(name, 0);
    if (!l) {
        printf("!!! no tile \"%s\"\n", name);
        return;
    }
    lv_area_t a;
    lv_obj_get_coords(l, &a);
    tap(a.x1 - P(54) + P(285) - P(34), (a.y1 + a.y2) / 2);
}

static void new_photo(void)
{
    wall_photo_t p = FEED->photos[photo_no % (FEED->nphotos ? FEED->nphotos : 1)];
    photo_setup();
    show_photo(&p);
}

/* ------------------------------------------------------------------ the script */

int main(int argc, char **argv)
{
    const char *only = argc > 1 ? argv[1] : "";
    verbose = !strcmp(only, "-v");
    if (getenv("SIM_LOG")) sim_quiet = 0;   /* the firmware's own log lines as well */
    if (getenv("SIM_FRAMES")) frames_to = fopen(getenv("SIM_FRAMES"), "w");
    if (getenv("SIM_SHOT_AT")) shot_at = (uint32_t)atoi(getenv("SIM_SHOT_AT"));
    if (getenv("SIM_KEEP")) kit_panel_keep(atoi(getenv("SIM_KEEP")) != 0);
    if (getenv("SIM_CULL")) kit_panel_cull(atoi(getenv("SIM_CULL")) != 0);
    lv_init();
    lv_tick_set_cb(tick);
    fb = calloc((size_t)WALL_W * WALL_H, 2);
    disp = lv_display_create(WALL_W, WALL_H);
    size_t bytes = (size_t)WALL_W * WALL_H * 2;
    lv_display_set_buffers(disp, malloc(bytes), malloc(bytes), bytes, LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_set_flush_cb(disp, flush);
    lv_display_add_event_cb(disp, on_render, LV_EVENT_RENDER_START, NULL);
    indev = lv_indev_create();
    lv_indev_set_type(indev, LV_INDEV_TYPE_POINTER);
    lv_indev_set_read_cb(indev, touch_read);

    memset(&S, 0, sizeof S);
    strcpy(S.ssid, "Home");
    strcpy(S.server, "https://start.example.net");
    strcpy(S.token, "x");
    strcpy(S.user, "morgan");
    S.night_from = S.night_to = 0;
    S.day_bright = 90; S.night_bright = 12; S.volume = 70; S.auto_update = true; S.snooze_min = 9;
    S.alarms[0] = (wall_alarm_t){.hour = 7, .minute = 0, .days = 0x3e, .on = true, .label = "Weekdays"};
    setenv("TZ", "EST5EDT,M3.2.0,M11.1.0", 1);
    tzset();

    feed_init();
    alarm_start();
    ui_start(disp);
    run(200);

    reset();
    fetch_once();
    views_poll();
    run(300);
    report("the first feed");
    reset();
    new_photo();
    run(1500);
    report("a photo fades in");
    shot("wall");

    reset();
    run(10000);
    report("the wall left alone, 10 s");

    reset();
    fetch_once();
    views_poll();
    run(300);
    report("the next feed, nothing new in it");

    /* the bar, then Settings */
    reset();
    tap(WALL_W / 2, WALL_H / 2 - P(160));
    run(300);
    report("a tap on the photo: the bar");
    shot("bar");
    reset();
    ui_show_settings();
    run(400);
    report("Settings opens");
    shot("settings");

    reset();
    run(5000);
    report("Settings left open, 5 s");

    int x, y;
    reset();
    drag(WALL_W / 2, WALL_H * 3 / 4, WALL_W / 2, WALL_H / 4, 400);
    run(1200);
    report("Settings scrolled up (a drag and its glide)");
    shot("settings-scrolled");
    reset();
    drag(WALL_W / 2, WALL_H / 4, WALL_W / 2, WALL_H * 3 / 4, 400);
    run(1200);
    report("Settings scrolled back");

    lv_obj_t *sl = find(&lv_slider_class, 0);
    if (sl) {
        lv_area_t a;
        lv_obj_get_coords(sl, &a);
        reset();
        drag(a.x1 + 40, (a.y1 + a.y2) / 2, a.x2 - 40, (a.y1 + a.y2) / 2, 600);
        run(200);
        report("the brightness slider dragged across");
    }
    lv_obj_t *sw = find(&lv_switch_class, 0);
    if (sw) {
        center(sw, &x, &y);
        reset();
        tap(x, y);
        run(400);
        report("the 24-hour switch tapped");
        tap(x, y);
        run(400);
    }
    /* a list that drops down (LVGL draws it through a see-through layer, for its round corners), and one of it picked */
    lv_obj_t *dd = find(&lv_dropdown_class, 0);
    if (dd) {
        center(dd, &x, &y);
        reset();
        tap(x, y);
        run(400);
        report("the night's first hour dropped down");
        shot("settings-dropdown");
        tap(x, y + P(140));
        run(400);
        if (lv_dropdown_get_selected(dd) == 0) printf("!!! no hour picked from the list\n");
        lv_dropdown_set_selected(dd, 0);
        lv_obj_send_event(dd, LV_EVENT_VALUE_CHANGED, NULL);
        run(200);
    }
    /* the display's own photos: the kinds, the albums and the smart albums of ioPix, two albums picked and one put back */
    if (tap_text("Choose the albums", 0, 0)) {
        run(400);
        report("Photos opens");
        shot("photos");
        if (!find_text("As the start page says (2 albums)", 0)) printf("!!! Photos does not say what the start page has\n");
        tap_text("Art (48)", 0, 0);
        run(300);
        tap_text("The dog", 0, 0);
        run(300);
        tap_text("Hikes (377)", 0, 0);
        run(300);
        tap_text("Art (48)", 0, 0);
        run(300);
        shot("photos-picked");
        tap_text("My favorites", 0, 0);
        run(300);
        shot("photos-favorites");
        tap_text("As the start page says (2 albums)", 0, 0);
        run(300);
        reset();
        ui_show_settings();
        run(400);
    }
    /* what is set once is on a page of its own, reached from the end of Settings */
    lv_obj_t *open = find_text("Open", 0);
    if (open) {
        lv_obj_scroll_to_view_recursive(lv_obj_get_parent(lv_obj_get_parent(open)), LV_ANIM_OFF);   /* its row */
        run(300);
        shot("settings-end");
        reset();
        tap_text("Open", 0, 0);
        run(400);
        report("Wi-Fi and sign-in opens");
        shot("settings-connection");
    } else printf("!!! no way to Wi-Fi and sign-in in Settings\n");
    reset();
    kit_close_panel();
    run(300);
    report("Settings closes");

    /* the other panels */
    reset();
    ui_open_alarms();
    run(300);
    report("Alarms opens");
    shot("alarms");
    kit_close_panel();
    reset();
    ui_open_timers();
    run(300);
    report("Timers opens");
    timer_add(300, "");
    reset();
    run(5000);
    report("Timers open with one running, 5 s");
    shot("timers");
    /* one of the family's, started elsewhere: listed here within seconds, and gone when it is stopped there */
    sim_timers_file = "timers.json";
    run(11000);
    shot("timers-family");
    if (!TIMER[1].on || TIMER[1].id != 7) printf("!!! the family's timer is not listed\n");
    timer_more(1, 60);
    run(300);
    sim_timers_file = "timers-none.json";
    run(9000);
    if (TIMER[1].on) printf("!!! a timer stopped elsewhere still runs here\n");
    if (!TIMER[0].on) printf("!!! this display's own timer went with it\n");
    sim_timers_file = NULL;
    kit_close_panel();
    timer_cancel(0);
    run(1200);
    /* two timers end one after the other: the first rings with a minute more to give it, not an alarm's snooze; the
       second waits and rings when the first is stopped */
    timer_add(2, "Eggs");
    timer_add(3, "Pasta");
    run(4500);
    shot("timer-rings");
    if (!alarm_ringing() || !find_text("Eggs timer", 0)) printf("!!! the timer that ended does not ring\n");
    if (!find_text("+1 min", 0) || find_text("Snooze 9 min", 0)) printf("!!! a ringing timer is not offered a minute more\n");
    alarm_stop();
    run(1500);
    if (!alarm_ringing() || !find_text("Pasta timer", 0)) printf("!!! the timer that ended meanwhile does not ring after it\n");
    alarm_stop();
    run(1500);
    if (alarm_ringing() || timer_any()) printf("!!! a timer is left after both rang\n");
    /* by voice: what was heard after "Jarvis", and what the display did of it (the clock stands at a Monday morning) */
    {
        static const struct { const char *heard, *said; } SAID[] = {
            {"Set a timer for ten minutes for the pasta.", "A timer of 10 minutes for pasta"},
            {"cancel the timer", "The timer is cancelled"},
            {"Stop the timer.", "No timer is running"},
            {"Set an alarm for 6:45 a.m. on weekdays", "An alarm for 6:45 AM on weekdays"},
            {"set a swim alarm for 7 pm on Friday", "An alarm for 7:00 PM on Friday, swim"},
            {"what alarms are set", "Alarms: 7:00 AM on weekdays, 6:45 AM on weekdays, 7:00 PM on Friday"},
            {"cancel the alarm", "Which one? Say its time: 7:00 AM on weekdays, 6:45 AM on weekdays, 7:00 PM on Friday"},
            {"cancel the 6 45 alarm", "The 6:45 AM alarm is cancelled"},
            {"cancel the seven pm alarm", "The 7:00 PM alarm is cancelled"},
            {"turn on the kitchen light", NULL},
        };
        for (size_t i = 0; i < sizeof SAID / sizeof SAID[0]; i++) {
            char said[400];
            bool here = alarm_by_voice(SAID[i].heard, said, sizeof said);
            if (here != (SAID[i].said != NULL) || (here && strcmp(said, SAID[i].said))) printf("!!! \"%s\": %s\n", SAID[i].heard, here ? said : "not for the display");
        }
        ui_open_alarms();
        run(300);
        shot("alarms-by-voice");
        kit_close_panel();
        run(200);
    }
    reset();
    ui_open_add();
    run(300);
    report("Add opens");
    lv_obj_t *kb = find(&lv_keyboard_class, 0);
    if (kb) {
        lv_area_t a;
        lv_obj_get_coords(kb, &a);
        reset();
        for (int i = 0; i < 8; i++) tap(a.x1 + (a.x2 - a.x1) * (2 + i) / 12, a.y1 + (a.y2 - a.y1) * 3 / 8);
        report("eight keys typed");
        touch_x = a.x1 + (a.x2 - a.x1) * 5 / 12; touch_y = a.y1 + (a.y2 - a.y1) * 3 / 8; touch_down = true;
        run(80);
        shot("add-key-down");
        touch_down = false;
        run(60);
    }
    shot("add");
    kit_close_panel();
    run(200);
    reset();
    ui_open_event(&FEED->today[1]);
    run(300);
    report("an event opens");
    shot("event");
    kit_close_panel();
    run(200);

    /* the views */
    views_poll();
    run(100);
    reset();
    drag(WALL_W * 3 / 4, WALL_H / 2, WALL_W / 4, WALL_H / 2, 200);
    run(1500);
    report("a swipe to the first view: the house");
    shot("view-home");

    /* the house: a light tapped, a tile's slider, a thing whole (a purifier, a thermostat, a light, a blind), and
     * what the display shows chosen anew */
    reset();
    tap_text("Counter", 0, 0);
    run(300);
    report("a light tapped");
    reset();
    {
        lv_obj_t *sl = find(&lv_slider_class, 0);
        if (sl) {
            lv_area_t a;
            lv_obj_get_coords(sl, &a);
            drag(a.x1 + (a.x2 - a.x1) * 7 / 10, (a.y1 + a.y2) / 2, a.x1 + (a.x2 - a.x1) / 4, (a.y1 + a.y2) / 2, 300);
            run(300);
            report("a light's brightness dragged");
        }
    }
    shot("home-tapped");
    reset();
    drag(WALL_W / 2, WALL_H - P(160), WALL_W / 2, P(260), 300);
    run(1200);
    report("the house scrolled");
    shot("home-scrolled");
    drag(WALL_W / 2, P(260), WALL_W / 2, WALL_H - P(60), 300);
    run(1200);
    reset();
    tap_corner("Purifier");
    run(400);
    report("a purifier opens");
    shot("home-purifier");
    drag(WALL_W / 2, WALL_H - P(160), WALL_W / 2, P(200), 300);
    run(1000);
    shot("home-purifier-scrolled");
    kit_close_panel();
    run(200);
    reset();
    tap_text("Thermostat", 0, 0);
    run(400);
    report("the thermostat opens");
    shot("home-thermostat");
    tap_text("+", 0, 0);
    run(300);
    tap_text("Cool", 0, 0);
    run(300);
    shot("home-thermostat-set");
    kit_close_panel();
    run(200);
    tap_corner("Lamp");
    run(400);
    shot("home-light");
    kit_close_panel();
    run(200);
    tap_corner("Blind");
    run(400);
    shot("home-blind");
    kit_close_panel();
    run(200);
    reset();
    tap_text("Choose", 0, 0);
    run(400);
    report("Choose opens");
    shot("home-choose");
    reset();
    tap_text("Single things", 1, 0);
    run(400);
    report("a room's things");
    shot("home-room");
    tap_text("On this display", 2, 0);
    run(300);
    tap_text("A tap switches it", 0, 0);
    run(300);
    drag(WALL_W / 2, WALL_H - P(160), WALL_W / 2, P(200), 300);
    run(1000);
    shot("home-room-scrolled");
    tap_text("All rooms", 0, 0);
    run(400);
    shot("home-choose-again");
    tap_text("Single things", 3, 0);
    run(400);
    shot("home-no-room");
    kit_close_panel();
    run(200);
    /* a display that shows nothing yet */
    sim_home_file = "ha-display-empty.json";
    ui_home_fetch(NULL);
    run(300);
    shot("home-empty");
    sim_home_file = "ha-display.json";
    ui_home_fetch(NULL);
    run(300);

    for (int i = 0; i < VIEWS && ui_views_showing(); i++) {
        reset();
        drag(WALL_W * 3 / 4, WALL_H / 2, WALL_W / 4, WALL_H / 2, 200);
        run(1500);
        if (!ui_views_showing()) break;
        char name[40];
        snprintf(name, sizeof name, "a swipe to view %d", i + 2);
        report(name);
        snprintf(name, sizeof name, "view-%d", i + 2);
        shot(name);
        seen[nseen] = malloc((size_t)WALL_W * WALL_H * 2);
        memcpy(seen[nseen++], fb, (size_t)WALL_W * WALL_H * 2);
        if (i == 2) {
            /* the headlines: one of the list opened, with its own text when it has come */
            int x = WALL_W - P(48) - P(200), y = P(150) + P(60);
            tap(x, y);
            run(600);
            shot("news-article");
            if (!kit_panel_open() || !find_text("The Kitchen Bench", 0)) printf("!!! a headline tapped does not open\n");
            /* the code to go on with it on a phone, at the article's end */
            lv_obj_t *code = find(&lv_qrcode_class, 0);
            if (code) {
                lv_obj_scroll_to_view_recursive(code, LV_ANIM_OFF);
                run(300);
                shot("news-article-code");
            } else printf("!!! an article without its code\n");
            kit_close_panel();
            run(200);
            tap(P(48) + P(200), P(150) + P(200));
            run(800);
            shot("news-lead");
            if (!kit_panel_open() || !find_text("21 min ago  ·  Dana Whitfield", 0)) printf("!!! the newest one does not open\n");
            kit_close_panel();
            run(200);
        }
        if (i == 0) {
            /* the calendar: a day tapped, the month after and the one after that, a day of the month before it,
               an event opened, one added for a day of the month, and back to the weeks from this one */
            int cw = (WALL_W - 2 * P(48)) / 7, top = P(150) + P(24), ch = (WALL_H - P(150) - P(56) - P(24)) / 5;
            tap(P(48) + 6 * cw + cw / 2, top + ch / 2);          /* Saturday the 28th */
            run(300);
            shot("month-day");
            if (!kit_panel_open() || !find_text("Saturday, November 28", 0)) printf("!!! the day tapped does not open\n");
            if (tap_text("Swim meet", 0, 0)) {
                run(400);
                shot("month-event");
                if (!find_text("Leo", 0)) printf("!!! the event opened does not say whose it is\n");
                kit_close_panel();
                run(200);
            }
            tap_text(LV_SYMBOL_RIGHT, 0, 0);
            run(400);
            shot("month-next");
            if (strcmp(ui_month_title(), "December 2026")) printf("!!! after the weeks ahead comes %s\n", ui_month_title());
            tap_text(LV_SYMBOL_RIGHT, 0, 0);
            run(400);
            shot("month-six-weeks");
            if (strcmp(ui_month_title(), "January 2027")) printf("!!! then comes %s\n", ui_month_title());
            ch = (WALL_H - P(150) - P(56) - P(24)) / 6;
            tap(P(48) + 4 * cw + cw / 2, top + ch / 2);          /* Thursday, December 31: the month before */
            run(400);
            if (strcmp(ui_month_title(), "December 2026")) printf("!!! a day of the month before does not turn to it\n");
            ch = (WALL_H - P(150) - P(56) - P(24)) / 5;
            tap(P(48) + 4 * cw + cw / 2, top + 4 * ch + ch / 2);   /* and there it opens */
            run(400);
            if (!find_text("New Year's Eve", 0)) printf("!!! the day does not say what is on it\n");
            if (tap_text("Add an event", 0, 0)) {
                run(500);
                shot("month-add");
                if (!find_text("Thu 31 December", 0)) printf("!!! the event is not added for the day tapped\n");
                kit_close_panel();
                run(200);
            }
            tap_text(LV_SYMBOL_LEFT, 0, 0);
            run(400);
            if (strcmp(ui_month_title(), "November 2026")) printf("!!! a month back is %s\n", ui_month_title());
            shot("month-back");
            tap_text("Today", 0, 0);
            run(400);
            if (strcmp(ui_month_title(), "Nov 22 – Dec 26")) printf("!!! Today goes to %s\n", ui_month_title());
        }
    }
    report("a swipe back to the wall");
    shot("wall-again");
    /* every view once more: its parts were kept, and it looks as it did (but for the minute of its clock) */
    drag(WALL_W * 3 / 4, WALL_H / 2, WALL_W / 4, WALL_H / 2, 200);
    run(1500);
    for (int i = 0; i < nseen && ui_views_showing(); i++) {
        reset();
        drag(WALL_W * 3 / 4, WALL_H / 2, WALL_W / 4, WALL_H / 2, 200);
        run(1500);
        if (!ui_views_showing()) break;
        char name[40];
        snprintf(name, sizeof name, "a swipe to view %d again", i + 2);
        report(name);
        int other = 0;
        for (int p = 0; p < WALL_W * WALL_H; p++) other += fb[p] != seen[i][p];
        if (other > WALL_W * WALL_H / 100) {
            printf("!!! view %d come back to is not as it was: %d pixels differ\n", i + 2, other);
            snprintf(name, sizeof name, "view-%d-again", i + 2);
            shot(name);
        }
        free(seen[i]);
    }
    ui_views_home();
    run(600);
    /* the wall at rest: left alone a minute it is a photo frame, and the touch that ends that is not a tap on the
       wall; in the night's hours it is a large clock */
    FRAME_MIN = 1;
    int alerts = FEED->nalerts;
    FEED->nalerts = 0;   /* while the house has something to say the wall stays */
    run(62000);
    shot("frame");
    if (!ui_rest_framed()) printf("!!! the wall left alone is no photo frame\n");
    if (!for_frame) printf("!!! the photo frame's photo is shaded as the wall's\n");
    if (find_text("Week", 0)) printf("!!! the wall's own parts show in the photo frame\n");
    tap(P(190), P(297));   /* where Week is */
    run(400);
    if (ui_rest_framed() || !find_text("TOMORROW", 0)) printf("!!! a touch on the photo frame does not just bring the wall back\n");
    if (for_frame) printf("!!! back from the photo frame, the photo is not shaded for the wall\n");
    shot("wall-after-frame");
    FRAME_MIN = 0;
    FEED->nalerts = alerts;
    /* The night's hours: the screen is off. A touch lights it at the night's brightness and shows the large clock,
       and is not a tap on the wall; a touch on the clock brings the wall, and half a minute after the last touch
       the screen is off again. */
    S.night_from = 9;
    S.night_to = 11;
    /* two alarms on, 7:00 on weekdays and one for once: under the clock, the one that rings next first */
    wall_alarm_t alarms_were[ALARMS];
    memcpy(alarms_were, S.alarms, sizeof alarms_were);
    memset(S.alarms, 0, sizeof S.alarms);
    S.alarms[0] = (wall_alarm_t){.hour = 7, .minute = 0, .days = 0x3e, .on = true};
    S.alarms[2] = (wall_alarm_t){.hour = 13, .minute = 30, .on = true};
    run(32000);
    if (backlight != 0) printf("!!! at night the screen is not off (%d)\n", backlight);
    /* the wall's own clock says the same under it: the night's is the second of the two */
    char at[8] = "";
    for (int m = 0; m < 10 && !find_text(at, 0); m++) snprintf(at, sizeof at, "10:0%d", m);
    tap(P(190), P(297));   /* where Week is */
    run(400);
    shot("night");
    if (backlight != S.night_bright) printf("!!! a touch at night lights the screen at %d, not at the night's %d\n", backlight, S.night_bright);
    if (!find_text(at, 1)) printf("!!! a touch at night shows no large clock\n");
    if (!find_text("TODAY", 0)) printf("!!! the touch that lit the screen was a tap on the wall too\n");
    lv_obj_t *first = find_text(LV_SYMBOL_BELL "  1:30 PM", 0), *second = find_text(LV_SYMBOL_BELL "  7:00 AM  weekdays", 0);
    if (!first || !second) printf("!!! the night's clock does not say the alarms that are on\n");
    else {
        int x1, y1, x2, y2;
        center(first, &x1, &y1);
        center(second, &x2, &y2);
        if (x1 >= x2) printf("!!! under the night's clock the alarm that rings next is not first\n");
    }
    /* all four on: they take a second row, and the clock makes room */
    S.alarms[1] = (wall_alarm_t){.hour = 8, .minute = 30, .days = 0x41, .on = true};
    S.alarms[3] = (wall_alarm_t){.hour = 12, .minute = 0, .days = 0x2a, .on = true};
    run(1200);
    shot("night-alarms");
    if (!find_text(LV_SYMBOL_BELL "  12:00 PM  Mon Wed Fri", 0) || !find_text(LV_SYMBOL_BELL "  8:30 AM  weekends", 0)) printf("!!! four alarms on are not all under the night's clock\n");
    S.alarms[1].on = S.alarms[3].on = false;
    run(18000);
    tap(P(190), P(297));
    run(400);
    shot("night-wall");
    if (find_text(LV_SYMBOL_BELL "  1:30 PM", 0)) printf("!!! a touch on the night's clock does not bring the wall\n");
    if (!find_text("TODAY", 0)) printf("!!! the touch that ended the night's clock was a tap on the wall too\n");
    if (backlight != S.night_bright) printf("!!! the wall at night is lit at %d, not at the night's %d\n", backlight, S.night_bright);
    run(20000);
    if (backlight == 0) printf("!!! the screen went off less than half a minute after the last touch\n");
    run(12000);
    if (backlight != 0) printf("!!! half a minute after the last touch at night the screen is not off (%d)\n", backlight);
    /* the wall instead of the clock: the touch lights the wall, and the next one is a tap on it */
    NIGHT_WALL = 1;
    run(1200);
    tap(P(190), P(297));
    run(400);
    if (backlight != S.night_bright) printf("!!! with the wall chosen, a touch at night lights the screen at %d\n", backlight);
    if (find_text(LV_SYMBOL_BELL "  1:30 PM", 0)) printf("!!! with the wall chosen, a touch at night shows the clock\n");
    if (!find_text("TODAY", 0)) printf("!!! with the wall chosen, the touch that lit the screen was a tap on it too\n");
    tap(P(190), P(297));
    run(600);
    if (find_text("TODAY", 0)) printf("!!! the wall lit at night does not take a tap\n");
    tap(P(90), P(297));   /* and back to today, as the script goes on from there */
    run(600);
    if (!find_text("TODAY", 0)) printf("!!! the wall is not back on today\n");
    NIGHT_WALL = 0;
    memcpy(S.alarms, alarms_were, sizeof alarms_were);
    S.night_from = S.night_to = 0;
    run(1200);
    reset();
    drag(WALL_W * 3 / 4, WALL_H / 2, WALL_W / 4, WALL_H / 2, 200);
    run(1500);
    drag(WALL_W * 3 / 4, WALL_H / 2, WALL_W / 4, WALL_H / 2, 200);
    run(1500);
    reset();
    fetch_once();
    views_poll();
    run(300);
    report("a feed while a view shows");
    ui_views_home();
    run(300);

    reset();
    new_photo();
    run(1500);
    report("the next photo fades in");

    /* the week, and a task ticked */
    reset();
    lv_obj_t *l = NULL;
    for (int i = 0; (l = find(&lv_label_class, i)); i++) {
        if (!strcmp(lv_label_get_text(l), "Week")) break;
    }
    if (l) {
        center(l, &x, &y);
        tap(x, y);
        run(300);
        report("a tap on Week");
        shot("week");
        reset();
        drag(P(300), WALL_H - P(120), P(300), P(320), 300);
        run(1000);
        report("the week scrolled");
    }
    /* the corners: two photos in a row, no photo (the sky), a panel and a view over the sky, black */
    new_photo();
    run(300);
    new_photo();
    run(100);
    shot("edge-two-photos-fading");
    run(1500);
    shot("edge-two-photos");
    ui_lock();
    ui_wall_photo(NULL, NULL, "", true);
    has_shown = false;
    ui_unlock();
    run(300);
    shot("edge-sky");
    ui_show_settings();
    run(300);
    shot("edge-sky-settings");
    kit_close_panel();
    run(200);
    drag(WALL_W * 3 / 4, WALL_H / 2, WALL_W / 4, WALL_H / 2, 200);
    run(600);
    shot("edge-sky-view");
    new_photo();
    run(1500);
    shot("edge-view-photo");
    drag(WALL_W / 4, WALL_H / 2, WALL_W * 3 / 4, WALL_H / 2, 200);
    run(600);
    shot("edge-back-from-view");
    strcpy(FEED->bg, "black");
    ui_wall_photo(NULL, NULL, "", true);
    ui_wall_feed_changed();
    run(300);
    shot("edge-black");
    strcpy(FEED->bg, "photos");
    ui_wall_feed_changed();
    run(100);
    shot("edge-sky-again");
    new_photo();
    run(400);
    shot("edge-photo-over-sky-fading");
    run(1200);
    ui_show_settings();
    run(300);
    drag(WALL_W / 2, WALL_H * 3 / 4, WALL_W / 2, WALL_H / 4, 200);
    run(1500);
    lv_obj_scroll_to_y(lv_obj_get_child(lv_obj_get_child(kit_panel_layer(), 0), 1), 4000, LV_ANIM_OFF);
    run(1200);
    shot("settings-bottom");
    kit_close_panel();
    run(300);
    /* a photo that comes while Settings is open */
    ui_show_settings();
    run(300);
    reset();
    new_photo();
    run(1500);
    report("a photo comes while Settings is open");
    shot("settings-new-photo");
    kit_close_panel();
    run(300);
    /* a task ticked, a switch tapped: only their own parts */
    reset();
    FEED->tasks[0].done = true;
    ui_wall_feed_changed();
    run(200);
    report("a task ticked");
    reset();
    FEED->temp++;
    ui_wall_feed_changed();
    run(200);
    report("one degree warmer");
    shot("edge-end");
    /* a timer running on the wall, 5 s */
    timer_add(300, "Tea");
    run(1200);
    reset();
    run(5000);
    report("a timer running on the wall, 5 s");
    shot("edge-timer");
    /* a minute passes */
    reset();
    run(61000);
    report("a minute on the wall (61 s)");
    (void)only;
    if (!frames_to) return 0;

    /* the check's own part: the panels scrolled, dragged and tapped all over, a few hundred times; every frame of it
     * is compared in step() */
    uint32_t seed = 12345;
#define RND(n) (rnd(&seed) % (n))
    timer_add(900, "Eggs");
    for (int i = 0; i < 400; i++) {
        if (!kit_panel_open() || i % 80 == 0) {
            if (ui_views_showing()) ui_views_home();
            ui_show_wall();
            run(100);
            switch (i / 80 % 5) {
            case 0: ui_show_settings(); break;
            case 1: ui_open_timers(); break;
            case 2: ui_open_alarms(); break;
            case 3: ui_open_add(); break;
            default: ui_open_event(&FEED->today[1]); break;
            }
            run(200);
        }
        int kind = RND(10);
        int x0 = WALL_W / 8 + RND(WALL_W * 3 / 4), y0 = WALL_H / 5 + RND(WALL_H * 7 / 10);
        if (kind < 6) {          /* a scroll, short or long, slow or flicked, at times let go before it ends */
            int y1 = y0 + RND(WALL_H) - WALL_H / 2;
            drag(x0, y0, x0, y1 < 0 ? 0 : y1 >= WALL_H ? WALL_H - 1 : y1, 60 + RND(500));
            run(RND(4) ? 60 + RND(900) : 10);
        } else if (kind < 9) {   /* a tap wherever: a switch, a button, a chip, a field, nothing */
            tap(x0, y0);
            run(RND(600));
        } else {                 /* a drag sideways: a slider when on one */
            int x1 = x0 + RND(WALL_W / 2) - WALL_W / 4;
            drag(x0, y0, x1 < 0 ? 0 : x1 >= WALL_W ? WALL_W - 1 : x1, y0, 100 + RND(300));
            run(200);
        }
        if (i % 40 == 39) fetch_once();   /* and the minute's feed behind it */
    }
    fclose(frames_to);
    return 0;
}
