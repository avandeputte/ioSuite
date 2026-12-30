/* The calendar by the week and the month: weeks of days with what is on each and whose it is (an initial in the
 * person's colour), the day tapped at the right with its events in full and what comes after it, and an event added
 * for that day. It opens on the five weeks from this one, since a wall is looked at for what is coming; the arrows
 * beside its name turn to whole months. The days come from the start page's /api/wall/days, six weeks at a time.
 *
 * The weeks are one object that draws its own days (some forty of them, each with a number and up to three events):
 * as LVGL's own parts they would be several hundred, made anew at every turn of a month. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "cJSON.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "wall.h"

#define TEXT lv_color_white()
#define DIM lv_color_hex(0xc3c7cf)
#define ACCENT lv_color_hex(0x3f86c9)
#define INK lv_color_hex(0x14181f)

#define GRID_DAYS 42    /* six weeks: what is asked for at a time */
#define DAY_CAP 16      /* as many events of a day as the list beside the weeks has */
#define LINES 3         /* and as many as a day of the weeks has room for, at most */
#define FRESH_S 300     /* the weeks on screen are asked for again this often */
#define NEXT_MOST 8     /* events coming up, under the day's own */

/* six weeks of the calendar as the start page gave them */
typedef struct {
    int start;          /* their first day, in days since 1970; 0: none */
    cJSON *j;
    time_t at;          /* when the start page answered */
    int64_t tried_ms;
    bool asking;
    char why[96];
    const cJSON *ev[GRID_DAYS][DAY_CAP];   /* each day's events (one of several days is on each of them) */
    uint8_t n[GRID_DAYS];
    uint16_t total[GRID_DAYS];
} span_t;

/* The five weeks from this one and the month turned to, an event read to list it and the one opened: some 8 K, asked
 * of malloc in one piece so that they are in the memory outside the chip, where there is room. */
static struct {
    span_t span[2];
    wall_event_t ev, open;
} *M;
#define SPAN (M->span)
#define EV (M->ev)
#define OPEN (M->open)

static bool ready(void)
{
    if (!M) M = calloc(1, sizeof *M);
    return M != NULL;
}

/* a day of the weeks as it is drawn */
typedef struct {
    char num[16];
    bool in, bold;
    uint8_t n;
    struct {
        char text[48];
        uint8_t nwho;
        char ini[2][5];
        lv_color_t who[2];
        lv_color_t bar;
    } ln[LINES];
    char more[24];
} cell_t;

static cell_t *CELL;
static int today, picked;            /* days since 1970 */
static int mon_y, mon_m;             /* the month on screen; mon_y 0: the five weeks from this one */
static int g_start, g_weeks;         /* the weeks on screen: their first day, how many */
static int cw, ch, hh, lines, pitch; /* a day's width and height, the weekdays' line, events a day and from one to the next */
static lv_obj_t *root, *grid, *list, *bar, *today_btn;
static char title[40];

static const char *MON[] = {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"};
static const char *WDAY[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
static const char *WD[] = {"SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"};

/* ------------------------------------------------------------------ days */

static int day_no(int y, int m, int d)
{
    y -= m <= 2;
    int era = (y >= 0 ? y : y - 399) / 400;
    int yoe = y - era * 400;
    int doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    return era * 146097 + yoe * 365 + yoe / 4 - yoe / 100 + doy - 719468;
}

static void day_of(int n, int *y, int *m, int *d)
{
    n += 719468;
    int era = (n >= 0 ? n : n - 146096) / 146097;
    int doe = n - era * 146097;
    int yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    int doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    int mp = (5 * doy + 2) / 153;
    *d = doy - (153 * mp + 2) / 5 + 1;
    *m = mp < 10 ? mp + 3 : mp - 9;
    *y = yoe + era * 400 + (*m <= 2);
}

static int wday_of(int n) { return (n % 7 + 11) % 7; }   /* 0: Sunday (day 0 was a Thursday) */

static void key_of(int n, char *out, size_t size)
{
    int y, m, d;
    day_of(n, &y, &m, &d);
    snprintf(out, size, "%04d-%02d-%02d", y, m, d);
}

static int no_of(const char *key)
{
    int y, m, d;
    return key && sscanf(key, "%d-%d-%d", &y, &m, &d) == 3 ? day_no(y, m, d) : 0;
}

static int today_no(void)
{
    time_t now = time(NULL);
    struct tm t;
    localtime_r(&now, &t);
    return day_no(t.tm_year + 1900, t.tm_mon + 1, t.tm_mday);
}

static const char *jtext(const cJSON *o, const char *k)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsString(v) && v->valuestring ? v->valuestring : "";
}

static bool jcolor(const cJSON *o, lv_color_t *out)
{
    const char *s = jtext(o, "color");
    unsigned r, g, b;
    if (s[0] != '#' || strlen(s) != 7 || sscanf(s + 1, "%2x%2x%2x", &r, &g, &b) != 3) return false;
    *out = lv_color_make((uint8_t)r, (uint8_t)g, (uint8_t)b);
    return true;
}

static span_t *span(void) { return &SPAN[mon_y ? 1 : 0]; }

/* ------------------------------------------------------------------ what the start page gave */

static void put(span_t *s, int i, const cJSON *ev)
{
    if (i < 0 || i >= GRID_DAYS) return;
    if (s->n[i] < DAY_CAP) s->ev[i][s->n[i]++] = ev;
    s->total[i]++;
}

static void sort_out(span_t *s)
{
    memset(s->n, 0, sizeof s->n);
    memset(s->total, 0, sizeof s->total);
    const cJSON *day, *ev;
    cJSON_ArrayForEach(day, cJSON_GetObjectItemCaseSensitive(s->j, "days")) {
        int at = no_of(jtext(day, "date"));
        if (!at) continue;
        cJSON_ArrayForEach(ev, cJSON_GetObjectItemCaseSensitive(day, "items")) {
            int first = no_of(jtext(ev, "day")), last = no_of(jtext(ev, "endDay"));
            if (cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(ev, "allDay")) && first && last > first + 1) {
                /* an event of several days is on each of them (its last day is the one before endDay) */
                for (int d = first < s->start ? s->start : first; d < last && d < s->start + GRID_DAYS; d++) put(s, d - s->start, ev);
            } else {
                put(s, at - s->start, ev);
            }
        }
    }
}

/* the weeks on screen, from the month turned to */
static void frame(void)
{
    int first = mon_y ? day_no(mon_y, mon_m, 1) : today;
    g_start = first - wday_of(first);
    g_weeks = mon_y ? 1 : 5;
    for (int i = 1; mon_y && i <= 5; i++) {
        int y, m, d;
        day_of(g_start + 7 * i, &y, &m, &d);
        if (y == mon_y && m == mon_m) g_weeks++;
    }
    span_t *s = span();
    if (s->start != g_start) {   /* other weeks than the ones it has: asked for at the next tick */
        cJSON *old = s->j;
        memset(s, 0, sizeof *s);
        s->start = g_start;
        if (old) cJSON_Delete(old);
    }
    if (!mon_y) {
        int y, m, d, y2, m2, d2;
        day_of(g_start, &y, &m, &d);
        day_of(g_start + g_weeks * 7 - 1, &y2, &m2, &d2);
        snprintf(title, sizeof title, "%.3s %d – %.3s %d", MON[m - 1], d, MON[m2 - 1], d2);
    } else {
        snprintf(title, sizeof title, "%s %d", MON[mon_m - 1], mon_y);
    }
}

const char *ui_month_title(void)
{
    if (!ready()) return "Calendar";
    if (!today) {
        today = picked = today_no();
        frame();
    }
    return title;
}

/* ------------------------------------------------------------------ the weeks */

/* as much of a line as fits, with "…" after it when that is not all */
static void fit(char *out, size_t size, const char *s, const lv_font_t *f, int w)
{
    strlcpy(out, s, size);
    size_t len = strlen(out);
    if (lv_text_get_width(out, len, f, 0) <= w) return;
    int dots = lv_text_get_width("…", 3, f, 0);
    size_t at = 0, good = 0;
    while (at < len) {
        size_t next = at + 1;
        while (next < len && ((unsigned char)out[next] & 0xC0) == 0x80) next++;
        if (next + 4 > size || lv_text_get_width(out, next, f, 0) + dots > w) break;
        good = at = next;
    }
    while (good && out[good - 1] == ' ') good--;
    strcpy(out + good, "…");
}

/* whose it is, as small as a day of the month has room for: the name's first letter */
static void initial(char *out, const char *name)
{
    while (*name == ' ') name++;
    size_t n = *name ? 1 : 0;
    while (n && n < 4 && ((unsigned char)name[n] & 0xC0) == 0x80) n++;
    memcpy(out, name, n);
    out[n] = 0;
    if (n == 1 && out[0] >= 'a' && out[0] <= 'z') out[0] = (char)(out[0] - 32);
}

static bool light(lv_color_t c) { return 299 * c.red + 587 * c.green + 114 * c.blue > 153000; }

#define F_NUM font_text(20)
#define F_NUM_B font_bold(20)
#define F_EV font_text(18)
#define F_INI font_bold(12)
#define F_MORE font_text(15)
#define F_WD font_bold(16)
#define CELL_GAP P(3)
#define CELL_PAD P(7)
#define INI_D P(19)
#define INI_STEP (INI_D - P(5))   /* two of them lie over each other a little: a day is not wide */

/* what each day of the weeks says, cut to its width: made when the weeks or their events are other ones */
static void lay_cells(void)
{
    if (!CELL) CELL = calloc(GRID_DAYS, sizeof *CELL);
    if (!CELL) return;
    span_t *s = span();
    int inner = cw - 2 * CELL_GAP - 2 * CELL_PAD;
    for (int i = 0; i < g_weeks * 7; i++) {
        cell_t *c = &CELL[i];
        memset(c, 0, sizeof *c);
        int y, m, d, day = g_start + i;
        day_of(day, &y, &m, &d);
        /* the first of a month says which month it is */
        if (d == 1) snprintf(c->num, sizeof c->num, "%.3s %d", MON[m - 1], d);
        else snprintf(c->num, sizeof c->num, "%d", d);
        c->bold = d == 1 || day == today;
        c->in = mon_y ? (y == mon_y && m == mon_m) : day >= today;
        int total = s->total[i], have = s->n[i];
        int show = total > lines ? lines - 1 : total;
        if (show > have) show = have;
        c->n = (uint8_t)show;
        for (int k = 0; k < show; k++) {
            const cJSON *ev = s->ev[i][k], *w;
            int x = 0;
            cJSON_ArrayForEach(w, cJSON_GetObjectItemCaseSensitive(ev, "who")) {
                if (c->ln[k].nwho >= 2) break;
                const char *name = jtext(w, "name");
                if (!name[0]) continue;
                int q = c->ln[k].nwho++;
                initial(c->ln[k].ini[q], name);
                if (!jcolor(w, &c->ln[k].who[q])) c->ln[k].who[q] = ACCENT;
                x = q * INI_STEP + INI_D + P(4);
            }
            /* an event of nobody's has its calendar's colour */
            if (!c->ln[k].nwho) {
                if (!jcolor(ev, &c->ln[k].bar)) c->ln[k].bar = ACCENT;
                x = P(4) + P(4);
            }
            fit(c->ln[k].text, sizeof c->ln[k].text, jtext(ev, "title"), F_EV, inner - x);
        }
        if (total > show) snprintf(c->more, sizeof c->more, "+%d more", total - show);
    }
}

static void cell_area(lv_area_t *out, int i)
{
    lv_area_t a;
    lv_obj_get_coords(grid, &a);
    out->x1 = a.x1 + (i % 7) * cw + CELL_GAP;
    out->y1 = a.y1 + hh + (i / 7) * ch + CELL_GAP;
    out->x2 = out->x1 + cw - 2 * CELL_GAP - 1;
    out->y2 = out->y1 + ch - 2 * CELL_GAP - 1;
}

static void text_at(lv_layer_t *layer, const lv_font_t *f, lv_color_t c, lv_opa_t opa, const char *t, int x, int y, int w, lv_text_align_t align)
{
    lv_draw_label_dsc_t d;
    lv_draw_label_dsc_init(&d);
    d.font = f;
    d.color = c;
    d.opa = opa;
    d.text = t;
    d.align = align;
    d.flag = LV_TEXT_FLAG_EXPAND;   /* one line: it was cut to its width */
    lv_area_t a = {x, y, x + w - 1, y + lv_font_get_line_height(f) - 1};
    lv_draw_label(layer, &d, &a);
}

static void fill_at(lv_layer_t *layer, lv_color_t c, lv_opa_t opa, int radius, int x, int y, int w, int h)
{
    lv_draw_rect_dsc_t d;
    lv_draw_rect_dsc_init(&d);
    d.bg_color = c;
    d.bg_opa = opa;
    d.radius = radius;
    lv_area_t a = {x, y, x + w - 1, y + h - 1};
    lv_draw_rect(layer, &d, &a);
}

static void on_grid_draw(lv_event_t *e)
{
    lv_layer_t *layer = lv_event_get_layer(e);
    if (!CELL || !layer) return;
    lv_area_t a, c;
    lv_obj_get_coords(grid, &a);
    for (int d = 0; d < 7; d++) text_at(layer, F_WD, DIM, LV_OPA_COVER, WD[d], a.x1 + d * cw, a.y1, cw, LV_TEXT_ALIGN_CENTER);
    int num_h = lv_font_get_line_height(F_NUM), ev_h = lv_font_get_line_height(F_EV), ini_h = lv_font_get_line_height(F_INI);
    for (int i = 0; i < g_weeks * 7; i++) {
        cell_area(&c, i);
        if (c.x2 < layer->_clip_area.x1 || c.x1 > layer->_clip_area.x2 || c.y2 < layer->_clip_area.y1 || c.y1 > layer->_clip_area.y2) continue;
        const cell_t *cl = &CELL[i];
        int day = g_start + i;
        if (day == picked) fill_at(layer, lv_color_white(), LV_OPA_30, P(12), c.x1, c.y1, lv_area_get_width(&c), lv_area_get_height(&c));
        else fill_at(layer, lv_color_black(), cl->in ? 115 : 51, P(12), c.x1, c.y1, lv_area_get_width(&c), lv_area_get_height(&c));
        int x = c.x1 + CELL_PAD, y = c.y1 + P(3), w = lv_area_get_width(&c) - 2 * CELL_PAD;
        const lv_font_t *fn = cl->bold ? F_NUM_B : F_NUM;
        if (day == today) {
            int tw = lv_text_get_width(cl->num, strlen(cl->num), fn, 0);
            fill_at(layer, ACCENT, LV_OPA_COVER, LV_RADIUS_CIRCLE, x - P(4), y, tw + 2 * P(8), num_h);
            text_at(layer, fn, TEXT, LV_OPA_COVER, cl->num, x + P(4), y, w, LV_TEXT_ALIGN_LEFT);
        } else {
            text_at(layer, fn, TEXT, cl->in ? LV_OPA_COVER : LV_OPA_50, cl->num, x, y, w, LV_TEXT_ALIGN_LEFT);
        }
        y += num_h + P(1);
        for (int k = 0; k < cl->n; k++, y += pitch) {
            int at = x;
            for (int q = 0; q < cl->ln[k].nwho; q++) {
                lv_color_t wc = cl->ln[k].who[q];
                int top = y + (ev_h - INI_D) / 2, left = x + q * INI_STEP;
                fill_at(layer, wc, LV_OPA_COVER, LV_RADIUS_CIRCLE, left, top, INI_D, INI_D);
                text_at(layer, F_INI, light(wc) ? INK : TEXT, LV_OPA_COVER, cl->ln[k].ini[q], left, top + (INI_D - ini_h) / 2, INI_D, LV_TEXT_ALIGN_CENTER);
                at = left + INI_D + P(4);
            }
            if (!cl->ln[k].nwho) {
                fill_at(layer, cl->ln[k].bar, LV_OPA_COVER, LV_RADIUS_CIRCLE, at, y + P(3), P(4), ev_h - 2 * P(3));
                at += P(4) + P(4);
            }
            text_at(layer, F_EV, cl->in ? TEXT : DIM, LV_OPA_COVER, cl->ln[k].text, at, y, c.x2 - CELL_PAD - at + 1, LV_TEXT_ALIGN_LEFT);
        }
        if (cl->more[0]) text_at(layer, F_MORE, DIM, LV_OPA_COVER, cl->more, x, y + P(1), w, LV_TEXT_ALIGN_LEFT);
    }
}

/* ------------------------------------------------------------------ the day tapped */

static lv_obj_t *box(lv_obj_t *parent)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

/* one line, cut with "…" when it is too long */
static lv_obj_t *line(lv_obj_t *parent, const lv_font_t *f, lv_color_t c, const char *text)
{
    lv_obj_t *l = kit_label(parent, f, c, text);
    lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
    lv_obj_set_size(l, lv_pct(100), lv_font_get_line_height(f));
    return l;
}

static void on_event(lv_event_t *e)
{
    const cJSON *o = lv_event_get_user_data(e);
    feed_event(o, &OPEN);
    ui_open_event(&OPEN);
}

/* an event of the day tapped, or one coming up with its day: what, when and where, and whose */
static void event_row(const cJSON *o, const char *on)
{
    bool small = on != NULL;
    feed_event(o, &EV);
    lv_obj_t *r = box(list);
    lv_obj_set_width(r, lv_pct(100));
    lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW);
    lv_obj_set_style_pad_column(r, P(12), 0);
    lv_obj_set_style_pad_ver(r, P(small ? 3 : 6), 0);
    lv_obj_set_style_radius(r, P(12), 0);
    lv_obj_set_style_bg_color(r, lv_color_white(), LV_STATE_PRESSED);
    lv_obj_set_style_bg_opa(r, LV_OPA_20, LV_STATE_PRESSED);
    lv_obj_add_flag(r, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(r, on_event, LV_EVENT_SHORT_CLICKED, (void *)o);
    lv_obj_t *b = box(r);
    lv_obj_set_size(b, P(5), P(small ? 38 : 46));
    lv_obj_set_style_radius(b, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(b, EV.has_color ? color_hex(EV.color) : ACCENT, 0);
    lv_obj_set_style_bg_opa(b, LV_OPA_COVER, 0);
    lv_obj_set_style_margin_top(b, P(6), 0);
    lv_obj_t *c = box(r);
    lv_obj_set_flex_grow(c, 1);
    lv_obj_set_flex_flow(c, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(c, P(small ? 2 : 4), 0);
    line(c, font_text(small ? 22 : 26), TEXT, EV.title);
    char when[160] = "", t[24];
    if (small) strlcpy(when, on, sizeof when);
    if (EV.all_day) {
        if (!small) strlcpy(when, "All day", sizeof when);
    } else {
        if (when[0]) strlcat(when, "  ·  ", sizeof when);
        fmt_time(t, sizeof t, EV.s);
        strlcat(when, t, sizeof when);
        if (!small && EV.e > EV.s) {
            fmt_time(t, sizeof t, EV.e);
            strlcat(when, " – ", sizeof when);
            strlcat(when, t, sizeof when);
        }
    }
    if (!small && EV.place[0]) {
        if (when[0]) strlcat(when, "  ·  ", sizeof when);
        strlcat(when, EV.place, sizeof when);
    }
    if (when[0]) line(c, font_text(small ? 18 : 20), DIM, when);
    kit_badges(c, &EV, small ? 14 : 16);
}

static lv_obj_t *head_lbl, *date_lbl, *add_btn;

static void fill_list(void)
{
    if (!list) return;
    lv_obj_clean(list);
    lv_obj_scroll_to_y(list, 0, LV_ANIM_OFF);
    char key[40], head[48], full[64];
    int y, m, d;
    key_of(picked, key, sizeof key);
    fmt_day_head(head, sizeof head, key);
    day_of(picked, &y, &m, &d);
    snprintf(full, sizeof full, "%s, %s %d", WDAY[wday_of(picked)], MON[m - 1], d);
    kit_set_text(head_lbl, head);
    kit_set_text(date_lbl, full);
    kit_show(add_btn, FEED->can_add_event && picked >= today);
    span_t *s = span();
    int i = picked - s->start;
    if (!s->j) {
        lv_obj_t *l = kit_label(list, font_text(22), DIM, s->why[0] ? s->why : "Asking the start page…");
        lv_obj_set_width(l, lv_pct(100));
        return;
    }
    if (i < 0 || i >= GRID_DAYS) return;
    if (!s->n[i]) lv_obj_set_style_margin_top(line(list, font_text(24), DIM, picked == today ? "Nothing more today" : "Nothing on"), P(8), 0);
    for (int k = 0; k < s->n[i]; k++) event_row(s->ev[i][k], NULL);
    /* and what comes after it, each event once */
    const cJSON *seen[DAY_CAP + NEXT_MOST];
    int nseen = 0, next = 0;
    for (int k = 0; k < s->n[i]; k++) seen[nseen++] = s->ev[i][k];
    for (int at = i + 1; at < GRID_DAYS && next < NEXT_MOST; at++) {
        for (int k = 0; k < s->n[at] && next < NEXT_MOST; k++) {
            bool had = false;
            for (int q = 0; q < nseen; q++) had |= seen[q] == s->ev[at][k];
            if (had) continue;
            seen[nseen++] = s->ev[at][k];
            if (!next++) {
                lv_obj_t *l = kit_label(list, font_bold(16), DIM, "COMING UP");
                lv_obj_set_style_pad_top(l, P(14), 0);
            }
            key_of(s->start + at, key, sizeof key);
            fmt_day_head(head, sizeof head, key);
            event_row(s->ev[at][k], head);
        }
    }
}

/* ------------------------------------------------------------------ the whole */

static void show_today_btn(void)
{
    if (today_btn) kit_show(today_btn, mon_y || picked != today);
}

static void on_grid_tap(lv_event_t *e)
{
    lv_indev_t *in = lv_indev_active();
    if (!in || !grid) return;
    lv_point_t p;
    lv_indev_get_point(in, &p);
    lv_area_t a;
    lv_obj_get_coords(grid, &a);
    if (p.y < a.y1 + hh || p.x < a.x1) return;
    int col = (p.x - a.x1) / cw, row = (p.y - a.y1 - hh) / ch;
    if (col > 6 || row >= g_weeks) return;
    int was = picked, y, m, d;
    picked = g_start + row * 7 + col;
    day_of(picked, &y, &m, &d);
    if (mon_y && (y != mon_y || m != mon_m)) {   /* a day of the month before or after: that month */
        mon_y = y;
        mon_m = m;
        ui_month_turned();
        return;
    }
    lv_area_t c;
    if (was >= g_start && was < g_start + g_weeks * 7) {
        cell_area(&c, was - g_start);
        lv_obj_invalidate_area(grid, &c);
    }
    cell_area(&c, picked - g_start);
    lv_obj_invalidate_area(grid, &c);
    fill_list();
    show_today_btn();
}

static void on_add(lv_event_t *e) { ui_open_add_on(picked - today); }

static void on_root_gone(lv_event_t *e) { root = grid = list = head_lbl = date_lbl = add_btn = NULL; }

static void fill(void)
{
    if (!root) return;
    lv_obj_clean(root);
    grid = list = head_lbl = date_lbl = add_btn = NULL;
    show_today_btn();
    if (!clock_is_set()) {
        lv_obj_t *l = kit_label(root, font_text(30), DIM, "The clock is not set yet");
        lv_obj_center(l);
        return;
    }
    lv_obj_update_layout(root);
    int W = lv_obj_get_width(root), H = lv_obj_get_height(root), sw = P(336), gw = W - sw - P(22);
    hh = lv_font_get_line_height(F_WD) + P(4);
    cw = gw / 7;
    ch = (H - hh) / g_weeks;
    /* as many events a day as its height has room for, their lines a little closer when that makes room for one more */
    int room = ch - 2 * CELL_GAP - P(3) - lv_font_get_line_height(F_NUM) - P(1) - P(2), ev_h = lv_font_get_line_height(F_EV);
    lines = room / (ev_h - P(3));
    if (lines > LINES) lines = LINES;
    if (lines < 1) lines = 1;
    pitch = room / lines < ev_h ? room / lines : ev_h;
    lay_cells();
    grid = lv_obj_create(root);
    lv_obj_remove_style_all(grid);
    lv_obj_set_size(grid, cw * 7, hh + ch * g_weeks);
    lv_obj_remove_flag(grid, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_event_cb(grid, on_grid_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_add_event_cb(grid, on_grid_tap, LV_EVENT_SHORT_CLICKED, NULL);
    /* the day tapped, in full, and under it what comes after */
    lv_obj_t *sheet = box(root);
    lv_obj_set_size(sheet, sw, H);
    lv_obj_set_pos(sheet, W - sw, 0);
    lv_obj_set_style_radius(sheet, P(18), 0);
    lv_obj_set_style_bg_color(sheet, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(sheet, 115, 0);
    lv_obj_set_style_pad_all(sheet, P(16), 0);
    lv_obj_set_flex_flow(sheet, LV_FLEX_FLOW_COLUMN);
    head_lbl = line(sheet, font_bold(32), TEXT, "");
    date_lbl = line(sheet, font_text(20), DIM, "");
    list = lv_obj_create(sheet);
    lv_obj_remove_style_all(list);
    lv_obj_set_width(list, lv_pct(100));
    lv_obj_set_flex_grow(list, 1);
    lv_obj_set_flex_flow(list, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(list, P(6), 0);
    lv_obj_set_style_margin_top(list, P(10), 0);
    lv_obj_set_scroll_dir(list, LV_DIR_VER);
    lv_obj_remove_flag(list, LV_OBJ_FLAG_CLICKABLE);
    add_btn = kit_button(sheet, "Add an event", on_add, NULL, false);
    lv_obj_set_size(add_btn, lv_pct(100), P(60));
    lv_obj_set_style_margin_top(add_btn, P(10), 0);
    lv_obj_set_style_text_font(lv_obj_get_child(add_btn, 0), font_bold(22), 0);
    fill_list();
}

static void ask(span_t *s);

/* another month, or other weeks: all of it anew */
void ui_month_turned(void)
{
    if (!ready()) return;
    frame();
    fill();
    ui_views_named();
    span_t *s = span();
    if (root && !s->j) ask(s);
}

void ui_month_build(lv_obj_t *body)
{
    root = box(body);
    lv_obj_set_size(root, lv_pct(100), lv_pct(100));
    lv_obj_add_event_cb(root, on_root_gone, LV_EVENT_DELETE, NULL);
    ui_month_title();
    if (M) fill();
}

static void step(int by)
{
    int y, m, d;
    if (mon_y) {
        y = mon_y;
        m = mon_m + by;
    } else {
        /* from the weeks ahead, back is the month with the days gone by and on is the month after the last day shown
           (never a month whose weeks are the very ones on screen: on the 30th the weeks ahead are next month's) */
        day_of(by < 0 ? g_start - 1 : g_start + g_weeks * 7, &y, &m, &d);
    }
    if (m < 1) { m = 12; y--; }
    if (m > 12) { m = 1; y++; }
    mon_y = y;
    mon_m = m;
    /* the day in full is one of that month: today when it is this month, else its first */
    int ty, tm, td;
    day_of(today, &ty, &tm, &td);
    picked = ty == y && tm == m ? today : day_no(y, m, 1);
    ui_month_turned();
}

static void on_prev(lv_event_t *e) { step(-1); }
static void on_next(lv_event_t *e) { step(1); }

static void on_today(lv_event_t *e)
{
    mon_y = 0;
    picked = today;
    ui_month_turned();
}

static lv_obj_t *pill(lv_obj_t *parent, const char *text, const lv_font_t *f, lv_event_cb_t cb)
{
    lv_obj_t *b = lv_obj_create(parent);
    lv_obj_remove_style_all(b);
    lv_obj_set_size(b, LV_SIZE_CONTENT, P(54));
    lv_obj_set_style_min_width(b, P(64), 0);
    lv_obj_set_style_radius(b, P(14), 0);
    lv_obj_set_style_bg_color(b, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(b, LV_OPA_40, 0);
    lv_obj_set_style_bg_opa(b, LV_OPA_70, LV_STATE_PRESSED);
    lv_obj_set_style_pad_hor(b, P(22), 0);
    lv_obj_set_ext_click_area(b, P(8));
    lv_obj_remove_flag(b, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_center(kit_label(b, f, TEXT, text));
    lv_obj_add_event_cb(b, cb, LV_EVENT_SHORT_CLICKED, NULL);
    return b;
}

/* beside the view's name: a month back, a month on, and back to the weeks from this one */
lv_obj_t *ui_month_bar(lv_obj_t *parent)
{
    bar = box(parent);
    lv_obj_set_flex_flow(bar, LV_FLEX_FLOW_ROW);
    lv_obj_set_style_pad_column(bar, P(12), 0);
    pill(bar, LV_SYMBOL_LEFT, font_symbols(24), on_prev);
    pill(bar, LV_SYMBOL_RIGHT, font_symbols(24), on_next);
    today_btn = pill(bar, "Today", font_text(24), on_today);
    lv_obj_add_flag(today_btn, LV_OBJ_FLAG_HIDDEN);
    return bar;
}

/* ------------------------------------------------------------------ asking the start page */

static void fetch(void *arg)
{
    span_t *s = arg;
    ui_lock();
    int start = s->start;
    ui_unlock();
    char key[40], path[200], w[96] = "";
    key_of(start, key, sizeof key);
    snprintf(path, sizeof path, "/api/wall/days?start=%s&days=%d%s%s", key, GRID_DAYS, S.tz[0] ? "&tz=" : "", S.tz);
    api_resp_t r = api_request("GET", path, NULL, 256 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_ParseWithLength(r.body, r.len) : NULL;
    if (!j) {
        if (r.status == 200) strlcpy(w, "The start page's answer could not be read", sizeof w);
        else if (r.status == 404) strlcpy(w, "The start page does not have the month: it needs an update", sizeof w);
        else if (r.status > 0) snprintf(w, sizeof w, "The start page answered %d", r.status);
        else strlcpy(w, r.why[0] ? r.why : "No answer from the start page", sizeof w);
    }
    api_free(&r);
    ui_lock();
    s->asking = false;
    cJSON *old = j;
    if (s->start == start) {   /* else: another month was turned to meanwhile */
        bool said = strcmp(s->why, w) != 0;
        strlcpy(s->why, w, sizeof s->why);
        if (j) {
            s->at = time(NULL);
            /* the same answer as the last one, as most are: what is on screen is not made again */
            if (!s->j || !cJSON_Compare(j, s->j, true)) {
                old = s->j;
                s->j = j;
                sort_out(s);
                if (grid && s == span()) {
                    lay_cells();
                    lv_obj_invalidate(grid);
                    fill_list();
                }
            }
        } else if (said && !s->j && list && s == span()) {
            fill_list();
        }
    }
    ui_unlock();
    if (old) cJSON_Delete(old);
}

static void ask(span_t *s)
{
    if (s->asking || !s->start || !S.token[0]) return;
    s->asking = true;
    s->tried_ms = esp_timer_get_time() / 1000;
    feed_run(fetch, s);
}

/* the view comes on: the weeks from this one again, with today in full */
void ui_month_shown(void)
{
    if (!ready()) return;
    today = today_no();
    mon_y = 0;
    picked = today;
    ui_month_turned();
    span_t *s = span();
    if (s->j && time(NULL) - s->at > 20) ask(s);
}

/* something was added to the calendar: the weeks are asked for again */
void ui_month_stale(void)
{
    for (int i = 0; M && i < 2; i++) SPAN[i].at = 0;
}

/* every second, holding the UI lock */
void ui_month_tick(bool showing)
{
    if (!M && !showing) return;   /* not looked at yet */
    if (!ready()) return;
    int t = today_no();
    if (t != today) {   /* midnight, or the clock was set */
        if (picked == today) picked = t;
        today = t;
        ui_month_turned();
    }
    if (!showing || !clock_is_set()) return;
    span_t *s = span();
    int64_t now = esp_timer_get_time() / 1000;
    if (s->asking || now - s->tried_ms < 10000) return;
    if (!s->j || time(NULL) - s->at >= FRESH_S) ask(s);
}

void ui_month_reset(void)
{
    for (int i = 0; M && i < 2; i++) {
        cJSON *old = SPAN[i].j;
        bool asking = SPAN[i].asking;
        memset(&SPAN[i], 0, sizeof SPAN[i]);
        SPAN[i].asking = asking;
        if (old) cJSON_Delete(old);
    }
    today = 0;
    mon_y = 0;
}
