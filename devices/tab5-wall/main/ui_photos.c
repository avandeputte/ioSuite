/* Which photos this display shows: as the start page says for the person's wall displays (Customize), or a choice of
 * its own, made here: photos at random, those of this day, the person's favorites, or the albums and smart albums of
 * ioPix that are lit, all of them together. The start page keeps the choice for the display (/api/wall/photos:
 * {photos: null, a kind, or album:<id> and smart:<id> joined by commas}) and its feed carries those photos from then
 * on. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "wall.h"

#define TEXT lv_color_white()
#define DIM lv_color_hex(0xb8bcc4)
#define RED lv_color_hex(0xff7a6e)
#define ACCENT lv_color_hex(0x3f86c9)
#define CARD2 lv_color_hex(0x2a2c31)
#define ALBUMS_MOST 12    /* the start page's: as many albums as one display's photos come from */
#define LISTED_MOST 80    /* albums of one kind listed here */

static cJSON *got;        /* the start page's answer: {photos, person, albums: [{id, name, n}], smart: [{id, name}]} */
static char picked[ALBUMS_MOST * 20 + 4];   /* the choice as made here: "" (as the start page says), a kind, or albums */
static char why[120];
static int saving;        /* choices on their way to the start page: the last one's answer is what counts */
static lv_obj_t *col;     /* the panel's column while it is open */

static void show(void);

static const char *str(const cJSON *o, const char *k)
{
    const cJSON *v = cJSON_GetObjectItemCaseSensitive(o, k);
    return cJSON_IsString(v) ? v->valuestring : "";
}

static bool albums_picked(void) { return !strncmp(picked, "album:", 6) || !strncmp(picked, "smart:", 6); }

/* whether one album (album:4, smart:9) is among those picked */
static bool has(const char *one)
{
    size_t n = strlen(one);
    for (const char *p = picked; albums_picked() && p && *p; p = strchr(p, ','), p = p ? p + 1 : NULL) {
        if (!strncmp(p, one, n) && (p[n] == ',' || !p[n])) return true;
    }
    return false;
}

static int count(void)
{
    int n = albums_picked() ? 1 : 0;
    for (const char *p = picked; n && (p = strchr(p, ',')); p++) n++;
    return n;
}

/* one album in or out of the choice; false when there is no room for one more */
static bool put(const char *one, bool in)
{
    char next[sizeof picked] = "";
    size_t n = strlen(one);
    for (const char *p = albums_picked() ? picked : ""; *p;) {
        size_t len = strcspn(p, ",");
        if (!(len == n && !strncmp(p, one, n))) {
            if (next[0]) strlcat(next, ",", sizeof next);
            size_t at = strlen(next);
            if (at + len < sizeof next) {
                memcpy(next + at, p, len);
                next[at + len] = 0;
            }
        }
        p += len;
        if (*p == ',') p++;
    }
    if (in) {
        if (count() >= ALBUMS_MOST) return false;
        if (next[0]) strlcat(next, ",", sizeof next);
        strlcat(next, one, sizeof next);
    }
    strlcpy(picked, next, sizeof picked);
    return true;
}

/* on the feed's task: what there is to choose from (arg NULL), or the choice to the start page (arg: the body) */
static void call(void *arg)
{
    char *body = arg;
    api_resp_t r = api_request(body ? "PUT" : "GET", "/api/wall/photos", body, 64 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_ParseWithLength(r.body, r.len) : NULL;
    if (body) cJSON_free(body);
    ui_lock();
    if (body && saving > 0) saving--;
    why[0] = 0;
    if (j) {
        if (got) cJSON_Delete(got);
        got = j;
    } else {
        strlcpy(why, r.status == 404 || r.status == 405 ? "The start page needs its update first." : r.why[0] ? r.why : "No answer from the start page", sizeof why);
    }
    /* as the start page has it, saved or not; a tap made since is on its way and stays as it is here */
    if (!saving && got) strlcpy(picked, str(got, "photos"), sizeof picked);
    if (col) show();
    ui_unlock();
    api_free(&r);
    if (body && j) feed_refresh_photos();   /* the photos of the new choice, and one of them now */
}

static void save(void)
{
    cJSON *b = cJSON_CreateObject();
    if (picked[0]) cJSON_AddStringToObject(b, "photos", picked);
    else cJSON_AddNullToObject(b, "photos");
    char *body = cJSON_PrintUnformatted(b);
    cJSON_Delete(b);
    if (!body) return;
    if (feed_run(call, body)) saving++;
    else cJSON_free(body);
}

static void on_kind(lv_event_t *e)
{
    strlcpy(picked, lv_event_get_user_data(e), sizeof picked);
    save();
    show();
}

static void on_album(lv_event_t *e)
{
    const cJSON *a = lv_event_get_user_data(e);   /* of `got`, which stays while the panel shows it */
    const cJSON *id = cJSON_GetObjectItemCaseSensitive(a, "id"), *x;
    bool smart = false;
    cJSON_ArrayForEach(x, cJSON_GetObjectItemCaseSensitive(got, "smart")) smart |= x == a;
    char one[24];
    snprintf(one, sizeof one, "%s:%.0f", smart ? "smart" : "album", cJSON_IsNumber(id) ? id->valuedouble : 0);
    if (!put(one, !has(one))) {
        ui_toast("Twelve albums at most");
        return;
    }
    save();
    show();
}

static lv_obj_t *note(int px, lv_color_t c, const char *t)
{
    lv_obj_t *l = kit_label(col, font_text(px), c, t);
    lv_label_set_long_mode(l, LV_LABEL_LONG_WRAP);
    lv_obj_set_width(l, lv_pct(100));
    return l;
}

static lv_obj_t *chips(void)
{
    lv_obj_t *r = lv_obj_create(col);
    lv_obj_remove_style_all(r);
    lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
    lv_obj_remove_flag(r, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW_WRAP);
    lv_obj_set_style_pad_column(r, P(14), 0);
    lv_obj_set_style_pad_row(r, P(14), 0);
    return r;
}

static void chip(lv_obj_t *row, const char *text, bool on, lv_event_cb_t cb, void *ud)
{
    lv_obj_t *b = lv_button_create(row);
    lv_obj_set_height(b, P(64));
    lv_obj_set_style_pad_hor(b, P(24), 0);
    lv_obj_set_style_radius(b, P(32), 0);
    lv_obj_set_style_shadow_width(b, 0, 0);
    lv_obj_set_style_bg_color(b, on ? ACCENT : CARD2, 0);
    lv_obj_t *l = kit_label(b, font_text(26), TEXT, text);
    lv_point_t size;
    lv_text_get_size(&size, text, font_text(26), 0, 0, LV_COORD_MAX, LV_TEXT_FLAG_NONE);
    if (size.x > P(520)) {   /* a long name: one line of it, ending in dots */
        lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
        lv_obj_set_size(l, P(520), lv_font_get_line_height(font_text(26)));
    }
    lv_obj_center(l);
    lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, ud);
}

/* what the person's own choice is, in words */
static void person_text(char *out, size_t n)
{
    const char *p = str(got, "person");
    int albums = 0;
    if (!strncmp(p, "album:", 6) || !strncmp(p, "smart:", 6)) {
        albums = 1;
        for (const char *c = p; (c = strchr(c, ',')); c++) albums++;
    }
    if (albums == 1) strlcpy(out, "one album", n);
    else if (albums) snprintf(out, n, "%d albums", albums);
    else strlcpy(out, !strcmp(p, "favorites") ? "your favorites" : !strcmp(p, "onthisday") ? "the photos of this day" : "photos at random", n);
}

static void on_closed(lv_event_t *e) { col = NULL; }

static void show(void)
{
    if (col) lv_obj_clean(col);
    else {
        col = kit_panel("Photos", P(1180), P(680));
        lv_obj_add_event_cb(col, on_closed, LV_EVENT_DELETE, NULL);
    }
    if (why[0]) note(24, RED, why);
    if (!got) {
        if (!why[0]) note(24, DIM, "Asking the start page…");
        return;
    }
    char t[160], w[40];
    person_text(w, sizeof w);
    lv_obj_t *r = chips();
    snprintf(t, sizeof t, "As the start page says (%s)", w);
    chip(r, t, !picked[0], on_kind, "");
    chip(r, "At random", !strcmp(picked, "rediscover"), on_kind, "rediscover");
    chip(r, "On this day", !strcmp(picked, "onthisday"), on_kind, "onthisday");
    chip(r, "My favorites", !strcmp(picked, "favorites"), on_kind, "favorites");

    const cJSON *albums = cJSON_GetObjectItemCaseSensitive(got, "albums"), *smart = cJSON_GetObjectItemCaseSensitive(got, "smart"), *a;
    if (!cJSON_GetArraySize(albums) && !cJSON_GetArraySize(smart)) {
        note(22, DIM, "ioPix has no albums yet. Make one there and it is here to pick.");
        return;
    }
    note(22, DIM, "Or the albums lit here, up to twelve: this display shows the photos of all of them.");
    for (int k = 0; k < 2; k++) {
        const cJSON *list = k ? smart : albums;
        if (!cJSON_GetArraySize(list)) continue;
        if (k) note(22, DIM, "Smart albums");
        r = chips();
        int n = 0;
        cJSON_ArrayForEach(a, list) {
            const cJSON *id = cJSON_GetObjectItemCaseSensitive(a, "id"), *many = cJSON_GetObjectItemCaseSensitive(a, "n");
            if (!cJSON_IsNumber(id) || n++ >= LISTED_MOST) continue;
            char one[24];
            snprintf(one, sizeof one, "%s:%.0f", k ? "smart" : "album", id->valuedouble);
            if (cJSON_IsNumber(many)) snprintf(t, sizeof t, "%s (%d)", str(a, "name"), many->valueint);
            else strlcpy(t, str(a, "name"), sizeof t);
            chip(r, t, has(one), on_album, (void *)a);
        }
    }
}

void ui_open_photos(void)
{
    kit_close_panel();
    if (got) cJSON_Delete(got);
    got = NULL;
    why[0] = picked[0] = 0;
    saving = 0;
    show();
    feed_run(call, NULL);
}
