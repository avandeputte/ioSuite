/* The headlines: the newest articles of the feeds the person the display is signed in as follows on the start page (its
 * Feeds page, /api/news). The newest one large, the others down the side; a tap opens one to read, as far as its feed
 * gives it, with a code to take it along on a phone. Words only: a feed's pictures are anybody's, in any size and
 * kind, and this board would have to fetch and unpack each. Nothing is marked read from the wall: whoever reads here
 * is not always the one who follows.
 *
 * The list down the side is one part that draws its own rows (see ui.c, "parts that draw themselves"). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include "cJSON.h"
#include "esp_timer.h"
#include "wall.h"
#include "misc/lv_text_private.h"

#define TEXT lv_color_white()
#define DIM lv_color_hex(0xc3c7cf)
#define FRESH_S 300
#define MOST 40
#define ARTICLE_MAX 5000   /* bytes of an article shown here: the rest is behind its code */

/* a row of the list as it is drawn */
typedef struct {
    const cJSON *item;
    char l1[120], l2[120], from[96];
} row_t;

static cJSON *NEWS;
static time_t got_at;
static int64_t tried_ms;
static bool asking, followed;   /* followed: the person has feeds, so the view is one to swipe to */
static char why[96];
static lv_obj_t *root, *rows_o;
static row_t *ROW;
static int nrows, row_h;
static const cJSON *lead;

#define F_ROW font_text(24)
#define F_FROM font_text(18)

/* ------------------------------------------------------------------ what an article says */

static const char *str(const cJSON *o, const char *k)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsString(v) && v->valuestring ? v->valuestring : "";
}

static void ago(char *out, size_t n, const cJSON *x)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(x, "at");
    time_t at = cJSON_IsNumber(v) ? (time_t)v->valuedouble : 0, now = time(NULL);
    long s = (long)(now - at);
    out[0] = 0;
    if (at <= 0 || !clock_is_set()) return;
    if (s < 3600) snprintf(out, n, "%ld min ago", s / 60 > 1 ? s / 60 : 1);
    else if (s < 86400) snprintf(out, n, "%ld h ago", s / 3600);
    else if (s < 2 * 86400) strlcpy(out, "yesterday", n);
    else {
        struct tm t;
        localtime_r(&at, &t);
        strftime(out, n, "%b", &t);
        snprintf(out + strlen(out), n - strlen(out), " %d", t.tm_mday);
    }
}

static bool has(const char *in, const char *what)
{
    size_t n = strlen(what);
    if (!n) return false;
    for (; *in; in++) {
        if (!strncasecmp(in, what, n)) return true;
    }
    return false;
}

/* A headline and where it is from. Many feeds end each headline with their own name (" - Reuters"), and a feed that
 * gathers from many (Google News) with the paper's: that end is taken off the headline and said as where it is from. */
static void told(const cJSON *x, char *title, size_t tn, char *from, size_t fn)
{
    static const char *DASH[] = {" - ", " | ", " – ", " — "};
    const char *feed = str(x, "feed");
    strlcpy(title, str(x, "title"), tn);
    strlcpy(from, feed, fn);
    for (size_t i = 0; i < sizeof DASH / sizeof DASH[0]; i++) {
        char *at = NULL;
        for (char *p = strstr(title, DASH[i]); p; p = strstr(p + 1, DASH[i])) at = p;
        if (!at || at - title < 12) continue;
        const char *end = at + strlen(DASH[i]);
        while (*end == ' ') end++;
        int spaces = 0;
        for (const char *p = end; *p; p++) spaces += *p == ' ';
        if (!*end || strlen(end) > 36 || spaces > 4) continue;
        bool gathered = has(feed, "Google News");
        if (!gathered && !has(feed, end) && !has(end, feed)) continue;
        if (gathered) strlcpy(from, end, fn);
        *at = 0;
        return;
    }
}

static void from_line(const cJSON *x, const char *from, char *out, size_t n)
{
    char when[32];
    ago(when, sizeof when, x);
    snprintf(out, n, "%s%s%s", from, from[0] && when[0] ? "  ·  " : "", when);
}

/* The words of a feed's cleaned HTML: its tags gone, a new line where a paragraph, a heading or a list's line ends,
 * the common entities as their letters. In place; cut at ARTICLE_MAX. */
static void words_of(char *s)
{
    char *out = s;
    int lines = 2;   /* line ends just written: none at the start, two at most between paragraphs */
    for (const char *p = s; *p && out - s < ARTICLE_MAX;) {
        if (*p == '<') {
            const char *end = strchr(p, '>');
            if (!end) break;
            const char *name = p + 1 + (p[1] == '/');
            bool block = !strncasecmp(name, "p", 1) && (name[1] == '>' || name[1] == ' ' || name[1] == '/');
            block |= !strncasecmp(name, "br", 2) || !strncasecmp(name, "li", 2) || !strncasecmp(name, "div", 3) || !strncasecmp(name, "blockquote", 10);
            block |= (name[0] == 'h' || name[0] == 'H') && name[1] >= '1' && name[1] <= '6';
            bool para = block && strncasecmp(name, "br", 2) && strncasecmp(name, "li", 2);
            for (int want = !block ? 0 : para ? 2 : 1; lines < want; lines++) *out++ = '\n';
            p = end + 1;
            continue;
        }
        char c = *p;
        size_t took = 1;
        if (c == '&') {
            static const struct { const char *name, *is; } ENT[] = {{"&amp;", "&"}, {"&lt;", "<"}, {"&gt;", ">"}, {"&quot;", "\""}, {"&#39;", "'"},
                {"&apos;", "'"}, {"&nbsp;", " "}, {"&#160;", " "}, {"&mdash;", "—"}, {"&ndash;", "–"}, {"&hellip;", "…"}, {"&rsquo;", "’"},
                {"&lsquo;", "‘"}, {"&rdquo;", "”"}, {"&ldquo;", "“"}};
            const char *is = NULL;
            for (size_t i = 0; i < sizeof ENT / sizeof ENT[0] && !is; i++) {
                if (!strncmp(p, ENT[i].name, strlen(ENT[i].name))) {
                    is = ENT[i].is;
                    took = strlen(ENT[i].name);
                }
            }
            if (is) {   /* never longer than what it stands for */
                size_t n = strlen(is);
                memmove(out, is, n);
                out += n;
                p += took;
                lines = 0;
                continue;
            }
        }
        if (c == '\n' || c == '\r' || c == '\t') c = ' ';
        if (c == ' ' && (lines || (out > s && out[-1] == ' '))) {   /* no space at a line's start, never two */
            p++;
            continue;
        }
        *out++ = c;
        p++;
        lines = 0;
    }
    while (out > s && (out[-1] == '\n' || out[-1] == ' ')) out--;
    /* not through the middle of a letter of several bytes */
    while (out > s && ((unsigned char)*out & 0xC0) == 0x80) out--;
    *out = 0;
}

/* ------------------------------------------------------------------ an article, opened */

static lv_obj_t *art_text;
static long art_id;

static void on_article_gone(lv_event_t *e) { art_text = NULL; }

/* on the feed's task: the article's own text, when the feed gives more than the lines the list has */
static void article_fetch(void *arg)
{
    long id = (long)(intptr_t)arg;
    char path[64];
    snprintf(path, sizeof path, "/api/news/items/%ld", id);
    api_resp_t r = api_request("GET", path, NULL, 256 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_ParseWithLength(r.body, r.len) : NULL;
    api_free(&r);
    cJSON *html = cJSON_GetObjectItemCaseSensitive(j, "html");
    if (cJSON_IsString(html) && html->valuestring) {
        words_of(html->valuestring);
        ui_lock();
        if (art_text && art_id == id && kit_panel_open() && strlen(html->valuestring) > strlen(lv_label_get_text(art_text))) {
            lv_label_set_text(art_text, html->valuestring);
        }
        ui_unlock();
    }
    if (j) cJSON_Delete(j);
}

static void open_article(const cJSON *x)
{
    char title[200], from[64], line[160], when[32];
    told(x, title, sizeof title, from, sizeof from);
    lv_obj_t *c = kit_panel(from[0] ? from : "Headlines", P(1100), P(660));
    lv_obj_set_style_pad_row(c, P(14), 0);
    lv_obj_t *t = kit_label(c, font_bold(36), TEXT, title);
    lv_obj_set_width(t, lv_pct(100));
    ago(when, sizeof when, x);
    snprintf(line, sizeof line, "%s%s%s", when, when[0] && str(x, "author")[0] ? "  ·  " : "", str(x, "author"));
    if (line[0]) {
        lv_obj_t *l = kit_label(c, font_text(22), DIM, line);
        lv_obj_set_width(l, lv_pct(100));
    }
    const char *text = str(x, "text");
    art_text = kit_label(c, font_text(26), TEXT, text[0] ? text : "The feed gives only the headline.");
    lv_obj_set_width(art_text, lv_pct(100));
    lv_obj_set_style_text_line_space(art_text, P(8), 0);
    lv_obj_add_event_cb(art_text, on_article_gone, LV_EVENT_DELETE, NULL);
    const char *link = str(x, "link");
    if (!strncmp(link, "http", 4) && strlen(link) < 600) {
        lv_obj_t *r = lv_obj_create(c);
        lv_obj_remove_style_all(r);
        lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
        lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW);
        lv_obj_set_flex_align(r, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
        lv_obj_set_style_pad_column(r, P(24), 0);
        lv_obj_remove_flag(r, LV_OBJ_FLAG_SCROLLABLE);
        lv_obj_t *qr = lv_qrcode_create(r);
        lv_qrcode_set_size(qr, P(170));
        lv_qrcode_set_dark_color(qr, lv_color_black());
        lv_qrcode_set_light_color(qr, lv_color_white());
        lv_obj_set_style_border_color(qr, lv_color_white(), 0);
        lv_obj_set_style_border_width(qr, P(8), 0);
        lv_qrcode_update(qr, link, strlen(link));
        lv_obj_t *side = lv_obj_create(r);
        lv_obj_remove_style_all(side);
        lv_obj_set_height(side, LV_SIZE_CONTENT);
        lv_obj_set_flex_grow(side, 1);
        lv_obj_set_flex_flow(side, LV_FLEX_FLOW_COLUMN);
        lv_obj_set_style_pad_row(side, P(8), 0);
        lv_obj_remove_flag(side, LV_OBJ_FLAG_SCROLLABLE);
        kit_label(side, font_text(26), TEXT, "The whole article, on a phone");
        char host[80];
        const char *h = strstr(link, "://");
        strlcpy(host, h ? h + 3 : link, sizeof host);
        char *slash = strchr(host, '/');
        if (slash) *slash = 0;
        kit_label(side, font_text(22), DIM, host);
    }
    const cJSON *id = cJSON_GetObjectItemCaseSensitive(x, "id");
    art_id = cJSON_IsNumber(id) ? (long)id->valuedouble : cJSON_IsString(id) ? atol(id->valuestring) : 0;
    if (art_id) feed_run(article_fetch, (void *)(intptr_t)art_id);
}

/* ------------------------------------------------------------------ the view */

static lv_obj_t *box(lv_obj_t *parent)
{
    lv_obj_t *o = lv_obj_create(parent);
    lv_obj_remove_style_all(o);
    lv_obj_set_size(o, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(o, LV_OBJ_FLAG_CLICKABLE);
    return o;
}

/* words on so many lines at most, with "…" when there are more: as tall as its words, up to that */
static lv_obj_t *lines_of(lv_obj_t *parent, const lv_font_t *f, lv_color_t c, const char *text, int w, int most, int space)
{
    lv_obj_t *l = kit_label(parent, f, c, text);
    lv_obj_set_style_text_line_space(l, space, 0);
    lv_point_t size;
    lv_text_get_size(&size, text, f, 0, space, w, LV_TEXT_FLAG_NONE);
    int tall = most * lv_font_get_line_height(f) + (most - 1) * space;
    lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
    lv_obj_set_size(l, w, size.y < tall ? size.y : tall);
    return l;
}

static void on_lead(lv_event_t *e)
{
    if (lead) open_article(lead);
}

static void on_rows_tap(lv_event_t *e)
{
    lv_indev_t *in = lv_indev_active();
    if (!in || !rows_o || !row_h) return;
    lv_point_t p;
    lv_indev_get_point(in, &p);
    lv_area_t a;
    lv_obj_get_coords(rows_o, &a);
    int i = (p.y - a.y1) / row_h;
    if (i >= 0 && i < nrows) open_article(ROW[i].item);
}

static void on_rows_draw(lv_event_t *e)
{
    lv_layer_t *layer = lv_event_get_layer(e);
    if (!layer || !ROW) return;
    lv_area_t a;
    lv_obj_get_coords(rows_o, &a);
    int w = lv_area_get_width(&a), lh = lv_font_get_line_height(F_ROW), fh = lv_font_get_line_height(F_FROM), gap = P(10);
    for (int i = 0; i < nrows; i++) {
        int y = a.y1 + i * row_h, h = row_h - gap;
        if (y + h < layer->_clip_area.y1 || y > layer->_clip_area.y2) continue;
        const row_t *r = &ROW[i];
        kit_draw_glass(layer, lv_color_black(), 115, P(16), a.x1, y, w, h);
        int tall = lh * (r->l2[0] ? 2 : 1) + P(4) + fh, ty = y + (h - tall) / 2, x = a.x1 + P(16), tw = w - 2 * P(16);
        kit_draw_text(layer, F_ROW, TEXT, LV_OPA_COVER, r->l1, x, ty, tw, LV_TEXT_ALIGN_LEFT);
        if (r->l2[0]) kit_draw_text(layer, F_ROW, TEXT, LV_OPA_COVER, r->l2, x, ty + lh, tw, LV_TEXT_ALIGN_LEFT);
        kit_draw_text(layer, F_FROM, DIM, LV_OPA_COVER, r->from, x, ty + tall - fh, tw, LV_TEXT_ALIGN_LEFT);
    }
}

/* what each row says, on two lines at most: made when the headlines are other ones */
static void lay_rows(int w)
{
    const cJSON *x;
    nrows = 0;
    if (!ROW) ROW = calloc(MOST, sizeof *ROW);
    if (!ROW) return;
    int tw = w - 2 * P(16);
    cJSON_ArrayForEach(x, cJSON_GetObjectItemCaseSensitive(NEWS, "items")) {
        if (x == lead || nrows >= MOST) continue;
        row_t *r = &ROW[nrows++];
        char title[240], from[64];
        told(x, title, sizeof title, from, sizeof from);
        r->item = x;
        r->l2[0] = 0;
        uint32_t first = lv_text_get_next_line(title, strlen(title), F_ROW, 0, tw, NULL, LV_TEXT_FLAG_NONE);
        if (first >= strlen(title)) {
            strlcpy(r->l1, title, sizeof r->l1);
        } else {
            size_t n = first < sizeof r->l1 - 1 ? first : sizeof r->l1 - 1;
            memcpy(r->l1, title, n);
            r->l1[n] = 0;
            while (n && r->l1[n - 1] == ' ') r->l1[--n] = 0;
            kit_fit(r->l2, sizeof r->l2, title + first, F_ROW, tw);
        }
        char line[96];
        from_line(x, from, line, sizeof line);
        kit_fit(r->from, sizeof r->from, line, F_FROM, tw);
    }
}

static void fill(void)
{
    if (!root) return;
    lv_obj_clean(root);
    rows_o = NULL;
    const cJSON *items = cJSON_GetObjectItemCaseSensitive(NEWS, "items");
    lead = cJSON_GetArrayItem(items, 0);
    if (!lead) {
        lv_obj_t *l = kit_label(root, font_text(30), DIM, NEWS ? "No headlines yet" : why[0] ? why : "Asking the start page…");
        lv_obj_center(l);
        return;
    }
    lv_obj_update_layout(root);
    int W = lv_obj_get_width(root), H = lv_obj_get_height(root), gap = P(24), lw = (W - gap) * 11 / 21, rw = W - gap - lw;
    char title[240], from[64], line[160];

    /* the newest, large */
    lv_obj_t *card = box(root);
    lv_obj_set_size(card, lw, H);
    lv_obj_set_style_radius(card, P(22), 0);
    lv_obj_add_style(card, kit_glass(lv_color_black(), 115), 0);
    lv_obj_add_style(card, kit_glass(lv_color_black(), 160), LV_STATE_PRESSED);
    lv_obj_set_style_pad_all(card, P(30), 0);
    lv_obj_set_flex_flow(card, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_style_pad_row(card, P(14), 0);
    lv_obj_add_flag(card, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(card, on_lead, LV_EVENT_SHORT_CLICKED, NULL);
    told(lead, title, sizeof title, from, sizeof from);
    from_line(lead, from, line, sizeof line);
    int inner = lw - 2 * P(30);
    lv_obj_t *f = kit_label(card, font_text(20), DIM, line);
    lv_label_set_long_mode(f, LV_LABEL_LONG_DOT);
    lv_obj_set_size(f, inner, lv_font_get_line_height(font_text(20)));
    lv_obj_t *head = lines_of(card, font_bold(46), TEXT, title, inner, 5, P(6));
    lv_obj_update_layout(card);
    int left = H - 2 * P(30) - lv_obj_get_height(f) - lv_obj_get_height(head) - 2 * P(14);
    const lv_font_t *ft = font_text(26);
    int each = lv_font_get_line_height(ft) + P(8), most = (left + P(8)) / each;
    if (str(lead, "text")[0] && most >= 1) lines_of(card, ft, DIM, str(lead, "text"), inner, most > 8 ? 8 : most, P(8));

    /* the others, down the side */
    lv_obj_t *side = lv_obj_create(root);
    lv_obj_remove_style_all(side);
    lv_obj_set_size(side, rw, H);
    lv_obj_set_pos(side, lw + gap, 0);
    lv_obj_set_scroll_dir(side, LV_DIR_VER);
    lv_obj_remove_flag(side, LV_OBJ_FLAG_CLICKABLE);
    lay_rows(rw);
    row_h = 2 * P(12) + 2 * lv_font_get_line_height(F_ROW) + P(4) + lv_font_get_line_height(F_FROM) + P(10);
    rows_o = lv_obj_create(side);
    lv_obj_remove_style_all(rows_o);
    lv_obj_set_size(rows_o, rw, nrows * row_h);
    lv_obj_remove_flag(rows_o, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(rows_o, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(rows_o, on_rows_draw, LV_EVENT_DRAW_MAIN, NULL);
    lv_obj_add_event_cb(rows_o, on_rows_tap, LV_EVENT_SHORT_CLICKED, NULL);
}

static void on_root_gone(lv_event_t *e) { root = rows_o = NULL; }

void ui_news_build(lv_obj_t *body)
{
    root = box(body);
    lv_obj_set_size(root, lv_pct(100), lv_pct(100));
    lv_obj_add_event_cb(root, on_root_gone, LV_EVENT_DELETE, NULL);
    fill();
}

bool ui_news_has(void) { return followed; }

/* ------------------------------------------------------------------ asking the start page */

static void fetch(void *arg)
{
    char w[96] = "", path[64];
    snprintf(path, sizeof path, "/api/news/items?show=all&limit=%d", MOST);
    api_resp_t r = api_request("GET", path, NULL, 384 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_ParseWithLength(r.body, r.len) : NULL;
    if (!j) {
        if (r.status == 200) strlcpy(w, "The start page's answer could not be read", sizeof w);
        else if (r.status > 0) snprintf(w, sizeof w, "The start page answered %d", r.status);
        else strlcpy(w, r.why[0] ? r.why : "No answer from the start page", sizeof w);
    }
    api_free(&r);
    ui_lock();
    asking = false;
    cJSON *old = j;
    bool said = strcmp(why, w) != 0;
    strlcpy(why, w, sizeof why);
    if (j) {
        got_at = time(NULL);
        if (!NEWS || !cJSON_Compare(j, NEWS, true)) {
            /* an article open, or a finger on the list: what they stand on stays until the view is made again.
             * The first headlines stand under nothing, and are shown as they come. */
            lv_indev_t *touch = lv_indev_get_next(NULL);
            if (NEWS && (kit_panel_open() || (touch && lv_indev_get_state(touch) == LV_INDEV_STATE_PRESSED))) {
                got_at = 0;
            } else {
                old = NEWS;
                NEWS = j;
                lead = NULL;
                fill();
            }
        }
    } else if (said && !NEWS) {
        fill();
    }
    ui_unlock();
    if (old) cJSON_Delete(old);
}

/* every second, holding the UI lock */
void ui_news_tick(bool showing)
{
    if (!showing || asking || !S.token[0]) return;
    int64_t now = esp_timer_get_time() / 1000;
    if (tried_ms && now - tried_ms < 10000) return;
    if (NEWS && time(NULL) - got_at < FRESH_S) return;
    asking = true;
    tried_ms = now ? now : 1;
    feed_run(fetch, NULL);
}

/* on the feed's task, now and then: does the person follow any feed? Without one there is no such view. */
void ui_news_poll(void)
{
    api_resp_t r = api_request("GET", "/api/news", NULL, 256 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_ParseWithLength(r.body, r.len) : NULL;
    bool any = cJSON_GetArraySize(cJSON_GetObjectItemCaseSensitive(j, "feeds")) > 0;
    int status = r.status;
    api_free(&r);
    if (j) cJSON_Delete(j);
    if (status != 200 && status != 403 && status != 404) return;   /* no answer: as it was */
    ui_lock();
    followed = any;
    ui_unlock();
}

void ui_news_reset(void)
{
    cJSON *old = NEWS;
    NEWS = NULL;
    lead = NULL;
    nrows = 0;
    got_at = 0;
    tried_ms = 0;
    followed = false;
    why[0] = 0;
    if (old) cJSON_Delete(old);
}
