/* The Home view: the Home Assistant things chosen for this display (the start page's /api/ha/display), each a tile to
 * read and, where an admin let a tap in, to tap: a light with its brightness, a fan with its speed, the thermostat
 * with − and +, a blind to open, stop and close, the sensors. (Nothing of what plays: a media player is a tile that
 * says how it is, and no more.) Every display has its own choice: rooms whole, which
 * are Home Assistant's own areas and go on following them, and single things from any other room or from none, so a
 * display that hangs between two rooms has things of both (ui_home_choose.c).
 *
 * A tap switches a thing; what has nothing to switch (a thermostat, a blind, a choice) opens whole instead, as does
 * the corner of a tile that has more to it (ui_home_thing.c). What a finger did shows at once and the start page's
 * answer after; while the view shows, the house is asked again every few seconds.
 *
 * The sizes are the Android wall's (ioWall, laid out for 1280 × 720 as this is): four tiles across; a few things have tall tiles, many have low ones and scroll. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "wall.h"
#include "ui_home.h"

#define TILE_LOW 156      /* a tile's height in a full room */
#define TILE_HIGH 310     /* and in a room of a few things */
#define ROOM_HEAD 48      /* a room's name over its tiles, with the gap under it */
#define MOST 160          /* tiles on one display */
#define ASK_EVERY_S 5     /* while the view shows */

cJSON *HOME;
char HOME_WHY[120];
static int64_t home_at;        /* when it came (ms since start) */
static int64_t hold_until;     /* what a finger just did stands until then: an answer asked before it is not taken */
static int64_t touch_until;    /* a finger is at a − + or has just let go of one: nothing is built anew under it */
static bool asking, known, offered;

static lv_obj_t *root;         /* the view's parts, in the views' body; NULL: another view has the body */
static uint32_t built_sig;
static bool stale;             /* the parts are of another answer and wait for the finger to lift */

/* ------------------------------------------------------------------ reading the answer */

const char *hj_str(const cJSON *o, const char *k)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsString(v) && v->valuestring ? v->valuestring : "";
}

bool hj_num(const cJSON *o, const char *k, double *out)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    if (!cJSON_IsNumber(v)) return false;
    *out = v->valuedouble;
    return true;
}

bool hj_is(const cJSON *o, const char *k) { return cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(o, k)); }

const cJSON *hj_obj(const cJSON *o, const char *k)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsObject(v) ? v : NULL;
}

const cJSON *hj_list(const cJSON *o, const char *k)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsArray(v) ? v : NULL;
}

bool home_in(const char *s, const char *set)   /* set: "light switch fan" */
{
    size_t n = strlen(s);
    for (const char *p = set; n && (p = strstr(p, s)); p += n) {
        if ((p == set || p[-1] == ' ') && (p[n] == ' ' || !p[n])) return true;
    }
    return false;
}

#define RUN_ONCE "scene script button input_button automation"
#define LIT "light switch fan input_boolean humidifier vacuum siren"
#define GONE "unavailable missing unknown"
#define OPENS "climate cover select input_select number input_number water_heater"
#define RICH "climate cover fan humidifier vacuum select input_select number input_number water_heater"

cJSON *home_item(const char *id)
{
    cJSON *x;
    cJSON_ArrayForEach(x, hj_list(HOME, "items")) {
        if (!strcmp(hj_str(x, "id"), id)) return x;
    }
    return NULL;
}

bool home_gone(const cJSON *it) { return home_in(hj_str(it, "state"), GONE); }
/* a tap is let in, and it answers. Never a media player: this wall shows that one is there and how it is, and leaves
 * what plays to other things. */
bool home_may(const cJSON *it) { return hj_is(it, "control") && !home_gone(it) && strcmp(hj_str(it, "domain"), "media_player"); }
bool home_on(const cJSON *it) { return hj_is(it, "on"); }

/* "Lamp" of "Living room lamp", in the living room */
void home_short(char *out, size_t n, const char *name, const char *room)
{
    size_t r = strlen(room);
    if (r && strlen(name) > r + 1 && !strncasecmp(name, room, r)) {
        name += r;
        while (*name == ' ') name++;
        strlcpy(out, name, n);
        if (out[0] >= 'a' && out[0] <= 'z') out[0] = (char)(out[0] - 32);
    } else {
        strlcpy(out, name, n);
    }
}

home_icon_t home_icon_of(const char *domain, const char *kind)
{
    static const struct { const char *names; home_icon_t icon; } BY_DOMAIN[] = {
        {"light", HI_BULB}, {"switch input_boolean", HI_POWER}, {"fan", HI_AIR}, {"climate water_heater", HI_THERMO}, {"cover", HI_WINDOW},
        {"lock", HI_LOCK}, {"media_player", HI_SPEAKER}, {"scene script automation button input_button", HI_SPARK}, {"vacuum", HI_VACUUM},
        {"person device_tracker", HI_PERSON}, {"humidifier", HI_DROP}, {"select input_select", HI_LIST}, {"number input_number", HI_SPEED},
        {"weather", HI_CLOUD},
    }, BY_KIND[] = {
        {"temperature", HI_THERMO}, {"humidity moisture", HI_DROP}, {"door garage_door opening", HI_DOOR}, {"window", HI_WINDOW},
        {"power energy battery current voltage", HI_BOLT}, {"illuminance", HI_SUN},
    };
    for (size_t i = 0; i < sizeof BY_DOMAIN / sizeof *BY_DOMAIN; i++) {
        if (home_in(domain, BY_DOMAIN[i].names)) return BY_DOMAIN[i].icon;
    }
    for (size_t i = 0; i < sizeof BY_KIND / sizeof *BY_KIND; i++) {
        if (home_in(kind, BY_KIND[i].names)) return BY_KIND[i].icon;
    }
    return HI_SENSOR;
}

/* whether the thing has more to it than its tile shows */
static bool has_more(const cJSON *it)
{
    const cJSON *l = hj_obj(it, "light");
    return home_in(hj_str(it, "domain"), RICH) || (l && (hj_is(l, "canKelvin") || hj_is(l, "canColor") || cJSON_GetArraySize(hj_list(l, "effects")) > 0));
}

/* how many things of the display are of that device */
static int of_device(const char *device)
{
    int n = 0;
    const cJSON *x;
    if (!device[0]) return 0;
    cJSON_ArrayForEach(x, hj_list(HOME, "items")) n += !strcmp(hj_str(x, "device"), device);
    return n;
}

/* ------------------------------------------------------------------ small parts */

lv_obj_t *home_box(lv_obj_t *parent)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

lv_obj_t *home_row(lv_obj_t *parent, int gap)
{
    lv_obj_t *o = home_box(parent);
    lv_obj_set_flex_flow(o, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(o, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(o, P(gap), 0);
    return o;
}

/* one line, cut with "…" when it is too long */
lv_obj_t *home_line(lv_obj_t *parent, const lv_font_t *f, lv_color_t c, const char *text)
{
    lv_obj_t *l = kit_label(parent, f, c, text);
    lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
    lv_obj_set_height(l, lv_font_get_line_height(f));
    return l;
}

lv_obj_t *home_image(lv_obj_t *parent, home_icon_t which, home_icon_size_t size, lv_color_t c)
{
    lv_obj_t *i = lv_image_create(parent);
    lv_image_set_src(i, home_icon(which, size));
    lv_obj_set_style_image_recolor(i, c, 0);
    lv_obj_set_style_image_recolor_opa(i, LV_OPA_COVER, 0);
    return i;
}

/* A slider a finger can pull sideways without the wall taking it for a swipe to the next view. Its colours: `main`. */
lv_obj_t *home_slider(lv_obj_t *parent, int from, int to, int value, lv_color_t main)
{
    lv_obj_t *s = lv_slider_create(parent);
    lv_obj_remove_flag(s, LV_OBJ_FLAG_GESTURE_BUBBLE);
    lv_slider_set_range(s, from, to);
    lv_slider_set_value(s, value, LV_ANIM_OFF);
    lv_obj_set_height(s, P(12));
    lv_obj_set_ext_click_area(s, P(18));
    home_slider_color(s, main);
    lv_obj_set_style_pad_all(s, P(8), LV_PART_KNOB);
    return s;
}

void home_slider_color(lv_obj_t *s, lv_color_t main)
{
    lv_obj_set_style_bg_color(s, main, LV_PART_MAIN);
    lv_obj_set_style_bg_opa(s, LV_OPA_30, LV_PART_MAIN);
    lv_obj_set_style_bg_color(s, main, LV_PART_INDICATOR);
    lv_obj_set_style_bg_color(s, main, LV_PART_KNOB);
}

void home_degrees(char *out, size_t n, double v)
{
    if (fabs(v - round(v)) < 0.05) snprintf(out, n, "%d°", (int)round(v));
    else snprintf(out, n, "%.1f°", v);
}

bool home_pressed(void)
{
    lv_indev_t *in = lv_indev_get_next(NULL);
    return in && lv_indev_get_state(in) == LV_INDEV_STATE_PRESSED;
}

int64_t home_ms(void) { return esp_timer_get_time() / 1000; }
void home_touched(int ms) { touch_until = home_ms() + ms; }
bool home_busy(void) { return home_pressed() || home_ms() < touch_until; }

/* ------------------------------------------------------------------ what a finger asks of the house */

typedef struct {
    char id[72];
    char action[8];   /* toggle | on | off; "": set, with body */
    char *body;
} job_t;

static void changed(void);

/* what the start page answers after a tap: the thing's state right after; what the Home view said of it stays (its
 * name there, its room, whether a tap is let in, its device) */
static void answered(const char *id, cJSON *o)
{
    cJSON *items = cJSON_GetObjectItemCaseSensitive(HOME, "items"), *old;
    int at = 0;
    cJSON_ArrayForEach(old, items) {
        if (!strcmp(hj_str(old, "id"), id)) break;
        at++;
    }
    if (!old) {
        cJSON_Delete(o);
        return;
    }
    static const char *const KEEP[] = {"name", "control", "room", "area", "device", "aside"};
    for (size_t i = 0; i < sizeof KEEP / sizeof *KEEP; i++) {
        cJSON *v = cJSON_DetachItemFromObjectCaseSensitive(old, KEEP[i]);
        cJSON_DeleteItemFromObjectCaseSensitive(o, KEEP[i]);
        if (v) cJSON_AddItemToObject(o, KEEP[i], v);
    }
    cJSON_ReplaceItemInArray(items, at, o);
    hold_until = home_ms() + 1500;
    changed();
}

static void call(void *arg)
{
    job_t *j = arg;
    char path[128];
    snprintf(path, sizeof path, "/api/ha/%s/%s", j->id, j->body ? "set" : j->action);
    api_resp_t r = api_request("POST", path, j->body ? j->body : "{}", 16 * 1024, NULL);
    cJSON *o = r.status == 200 ? cJSON_Parse(r.body) : NULL;
    ui_lock();
    if (r.status != 200) {
        ui_toast(r.why[0] ? r.why : "It was not done");
        hold_until = 0;
    } else if (o && HOME && cJSON_GetObjectItemCaseSensitive(o, "state")) {
        answered(j->id, o);
        o = NULL;
    }
    ui_unlock();
    if (o) cJSON_Delete(o);
    bool failed = r.status != 200;
    api_free(&r);
    free(j->body);
    free(j);
    if (failed) ui_home_fetch(NULL);   /* as the house has it */
}

static void send(const char *id, const char *action, char *body)
{
    job_t *j = calloc(1, sizeof *j);
    if (!j) {
        free(body);
        return;
    }
    strlcpy(j->id, id, sizeof j->id);
    strlcpy(j->action, action ? action : "", sizeof j->action);
    j->body = body;
    hold_until = home_ms() + 4000;
    if (!feed_run(call, j)) {
        free(j->body);
        free(j);
    }
}

/* toggle | on | off; a switchable thing shows the other state at once, and the start page's answer after */
void home_act(const char *id, const char *action)
{
    /* the id is a tile's or a control's own, and those are made again with what changed() draws anew */
    char own[72];
    strlcpy(own, id, sizeof own);
    cJSON *it = home_item(own);
    cJSON *on = it ? cJSON_GetObjectItemCaseSensitive(it, "on") : NULL;
    if (!strcmp(action, "toggle") && cJSON_IsBool(on)) {
        cJSON_ReplaceItemInObjectCaseSensitive(it, "on", cJSON_CreateBool(!cJSON_IsTrue(on)));
        changed();
    }
    sound_beep(30);
    send(own, action, NULL);
}

/* a brightness, a temperature, open / close / stop: body is the JSON, and is freed */
void home_set(const char *id, cJSON *body)
{
    char *text = cJSON_PrintUnformatted(body);
    cJSON_Delete(body);
    if (text) send(id, NULL, text);
}

void home_set_number(const char *id, const char *key, double v)
{
    cJSON *b = cJSON_CreateObject();
    cJSON_AddNumberToObject(b, key, v);
    home_set(id, b);
}

void home_set_word(const char *id, const char *key, const char *v)
{
    cJSON *b = cJSON_CreateObject();
    cJSON_AddStringToObject(b, key, v);
    home_set(id, b);
}

/* ------------------------------------------------------------------ a tile */

enum { K_NONE, K_LIGHT, K_FAN, K_CLIMATE, K_COVER };

typedef struct {
    char id[72];
    lv_obj_t *obj, *icon, *name, *text, *tune, *slider, *value;
    lv_style_t *glass;   /* its background (kit_glass) */
    lv_obj_t *mini[3];
    int kind;
    bool big;
    /* the finger's value, until the house has caught up */
    double mine;
    bool has_mine, sent;
    lv_timer_t *timer;
} tile_t;

static tile_t *tiles[MOST];
static int ntiles;

static int kind_of(const cJSON *it)
{
    if (!home_may(it)) return K_NONE;
    const char *dom = hj_str(it, "domain");
    if (!strcmp(dom, "light") && hj_is(hj_obj(it, "light"), "dims")) return K_LIGHT;
    if (hj_is(hj_obj(it, "fan"), "canSpeed")) return K_FAN;
    double t;
    if (hj_obj(it, "climate")) return hj_num(hj_obj(it, "climate"), "target", &t) ? K_CLIMATE : K_NONE;
    if (hj_obj(it, "cover")) return K_COVER;
    return K_NONE;
}

static bool more_of(const cJSON *it)
{
    return !home_gone(it) && (has_more(it) || of_device(hj_str(it, "device")) > 1);
}

static bool taps(const cJSON *it)
{
    return (home_may(it) && !home_in(hj_str(it, "domain"), OPENS)) || more_of(it);
}

/* what the thing says now, into the tile's parts as they are */
static void tile_fill(tile_t *t, const cJSON *it)
{
    const char *dom = hj_str(it, "domain");
    bool on = home_on(it), gone = home_gone(it), lit = on && home_in(dom, LIT);
    lv_color_t ink = lv_color_hex(0x1b1b1b), dim = lv_color_hex(0xc3c7cf), sunny = lv_color_hex(0xffd36b);
    lv_color_t main = lit ? ink : lv_color_white();
    lv_style_t *glass = lit ? kit_glass(sunny, 0xf0) : kit_glass(lv_color_hex(0x141c28), 0xb3);
    if (glass != t->glass) {
        if (t->glass) lv_obj_remove_style(t->obj, t->glass, 0);
        lv_obj_add_style(t->obj, t->glass = glass, 0);
    }
    lv_obj_set_style_image_recolor(t->icon, lit ? ink : on ? sunny : dim, 0);
    lv_obj_set_style_text_color(t->name, gone ? dim : main, 0);
    lv_obj_set_style_text_color(t->text, lit ? lv_color_hex(0x3a3a3a) : on ? sunny : dim, 0);
    kit_set_text(t->text, hj_str(it, "text"));
    if (t->tune) lv_obj_set_style_image_recolor(t->tune, lit ? ink : dim, 0);
    double v = 0;
    if (t->slider) {
        home_slider_color(t->slider, main);
        if (t->kind == K_LIGHT) hj_num(hj_obj(it, "light"), "brightness", &v);
        else if (on) hj_num(hj_obj(it, "fan"), "speed", &v);
        if (!t->has_mine && !lv_obj_has_state(t->slider, LV_STATE_PRESSED) && lv_slider_get_value(t->slider) != (int)round(v)) {
            lv_slider_set_value(t->slider, (int)round(v), LV_ANIM_OFF);
        }
    }
    if (t->value && !t->has_mine && hj_num(hj_obj(it, "climate"), "target", &v)) {
        char s[16];
        home_degrees(s, sizeof s, v);
        kit_set_text(t->value, s);
    }
    for (int i = 0; i < 3; i++) {
        if (t->mini[i]) lv_obj_set_style_bg_color(t->mini[i], lit ? lv_color_black() : lv_color_white(), 0);
    }
}

static void on_tile_gone(lv_event_t *e)
{
    tile_t *t = lv_event_get_user_data(e);
    if (t->timer) lv_timer_delete(t->timer);
    free(t);
}

static void on_tile(lv_event_t *e)
{
    tile_t *t = lv_event_get_user_data(e);
    const cJSON *it = home_item(t->id);
    if (!it) return;
    const char *dom = hj_str(it, "domain");
    if (!home_may(it) || home_in(dom, OPENS)) {
        if (more_of(it)) ui_home_open_thing(t->id);
        return;
    }
    if (home_in(dom, RUN_ONCE)) ui_toast(lv_label_get_text(t->name));
    home_act(t->id, "toggle");
}

static void on_tune(lv_event_t *e)
{
    tile_t *t = lv_event_get_user_data(e);
    ui_home_open_thing(t->id);
}

/* the finger's value is let go: the house has had its time to catch up */
static void mine_over(lv_timer_t *tm)
{
    tile_t *t = lv_timer_get_user_data(tm);
    t->timer = NULL;
    t->has_mine = false;
    const cJSON *it = home_item(t->id);
    if (it) tile_fill(t, it);
}

static void mine_for(tile_t *t, int ms, lv_timer_cb_t then)
{
    if (t->timer) lv_timer_delete(t->timer);
    t->timer = lv_timer_create(then, ms, t);
    lv_timer_set_repeat_count(t->timer, 1);
}

static void on_tile_slider(lv_event_t *e)
{
    tile_t *t = lv_event_get_user_data(e);
    if (lv_event_get_code(e) == LV_EVENT_VALUE_CHANGED) {
        t->has_mine = true;
        return;
    }
    if (!t->has_mine) return;   /* let go where it was */
    int v = lv_slider_get_value(t->slider);
    if (t->kind == K_LIGHT && v < 1) home_act(t->id, "off");
    else home_set_number(t->id, t->kind == K_LIGHT ? "brightness" : "speed", v);
    mine_for(t, 4000, mine_over);
}

/* − and +: a few taps in a row are one change, sent when the finger rests */
static void step_send(lv_timer_t *tm)
{
    tile_t *t = lv_timer_get_user_data(tm);
    t->timer = NULL;
    home_set_number(t->id, "temperature", t->mine);
    mine_for(t, 5000, mine_over);
}

static void on_step(lv_event_t *e)
{
    lv_obj_t *b = lv_event_get_target(e);
    tile_t *t = lv_obj_get_user_data(b);
    int dir = (int)(intptr_t)lv_event_get_user_data(e);
    const cJSON *c = hj_obj(home_item(t->id), "climate");
    double v = 0, step = 0.5, lo = 7, hi = 35;
    if (!c || !hj_num(c, "target", &v)) return;
    hj_num(c, "step", &step);
    hj_num(c, "min", &lo);
    hj_num(c, "max", &hi);
    v = (t->has_mine ? t->mine : v) + dir * step;
    t->mine = v < lo ? lo : v > hi ? hi : v;
    t->has_mine = true;
    char s[16];
    home_degrees(s, sizeof s, t->mine);
    kit_set_text(t->value, s);
    home_touched(1200);
    mine_for(t, 600, step_send);
}

static void on_cover(lv_event_t *e)
{
    tile_t *t = lv_obj_get_user_data(lv_event_get_target(e));
    home_set_word(t->id, "action", lv_event_get_user_data(e));
}

/* a small button of a tile: − +, Open Stop Close */
static lv_obj_t *mini(lv_obj_t *parent, tile_t *t, const char *text, lv_event_cb_t cb, void *ud)
{
    lv_obj_t *b = home_box(parent);
    lv_obj_add_flag(b, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_user_data(b, t);
    lv_obj_set_style_radius(b, P(10), 0);
    lv_obj_set_style_bg_opa(b, LV_OPA_20, 0);
    lv_obj_set_style_bg_opa(b, LV_OPA_50, LV_STATE_PRESSED);
    lv_obj_set_style_pad_hor(b, P(14), 0);
    lv_obj_set_style_pad_ver(b, P(7), 0);
    lv_obj_set_ext_click_area(b, P(8));
    lv_obj_t *l = kit_label(b, font_bold(22), lv_color_white(), text);
    lv_obj_center(l);
    lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, ud);
    return b;
}

static void tile(lv_obj_t *parent, const cJSON *it, const char *room, int w, int h)
{
    tile_t *t = ntiles < MOST ? calloc(1, sizeof *t) : NULL;
    if (!t) return;
    tiles[ntiles++] = t;
    strlcpy(t->id, hj_str(it, "id"), sizeof t->id);
    t->big = h >= 220;   /* room for a larger hand: the name on two lines under the icon, the state larger */
    t->kind = kind_of(it);
    bool more = more_of(it);
    char name[64];
    home_short(name, sizeof name, hj_str(it, "name"), room);

    lv_obj_t *o = t->obj = home_box(parent);
    lv_obj_set_size(o, P(w), P(h));
    lv_obj_set_style_radius(o, P(t->big ? 22 : 18), 0);
    lv_obj_set_style_pad_hor(o, P(t->big ? 20 : 16), 0);
    lv_obj_set_style_pad_ver(o, P(t->big ? 16 : 12), 0);
    lv_obj_set_flex_flow(o, LV_FLEX_FLOW_COLUMN);
    lv_obj_add_event_cb(o, on_tile_gone, LV_EVENT_DELETE, t);
    if (taps(it)) {
        lv_obj_add_flag(o, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_style_bg_color(o, lv_color_hex(0x2a3648), LV_STATE_PRESSED);
        lv_obj_add_event_cb(o, on_tile, LV_EVENT_SHORT_CLICKED, t);
    }

    lv_obj_t *head = home_row(o, 10);
    lv_obj_set_width(head, lv_pct(100));
    if (t->big) lv_obj_set_flex_align(head, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START);
    t->icon = home_image(head, home_icon_of(hj_str(it, "domain"), hj_str(it, "class")), t->big ? HI_BIG : HI_SMALL, lv_color_white());
    const lv_font_t *nf = font_bold(t->big ? 28 : 24);
    lv_obj_t *namebox = t->big ? o : head;
    if (t->big) {
        lv_obj_t *gap = home_box(head);
        lv_obj_set_flex_grow(gap, 1);
        lv_obj_set_height(gap, 1);
    }
    if (more) {   /* the whole of it: its modes, its settings, what else its device has */
        t->tune = home_image(head, HI_TUNE, HI_SMALL, lv_color_white());
        lv_obj_add_flag(t->tune, LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_ext_click_area(t->tune, P(14));
        lv_obj_add_event_cb(t->tune, on_tune, LV_EVENT_SHORT_CLICKED, t);
    }
    /* a tile with nothing to set under its name has room for a name of two lines ("Air quality monitor carbon dioxide") */
    int lines = t->big || t->kind == K_NONE ? 2 : 1;
    t->name = kit_label(namebox, nf, lv_color_white(), name);
    lv_label_set_long_mode(t->name, LV_LABEL_LONG_DOT);
    if (t->big) {
        lv_obj_set_width(t->name, lv_pct(100));
        lv_obj_set_style_pad_top(t->name, P(10), 0);
    } else {
        lv_obj_set_flex_grow(t->name, 1);
        if (t->tune) lv_obj_move_to_index(t->name, 1);
    }
    /* as tall as its words, two lines at most: a fixed height is what makes LVGL cut with "…" */
    lv_point_t size;
    int room_w = P(w) - 2 * P(t->big ? 20 : 16) - (t->big ? 0 : P(30) + P(10) + (more ? P(30) + P(10) : 0));
    lv_text_get_size(&size, name, nf, 0, 0, room_w, LV_TEXT_FLAG_NONE);
    int lh = lv_font_get_line_height(nf);
    lv_obj_set_height(t->name, size.y > lh && lines > 1 ? 2 * lh : lh);

    t->text = home_line(o, font_text(t->big ? 25 : 22), lv_color_white(), "");
    lv_obj_set_width(t->text, lv_pct(100));
    lv_obj_set_style_pad_top(t->text, P(4), 0);
    lv_obj_t *gap = home_box(o);
    lv_obj_set_flex_grow(gap, 1);
    lv_obj_set_height(gap, 1);

    if (t->kind == K_LIGHT || t->kind == K_FAN) {
        t->slider = home_slider(o, 0, 100, 0, lv_color_white());
        lv_obj_set_width(t->slider, P(w) - 2 * P(t->big ? 20 : 16) - P(16));
        lv_obj_set_style_margin_hor(t->slider, P(8), 0);
        lv_obj_set_style_margin_bottom(t->slider, P(12), 0);
        lv_obj_add_event_cb(t->slider, on_tile_slider, LV_EVENT_VALUE_CHANGED, t);
        lv_obj_add_event_cb(t->slider, on_tile_slider, LV_EVENT_RELEASED, t);
    } else if (t->kind == K_CLIMATE) {
        lv_obj_t *r = home_row(o, 10);
        lv_obj_set_width(r, lv_pct(100));
        t->mini[0] = mini(r, t, "−", on_step, (void *)(intptr_t)-1);
        t->value = kit_label(r, font_text(26), lv_color_white(), "");
        lv_obj_set_flex_grow(t->value, 1);
        lv_obj_set_style_text_align(t->value, LV_TEXT_ALIGN_CENTER, 0);
        t->mini[1] = mini(r, t, "+", on_step, (void *)(intptr_t)1);
    } else if (t->kind == K_COVER) {
        const cJSON *c = hj_obj(it, "cover");
        lv_obj_t *r = home_row(o, 8);
        lv_obj_set_width(r, lv_pct(100));
        static const char *const CAN[] = {"canOpen", "canStop", "canClose"}, *const SAYS[] = {"Open", "Stop", "Close"},
                          *const DOES[] = {"open", "stop", "close"};
        for (int i = 0; i < 3; i++) {
            if (!hj_is(c, CAN[i])) continue;
            t->mini[i] = mini(r, t, SAYS[i], on_cover, (void *)DOES[i]);
            lv_obj_set_flex_grow(t->mini[i], 1);
        }
    }
    tile_fill(t, it);
}

/* ------------------------------------------------------------------ the view */

static void message(lv_obj_t *parent, const char *text)
{
    lv_obj_t *l = kit_label(parent, font_text(30), lv_color_hex(0xc3c7cf), text);
    lv_label_set_long_mode(l, LV_LABEL_LONG_WRAP);
    lv_obj_set_width(l, lv_pct(75));
    lv_obj_set_style_text_align(l, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_align(l, LV_ALIGN_CENTER, 0, -P(40));
}

static void on_choose(lv_event_t *e) { ui_home_open_choose(); }

static uint32_t hash(uint32_t h, const char *s)
{
    while (*s) h = (h ^ (uint8_t)*s++) * 16777619u;
    return (h ^ 0xff) * 16777619u;
}

/* The tiles, room by room in the order the rooms were chosen (the start page's); in a room, what does not answer
 * goes last: it has nothing to say and nothing to tap. make: the parts too; else only what they would be, as a sum
 * that says whether the parts there are still the right ones. */
static uint32_t lay_out(bool make)
{
    uint32_t sig = 2166136261u;
    static const cJSON *list[MOST];
    static const char *areas[MOST];
    int n = 0, nrooms = 0;
    const cJSON *x;
    cJSON_ArrayForEach(x, hj_list(HOME, "items")) {
        if (hj_is(x, "aside") || n == MOST) continue;
        list[n++] = x;
    }
    /* by room, in the order of each room's first thing; then what answers before what does not */
    static const cJSON *by[MOST];
    static int room_of[MOST], count[MOST];
    int m = 0;
    for (int i = 0; i < n; i++) {
        const char *a = hj_str(list[i], "area");
        int r = 0;
        while (r < nrooms && strcmp(areas[r], a)) r++;
        if (r == nrooms) {
            areas[nrooms] = a;
            count[nrooms++] = 0;
        }
        count[r]++;
    }
    for (int r = 0; r < nrooms; r++) {
        for (int pass = 0; pass < 2; pass++) {
            for (int i = 0; i < n; i++) {
                if (!strcmp(hj_str(list[i], "area"), areas[r]) && home_gone(list[i]) == (pass == 1)) {
                    room_of[m] = r;
                    by[m++] = list[i];
                }
            }
        }
    }
    bool named = nrooms > 1;   /* things of one room need no name over them: the view has it */
    int across = 4, width = 285, rows = 0;
    for (int r = 0; r < nrooms; r++) rows += (count[r] + across - 1) / across;
    /* what is between the rows: the gaps in a room, the rooms' names, the gaps between the rooms */
    int between = (rows - nrooms) * 14 + (named ? nrooms * ROOM_HEAD : 0) + (nrooms > 1 ? (nrooms - 1) * 12 : 0);
    int space = (WALL_H - P(150) - P(56)) * 1280 / WALL_W - (HOME_WHY[0] ? 40 : 0);
    int height = (space - between) / (rows ? rows : 1);
    height = height < TILE_LOW ? TILE_LOW : height > TILE_HIGH ? TILE_HIGH : height;

    char s[40];
    snprintf(s, sizeof s, "%d %d %d", height, named, HOME_WHY[0] != 0);
    sig = hash(sig, s);
    for (int i = 0; i < m; i++) {
        snprintf(s, sizeof s, "%d %d %d %d %d", room_of[i], kind_of(by[i]), more_of(by[i]), taps(by[i]), home_gone(by[i]));
        sig = hash(hash(hash(sig, hj_str(by[i], "id")), s), hj_str(by[i], "name"));
        const cJSON *c = hj_obj(by[i], "cover");
        if (c) sig = hash(sig, hj_is(c, "canOpen") ? hj_is(c, "canStop") ? "os" : "o" : "-");
    }
    if (!make) return sig;

    lv_obj_t *col = lv_obj_create(root);
    lv_obj_remove_style_all(col);
    lv_obj_set_size(col, lv_pct(100), lv_pct(100));
    lv_obj_set_flex_flow(col, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(col, P(12), 0);
    lv_obj_set_scroll_dir(col, LV_DIR_VER);
    lv_obj_remove_flag(col, LV_OBJ_FLAG_CLICKABLE);
    if (HOME_WHY[0]) home_line(col, font_text(22), lv_color_hex(0xff7a6e), HOME_WHY);
    lv_obj_t *flow = NULL;
    for (int i = 0; i < m; i++) {
        const char *room = hj_str(by[i], "room");
        if (!i || room_of[i] != room_of[i - 1]) {
            if (named) {
                char up[64];
                strlcpy(up, room[0] ? room : "The house", sizeof up);   /* what is in no room is the house's */
                for (char *p = up; *p; p++) {
                    if (*p >= 'a' && *p <= 'z') *p = (char)(*p - 32);
                }
                lv_obj_t *h = home_line(col, font_bold(20), lv_color_hex(0xc3c7cf), up);
                lv_obj_set_style_text_letter_space(h, P(2), 0);
                lv_obj_set_style_pad_top(h, P(8), 0);
                lv_obj_set_height(h, lv_font_get_line_height(font_bold(20)) + P(8));   /* a line is as high as its text: the room above it is added */
            }
            flow = home_box(col);
            lv_obj_set_width(flow, lv_pct(100));
            lv_obj_set_flex_flow(flow, LV_FLEX_FLOW_ROW_WRAP);
            lv_obj_set_style_pad_column(flow, P(14), 0);
            lv_obj_set_style_pad_row(flow, P(14), 0);
        }
        tile(flow, by[i], room, width, height);
    }
    return sig;
}

/* how many tiles the display has, and the one room they are all of ("" when of several, or of none) */
static int tiles_of(const char **one)
{
    int n = 0;
    const char *room = NULL;
    bool same = true;
    const cJSON *x;
    cJSON_ArrayForEach(x, hj_list(HOME, "items")) {
        if (hj_is(x, "aside")) continue;
        n++;
        if (!room) room = hj_str(x, "room");
        else if (strcmp(room, hj_str(x, "room"))) same = false;
    }
    if (one) *one = room && same ? room : "";
    return n;
}

const char *ui_home_title(void)
{
    const char *one = "";
    tiles_of(&one);   /* a display with the things of one room is that room's */
    return one[0] ? one : "Home";
}

static void fill(void)
{
    ntiles = 0;
    built_sig = 0;
    stale = false;
    if (!HOME) {
        message(root, HOME_WHY[0] ? HOME_WHY : "Asking the start page…");
        return;
    }
    if (!tiles_of(NULL)) {
        lv_obj_t *c = home_box(root);
        lv_obj_set_size(c, lv_pct(100), lv_pct(100));
        lv_obj_set_flex_flow(c, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_flex_align(c, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_row(c, P(18), 0);
        lv_obj_set_style_pad_bottom(c, P(60), 0);
        kit_label(c, font_light(44), lv_color_white(), "What should this display show?");
        lv_obj_t *l = kit_label(c, font_text(26), lv_color_hex(0xc3c7cf), "Choose whole rooms of Home Assistant, or single things from any of them: "
                                "lights and switches, the thermostat, the blinds, the sensors.");
        lv_label_set_long_mode(l, LV_LABEL_LONG_WRAP);
        lv_obj_set_width(l, lv_pct(62));
        lv_obj_set_style_text_align(l, LV_TEXT_ALIGN_CENTER, 0);
        if (HOME_WHY[0]) kit_label(c, font_text(22), lv_color_hex(0xff7a6e), HOME_WHY);
        kit_button(c, "Choose what it shows", on_choose, NULL, true);
        return;
    }
    built_sig = lay_out(true);
}

static void on_root_gone(lv_event_t *e)
{
    root = NULL;
    ntiles = 0;
}

void ui_home_build(lv_obj_t *body)
{
    root = home_box(body);
    lv_obj_set_size(root, lv_pct(100), lv_pct(100));
    lv_obj_add_event_cb(root, on_root_gone, LV_EVENT_DELETE, NULL);
    fill();
}

/* The house says something else: into the tiles as they are when they are still the right ones (the same things with
 * the same to set), else all of them anew, once no finger is on them. */
static void changed(void)
{
    ui_home_thing_changed();
    if (!root) return;
    if (HOME && ntiles && lay_out(false) == built_sig) {
        for (int i = 0; i < ntiles; i++) {
            const cJSON *it = home_item(tiles[i]->id);
            if (it) tile_fill(tiles[i], it);
        }
        return;
    }
    if (home_busy()) {
        stale = true;
        return;
    }
    ui_views_named();   /* the view's name is its room's when it has the things of one */
    lv_obj_clean(root);
    fill();
}

void ui_home_changed(void) { changed(); }

/* ------------------------------------------------------------------ asking the start page */

void ui_home_fetch(void *arg)
{
    if (!S.token[0]) {
        asking = false;
        return;
    }
    int64_t asked = home_ms();
    api_resp_t r = api_request("GET", "/api/ha/display", NULL, 512 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_Parse(r.body) : NULL;
    char why[sizeof HOME_WHY] = "";
    bool off = false;
    if (!j) {
        off = r.status == 404 || r.status == 405;
        if (off) strlcpy(why, "The start page needs its update first: it keeps what this display shows.", sizeof why);
        else if (r.status == 200) strlcpy(why, "The start page's answer could not be read", sizeof why);
        else strlcpy(why, r.why[0] ? r.why : "No answer from the start page", sizeof why);
    } else if (cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(j, "enabled"))) {
        strlcpy(why, "Home Assistant is not set up on the start page (Settings › Home Assistant).", sizeof why);
    } else {
        strlcpy(why, hj_str(j, "error"), sizeof why);
    }
    int status = r.status;
    api_free(&r);
    ui_lock();
    asking = false;
    cJSON *old = NULL;
    bool other = strcmp(why, HOME_WHY) != 0;
    strlcpy(HOME_WHY, why, sizeof HOME_WHY);
    if (j && asked < hold_until && HOME) {
        old = j;   /* asked before what a finger did since: the house may not have had it yet */
    } else if (j) {
        home_at = home_ms();
        if (HOME && cJSON_Compare(j, HOME, true)) {
            old = j;
        } else {
            old = HOME;
            HOME = j;
            other = true;
        }
    } else if (status >= 400 && status < 500 && HOME) {
        old = HOME;
        HOME = NULL;
        other = true;
    }
    if (other) changed();
    ui_unlock();
    if (old) cJSON_Delete(old);
}

void ui_home_ask(void)
{
    if (asking) return;
    asking = feed_run(ui_home_fetch, NULL);
}

/* what a display's choice answered (ui_home_choose.c): the page as it is now */
void ui_home_take(cJSON *j)
{
    cJSON *old = HOME;
    HOME = j;
    home_at = home_ms();
    hold_until = home_ms() + 1500;
    strlcpy(HOME_WHY, hj_str(j, "error"), sizeof HOME_WHY);
    changed();
    if (old) cJSON_Delete(old);
}

/* on the feed's task, after each feed: whether the start page has a Home Assistant at all (now and then), and the
 * display's things now and then, so that the view has them when it is opened (wanted: it is one of those swiped to) */
void ui_home_poll(bool wanted)
{
    static time_t asked_at;
    time_t now = time(NULL);
    if (!S.token[0] || net_state() != NET_UP) return;
    if (!offered || now - asked_at > 1800 || now < asked_at) {
        api_resp_t r = api_request("GET", "/api/ha/rooms", NULL, 64 * 1024, NULL);
        cJSON *j = r.status == 200 ? cJSON_Parse(r.body) : NULL;
        bool has = j && hj_is(j, "enabled");
        if (j) cJSON_Delete(j);
        bool heard = r.status == 200 || r.status == 404;
        api_free(&r);
        if (heard) {
            ui_lock();
            known = has || FEED->has_home;
            offered = true;
            asked_at = now;
            ui_unlock();
        }
    }
    if (known && wanted && (!HOME || home_ms() - home_at > 55000)) ui_home_fetch(NULL);
}

bool ui_home_has(void) { return known; }

/* a new sign-in: nothing of what was read before */
void ui_home_reset(void)
{
    if (HOME) cJSON_Delete(HOME);
    HOME = NULL;
    HOME_WHY[0] = 0;
    known = offered = false;
    home_at = hold_until = 0;
}

/* every second while the view shows, or a panel of it is open */
void ui_home_tick(bool showing)
{
    if (stale && !home_busy()) changed();
    ui_home_thing_tick();
    if ((showing || ui_home_thing_open()) && home_ms() - home_at > ASK_EVERY_S * 1000 && !home_busy()) ui_home_ask();
}
