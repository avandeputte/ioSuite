/* One thing of the Home view, whole: what a tile has no room for. A thermostat's temperature or its range, its mode,
 * fan, preset, swing and humidity; an air purifier's speed, its modes, its swing; a light's white and color; a
 * blind's position and tilt; a vacuum; a select, a number. And beside it what else its
 * device has in Home Assistant: the purifier's child lock and display, what is left of its filter. Each control is
 * there because the entity itself offers it (the start page says so, and checks again what it is asked to set).
 *
 * The panel is made from the thing as the house last said it is. What a finger sets shows at once where it was set;
 * when the house says something else of the thing, or of its device, the panel is made anew, once the finger has
 * lifted. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "wall.h"
#include "ui_home.h"

#define TEXT lv_color_white()
#define DIM lv_color_hex(0xb8bcc4)
#define ACCENT lv_color_hex(0x3f86c9)
#define CARD2 lv_color_hex(0x2a2c31)

#define TOGGLES "light switch fan input_boolean humidifier siren automation"
#define RUNS "scene script button input_button"
#define RICH "climate cover fan humidifier vacuum select input_select number input_number water_heater"

static char thing_id[72];
static lv_obj_t *col;          /* the open panel's column; NULL: none is open */
static uint32_t shown;         /* a sum over what the panel was made from */
static bool stale;

/* ------------------------------------------------------------------ what a control carries */

enum { C_ACT, C_RUN, C_WORD, C_FLAG, C_COLOR, C_SLIDE, C_STEP };
enum { F_PCT, F_DEG, F_KELVIN, F_PLAIN };

typedef struct {
    char id[72];
    int kind;
    const char *key;        /* what it sets */
    char word[64];          /* an action, or one of a few options */
    bool flag;
    uint8_t rgb[3];
    /* a slider, or − value + */
    lv_obj_t *label, *slider;
    int fmt;
    char unit[12];
    double mine, step, lo, hi, other;
    const char *other_key;  /* a range is set whole: the other end, said again */
    bool has_mine;
    lv_timer_t *timer;
} ctl_t;

static void on_ctl_gone(lv_event_t *e)
{
    ctl_t *c = lv_event_get_user_data(e);
    if (c->timer) lv_timer_delete(c->timer);
    free(c);
}

static ctl_t *ctl(lv_obj_t *o, const char *id, int kind, const char *key)
{
    ctl_t *c = calloc(1, sizeof *c);
    if (!c) return NULL;
    strlcpy(c->id, id, sizeof c->id);
    c->kind = kind;
    c->key = key;
    lv_obj_add_event_cb(o, on_ctl_gone, LV_EVENT_DELETE, c);
    return c;
}

/* "heat_cool" as people read it */
static void word(char *out, size_t n, const char *m)
{
    if (!strcmp(m, "heat_cool")) strlcpy(out, "Heat · cool", n);
    else if (!strcmp(m, "fan_only")) strlcpy(out, "Fan only", n);
    else if (!strcmp(m, "not_home")) strlcpy(out, "Away", n);
    else {
        strlcpy(out, m, n);
        for (char *p = out; *p; p++) {
            if (*p == '_') *p = ' ';
        }
        if (out[0] >= 'a' && out[0] <= 'z') out[0] = (char)(out[0] - 32);
    }
}

static void say(char *out, size_t n, int fmt, const char *unit, double v)
{
    switch (fmt) {
    case F_PCT: snprintf(out, n, "%d%%", (int)round(v)); break;
    case F_DEG: home_degrees(out, n, v); break;
    case F_KELVIN: strlcpy(out, v < 3300 ? "Warm" : v < 5000 ? "Neutral" : "Cold", n); break;
    default:
        if (fabs(v - round(v)) < 1e-6) snprintf(out, n, "%d", (int)round(v));
        else {
            snprintf(out, n, "%.2f", v);
            char *end = out + strlen(out) - 1;
            while (end > out && *end == '0') *end-- = 0;
            if (*end == '.') *end = 0;
        }
        if (unit && unit[0]) {
            if (strcmp(unit, "%")) strlcat(out, " ", n);
            strlcat(out, unit, n);
        }
    }
}

/* ------------------------------------------------------------------ the panel's parts */

static lv_obj_t *wrap(lv_obj_t *p, int gap)
{
    lv_obj_t *r = lv_obj_create(p);
    lv_obj_remove_style_all(r);
    lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
    lv_obj_remove_flag(r, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW_WRAP);
    lv_obj_set_flex_align(r, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(r, P(gap), 0);
    lv_obj_set_style_pad_row(r, P(gap), 0);
    return r;
}

/* a row: what it sets, and where what sets it goes */
static lv_obj_t *part(lv_obj_t *p, const char *name)
{
    lv_obj_t *r = lv_obj_create(p);
    lv_obj_remove_style_all(r);
    lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
    lv_obj_remove_flag(r, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(r, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(r, P(16), 0);
    lv_obj_set_style_pad_ver(r, P(4), 0);
    lv_obj_t *l = home_line(r, font_text(24), DIM, name);
    lv_obj_set_width(l, P(190));
    lv_obj_t *c = wrap(r, 10);
    lv_obj_set_width(c, LV_SIZE_CONTENT);
    lv_obj_set_flex_grow(c, 1);
    return c;
}

static void note(lv_obj_t *p, int px, lv_color_t c, const char *t)
{
    lv_obj_t *l = kit_label(p, font_text(px), c, t);
    lv_label_set_long_mode(l, LV_LABEL_LONG_WRAP);
    lv_obj_set_width(l, lv_pct(100));
}

static void head(lv_obj_t *p, const char *t)
{
    lv_obj_t *h = home_line(p, font_bold(20), DIM, t);
    lv_obj_set_style_text_letter_space(h, P(2), 0);
    lv_obj_set_style_pad_top(h, P(8), 0);
    lv_obj_set_height(h, lv_font_get_line_height(font_bold(20)) + P(8));   /* a line is as high as its text: the room above it is added */
}

/* a button of a row, lit or not: its ground and the weight of its word */
static void lit(lv_obj_t *b, bool on)
{
    lv_obj_set_style_bg_color(b, on ? ACCENT : CARD2, 0);
    lv_obj_t *l = lv_obj_get_child(b, 0);
    if (l) lv_obj_set_style_text_font(l, on ? font_bold(26) : font_text(26), 0);
}

static void on_ctl(lv_event_t *e)
{
    ctl_t *c = lv_event_get_user_data(e);
    lv_obj_t *b = lv_event_get_target(e);
    home_touched(2500);
    /* at once where it was set: this one lit, the others of its row not */
    lv_obj_t *row = lv_obj_get_parent(b);
    if (c->kind == C_WORD || c->kind == C_ACT || c->kind == C_FLAG) {
        for (uint32_t i = 0; i < lv_obj_get_child_count(row); i++) {
            lv_obj_t *o = lv_obj_get_child(row, i);
            if (lv_obj_check_type(o, &lv_button_class)) lit(o, o == b);
        }
    }
    switch (c->kind) {
    case C_ACT:
        if (c->key) home_set_word(c->id, c->key, c->word);   /* {action: …} */
        else home_act(c->id, c->word);
        break;
    case C_RUN: {
        const cJSON *it = home_item(c->id);
        if (it) ui_toast(hj_str(it, "name"));
        home_act(c->id, "toggle");
        break;
    }
    case C_WORD:
        home_set_word(c->id, c->key, c->word);
        break;
    case C_FLAG: {
        cJSON *body = cJSON_CreateObject();
        cJSON_AddBoolToObject(body, c->key, c->flag);
        home_set(c->id, body);
        break;
    }
    case C_COLOR: {
        cJSON *body = cJSON_CreateObject(), *a = cJSON_AddArrayToObject(body, "color");
        for (int i = 0; i < 3; i++) cJSON_AddItemToArray(a, cJSON_CreateNumber(c->rgb[i]));
        home_set(c->id, body);
        break;
    }
    default:
        break;
    }
}

/* a button: one of a few with the chosen one lit, or something to do */
static lv_obj_t *btn(lv_obj_t *p, const char *text, bool on)
{
    lv_obj_t *b = lv_button_create(p);
    lv_obj_set_height(b, P(60));
    lv_obj_set_style_pad_hor(b, P(22), 0);
    lv_obj_set_style_radius(b, P(14), 0);
    lv_obj_set_style_shadow_width(b, 0, 0);
    lv_obj_set_style_bg_color(b, on ? ACCENT : CARD2, 0);
    lv_obj_t *l = kit_label(b, on ? font_bold(26) : font_text(26), TEXT, text);
    lv_obj_center(l);
    return b;
}

static ctl_t *ctl_btn(lv_obj_t *p, const char *text, bool on, const char *id, int kind, const char *key, const char *w)
{
    lv_obj_t *b = btn(p, text, on);
    ctl_t *c = ctl(b, id, kind, key);
    if (!c) return NULL;
    strlcpy(c->word, w ? w : "", sizeof c->word);
    lv_obj_add_event_cb(b, on_ctl, LV_EVENT_CLICKED, c);
    return c;
}

/* one of a few: the entity's own modes, by their own names (plain: as they are, a source's or a sound's) */
static void chips(lv_obj_t *p, const cJSON *options, const char *now, const char *id, const char *key, bool plain, int most)
{
    const cJSON *o;
    int n = 0;
    cJSON_ArrayForEach(o, options) {
        if (!cJSON_IsString(o) || n++ >= most) continue;
        char t[64];
        if (plain) strlcpy(t, o->valuestring, sizeof t);
        else word(t, sizeof t, o->valuestring);
        ctl_btn(p, t, !strcmp(o->valuestring, now), id, C_WORD, key, o->valuestring);
    }
}

static void on_slide(lv_event_t *e)
{
    ctl_t *c = lv_event_get_user_data(e);
    int v = lv_slider_get_value(c->slider);
    char s[24];
    say(s, sizeof s, c->fmt, c->unit, v);
    kit_set_text(c->label, s);
    if (lv_event_get_code(e) == LV_EVENT_VALUE_CHANGED) {
        c->has_mine = true;
        return;
    }
    if (!c->has_mine) return;
    c->has_mine = false;
    home_touched(3500);
    if (!strcmp(c->key, "brightness") && v < 1) home_act(c->id, "off");
    else home_set_number(c->id, c->key, v);
}

/* a slider with what it stands at beside it */
static void slid(lv_obj_t *p, const char *id, const char *key, const double *value, double from, double to, int fmt)
{
    lv_obj_t *s = home_slider(p, (int)round(from), (int)round(to), (int)round(value ? *value : from), TEXT);
    lv_obj_set_width(s, P(520));
    lv_obj_set_style_margin_hor(s, P(12), 0);
    lv_obj_set_style_margin_ver(s, P(16), 0);
    char t[24] = "–";
    if (value) say(t, sizeof t, fmt, "", *value);
    lv_obj_t *l = kit_label(p, font_text(24), TEXT, t);
    lv_obj_set_width(l, P(110));
    lv_obj_set_style_text_align(l, LV_TEXT_ALIGN_RIGHT, 0);
    ctl_t *c = ctl(s, id, C_SLIDE, key);
    if (!c) return;
    c->slider = s;
    c->label = l;
    c->fmt = fmt;
    lv_obj_add_event_cb(s, on_slide, LV_EVENT_VALUE_CHANGED, c);
    lv_obj_add_event_cb(s, on_slide, LV_EVENT_RELEASED, c);
}

static void step_send(lv_timer_t *tm)
{
    ctl_t *c = lv_timer_get_user_data(tm);
    c->timer = NULL;
    home_touched(3000);
    if (c->other_key) {
        cJSON *b = cJSON_CreateObject();
        cJSON_AddNumberToObject(b, c->key, c->mine);
        cJSON_AddNumberToObject(b, c->other_key, c->other);
        home_set(c->id, b);
    } else {
        home_set_number(c->id, c->key, c->mine);
    }
}

static void on_step(lv_event_t *e)
{
    ctl_t *c = lv_obj_get_user_data(lv_event_get_target(e));
    int dir = (int)(intptr_t)lv_event_get_user_data(e);
    double v = c->mine + dir * c->step;
    c->mine = v < c->lo ? c->lo : v > c->hi ? c->hi : v;
    char s[32];
    say(s, sizeof s, c->fmt, c->unit, c->mine);
    kit_set_text(c->label, s);
    home_touched(1200);
    if (c->timer) lv_timer_delete(c->timer);
    c->timer = lv_timer_create(step_send, 600, c);   /* a few taps in a row are one change */
    lv_timer_set_repeat_count(c->timer, 1);
}

/* − value +, by the thing's own step and between its own ends */
static ctl_t *stepped(lv_obj_t *p, const char *id, const char *key, double value, double step, double lo, double hi, int fmt, const char *unit, bool compact)
{
    lv_obj_t *minus = btn(p, "−", false);
    char s[32];
    say(s, sizeof s, fmt, unit, value);
    lv_obj_t *l = kit_label(p, compact ? font_text(26) : font_light(44), TEXT, s);
    lv_obj_set_width(l, P(compact ? 130 : 170));
    lv_obj_set_style_text_align(l, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_t *plus = btn(p, "+", false);
    ctl_t *c = ctl(l, id, C_STEP, key);
    if (!c) return NULL;
    c->label = l;
    c->mine = value;
    c->step = step > 0 ? step : 1;
    c->lo = lo;
    c->hi = hi;
    c->fmt = fmt;
    strlcpy(c->unit, unit ? unit : "", sizeof c->unit);
    lv_obj_set_user_data(minus, c);
    lv_obj_set_user_data(plus, c);
    lv_obj_add_event_cb(minus, on_step, LV_EVENT_CLICKED, (void *)(intptr_t)-1);
    lv_obj_add_event_cb(plus, on_step, LV_EVENT_CLICKED, (void *)(intptr_t)1);
    return c;
}

static double num(const cJSON *o, const char *k, double or_else)
{
    double v = or_else;
    hj_num(o, k, &v);
    return v;
}

static bool any(const cJSON *o, const char *k) { return cJSON_GetArraySize(hj_list(o, k)) > 0; }

static void numbered(lv_obj_t *p, const char *id, const cJSON *n, bool compact)
{
    double lo = num(n, "min", 0);
    stepped(p, id, "value", num(n, "value", lo), num(n, "step", 1), lo, num(n, "max", 100), F_PLAIN, hj_str(n, "unit"), compact);
}

/* ------------------------------------------------------------------ what a thing says, and what sets it */

static void join(char *out, size_t n, const char *more)
{
    if (out[0]) strlcat(out, "  ·  ", n);
    strlcat(out, more, n);
}

/* what a thing says of itself when nothing of it is set from here */
static void readings(lv_obj_t *p, const cJSON *it)
{
    char said[200] = "", t[48], w[40];
    double v;
    const cJSON *c = hj_obj(it, "climate"), *f = hj_obj(it, "fan"), *h = hj_obj(it, "humidifier");
    if (c) {
        if (hj_num(c, "current", &v)) { home_degrees(w, sizeof w, v); snprintf(t, sizeof t, "Now %s", w); join(said, sizeof said, t); }
        if (hj_num(c, "target", &v)) { home_degrees(w, sizeof w, v); snprintf(t, sizeof t, "Set to %s", w); join(said, sizeof said, t); }
        if (hj_num(c, "humidity", &v)) { snprintf(t, sizeof t, "Humidity %d%%", (int)round(v)); join(said, sizeof said, t); }
        if (hj_str(c, "preset")[0]) { word(t, sizeof t, hj_str(c, "preset")); join(said, sizeof said, t); }
    }
    if (f) {
        if (hj_num(f, "speed", &v)) { snprintf(t, sizeof t, "Speed %d%%", (int)round(v)); join(said, sizeof said, t); }
        if (hj_str(f, "preset")[0]) { word(t, sizeof t, hj_str(f, "preset")); join(said, sizeof said, t); }
    }
    if (h) {
        if (hj_num(h, "current", &v)) { snprintf(t, sizeof t, "Now %d%%", (int)round(v)); join(said, sizeof said, t); }
        if (hj_num(h, "target", &v)) { snprintf(t, sizeof t, "Set to %d%%", (int)round(v)); join(said, sizeof said, t); }
    }
    if (hj_num(hj_obj(it, "cover"), "position", &v)) { snprintf(t, sizeof t, "%d%% open", (int)round(v)); join(said, sizeof said, t); }
    if (said[0]) note(p, 26, TEXT, said);
}

/* a fan's speed button carries its percent in `mine` */
static void on_speed(lv_event_t *e)
{
    ctl_t *c = lv_event_get_user_data(e);
    home_touched(2500);
    lv_obj_t *b = lv_event_get_target(e), *row = lv_obj_get_parent(b);
    for (uint32_t i = 0; i < lv_obj_get_child_count(row); i++) {
        lv_obj_t *o = lv_obj_get_child(row, i);
        lit(o, o == b);
    }
    home_set_number(c->id, c->key, c->mine);
}

static void controls(lv_obj_t *p, const cJSON *it)
{
    const char *id = hj_str(it, "id"), *dom = hj_str(it, "domain");
    bool on = home_on(it);
    char t[200], w[48];
    double v;
    lv_obj_t *r;

    if (home_in(dom, TOGGLES)) {
        r = part(p, "Power");
        ctl_btn(r, "On", on, id, C_ACT, NULL, "on");
        ctl_btn(r, "Off", !on, id, C_ACT, NULL, "off");
    } else if (home_in(dom, RUNS)) {
        r = wrap(p, 10);
        ctl_btn(r, !strcmp(dom, "scene") || !strcmp(dom, "script") ? "Run it" : "Press it", true, id, C_RUN, NULL, NULL);
    } else if (!strcmp(dom, "lock")) {
        r = part(p, "The lock");
        ctl_btn(r, "Lock", !on, id, C_ACT, NULL, "on");
        ctl_btn(r, "Unlock", on, id, C_ACT, NULL, "off");
    }

    const cJSON *c = hj_obj(it, "climate");
    if (c) {
        double step = num(c, "step", 0.5), lo = num(c, "min", 7), hi = num(c, "max", 35), target, low, high;
        t[0] = 0;
        if (hj_num(c, "current", &v)) { home_degrees(w, sizeof w, v); snprintf(t, sizeof t, "Now %s", w); }
        if (hj_str(c, "action")[0]) { word(w, sizeof w, hj_str(c, "action")); join(t, sizeof t, w); }
        if (hj_num(c, "humidity", &v)) { snprintf(w, sizeof w, "humidity %d%%", (int)round(v)); join(t, sizeof t, w); }
        if (t[0]) note(p, 26, DIM, t);
        if (hj_num(c, "target", &target)) stepped(part(p, "Set to"), id, "temperature", target, step, lo, hi, F_DEG, "", false);
        if (hj_num(c, "low", &low) && hj_num(c, "high", &high)) {
            /* a range is set whole: one end moved, the other said again */
            ctl_t *s = stepped(part(p, "Heat to"), id, "low", low, step, lo, high, F_DEG, "", false);
            if (s) { s->other_key = "high"; s->other = high; }
            s = stepped(part(p, "Cool to"), id, "high", high, step, low, hi, F_DEG, "", false);
            if (s) { s->other_key = "low"; s->other = low; }
        }
        if (any(c, "modes")) chips(part(p, "Mode"), hj_list(c, "modes"), hj_str(c, "mode"), id, "mode", false, 16);
        if (any(c, "presets")) chips(part(p, "Preset"), hj_list(c, "presets"), hj_str(c, "preset"), id, "preset", false, 16);
        if (any(c, "fans")) chips(part(p, "Fan"), hj_list(c, "fans"), hj_str(c, "fan"), id, "fan", false, 16);
        if (any(c, "swings")) chips(part(p, "Swing"), hj_list(c, "swings"), hj_str(c, "swing"), id, "swing", false, 16);
        if (hj_is(c, "canHumidity")) {
            bool has = hj_num(c, "targetHumidity", &v);
            slid(part(p, "Humidity"), id, "humidity", has ? &v : NULL, num(c, "minHumidity", 30), num(c, "maxHumidity", 99), F_PCT);
        }
    }

    const cJSON *f = hj_obj(it, "fan");
    if (f) {
        double step = num(f, "step", 1), speed = 0;
        bool has = hj_num(f, "speed", &speed);
        if (hj_is(f, "canSpeed")) {
            r = part(p, "Speed");
            int speeds = (int)round(100 / (step > 0 ? step : 1));
            if (speeds >= 2 && speeds <= 6) {   /* a fan of a few speeds: each its own button */
                int at = on && has ? (int)round(speed / step) : 0;
                for (int i = 1; i <= speeds; i++) {
                    snprintf(w, sizeof w, "%d", i);
                    lv_obj_t *b = btn(r, w, i == at);
                    ctl_t *k = ctl(b, id, C_SLIDE, "speed");
                    if (!k) continue;
                    int pct = (int)round(i * step);
                    k->mine = pct < 1 ? 1 : pct > 100 ? 100 : pct;
                    lv_obj_add_event_cb(b, on_speed, LV_EVENT_CLICKED, k);
                }
            } else {
                v = on ? speed : 0;
                slid(r, id, "speed", on && !has ? NULL : &v, 0, 100, F_PCT);
            }
        }
        if (any(f, "presets")) chips(part(p, "Mode"), hj_list(f, "presets"), hj_str(f, "preset"), id, "preset", false, 16);
        if (hj_is(f, "canOscillate")) {
            r = part(p, "Swing");
            bool osc = hj_is(f, "oscillating");
            ctl_t *k = ctl_btn(r, "On", osc, id, C_FLAG, "oscillating", NULL);
            if (k) k->flag = true;
            k = ctl_btn(r, "Off", !osc, id, C_FLAG, "oscillating", NULL);
            if (k) k->flag = false;
        }
        if (hj_is(f, "canDirection")) {
            r = part(p, "Turns");
            ctl_btn(r, "Forward", !strcmp(hj_str(f, "direction"), "forward"), id, C_WORD, "direction", "forward");
            ctl_btn(r, "Reverse", !strcmp(hj_str(f, "direction"), "reverse"), id, C_WORD, "direction", "reverse");
        }
    }

    const cJSON *h = hj_obj(it, "humidifier");
    if (h) {
        if (hj_num(h, "current", &v)) {
            snprintf(t, sizeof t, "Now %d%%", (int)round(v));
            if (hj_str(h, "action")[0]) { word(w, sizeof w, hj_str(h, "action")); join(t, sizeof t, w); }
            note(p, 26, DIM, t);
        }
        bool has = hj_num(h, "target", &v);
        slid(part(p, "Humidity"), id, "humidity", has ? &v : NULL, num(h, "min", 0), num(h, "max", 100), F_PCT);
        if (any(h, "modes")) chips(part(p, "Mode"), hj_list(h, "modes"), hj_str(h, "mode"), id, "mode", false, 16);
    }

    const cJSON *l = hj_obj(it, "light");
    if (l) {
        if (hj_is(l, "dims")) {
            v = num(l, "brightness", 0);
            slid(part(p, "Brightness"), id, "brightness", &v, 0, 100, F_PCT);
        }
        if (hj_is(l, "canKelvin")) {
            double lo = num(l, "minKelvin", 2000), hi = num(l, "maxKelvin", 6500);
            bool has = hj_num(l, "kelvin", &v);
            if (has) v = v < lo ? lo : v > hi ? hi : v;
            slid(part(p, "White"), id, "kelvin", has ? &v : NULL, lo, hi, F_KELVIN);
        }
        if (hj_is(l, "canColor")) {
            static const uint8_t SWATCHES[][3] = {{255, 255, 255}, {255, 197, 143}, {255, 59, 48}, {255, 149, 0}, {255, 214, 10}, {52, 199, 89},
                                                  {0, 199, 190}, {10, 132, 255}, {94, 92, 230}, {175, 82, 222}, {255, 55, 95}};
            const cJSON *now = hj_list(l, "color");
            int rgb[3] = {-999, -999, -999}, i = 0;
            const cJSON *x;
            cJSON_ArrayForEach(x, now) {
                if (i < 3 && cJSON_IsNumber(x)) rgb[i++] = x->valueint;
            }
            r = part(p, "Color");
            for (size_t s = 0; s < sizeof SWATCHES / sizeof *SWATCHES; s++) {
                bool near = abs(rgb[0] - SWATCHES[s][0]) + abs(rgb[1] - SWATCHES[s][1]) + abs(rgb[2] - SWATCHES[s][2]) < 40;
                lv_obj_t *b = home_box(r);
                lv_obj_add_flag(b, LV_OBJ_FLAG_CLICKABLE);
                lv_obj_set_size(b, P(54), P(54));
                lv_obj_set_style_radius(b, LV_RADIUS_CIRCLE, 0);
                lv_obj_set_style_bg_color(b, lv_color_make(SWATCHES[s][0], SWATCHES[s][1], SWATCHES[s][2]), 0);
                lv_obj_set_style_bg_opa(b, LV_OPA_COVER, 0);
                lv_obj_set_style_border_width(b, near ? P(5) : 1, 0);
                lv_obj_set_style_border_color(b, near ? ACCENT : lv_color_hex(0x6d7076), 0);
                ctl_t *k = ctl(b, id, C_COLOR, "color");
                if (!k) continue;
                memcpy(k->rgb, SWATCHES[s], 3);
                lv_obj_add_event_cb(b, on_ctl, LV_EVENT_CLICKED, k);
            }
        }
        if (any(l, "effects")) chips(part(p, "Effect"), hj_list(l, "effects"), hj_str(l, "effect"), id, "effect", false, 16);
    }

    c = hj_obj(it, "cover");
    if (c) {
        r = part(p, "The cover");
        if (hj_is(c, "canOpen")) ctl_btn(r, "Open", false, id, C_ACT, "action", "open");
        if (hj_is(c, "canStop")) ctl_btn(r, "Stop", false, id, C_ACT, "action", "stop");
        if (hj_is(c, "canClose")) ctl_btn(r, "Close", false, id, C_ACT, "action", "close");
        bool has = hj_num(c, "position", &v);
        if (hj_is(c, "canPosition")) slid(part(p, "Open by"), id, "position", has ? &v : NULL, 0, 100, F_PCT);
        has = hj_num(c, "tilt", &v);
        if (hj_is(c, "canTilt")) slid(part(p, "Tilt"), id, "tilt", has ? &v : NULL, 0, 100, F_PCT);
    }

    const cJSON *vac = hj_obj(it, "vacuum");
    if (vac) {
        static const char *const CAN[] = {"canStart", "canPause", "canStop", "canDock", "canSpot", "canLocate"},
                          *const DOES[] = {"start", "pause", "stop", "dock", "spot", "locate"},
                          *const SAYS[] = {"Start", "Pause", "Stop", "To its dock", "This spot", "Find it"};
        r = part(p, "The vacuum");
        for (int i = 0; i < 6; i++) {
            if (hj_is(vac, CAN[i])) ctl_btn(r, SAYS[i], false, id, C_ACT, "action", DOES[i]);
        }
        if (any(vac, "fans")) chips(part(p, "Suction"), hj_list(vac, "fans"), hj_str(vac, "fan"), id, "fan", false, 12);
        if (hj_num(it, "battery", &v)) {
            snprintf(t, sizeof t, "Battery %d%%", (int)round(v));
            note(p, 24, DIM, t);
        }
    }

    const cJSON *sel = hj_obj(it, "select");
    if (sel) chips(wrap(p, 10), hj_list(sel, "options"), hj_str(sel, "option"), id, "option", false, 40);

    const cJSON *n = hj_obj(it, "number");
    if (n) numbered(wrap(p, 14), id, n, false);

    const cJSON *wh = hj_obj(it, "heater");
    if (wh) {
        if (hj_num(wh, "current", &v)) {
            home_degrees(w, sizeof w, v);
            snprintf(t, sizeof t, "Now %s", w);
            note(p, 26, DIM, t);
        }
        if (hj_num(wh, "target", &v)) stepped(part(p, "Set to"), id, "temperature", v, num(wh, "step", 1), num(wh, "min", 30), num(wh, "max", 65), F_DEG, "", false);
        if (any(wh, "modes")) chips(part(p, "Mode"), hj_list(wh, "modes"), hj_str(wh, "mode"), id, "mode", false, 16);
    }
}

/* something else of the same device: a reading, or a setting of it with what sets it */
static void also(lv_obj_t *p, const cJSON *x, const char *of)
{
    const char *id = hj_str(x, "id"), *dom = hj_str(x, "domain");
    bool may = home_may(x), on = home_on(x);
    const cJSON *sel = hj_obj(x, "select"), *n = hj_obj(x, "number");
    lv_obj_t *box = lv_obj_create(p);
    lv_obj_remove_style_all(box);
    lv_obj_set_size(box, lv_pct(100), LV_SIZE_CONTENT);
    lv_obj_remove_flag(box, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_flex_flow(box, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(box, P(8), 0);
    lv_obj_set_style_radius(box, P(14), 0);
    lv_obj_set_style_bg_color(box, lv_color_hex(0x1f2630), 0);
    lv_obj_set_style_bg_opa(box, LV_OPA_COVER, 0);
    lv_obj_set_style_pad_hor(box, P(16), 0);
    lv_obj_set_style_pad_ver(box, P(10), 0);
    lv_obj_t *r = home_row(box, 12);
    lv_obj_set_width(r, lv_pct(100));
    home_image(r, home_icon_of(dom, hj_str(x, "class")), HI_SMALL, DIM);
    char name[64];
    home_short(name, sizeof name, hj_str(x, "name"), of);
    lv_obj_t *l = home_line(r, font_text(26), TEXT, name);
    lv_obj_set_flex_grow(l, 1);
    if (may && home_in(dom, TOGGLES)) ctl_btn(r, on ? "On" : "Off", on, id, C_RUN, NULL, NULL);
    else if (may && home_in(dom, RUNS)) ctl_btn(r, "Press", false, id, C_RUN, NULL, NULL);
    else if (may && n) numbered(r, id, n, true);
    else if (!(may && sel)) kit_label(r, font_text(26), DIM, hj_str(x, "text"));
    if (may && sel) chips(wrap(box, 10), hj_list(sel, "options"), hj_str(sel, "option"), id, "option", false, 40);
}

/* ------------------------------------------------------------------ the panel */

static uint32_t sum_of(const cJSON *it)
{
    uint32_t h = 2166136261u;
    const char *device = hj_str(it, "device");
    const cJSON *x;
    cJSON_ArrayForEach(x, hj_list(HOME, "items")) {
        if (x != it && (!device[0] || strcmp(hj_str(x, "device"), device))) continue;
        cJSON *copy = cJSON_Duplicate(x, true);
        /* what a player plays is not on the panel */
        if (copy) cJSON_DeleteItemFromObjectCaseSensitive(copy, "media");
        if (copy) cJSON_DeleteItemFromObjectCaseSensitive(copy, "changed");
        char *s = copy ? cJSON_PrintUnformatted(copy) : NULL;
        for (const char *p = s; p && *p; p++) h = (h ^ (uint8_t)*p) * 16777619u;
        cJSON_free(s);
        cJSON_Delete(copy);
    }
    return h;
}

static void fill(const cJSON *it)
{
    const char *id = hj_str(it, "id"), *dom = hj_str(it, "domain"), *device = hj_str(it, "device");
    lv_obj_t *r = home_row(col, 14);
    lv_obj_set_width(r, lv_pct(100));
    home_image(r, home_icon_of(dom, hj_str(it, "class")), HI_BIG, DIM);
    lv_obj_t *l = home_line(r, font_text(30), TEXT, hj_str(it, "text"));
    lv_obj_set_flex_grow(l, 1);
    const char *state = hj_str(it, "state");
    if (!strcmp(state, "unavailable") || !strcmp(state, "missing")) {
        note(col, 24, DIM, "It does not answer Home Assistant right now.");
    } else if (!hj_is(it, "control")) {
        readings(col, it);
        /* of what could be set, and is not from this wall: why */
        if (home_in(dom, TOGGLES) || home_in(dom, RUNS) || home_in(dom, RICH) || !strcmp(dom, "lock")) {
            note(col, 22, DIM, "Only shown on this wall. An admin lets a tap in under Home › Choose, with the things of its room.");
        }
    } else {
        controls(col, it);
    }
    bool first = true;
    const cJSON *x;
    cJSON_ArrayForEach(x, hj_list(HOME, "items")) {
        if (!device[0] || x == it || strcmp(hj_str(x, "device"), device)) continue;
        if (first) head(col, "ALSO OF THIS DEVICE");
        first = false;
        also(col, x, hj_str(it, "name"));
    }
    (void)id;
    shown = sum_of(it);
    stale = false;
}

static void on_closed(lv_event_t *e)
{
    col = NULL;
    thing_id[0] = 0;
}

void ui_home_open_thing(const char *id)
{
    const cJSON *it = home_item(id);
    if (!it) return;
    char name[64], t[72];
    strlcpy(t, id, sizeof t);   /* id may be the open panel's own */
    home_short(name, sizeof name, hj_str(it, "name"), hj_str(it, "room"));
    lv_obj_t *c = kit_panel(name, P(1000), P(664));
    strlcpy(thing_id, t, sizeof thing_id);
    col = c;
    lv_obj_add_event_cb(c, on_closed, LV_EVENT_DELETE, NULL);
    fill(it);
}

bool ui_home_thing_open(void) { return col != NULL; }

/* the house says something else: the panel anew when it is of this thing or its device, once no finger is at it */
void ui_home_thing_changed(void)
{
    if (!col) return;
    const cJSON *it = home_item(thing_id);
    if (!it) {   /* it is no longer among the display's things */
        kit_close_panel();
        return;
    }
    if (sum_of(it) == shown) return;
    if (home_busy()) {
        stale = true;
        return;
    }
    lv_obj_t *body = lv_obj_get_parent(col);
    int y = lv_obj_get_scroll_y(body);
    lv_obj_clean(col);
    fill(it);
    lv_obj_update_layout(body);
    lv_obj_scroll_to_y(body, y, LV_ANIM_OFF);
}

void ui_home_thing_tick(void)
{
    if (col && stale && !home_busy()) ui_home_thing_changed();
}
