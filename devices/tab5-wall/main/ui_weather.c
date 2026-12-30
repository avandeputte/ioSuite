/* The weather on a whole view, from the start page's own weather (/api/weather): now, with what it feels like and the
 * day's facts; the next twelve hours as a line, with the chance of rain under it; the coming days with how far each
 * one's temperature goes within the week's; and the warnings in force.
 *
 * The hours and the days are a part each that draws itself (see ui.c, "parts that draw themselves"). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "cJSON.h"
#include "esp_timer.h"
#include "wall.h"
#include "icons.h"

#define TEXT lv_color_white()
#define DIM lv_color_hex(0xc3c7cf)
#define RED lv_color_hex(0xff7a6e)
#define SUNNY lv_color_hex(0xffd36b)
#define RAINY lv_color_hex(0x9fd0ff)
#define MOONY lv_color_hex(0xe8ecff)
#define FRESH_S 600   /* asked for again this often while it is on screen */

typedef struct {
    char at[12];
    int temp, rain, icon;
    bool has;
} hour_t;

typedef struct {
    char day[8], text[48];
    int lo, hi, rain, icon;
    bool has;
} day_t;

static cJSON *WX;
static time_t got_at;
static int64_t tried_ms;
static bool asking;
static char why[96];
static lv_obj_t *root, *hours_o, *days_o;
static hour_t HOUR[12];
static day_t DAY[6];
static int nhours, ndays;

/* ------------------------------------------------------------------ reading the answer */

static const cJSON *in(const cJSON *o, const char *k) { return cJSON_GetObjectItemCaseSensitive(o, k); }

static const char *str(const cJSON *o, const char *k)
{
    const cJSON *v = in(o, k);
    return cJSON_IsString(v) && v->valuestring ? v->valuestring : "";
}

static bool num(const cJSON *o, const char *k, double *out)
{
    const cJSON *v = in(o, k);
    if (!cJSON_IsNumber(v)) return false;
    *out = v->valuedouble;
    return true;
}

static int whole(double v) { return (int)(v < 0 ? v - 0.5 : v + 0.5); }

/* a temperature the start page gives in °C, in the household's unit */
static bool deg(const cJSON *o, const char *k, bool imperial, int *out)
{
    double c;
    if (!num(o, k, &c)) return false;
    *out = whole(imperial ? c * 9 / 5 + 32 : c);
    return true;
}

/* of the two a reading comes in */
static bool either(const cJSON *o, const char *k, bool imperial, double *out) { return num(in(o, k), imperial ? "imperial" : "metric", out); }

/* "2026-11-23T14:30:00-05:00": its hour and minute, as the place's clock has them */
static bool clock_of(const char *iso, int *h, int *m)
{
    return strlen(iso) >= 16 && sscanf(iso + 11, "%2d:%2d", h, m) == 2;
}

static void lay(void)
{
    bool imperial = !strcmp(str(WX, "units"), "imperial");
    const cJSON *x;
    nhours = ndays = 0;
    cJSON_ArrayForEach(x, in(WX, "hourly")) {
        if (nhours >= 12) break;
        hour_t *h = &HOUR[nhours++];
        memset(h, 0, sizeof *h);
        int hh, mm;
        double r;
        if (clock_of(str(x, "t"), &hh, &mm)) {
            if (S.clock24) snprintf(h->at, sizeof h->at, "%02d", hh);
            else snprintf(h->at, sizeof h->at, "%d %s", hh % 12 ? hh % 12 : 12, hh < 12 ? "AM" : "PM");
        }
        h->has = deg(x, "temp", imperial, &h->temp);
        h->rain = num(x, "rain", &r) ? whole(r) : 0;
        h->icon = num(x, "icon", &r) ? (int)r : 0;
    }
    static const char *WD[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
    cJSON_ArrayForEach(x, in(in(WX, "forecast"), "days")) {
        if (ndays >= 6) break;
        day_t *d = &DAY[ndays];
        memset(d, 0, sizeof *d);
        int y, m, dd;
        double r;
        if (!ndays) {
            strlcpy(d->day, "Today", sizeof d->day);
        } else if (sscanf(str(x, "date"), "%d-%d-%d", &y, &m, &dd) == 3) {
            struct tm t = {.tm_year = y - 1900, .tm_mon = m - 1, .tm_mday = dd, .tm_hour = 12, .tm_isdst = -1};
            mktime(&t);
            strlcpy(d->day, WD[t.tm_wday % 7], sizeof d->day);
        }
        strlcpy(d->text, str(x, "text"), sizeof d->text);
        d->has = deg(x, "min", imperial, &d->lo) && deg(x, "max", imperial, &d->hi);
        d->rain = num(x, "rain", &r) ? whole(r) : 0;
        d->icon = num(x, "icon", &r) ? (int)r : 0;
        ndays++;
    }
}

/* ------------------------------------------------------------------ the hours */

static void icon_at(lv_layer_t *layer, int n, bool day, int px, int cx, int cy)
{
    icon_kind_t k = icon_for_accuweather(n, day);
    const lv_image_dsc_t *im = kit_icon(k, P(px));
    lv_draw_image_dsc_t d;
    lv_draw_image_dsc_init(&d);
    d.src = im;
    d.recolor = k == ICON_MOON || k == ICON_PARTLY_NIGHT ? MOONY : SUNNY;
    d.recolor_opa = LV_OPA_COVER;
    lv_area_t a = {cx - im->header.w / 2, cy - im->header.h / 2, 0, 0};
    a.x2 = a.x1 + im->header.w - 1;
    a.y2 = a.y1 + im->header.h - 1;
    lv_draw_image(layer, &d, &a);
}

/* the temperature as a line with each hour's reading on it, the chance of rain as bars under it, and under those the
 * sky and the hour */
static void on_hours_draw(lv_event_t *e)
{
    lv_layer_t *layer = lv_event_get_layer(e);
    if (!layer || !nhours) return;
    lv_area_t a;
    lv_obj_get_coords(hours_o, &a);
    int pad = P(14), x0 = a.x1 + pad, w = lv_area_get_width(&a) - 2 * pad, step = w / nhours;
    const lv_font_t *f_hour = font_text(16), *f_rain = font_text(15), *f_temp = font_bold(22);
    int hour_y = a.y2 - pad - lv_font_get_line_height(f_hour) + 1, icon_y = hour_y - P(4) - P(26) / 2, rain_y = icon_y - P(26) / 2 - P(2) - lv_font_get_line_height(f_rain);
    int floor_y = rain_y - P(6), top = a.y1 + pad + lv_font_get_line_height(f_temp) + P(12), bottom = floor_y - P(12);
    if (bottom < top) bottom = top;
    int low = 0, high = 0, known = 0;
    for (int i = 0; i < nhours; i++) {
        if (!HOUR[i].has) continue;
        if (!known++ || HOUR[i].temp < low) low = HOUR[i].temp;
        if (known == 1 || HOUR[i].temp > high) high = HOUR[i].temp;
    }
    int span = high - low > 0 ? high - low : 1;
    /* the chance of rain, from the bottom up */
    for (int i = 0; i < nhours; i++) {
        if (HOUR[i].rain < 10) continue;
        int tall = (floor_y - a.y1 - pad) * HOUR[i].rain * 55 / 10000;
        if (tall < P(6)) tall = P(6);
        kit_draw_fill(layer, RAINY, 82, P(6), x0 + step * i + step * 22 / 100, floor_y - tall, step * 56 / 100, tall);
    }
    int px = 0, py = 0;
    bool was = false;
    for (int i = 0; i < nhours; i++) {
        if (!HOUR[i].has) continue;
        int x = x0 + step * i + step / 2, y = bottom - (HOUR[i].temp - low) * (bottom - top) / span;
        if (was) {
            lv_draw_line_dsc_t l;
            lv_draw_line_dsc_init(&l);
            l.color = SUNNY;
            l.width = P(4);
            l.round_start = l.round_end = 1;
            l.p1.x = px;
            l.p1.y = py;
            l.p2.x = x;
            l.p2.y = y;
            lv_draw_line(layer, &l);
        }
        px = x;
        py = y;
        was = true;
    }
    static char temps[12][8];   /* the readings' words stay until the frame is drawn */
    for (int i = 0; i < nhours; i++) {
        int cx = x0 + step * i + step / 2;
        if (HOUR[i].has) {
            int y = bottom - (HOUR[i].temp - low) * (bottom - top) / span;
            kit_draw_fill(layer, SUNNY, LV_OPA_COVER, LV_RADIUS_CIRCLE, cx - P(6), y - P(6), 2 * P(6), 2 * P(6));
            snprintf(temps[i], sizeof temps[i], "%d°", HOUR[i].temp);
            kit_draw_text(layer, f_temp, TEXT, LV_OPA_COVER, temps[i], cx - step / 2, y - P(10) - lv_font_get_line_height(f_temp), step, LV_TEXT_ALIGN_CENTER);
        }
        static char rains[12][8];
        if (HOUR[i].rain >= 10) {
            snprintf(rains[i], sizeof rains[i], "%d%%", HOUR[i].rain);
            kit_draw_text(layer, f_rain, RAINY, LV_OPA_COVER, rains[i], cx - step / 2, rain_y, step, LV_TEXT_ALIGN_CENTER);
        }
        icon_at(layer, HOUR[i].icon, true, 26, cx, icon_y);
        kit_draw_text(layer, f_hour, DIM, LV_OPA_COVER, HOUR[i].at, cx - step / 2, hour_y, step, LV_TEXT_ALIGN_CENTER);
    }
}

/* ------------------------------------------------------------------ the days */

/* the sky, the chance of rain, and how far the day's temperature goes within the week's */
static void on_days_draw(lv_event_t *e)
{
    lv_layer_t *layer = lv_event_get_layer(e);
    if (!layer || !ndays) return;
    lv_area_t a;
    lv_obj_get_coords(days_o, &a);
    int pad = P(18), x0 = a.x1 + pad, w = lv_area_get_width(&a) - 2 * pad, rh = (lv_area_get_height(&a) - 2 * P(8)) / ndays;
    const lv_font_t *f = font_text(24), *f_rain = font_text(18), *f_text = font_text(20);
    int low = 0, high = 0, known = 0;
    for (int i = 0; i < ndays; i++) {
        if (!DAY[i].has) continue;
        if (!known++ || DAY[i].lo < low) low = DAY[i].lo;
        if (known == 1 || DAY[i].hi > high) high = DAY[i].hi;
    }
    int span = high - low > 0 ? high - low : 1;
    static char los[6][8], his[6][8], rains[6][8], texts[6][48];
    for (int i = 0; i < ndays; i++) {
        const day_t *d = &DAY[i];
        int cy = a.y1 + P(8) + rh * i + rh / 2, x = x0;
        kit_draw_text(layer, f, TEXT, LV_OPA_COVER, d->day, x, cy - lv_font_get_line_height(f) / 2, P(78), LV_TEXT_ALIGN_LEFT);
        x += P(78) + P(12);
        icon_at(layer, d->icon, true, 36, x + P(18), cy);
        x += P(36) + P(12);
        if (d->rain >= 20) {
            snprintf(rains[i], sizeof rains[i], "%d%%", d->rain);
            kit_draw_text(layer, f_rain, RAINY, LV_OPA_COVER, rains[i], x, cy - lv_font_get_line_height(f_rain) / 2, P(48), LV_TEXT_ALIGN_LEFT);
        }
        x += P(48) + P(12);
        int text_w = w * 30 / 100;
        kit_fit(texts[i], sizeof texts[i], d->text, f_text, text_w);
        kit_draw_text(layer, f_text, DIM, LV_OPA_COVER, texts[i], x, cy - lv_font_get_line_height(f_text) / 2, text_w, LV_TEXT_ALIGN_LEFT);
        x += text_w + P(12);
        int right = x0 + w - P(52), bar_x = x + P(52) + P(12), bar_w = right - P(12) - bar_x;
        if (!d->has || bar_w < P(20)) continue;
        snprintf(los[i], sizeof los[i], "%d°", d->lo);
        snprintf(his[i], sizeof his[i], "%d°", d->hi);
        kit_draw_text(layer, f, DIM, LV_OPA_COVER, los[i], x, cy - lv_font_get_line_height(f) / 2, P(52), LV_TEXT_ALIGN_RIGHT);
        kit_draw_text(layer, f, TEXT, LV_OPA_COVER, his[i], right, cy - lv_font_get_line_height(f) / 2, P(52), LV_TEXT_ALIGN_LEFT);
        kit_draw_fill(layer, lv_color_white(), LV_OPA_20, LV_RADIUS_CIRCLE, bar_x, cy - P(5), bar_w, P(10));
        int from = (d->lo - low) * bar_w / span, to = (d->hi - low) * bar_w / span;
        if (to < from + P(10)) to = from + P(10);
        if (to > bar_w) {
            from -= to - bar_w;
            to = bar_w;
        }
        if (from < 0) from = 0;
        /* cold to warm along the week's whole span: this day's share of it */
        lv_draw_rect_dsc_t g;
        lv_draw_rect_dsc_init(&g);
        g.radius = LV_RADIUS_CIRCLE;
        g.bg_opa = LV_OPA_COVER;
        g.bg_color = lv_color_mix(SUNNY, RAINY, (uint8_t)(from * 255 / bar_w));
        g.bg_grad.dir = LV_GRAD_DIR_HOR;
        g.bg_grad.stops_count = 2;
        g.bg_grad.stops[0].color = g.bg_color;
        g.bg_grad.stops[0].opa = LV_OPA_COVER;
        g.bg_grad.stops[0].frac = 0;
        g.bg_grad.stops[1].color = lv_color_mix(SUNNY, RAINY, (uint8_t)(to * 255 / bar_w));
        g.bg_grad.stops[1].opa = LV_OPA_COVER;
        g.bg_grad.stops[1].frac = 255;
        lv_area_t seg = {bar_x + from, cy - P(5), bar_x + to - 1, cy - P(5) + P(10) - 1};
        lv_draw_rect(layer, &g, &seg);
    }
}

/* ------------------------------------------------------------------ the whole */

static lv_obj_t *box(lv_obj_t *parent)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

static lv_obj_t *line(lv_obj_t *parent, const lv_font_t *f, lv_color_t c, const char *text)
{
    lv_obj_t *l = kit_label(parent, f, c, text);
    lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
    lv_obj_set_size(l, lv_pct(100), lv_font_get_line_height(f));
    return l;
}

static lv_obj_t *sheet(lv_obj_t *parent, lv_event_cb_t draw)
{
    lv_obj_t *o = box(parent);
    lv_obj_set_width(o, lv_pct(100));
    lv_obj_set_style_radius(o, P(18), 0);
    lv_obj_set_style_bg_color(o, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(o, 115, 0);
    lv_obj_add_event_cb(o, draw, LV_EVENT_DRAW_MAIN, NULL);
    return o;
}

static void fact(lv_obj_t *row, const char *name, const char *value)
{
    lv_obj_t *t = box(row);
    lv_obj_set_height(t, lv_pct(100));
    lv_obj_set_flex_grow(t, 1);
    lv_obj_set_style_radius(t, P(16), 0);
    lv_obj_set_style_bg_color(t, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(t, 115, 0);
    lv_obj_set_style_pad_hor(t, P(16), 0);
    lv_obj_set_flex_flow(t, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(t, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_START);
    line(t, font_bold(15), DIM, name);
    line(t, font_text(26), TEXT, value[0] ? value : "–");
}

static void fill(void)
{
    if (!root) return;
    lv_obj_clean(root);
    hours_o = days_o = NULL;
    const cJSON *cur = in(WX, "current");
    if (!cJSON_IsObject(cur)) {
        const char *say = why[0] ? why : "Asking the start page…";
        if (WX && cJSON_IsFalse(in(WX, "enabled"))) say = "The weather is not set up on the start page";
        else if (WX && str(WX, "error")[0]) say = str(WX, "error");
        lv_obj_t *l = kit_label(root, font_text(30), DIM, say);
        lv_obj_set_width(l, lv_pct(80));
        lv_obj_set_style_text_align(l, LV_TEXT_ALIGN_CENTER, 0);
        lv_obj_center(l);
        return;
    }
    lay();
    bool imperial = !strcmp(str(WX, "units"), "imperial");
    const cJSON *first = cJSON_GetArrayItem(in(in(WX, "forecast"), "days"), 0);
    lv_obj_update_layout(root);
    int W = lv_obj_get_width(root), H = lv_obj_get_height(root), lw = P(400), gap = P(24);
    char t[96], u[48];
    double v;

    /* now, and the day's facts */
    lv_obj_t *left = box(root);
    lv_obj_set_size(left, lw, H);
    lv_obj_set_flex_flow(left, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(left, P(8), 0);
    lv_obj_t *now = box(left);
    lv_obj_set_flex_flow(now, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(now, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(now, P(18), 0);
    icon_kind_t k = icon_for_accuweather(num(cur, "icon", &v) ? (int)v : 0, !cJSON_IsFalse(in(cur, "isDay")));
    lv_obj_t *im = lv_image_create(now);
    lv_image_set_src(im, kit_icon(k, P(112)));
    lv_obj_set_style_image_recolor(im, k == ICON_MOON || k == ICON_PARTLY_NIGHT ? MOONY : SUNNY, 0);
    lv_obj_set_style_image_recolor_opa(im, LV_OPA_COVER, 0);
    if (either(cur, "temp", imperial, &v)) snprintf(t, sizeof t, "%d°", whole(v));
    else strlcpy(t, "–", sizeof t);
    kit_label(now, font_light(112), TEXT, t);
    line(left, font_text(32), TEXT, str(cur, "text"));
    strlcpy(t, str(WX, "location"), sizeof t);
    char *comma = strchr(t, ',');
    if (comma) *comma = 0;
    if (either(cur, "feels", imperial, &v)) {
        snprintf(u, sizeof u, "%sfeels like %d°", t[0] ? "  ·  " : "", whole(v));
        strlcat(t, u, sizeof t);
    }
    line(left, font_text(24), DIM, t);
    lv_obj_t *facts = box(left);
    lv_obj_set_width(facts, lv_pct(100));
    lv_obj_set_flex_grow(facts, 1);
    lv_obj_set_flex_flow(facts, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(facts, P(10), 0);
    lv_obj_set_style_margin_top(facts, P(6), 0);
    char val[8][40];
    int d, hh, mm;
    memset(val, 0, sizeof val);
    if (deg(first, "max", imperial, &d)) snprintf(val[0], sizeof val[0], "%d°", d);
    if (deg(first, "min", imperial, &d)) snprintf(val[1], sizeof val[1], "%d°", d);
    if (either(cur, "wind", imperial, &v)) snprintf(val[2], sizeof val[2], "%d %s", whole(v), imperial ? "mph" : "km/h");
    if (num(cur, "humidity", &v)) snprintf(val[3], sizeof val[3], "%d%%", whole(v));
    if (num(cur, "uv", &v)) {
        int n = whole(v);
        snprintf(val[4], sizeof val[4], "%d, %s", n, n <= 2 ? "low" : n <= 5 ? "moderate" : n <= 7 ? "high" : n <= 10 ? "very high" : "extreme");
    }
    strlcpy(val[5], str(in(first, "air"), "category"), sizeof val[5]);
    if (clock_of(str(first, "sunrise"), &hh, &mm)) fmt_clock(val[6], sizeof val[6], hh, mm);
    if (clock_of(str(first, "sunset"), &hh, &mm)) fmt_clock(val[7], sizeof val[7], hh, mm);
    static const char *NAMES[8] = {"HIGH", "LOW", "WIND", "HUMIDITY", "UV", "AIR", "SUNRISE", "SUNSET"};
    for (int i = 0; i < 8; i += 2) {
        lv_obj_t *r = box(facts);
        lv_obj_set_width(r, lv_pct(100));
        lv_obj_set_flex_grow(r, 1);
        lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW);
        lv_obj_set_style_pad_column(r, P(10), 0);
        fact(r, NAMES[i], val[i]);
        fact(r, NAMES[i + 1], val[i + 1]);
    }

    /* the warnings in force, the coming hours, the coming days */
    lv_obj_t *right = box(root);
    lv_obj_set_size(right, W - lw - gap, H);
    lv_obj_set_pos(right, lw + gap, 0);
    lv_obj_set_flex_flow(right, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(right, P(14), 0);
    const cJSON *warn = in(in(WX, "warnings"), "items"), *x;
    t[0] = 0;
    int n = 0;
    cJSON_ArrayForEach(x, warn) {
        if (n++ >= 2 || !str(x, "event")[0]) continue;
        if (t[0]) strlcat(t, "  ·  ", sizeof t);
        strlcat(t, str(x, "event"), sizeof t);
    }
    if (t[0]) {
        line(right, font_bold(24), RED, t);
    } else if (str(in(WX, "forecast"), "headline")[0]) {
        line(right, font_text(24), RAINY, str(in(WX, "forecast"), "headline"));
    }
    if (nhours) {
        hours_o = sheet(right, on_hours_draw);
        lv_obj_set_flex_grow(hours_o, 1);
    }
    if (ndays) {
        days_o = sheet(right, on_days_draw);
        if (nhours) lv_obj_set_height(days_o, P(268));
        else lv_obj_set_flex_grow(days_o, 1);
    }
}

static void on_root_gone(lv_event_t *e) { root = hours_o = days_o = NULL; }

void ui_weather_build(lv_obj_t *body)
{
    root = box(body);
    lv_obj_set_size(root, lv_pct(100), lv_pct(100));
    lv_obj_add_event_cb(root, on_root_gone, LV_EVENT_DELETE, NULL);
    fill();
}

/* ------------------------------------------------------------------ asking the start page */

static void fetch(void *arg)
{
    char w[96] = "";
    api_resp_t r = api_request("GET", "/api/weather", NULL, 96 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_ParseWithLength(r.body, r.len) : NULL;
    if (!j) {
        if (r.status == 200) strlcpy(w, "The start page's answer could not be read", sizeof w);
        else if (r.status > 0) snprintf(w, sizeof w, "The start page answered %d", r.status);
        else strlcpy(w, r.why[0] ? r.why : "No answer from the start page", sizeof w);
    }
    api_free(&r);
    /* when each part was read from the weather service: not shown, and without them an answer that says nothing new is
       the same as the one before */
    if (j) {
        cJSON_DeleteItemFromObject(j, "currentAt");
        cJSON_DeleteItemFromObject(j, "forecastAt");
    }
    ui_lock();
    asking = false;
    cJSON *old = j;
    bool said = strcmp(why, w) != 0;
    strlcpy(why, w, sizeof why);
    if (j) {
        got_at = time(NULL);
        if (!WX || !cJSON_Compare(j, WX, true)) {
            old = WX;
            WX = j;
            fill();
        }
    } else if (said && !WX) {
        fill();
    }
    ui_unlock();
    if (old) cJSON_Delete(old);
}

/* every second, holding the UI lock */
void ui_weather_tick(bool showing)
{
    if (!showing || asking || !S.token[0]) return;
    int64_t now = esp_timer_get_time() / 1000;
    if (tried_ms && now - tried_ms < 10000) return;
    if (WX && time(NULL) - got_at < FRESH_S) return;
    asking = true;
    tried_ms = now ? now : 1;
    feed_run(fetch, NULL);
}

void ui_weather_reset(void)
{
    cJSON *old = WX;
    WX = NULL;
    got_at = 0;
    tried_ms = 0;
    why[0] = 0;
    if (old) cJSON_Delete(old);
}
