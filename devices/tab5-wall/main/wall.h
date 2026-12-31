/* The wall display for an M5Stack Tab5 or a Waveshare ESP32-P4-WIFI6-Touch-LCD-7B (board.h): what the parts share.
 *
 * main.c      starts everything
 * settings.c  what is kept across restarts (NVS): Wi-Fi, the start page's address and the device's app password,
 *             the clock, the night, alarms, volume
 * net.c       Wi-Fi through the ESP32-C6, the clock from the network (SNTP)
 * api.c       HTTP to the start page with the device's app password
 * feed.c      the start page's wall feed (/api/wall/feed) every minute, and its photos (/api/wall/photo/<id>.jpg),
 *             decoded by the P4's JPEG engine
 * ui*.c       the screens (LVGL): the wall, the views a swipe away from it, setting up, settings, the panels that
 *             open over the wall
 * alarm.c     timers and alarms, and the sound (the board's speaker)
 * voice.c     "Jarvis": the microphone, the wake word, a question for Home Assistant by way of the start page
 * ota.c       a newer firmware from GitHub, over the air
 * power.c     the battery's level, on a board that measures it
 * boot.c      what stopped the last start, shown on the screen
 *
 * LVGL is not thread-safe: every LVGL call outside its own callbacks happens between ui_lock() and ui_unlock().
 */
#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <time.h>
#include "lvgl.h"

#include "board.h"

/* The screens are laid out for the Tab5's 1280 × 720; P() brings a size to this board's screen (the 7B's 1024 × 600:
 * four fifths). Fonts take their size the same way (font_text and the others). */
#define WALL_W BOARD_W
#define WALL_H BOARD_H
#define P(n) ((n) * WALL_W / 1280)

/* ------------------------------------------------------------------ settings.c */

#define ALARMS 4

typedef struct {
    uint8_t hour, minute;
    uint8_t days;   /* bit 0 Sunday … bit 6 Saturday; 0: once, the next time it comes */
    bool on;
    char label[24];
} wall_alarm_t;

typedef struct {
    uint32_t version;
    char ssid[33];
    char wifi_pass[65];
    char server[128];      /* "http://192.168.1.20:8600" */
    char token[160];       /* the device's ioStart app password */
    char user[64];         /* whose it is */
    char tz[64];           /* the time zone (IANA) asked of the start page; "" its own */
    char posix[64];        /* the last POSIX TZ string it gave, so the clock is right before the network is up */
    bool clock24;
    bool flip;             /* landscape the other way round (the USB-C port on the other side) */
    uint8_t night_from, night_to;  /* hours; the same: no night */
    uint8_t day_bright, night_bright; /* percent; the night's is that of the half minute after a touch */
    uint8_t volume;        /* percent */
    bool auto_update;
    uint16_t snooze_min;
    wall_alarm_t alarms[ALARMS];
} wall_settings_t;

extern wall_settings_t S;
void settings_load(void);
/** After settings_load: the task that writes what settings_save and settings_save_views hand it. */
void settings_start(void);
/** Kept across restarts from here on; the write itself is done by a task of its own, a moment later. */
void settings_save(void);
void settings_forget_sign_in(void);
void settings_reset(void);
/** The views (ui_views.c) not swiped to, a bit each; kept beside the rest, so adding it did not ask for a new set-up. */
extern uint32_t VIEWS_OFF;
void settings_save_views(void);
/** Listening for "Jarvis" (voice.c): 0 off, 1 on, 2 on and just starting. Kept beside the rest, as the views are. A 2
 *  read back at a start means the display stopped while the microphone was starting: it is then off, and says so. */
extern uint8_t VOICE_ON;
/** The day an alarm that rings once waits for, when that is not the next time its hour comes ("on Friday at seven",
 *  by voice): the start of that day, seconds since 1970; 0: none. Kept beside the rest, as the views are. */
extern uint32_t ALARM_DAY[ALARMS];
void settings_save_days(void);
extern bool VOICE_STOPPED;
void settings_save_voice(void);
/** The wall at rest (ui_rest.c): after so many minutes left alone it is a photo frame (0: never), and a touch at
 *  night lights the wall instead of the large clock. Kept beside the rest, as the views are. */
extern uint8_t FRAME_MIN, NIGHT_WALL;
void settings_save_rest(void);

/* ------------------------------------------------------------------ net.c */

typedef enum { NET_OFF, NET_CONNECTING, NET_UP, NET_FAILED } net_state_t;

typedef struct {
    char ssid[33];
    int8_t rssi;
    bool open;
} net_ap_t;

void net_init(void);
void net_connect(const char *ssid, const char *pass);
net_state_t net_state(void);
const char *net_ip(void);
const char *net_why(void);
/** Looks for networks; blocks a few seconds; returns how many it put in out. */
int net_scan(net_ap_t *out, int max);
bool clock_is_set(void);
bool clock_from_network(void);   /* a time server answered; until then the start page's feed sets the clock */
void clock_set_zone(const char *posix);

/* ------------------------------------------------------------------ api.c */

typedef struct {
    int status;            /* HTTP status; < 0: no answer (see why) */
    char *body;            /* NUL-terminated, in PSRAM; free with api_free */
    size_t len;
    char why[96];
    char type[48];         /* its Content-Type */
} api_resp_t;

/** method "GET" / "POST"; body JSON or NULL; max: the most it reads (bytes). Uses S.server and S.token unless
 *  base is given (setting up: an address not saved yet). */
api_resp_t api_request(const char *method, const char *path, const char *body, size_t max, const char *base);
/** The same with an Authorization header of its own ("Basic …": signing in with a name and a password). */
api_resp_t api_request_auth(const char *method, const char *path, const char *body, size_t max, const char *base,
                            const char *authorization);
/** POST of something that is not JSON (a recording): its bytes, its Content-Type, and how long to wait for the answer. */
api_resp_t api_post_data(const char *path, const void *data, size_t len, const char *ctype, size_t max, int timeout_ms);
void api_free(api_resp_t *r);
/** The address as typed ("192.168.1.20:8600", "start.example.com") made a URL; false when it cannot be one. */
bool api_normalize(const char *in, char *out, size_t n);

/* ------------------------------------------------------------------ feed.c */

typedef struct {
    char title[96];
    char place[64];
    char location[160];
    bool all_day;
    time_t s, e;
    char day[11], end_day[11];
    uint32_t color;
    bool has_color;
    /* what a tap on it adds, where ioCalendar has any */
    struct {
        char name[32];
        uint32_t color;
        bool has_color;
    } who[6];              /* the family members it is for */
    int nwho;
    char people[160];      /* the other people on it, "A, B" */
    char calendar[48];
    char notes[400];
    bool recurring;
} wall_event_t;

typedef struct {
    char date[11];
    int n;
    wall_event_t ev[8];
} wall_day_t;

typedef struct {
    char id[24];
    char title[96];
    bool late;
    uint32_t color;
    bool has_color;
    bool done;             /* ticked here; the next feed leaves it out */
} wall_task_t;

typedef struct {
    char id[64];
    char name[48];
    char text[32];
    char domain[24];
    char tap[8];           /* "toggle", "on", or "" when a tap does nothing */
    int on;                /* 1, 0, or -1 when it has no on and off */
} wall_ha_t;

typedef struct {
    time_t t;
    int temp, icon, rain;
    bool wet, has_temp;
} wall_hour_t;

typedef struct {
    char date[11];
    int max, min, icon, rain;
    bool has_temp;
} wall_wday_t;

typedef struct {
    char name[48];
    int in;
    char label[24];
    int turns;
} wall_bday_t;

typedef struct {
    char id[24];
    int year, ago;
} wall_photo_t;

typedef struct {
    bool ok;
    time_t fetched;
    char why[120];
    char zone[64], posix[64];
    bool imperial;
    char bg[8];            /* photos | sky | black */
    int every;             /* seconds per photo */
    char user[48], role[12];

    bool has_weather;
    int temp; bool has_temp;
    char wtext[48]; int wicon; bool wday;
    char place[64];
    char rain_what[8]; time_t rain_from, rain_until; int rain_mode; /* 0 none, 1 from, 2 until, 3 for hours */
    wall_hour_t hours[12]; int nhours;
    wall_wday_t wdays[5]; int nwdays;

    bool has_home;
    wall_ha_t ha[12]; int nha;
    char alerts[3][96]; int nalerts;

    wall_bday_t bdays[6]; int nbdays;

    bool has_today;
    wall_event_t today[12]; int ntoday, today_more;
    bool has_next; wall_event_t next;
    bool has_days;
    wall_day_t days[7]; int ndays;

    bool has_tasks;
    wall_task_t tasks[10]; int ntasks, tasks_more, overdue;

    wall_photo_t photos[24]; int nphotos;
    bool can_add_task, can_add_event, can_fav, can_home;
    bool can_ask;          /* the start page offers Home Assistant's assistant */
} wall_feed_t;

/** The feed the screens show (read it holding the UI lock); never NULL once feed_init ran, and always the same
 *  memory: a new feed is copied into it, so what the wall's rows point at stays where it is. */
extern wall_feed_t *FEED;
/** Before any screen: an empty feed and the task behind feed_run. */
void feed_init(void);
/** Asking the start page, and the photos: once the network is set up. */
void feed_start(void);
/** Ask again now (after a change made here, or a tap on Refresh). */
void feed_refresh(void);
/** Ask again now, and show a photo of the answer at once (other photos were chosen for this display). */
void feed_refresh_photos(void);
/** The next photo now (a tap on the background). */
void feed_next_photo(void);
/** The photo on screen, or NULL. */
const wall_photo_t *feed_current_photo(void);
/** Whether the photo on screen is a favorite (set by a hold). */
bool feed_photo_is_favorite(void);
void feed_set_photo_favorite(bool on);
/** Run fn(arg) on the feed's task (an HTTP call that should not hold up the screen). */
bool feed_run(void (*fn)(void *), void *arg);   /* false: its queue is full and fn will not run (what was set or allocated for it is the caller's to undo) */
/** An event as the start page gives it (the feed's, /api/wall/days'), read into `e`. */
struct cJSON;
void feed_event(const struct cJSON *o, wall_event_t *e);

/* ------------------------------------------------------------------ ui.c and its parts */

void ui_lock(void);
void ui_unlock(void);
void ui_start(lv_display_t *disp);
/** The fonts: text sizes in pixels. */
const lv_font_t *font_text(int px);
const lv_font_t *font_bold(int px);
const lv_font_t *font_light(int px);
/** LVGL's own font, for a symbol (LV_SYMBOL_…) or the keyboard: the nearest size it has. */
const lv_font_t *font_symbols(int px);

void ui_show_setup(void);        /* Wi-Fi, address, sign-in */
void ui_show_setup_why(const char *why); /* the same, saying on the address screen why the display is back there */
void ui_show_wall(void);
void ui_wall_feed_changed(void); /* FEED has other things in it: the parts of the wall that show them are drawn again */
/** A photo just decoded, before the wall has it: darkened where the wall's text is, as much as it is bright there.
 *  Plain work on its pixels, for the photos' task and not the screen's. */
void wall_shade_photo(lv_image_dsc_t *img, bool framed); /* framed: for the photo frame, dark only under its clock */
void wall_far_photo(const lv_image_dsc_t *img, lv_image_dsc_t *far, uint8_t *room); /* the photo as it is behind a view, into room */
/* a new photo to fade in, or there at once; NULL: none. far: the same as it is behind a view, if there is room for one */
void ui_wall_photo(const lv_image_dsc_t *img, const lv_image_dsc_t *far, const char *caption, bool now);
void feed_photo_reframe(void); /* the photo frame began or ended: the photo shown again, shaded for that */
void ui_wall_tick(void);         /* every second: the clock, timers */
void ui_wall_viewing(bool on);   /* a view is over the wall: its own parts go, the photo darkens */

/* the wall at rest: a photo frame when left alone, a large clock for a touch at night (ui_rest.c) */
void ui_rest_init(lv_obj_t *scr);
void ui_rest_tick(void);
bool ui_rest_touched(bool was_dark); /* a finger comes down, on a screen that was off or not; true: the touch was for the wall at rest alone */
bool ui_rest_framed(void);
void ui_rest_try(int what);      /* for the measuring: 1 the photo frame now, 2 the night's clock, 0 neither */
void ui_wall_framed(bool on);    /* the wall's own parts go, the photo stays as it is */
bool ui_wall_photo_covers(void); /* a photo fills the wall */
const char *ui_wall_caption(void); /* what the photo on it is of */
bool ui_wall_showing(void);      /* the wall's screen is the one on, not the set-up's */
bool ui_night(void);             /* the night's hours */

/* the views a swipe away from the wall (ui_views.c) */
#define VIEWS 6
void ui_views_init(lv_obj_t *parent);
void ui_views_swipe(int dir);    /* 1: the next one, -1: the one before */
void ui_views_home(void);        /* back to the wall */
bool ui_views_showing(void);
void ui_views_reset(void);
void ui_views_tick(void);
const char *ui_views_name(int i);
const char *ui_views_now(void);  /* the one on screen; "": the wall */
bool ui_views_has(int i);        /* the start page has it for this person */
void views_poll(void);           /* on the feed's task, after each feed */
void ui_views_named(void);       /* the view on screen has another name now */

/* the calendar by the week and the month, one of the views (ui_month.c) */
void ui_month_build(lv_obj_t *body);
lv_obj_t *ui_month_bar(lv_obj_t *parent);   /* its arrows and Today, for beside its name */
const char *ui_month_title(void);
void ui_month_shown(void);       /* the view comes on */
void ui_month_turned(void);
void ui_month_stale(void);       /* the calendar has something new */
void ui_month_tick(bool showing);
void ui_month_reset(void);

/* the headlines of the feeds the person follows, one of the views (ui_news.c) */
void ui_news_build(lv_obj_t *body);
bool ui_news_has(void);          /* the person follows a feed */
void ui_news_poll(void);         /* on the feed's task: asks whether they do */
void ui_news_tick(bool showing);
void ui_news_reset(void);

/* the weather in full, one of the views (ui_weather.c) */
void ui_weather_build(lv_obj_t *body);
void ui_weather_tick(bool showing);
void ui_weather_reset(void);
void ui_toast(const char *text);
void ui_toast_ms(const char *text, int ms);   /* the same, shown this long */
void ui_show_settings(void);
void ui_open_photos(void);     /* which photos this display shows (ui_photos.c) */
void ui_open_event(const wall_event_t *ev);
void ui_open_add(void);
void ui_open_add_on(int ahead);  /* an event, for the day that many days from today */
void ui_open_timers(void);
void ui_open_alarms(void);
void ui_ringing(bool on, const char *what);
void ui_wake(void);              /* a touch, a word of "Jarvis": at night the screen is lit for half a minute */
void ui_apply_brightness(void);
void ui_try_brightness(int percent); /* one being set in Settings: the screen shows it for two seconds */
void ui_apply_rotation(void);
bool ui_screen_dark(void);      /* the night has turned the backlight off */

/* the parts screens are made of (ui.c) */
lv_obj_t *kit_label(lv_obj_t *p, const lv_font_t *f, lv_color_t c, const char *t);
/** A label's text, set only when it is another one: LVGL lays a label out and draws it again at every set. */
void kit_set_text(lv_obj_t *l, const char *t);
/** Shown or hidden, touched only when it is the other: LVGL draws again whatever is shown, shown already or not. */
void kit_show(lv_obj_t *o, bool on);
/** A weather icon (an icon_kind_t of icons.h) px pixels wide, made once from the drawn one nearest above that size:
 *  an icon LVGL resizes is resized at every redraw of it. */
const lv_image_dsc_t *kit_icon(int kind, int px);
lv_obj_t *kit_button(lv_obj_t *p, const char *text, lv_event_cb_t cb, void *ud, bool primary);
int kit_badges(lv_obj_t *p, const wall_event_t *ev, int size);   /* whose an event is; returns their width */
/* for a part that draws its own small things (ui.c) */
void kit_fit(char *out, size_t size, const char *s, const lv_font_t *f, int w);
void kit_draw_text(lv_layer_t *layer, const lv_font_t *f, lv_color_t c, lv_opa_t opa, const char *t, int x, int y, int w, lv_text_align_t align);
void kit_draw_fill(lv_layer_t *layer, lv_color_t c, lv_opa_t opa, int radius, int x, int y, int w, int h);
/* What is see-through in a view: a card, a tile. Over the photo behind a view it is drawn as one colour that is not
 * see-through, the colour it has over the photo's mean (kit_far says what that is, and when there is no such photo). */
void kit_far(const lv_color_t *mean);
lv_color_t kit_over(lv_color_t c, lv_opa_t opa, lv_opa_t *is);
lv_style_t *kit_glass(lv_color_t c, lv_opa_t opa);   /* a background of it, kept right as the photo changes */
void kit_draw_glass(lv_layer_t *layer, lv_color_t c, lv_opa_t opa, int radius, int x, int y, int w, int h);
lv_obj_t *kit_textarea(lv_obj_t *p, const char *placeholder, bool password);
lv_obj_t *kit_keyboard(lv_obj_t *p, lv_obj_t *ta, lv_event_cb_t on_ready, void *ud);
/** A card over the screen with a title and a close button; returns the column its rows are put in, which scrolls
 *  in the card when it is longer. What it shows is kept as a picture and the picture is what a scroll moves (ui.c). */
lv_obj_t *kit_panel(const char *title, int w, int h);
lv_obj_t *kit_panel_card(void);   /* the open panel's card, to place it; NULL when none is open */
/** false: a panel's rows are drawn at every frame, as LVGL does by itself, and no picture of them is kept. For
 *  comparing: the simulator checks every frame of one against the other, the board's own measuring times both. */
void kit_panel_keep(bool on);
/** false: what an open panel's card hides is drawn under it all the same, as LVGL does by itself. For comparing, as
 *  kit_panel_keep. */
void kit_panel_cull(bool on);
/** For the measuring: how long (µs) the rows of the open panel that are in view take to draw into its picture
 *  (0: none is open, or it keeps no picture). */
uint32_t kit_panel_rows_us(void);
void kit_close_panel(void);
bool kit_panel_open(void);
/** What the open panel is drawn on, the whole screen wide (a keyboard under its card goes here); NULL when none is. */
lv_obj_t *kit_panel_layer(void);
/** How long the redraws took since the last reset: how many, and added up over them the time of each (µs), how much
 *  of it went to sending what was drawn to the panel (the rest is drawing), the pixels sent, and the slowest one. */
typedef struct {
    uint32_t n, all, sending, px, worst;
    uint32_t layout;   /* µs laying out, before the first pixel */
    uint32_t rows;     /* µs drawing a panel's rows into their picture (kit_panel), also before the first pixel */
    uint32_t beside;   /* µs a turned screen's frames took to turn, beside the drawing of the next (send.c) */
} ui_frames_t;
/** What the screen's task is at, for the measuring's samples (bench.c): between frames (touches, building what a tap
 *  asked for), laying a frame out, drawing it, sending it, or drawing a panel's rows into their picture. */
enum { UI_BETWEEN, UI_LAYING_OUT, UI_DRAWING, UI_SENDING, UI_ROWS };
extern volatile uint8_t ui_phase;
/** Counts from here the frames that send from_px pixels or more; 0: the large ones, a quarter of the screen. */
void ui_frames_reset(uint32_t from_px);
void ui_frames_get(ui_frames_t *out);
void ui_frames_beside(uint32_t us, uint32_t px);   /* from the task that sends a turned screen's frames */

/* time and text, as the person reads them */
void fmt_time(char *out, size_t n, time_t t);           /* "6:00 PM" / "18:00" */
void fmt_clock(char *out, size_t n, int hour, int minute); /* the same from an hour and a minute */
void fmt_hour(char *out, size_t n, time_t t);           /* "6 PM" / "18" */
void fmt_event_when(char *out, size_t n, const wall_event_t *e);
void fmt_day_head(char *out, size_t n, const char *date);  /* "Tomorrow", "Friday", "Fri 28 Nov" */
lv_color_t color_hex(uint32_t rgb);

/* ------------------------------------------------------------------ alarm.c */

#define TIMERS 4

/* A timer that runs. The timers are the family's (the start page's /api/timers): one started here counts down on
 * every start page and wall, and one started there is here; with no start page to take it, a timer is this
 * display's alone. */
typedef struct {
    bool on;
    int64_t ends_ms;       /* esp_timer time it rings */
    int total_s;
    char label[24];
    long id;               /* the start page's; 0: this display's alone, or not taken there yet */
    char by[16];           /* who started it, when it was someone elsewhere */
    int64_t put_ms;        /* esp_timer time it was started or changed here */
    int64_t made_ms;       /* esp_timer time it was started here: what the start page's answer to that is known by */
    int more_s;            /* seconds added here before the start page had named it */
} wall_timer_t;

extern wall_timer_t TIMER[TIMERS];
void alarm_start(void);
void alarm_tick(void);           /* every second, holding the UI lock */
int timer_add(int seconds, const char *label);
void timer_cancel(int i);        /* stopped, on every screen */
void timer_more(int i, int seconds);
bool timer_any(void);            /* one runs */
/** The timer that runs is stopped, the soonest when there are several: by voice ("cancel the timer"). False: none. */
bool timer_cancel_first(void);
bool alarm_ringing(void);
bool alarm_ring_timer(void);     /* what rings is a timer, not an alarm */
void alarm_stop(void);
void alarm_snooze(void);
void alarm_more(void);           /* the timer that rings gets a minute more */
/** What rings keeps quiet while the display listens ("Jarvis, stop" is to be heard), and rings on after. */
void alarm_hold(bool on);
bool alarm_held(void);
/** An alarm by voice, in a place that is free (one that rings once and is off): its place, or -1 when none is.
 *  in_days: for one that rings once, the day it rings counted from today. */
int alarm_add(int hour, int minute, int days, int in_days, const char *label);
/** What was heard after "Jarvis", when it is about a timer or an alarm (words.c): done here, and `said` is the
 *  answer to show. False: the words are about something else, and Home Assistant's answer stands. Holding the UI lock. */
bool alarm_by_voice(const char *heard, char *said, size_t n);
/** The next alarm that is on: its time, or 0. A ring that was snoozed counts. */
time_t alarm_next(void);
/** When alarm i rings next (0: it is off, or not within a week), and when a ring that was snoozed comes back (0: none). */
time_t alarm_next_of(int i);
time_t alarm_snoozed(void);
void sound_beep(int ms);
/** Plays sound (16-bit, mono, at rate) on the speaker and returns when it is through; a ring stops it. */
void sound_pcm(const int16_t *mono, size_t n, int rate);
void sound_set_volume(int pct);

/* ------------------------------------------------------------------ voice.c */

/** The task behind "Jarvis"; it opens the microphone only once listening is switched on, or a question is asked. */
void voice_start(void);
/** This build listens (false: this board's build has no microphone code, and the calls below do nothing). */
bool voice_built(void);
/** Switches listening for "Jarvis" on or off; kept across restarts. */
void voice_set(bool on);
/** A question now, without the wake word (a button). */
void voice_ask(void);
/** For Settings: "Listening · microphone 3% · heard “Jarvis” 2 times". */
void voice_text(char *out, size_t n);

/* ------------------------------------------------------------------ power.c */

void power_start(void);
void power_tick(void);           /* every ten seconds */
/** True when the board runs on its battery; pct: how full it is. False on USB power, with no battery, or on a board
 *  that cannot tell. */
bool power_on_battery(int *pct);
/** USB power is filling the battery (the level then shows with a charge mark). */
bool power_charging(void);

/* ------------------------------------------------------------------ ota.c */

typedef enum { OTA_IDLE, OTA_CHECKING, OTA_NONE, OTA_FOUND, OTA_UPDATING, OTA_FAILED } ota_state_t;

void ota_start(void);
void ota_check_now(bool install);
ota_state_t ota_state(void);
const char *ota_text(void);
const char *wall_version(void);

/* ------------------------------------------------------------------ send.c */
/** A turned screen's frames are turned and put on the panel by a task of their own from here on, while LVGL draws
 *  the next. Once, with LVGL locked, after the board package has started the screen. */
void send_start(lv_display_t *disp);
bool send_beside(void);   /* it does so (false: the task could not be started, or a turned frame came out wrong) */

/* ------------------------------------------------------------------ bench.c */

/** Measures the screen on the board: scrolls Settings, drags, swipes and changes the photo by itself, after_ms from
 *  now and on a task of its own, and says in the log what the frames of each took. Only a build made to measure
 *  (WALL_BENCH=1) has it; in every other one nothing touches the screen by itself. */
#if defined(WALL_BENCH)
void bench_start(int after_ms);
bool bench_running(void);
#else
static inline void bench_start(int after_ms) { (void)after_ms; }
static inline bool bench_running(void) { return false; }
#endif

/* ------------------------------------------------------------------ boot.c */

typedef enum { BOOT_BEGIN, BOOT_SCREEN, BOOT_SOUND, BOOT_ROTATE, BOOT_UI, BOOT_WIFI, BOOT_FEED, BOOT_OTA, BOOT_RUNNING } boot_step_t;

void boot_begin(void);              /* first thing: reads what the last run left */
void boot_step(boot_step_t s);      /* the step now starting */
bool boot_skip(boot_step_t s);      /* the last run stopped in this step: leave it out */
void boot_report(bool can_go_on);   /* the last stop, on the screen */
void boot_running(void);

#define TAG_WALL "wall"
