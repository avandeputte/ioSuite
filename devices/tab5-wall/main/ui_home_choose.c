/* What this display's Home view shows: rooms whole, and single things from any room. The rooms are Home Assistant's
 * own areas, with what it has in each: there is no list of rooms to keep here, and a room made, renamed or filled in
 * Home Assistant is the same room on the wall. The start page keeps the choice for the display (PUT /api/ha/display:
 * {rooms, things, not}); an admin choosing is what lets the displays switch what is chosen, and only an admin says
 * what a tap switches where the kind does not say it (a lock, a cover: PUT /api/ha/taps).
 *
 * Two panels: the rooms, and one room's things. A tap on a button shows there at once; the start page's answer is the
 * Home view as it is from then on. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "wall.h"
#include "ui_home.h"

#define TEXT lv_color_white()
#define DIM lv_color_hex(0xb8bcc4)
#define RED lv_color_hex(0xff7a6e)
#define ACCENT lv_color_hex(0x3f86c9)
#define CARD2 lv_color_hex(0x2a2c31)
#define NO_ROOM "-"       /* the start page's: what Home Assistant has in no area, as one more room to pick from */
#define LIST_MOST 60      /* the things of one kind listed at once; a name finds the others */

static cJSON *choice;     /* {rooms, things, not} as chosen here; what the start page has, once it answered */
static cJSON *rooms;      /* the start page's /api/ha/rooms */
static cJSON *room;       /* and one room of it, /api/ha/rooms/<id> */
static char room_id[80], room_name[64], why[120], unsaved[120], find[40];
static bool can_edit, every, sure, asked;
static int open;          /* 0: none of these panels; 1: the rooms; 2: one room's things; 3: typing a name to find */
static lv_obj_t *col;

static void show_rooms(void);
static void show_room(void);

/* ------------------------------------------------------------------ the choice */

static cJSON *ids(const char *k) { return cJSON_GetObjectItemCaseSensitive(choice, k); }

static bool has(const char *k, const char *id)
{
    const cJSON *x;
    cJSON_ArrayForEach(x, ids(k)) {
        if (cJSON_IsString(x) && !strcmp(x->valuestring, id)) return true;
    }
    return false;
}

static void put(const char *k, const char *id, bool in)
{
    cJSON *a = ids(k), *x;
    int at = 0;
    cJSON_ArrayForEach(x, a) {
        if (cJSON_IsString(x) && !strcmp(x->valuestring, id)) {
            cJSON_DeleteItemFromArray(a, at);
            break;
        }
        at++;
    }
    if (in) cJSON_AddItemToArray(a, cJSON_CreateString(id));
}

static void choice_from_home(void)
{
    if (choice) cJSON_Delete(choice);
    choice = cJSON_CreateObject();
    static const char *const KEYS[] = {"rooms", "things", "not"};
    for (int i = 0; i < 3; i++) {
        const cJSON *a = hj_list(HOME, KEYS[i]);
        cJSON_AddItemToObject(choice, KEYS[i], a ? cJSON_Duplicate(a, true) : cJSON_CreateArray());
    }
}

/* the start page has the choice as it is here */
static bool settled(void)
{
    static const char *const KEYS[] = {"rooms", "things", "not"};
    for (int i = 0; i < 3; i++) {
        const cJSON *a = hj_list(HOME, KEYS[i]);
        if (!a ? cJSON_GetArraySize(ids(KEYS[i])) > 0 : !cJSON_Compare(a, ids(KEYS[i]), true)) return false;
    }
    return true;
}

/* whether a thing is shown. room: the room it is in; own: that room shows it by itself */
static bool shows(const char *id, const char *in_room, bool own)
{
    return has("things", id) || (own && has("rooms", in_room) && !has("not", id));
}

/* the thing shown, or not, from now on. What its whole room shows anyway is no single thing: it is left out, or no longer. */
static void show(const char *id, const char *in_room, bool own, bool on)
{
    bool by_room = own && has("rooms", in_room);
    put("things", id, on && !by_room);
    put("not", id, !on && by_room);
}

/* What Home Assistant keeps aside on a device (its settings, its upkeep) is no tile: it comes with its device. By
 * itself when a room shows it (own), until it is left out; else only when picked. */
static bool comes(const char *id, bool own) { return own ? !has("not", id) : has("things", id); }

static void come(const char *id, bool own, bool on)
{
    if (own) put("not", id, !on);
    else put("things", id, on);
}

/* on the taps' task: the choice to the start page, whose answer is the Home view from now on */
static void save_call(void *arg)
{
    char *body = arg;
    api_resp_t r = api_request("PUT", "/api/ha/display", body, 512 * 1024, NULL);
    cJSON_free(body);
    cJSON *j = r.status == 200 ? cJSON_Parse(r.body) : NULL;
    ui_lock();
    if (j) {
        unsaved[0] = 0;
        ui_home_take(j);
    } else {
        strlcpy(unsaved, r.status == 404 || r.status == 405 ? "The start page needs its update first." : r.why[0] ? r.why : "It was not saved", sizeof unsaved);
        ui_toast(unsaved);
    }
    if (open == 1) show_rooms();   /* how many things of each room are here now */
    ui_unlock();
    api_free(&r);
}

static void save(void)
{
    char *body = cJSON_PrintUnformatted(choice);
    if (body && !feed_run(save_call, body)) cJSON_free(body);
}

/* ------------------------------------------------------------------ parts */

static lv_obj_t *note(lv_obj_t *p, int px, lv_color_t c, const char *t)
{
    lv_obj_t *l = kit_label(p, font_text(px), c, t);
    lv_label_set_long_mode(l, LV_LABEL_LONG_WRAP);
    lv_obj_set_width(l, lv_pct(100));
    return l;
}

static lv_obj_t *btn(lv_obj_t *p, const char *text, bool on, lv_event_cb_t cb, void *ud)
{
    lv_obj_t *b = lv_button_create(p);
    lv_obj_set_height(b, P(60));
    lv_obj_set_style_pad_hor(b, P(22), 0);
    lv_obj_set_style_radius(b, P(14), 0);
    lv_obj_set_style_shadow_width(b, 0, 0);
    lv_obj_set_style_bg_color(b, on ? ACCENT : CARD2, 0);
    lv_obj_t *l = kit_label(b, font_text(26), TEXT, text);
    lv_obj_center(l);
    if (cb) lv_obj_add_event_cb(b, cb, LV_EVENT_CLICKED, ud);
    return b;
}

static void lit(lv_obj_t *b, bool on) { lv_obj_set_style_bg_color(b, on ? ACCENT : CARD2, 0); }

/* a row: a name with a note under it on the left, what sets it on the right; returns where the buttons go */
static lv_obj_t *set_row(lv_obj_t *p, const char *name, const char *under, lv_obj_t **name_out)
{
    lv_obj_t *r = lv_obj_create(p);
    lv_obj_remove_style_all(r);
    lv_obj_set_size(r, lv_pct(100), LV_SIZE_CONTENT);
    lv_obj_remove_flag(r, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_flex_flow(r, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(r, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(r, P(10), 0);
    lv_obj_set_style_pad_ver(r, P(4), 0);
    lv_obj_t *left = home_box(r);
    lv_obj_set_flex_grow(left, 1);
    lv_obj_set_flex_flow(left, LV_FLEX_FLOW_COLUMN);
    lv_obj_t *n = home_line(left, font_text(26), TEXT, name);
    lv_obj_set_width(n, lv_pct(100));
    if (name_out) *name_out = n;
    if (under && under[0]) {
        lv_obj_t *u = home_line(left, font_text(20), DIM, under);
        lv_obj_set_width(u, lv_pct(100));
    }
    return r;
}

static void head(lv_obj_t *p, const char *t)
{
    lv_obj_t *h = home_line(p, font_bold(20), DIM, t);
    lv_obj_set_style_text_letter_space(h, P(2), 0);
    lv_obj_set_style_pad_top(h, P(8), 0);
    lv_obj_set_height(h, lv_font_get_line_height(font_bold(20)) + P(8));   /* a line is as high as its text: the room above it is added */
}

static void things(char *out, size_t n, int count)
{
    if (count == 1) strlcpy(out, "1 thing", n);
    else snprintf(out, n, "%d things", count);
}

static void on_closed(lv_event_t *e)
{
    col = NULL;
    open = 0;
}

static lv_obj_t *panel(const char *title, int which, int w, int h)
{
    lv_obj_t *c = kit_panel(title, P(w), P(h));   /* closes the one before, whose on_closed clears `open` */
    open = which;
    col = c;
    lv_obj_add_event_cb(c, on_closed, LV_EVENT_DELETE, NULL);
    return c;
}

/* ------------------------------------------------------------------ the rooms */

/* how many tiles of a room are on the display now */
static int here(const char *area)
{
    int n = 0;
    const cJSON *x;
    cJSON_ArrayForEach(x, hj_list(HOME, "items")) n += !hj_is(x, "aside") && !strcmp(hj_str(x, "area"), area);
    return n;
}

static void rooms_call(void *arg)
{
    api_resp_t r = api_request("GET", "/api/ha/rooms", NULL, 128 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_Parse(r.body) : NULL;
    ui_lock();
    asked = true;
    why[0] = 0;
    if (!j) strlcpy(why, r.status == 404 || r.status == 405 ? "The start page needs its update first." : r.why[0] ? r.why : "No answer", sizeof why);
    else if (!hj_is(j, "enabled")) strlcpy(why, "Home Assistant is not set up on the start page (Settings › Home Assistant).", sizeof why);
    if (rooms) cJSON_Delete(rooms);
    rooms = j;
    can_edit = j && hj_is(j, "canEdit");
    if (open == 1) show_rooms();
    ui_unlock();
    api_free(&r);
}

static void on_whole(lv_event_t *e)
{
    const char *id = lv_event_get_user_data(e);   /* a string of `rooms`, or room_id */
    bool on = !has("rooms", id);
    put("rooms", id, on);
    save();
    if (open == 2) show_room();
    else lit(lv_event_get_target(e), on);
}

static void on_single(lv_event_t *e)
{
    const cJSON *r = lv_event_get_user_data(e);
    strlcpy(room_id, r ? hj_str(r, "id") : NO_ROOM, sizeof room_id);
    strlcpy(room_name, r ? hj_str(r, "name") : "In no room", sizeof room_name);
    if (room) cJSON_Delete(room);
    room = NULL;
    every = false;
    find[0] = 0;
    why[0] = 0;
    show_room();
}

static void on_nothing(lv_event_t *e)
{
    if (sure) {
        cJSON_Delete(choice);
        choice = NULL;
        choice = cJSON_CreateObject();
        cJSON_AddArrayToObject(choice, "rooms");
        cJSON_AddArrayToObject(choice, "things");
        cJSON_AddArrayToObject(choice, "not");
        save();
    }
    sure = !sure;
    show_rooms();
}

static void room_row(const cJSON *r, bool is_settled)
{
    const char *id = hj_str(r, "id");
    double count = 0;
    hj_num(r, "count", &count);
    int n = (int)count, shown = here(id);
    bool whole = has("rooms", id);
    char t[96], w[32];
    things(w, sizeof w, n);
    if (!is_settled) strlcpy(t, whole ? "The whole room" : w, sizeof t);
    else if (whole && shown < n) snprintf(t, sizeof t, "The whole room, but %d left out", n - shown);
    else if (whole && shown > n) snprintf(t, sizeof t, "The whole room, and %d more", shown - n);
    else if (whole) snprintf(t, sizeof t, "The whole room: %s", w);
    else if (shown > 0 && shown < n) snprintf(t, sizeof t, "%d of %s", shown, w);
    else if (shown > 0) things(t, sizeof t, shown);
    else strlcpy(t, w, sizeof t);
    lv_obj_t *row = set_row(col, hj_str(r, "name"), t, NULL);
    btn(row, "Whole room", whole, on_whole, (void *)id);
    btn(row, "Single things", is_settled && !whole && shown > 0, on_single, (void *)r);
}

static void show_rooms(void)
{
    if (open == 1 && col) lv_obj_clean(col);
    else panel("What this display shows", 1, 1000, 664);
    const cJSON *list = hj_list(rooms, "rooms"), *r;
    if (why[0]) note(col, 24, RED, why);
    else if (!rooms) note(col, 24, DIM, "Asking Home Assistant…");
    else note(col, 22, DIM, "A whole room goes on following Home Assistant: what is added to it there shows up here by itself. Single things come "
                            "from any room, so a display between two rooms has things of both.");
    if (unsaved[0]) note(col, 22, RED, unsaved);
    bool is_settled = settled();
    int n = 0;
    /* the rooms this display has things of first (they are the ones to change), then the others as Home Assistant
     * names them; an empty area of Home Assistant is no use on a wall */
    for (int pass = 0; pass < 2; pass++) {
        cJSON_ArrayForEach(r, list) {
            const char *id = hj_str(r, "id");
            double count = 0;
            hj_num(r, "count", &count);
            bool mine = has("rooms", id) || here(id) > 0;
            if (mine != (pass == 0) || (!mine && count < 1)) continue;
            room_row(r, is_settled);
            n++;
        }
    }
    if (rooms && !why[0] && !n) {
        note(col, 24, DIM, "Home Assistant has no areas with anything in them yet. Make the rooms there (Settings › Areas) and give its devices one: "
                           "they show up here by themselves.");
    }
    if (rooms && !why[0] && can_edit) {
        int nowhere = here(NO_ROOM);
        char t[120] = "Scenes, scripts, helpers and what else has no area", w[32];
        if (is_settled && nowhere > 0) {
            things(w, sizeof w, nowhere);
            strlcat(t, ": ", sizeof t);
            strlcat(t, w, sizeof t);
            strlcat(t, " here", sizeof t);
        }
        lv_obj_t *row = set_row(col, "In no room", t, NULL);
        btn(row, "Single things", is_settled && nowhere > 0, on_single, NULL);
    }
    if (cJSON_GetArraySize(ids("rooms")) || cJSON_GetArraySize(ids("things"))) {
        lv_obj_t *b = btn(col, sure ? "Really take everything off" : "Nothing on this display", false, on_nothing, NULL);
        if (sure) lv_obj_set_style_bg_color(b, lv_color_hex(0x7a2a22), 0);
    }
}

void ui_home_open_choose(void)
{
    choice_from_home();
    sure = false;
    unsaved[0] = 0;
    why[0] = 0;
    show_rooms();
    feed_run(rooms_call, NULL);
}

/* ------------------------------------------------------------------ one room's things */

typedef struct {
    char id[72];
    bool own, aside, can_tap, tap;
    lv_obj_t *name, *tap_btn;
} pick_t;

static void on_pick_gone(lv_event_t *e) { free(lv_event_get_user_data(e)); }

static bool pick_on(const pick_t *p) { return p->aside ? comes(p->id, p->own) : shows(p->id, room_id, p->own); }

static void on_pick(lv_event_t *e)
{
    pick_t *p = lv_event_get_user_data(e);
    bool on = !pick_on(p);
    if (p->aside) come(p->id, p->own, on);
    else show(p->id, room_id, p->own, on);
    lit(lv_event_get_target(e), on);
    lv_obj_set_style_text_color(p->name, on ? TEXT : DIM, 0);
    save();
}

typedef struct {
    char id[72];
    bool on;
} tap_job_t;

/* the admin's word, shown at once and taken back when the start page does not keep it */
static void tap_call(void *arg)
{
    tap_job_t *j = arg;
    cJSON *b = cJSON_CreateObject();
    cJSON_AddBoolToObject(b, j->id, j->on);
    char *body = cJSON_PrintUnformatted(b);
    cJSON_Delete(b);
    api_resp_t r = api_request("PUT", "/api/ha/taps", body, 16 * 1024, NULL);
    cJSON_free(body);
    bool ok = r.status == 200;
    ui_lock();
    if (!ok) {
        ui_toast(r.why[0] ? r.why : "It was not saved");
        cJSON *x;
        cJSON_ArrayForEach(x, hj_list(room, "items")) {
            if (!strcmp(hj_str(x, "id"), j->id)) cJSON_ReplaceItemInObjectCaseSensitive(x, "tap", cJSON_CreateBool(!j->on));
        }
        if (open == 2) show_room();
    }
    ui_unlock();
    api_free(&r);
    free(j);
    if (ok) ui_home_fetch(NULL);   /* what a tap switches on the Home view, as it is now */
}

static void on_tap_word(lv_event_t *e)
{
    pick_t *p = lv_event_get_user_data(e);
    p->tap = !p->tap;
    lit(p->tap_btn, p->tap);
    cJSON *x;
    cJSON_ArrayForEach(x, hj_list(room, "items")) {
        if (!strcmp(hj_str(x, "id"), p->id)) cJSON_ReplaceItemInObjectCaseSensitive(x, "tap", cJSON_CreateBool(p->tap));
    }
    tap_job_t *j = calloc(1, sizeof *j);
    if (!j) return;
    strlcpy(j->id, p->id, sizeof j->id);
    j->on = p->tap;
    if (!feed_run(tap_call, j)) free(j);
}

static void room_call(void *arg)
{
    char path[160];
    snprintf(path, sizeof path, "/api/ha/rooms/%s%s", room_id, can_edit ? "?edit=1" : "");
    api_resp_t r = api_request("GET", path, NULL, 512 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_Parse(r.body) : NULL;
    ui_lock();
    why[0] = 0;
    if (j && hj_str(j, "error")[0]) strlcpy(why, hj_str(j, "error"), sizeof why);
    else if (!j || cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(j, "enabled"))) strlcpy(why, r.why[0] ? r.why : "The room could not be read", sizeof why);
    if (room) cJSON_Delete(room);
    room = j;
    if (open == 2) show_room();
    ui_unlock();
    api_free(&r);
}

static void on_back(lv_event_t *e)
{
    why[0] = 0;
    show_rooms();
}

static void on_every(lv_event_t *e)
{
    every = true;
    show_room();
}

static lv_obj_t *find_ta;

static void on_find_go(lv_event_t *e)
{
    strlcpy(find, find_ta ? lv_textarea_get_text(find_ta) : "", sizeof find);
    show_room();
}

static void on_find(lv_event_t *e)
{
    lv_obj_t *c = panel("Find by name", 3, 1220, 230);
    lv_obj_align(kit_panel_card(), LV_ALIGN_TOP_MID, 0, P(4));   /* the card, above the keyboard */
    find_ta = kit_textarea(c, "A name, or a part of one", false);
    lv_textarea_set_text(find_ta, find);
    lv_obj_t *kb = kit_keyboard(kit_panel_layer(), find_ta, on_find_go, NULL);
    lv_obj_set_height(kb, P(300));
}

/* every word of what is looked for is in the thing's name or in its id */
static bool found(const cJSON *x)
{
    char words[sizeof find], name[96];
    strlcpy(words, find, sizeof words);
    strlcpy(name, hj_str(x, "name"), sizeof name);
    for (char *p = name; *p; p++) {
        if (*p >= 'A' && *p <= 'Z') *p = (char)(*p + 32);
    }
    for (char *w = strtok(words, " "); w; w = strtok(NULL, " ")) {
        for (char *p = w; *p; p++) {
            if (*p >= 'A' && *p <= 'Z') *p = (char)(*p + 32);
        }
        if (!strstr(name, w) && !strstr(hj_str(x, "id"), w)) return false;
    }
    return true;
}

static void pick_row(const cJSON *x)
{
    pick_t *p = calloc(1, sizeof *p);
    if (!p) return;
    strlcpy(p->id, hj_str(x, "id"), sizeof p->id);
    p->own = hj_is(x, "own");
    p->aside = hj_is(x, "aside");
    p->can_tap = hj_is(x, "canTap");
    p->tap = hj_is(x, "tap");
    bool on = pick_on(p);
    char under[160];
    snprintf(under, sizeof under, "%s%s%s", p->id, hj_str(x, "text")[0] ? "  ·  " : "", hj_str(x, "text"));
    lv_obj_t *row = set_row(col, hj_str(x, "name"), under, &p->name);
    lv_obj_add_event_cb(row, on_pick_gone, LV_EVENT_DELETE, p);
    lv_obj_set_style_text_color(p->name, on ? TEXT : DIM, 0);
    if (can_edit && p->can_tap) p->tap_btn = btn(row, "A tap switches it", p->tap, on_tap_word, p);
    btn(row, p->aside ? "With its device" : "On this display", on, on_pick, p);
}

/* What a room has, to pick from for this display: the room whole, or its things one by one. An admin sees what the
 * room leaves out by itself too (Home Assistant's diagnostic and configuration entities, the sensors that say
 * nothing of a room), and says here what a tap switches: a light does by itself, a lock or a cover on that word. */
static void show_room(void)
{
    bool nowhere = !strcmp(room_id, NO_ROOM);
    if (open == 2 && col) {
        lv_obj_t *body = lv_obj_get_parent(col);
        lv_obj_clean(col);
        lv_obj_scroll_to_y(body, 0, LV_ANIM_OFF);
    } else {
        panel(room_name, 2, 1100, 690);
        /* beside the cross, where it stays while the things scroll: back to the rooms */
        lv_obj_t *back = btn(lv_obj_get_child(kit_panel_card(), 0), "All rooms", false, on_back, NULL);
        lv_obj_align(back, LV_ALIGN_RIGHT_MID, -P(80), 0);
    }
    lv_obj_t *top = set_row(col, "", "", NULL);
    lv_obj_t *words = lv_obj_get_child(top, 0);
    lv_obj_clean(words);
    note(words, 22, DIM, nowhere ? "What Home Assistant has in no room. Pick the things this display shows."
                                 : "The whole room, as Home Assistant has it now and later, or its things one by one. To move a device to this "
                                   "room, give it this area in Home Assistant.");
    if (!nowhere) btn(top, "Whole room", has("rooms", room_id), on_whole, room_id);
    if (why[0]) note(col, 22, RED, why);
    if (unsaved[0]) note(col, 22, RED, unsaved);
    if (!room) {
        if (!why[0]) {
            note(col, 24, DIM, "Asking Home Assistant…");
            feed_run(room_call, NULL);
        }
        return;
    }
    const cJSON *items = hj_list(room, "items"), *x;
    /* a house has hundreds of things in no room: a name, or a part of one, finds among them */
    if (cJSON_GetArraySize(items) > LIST_MOST / 2 || find[0]) {
        char t[80];
        if (find[0]) snprintf(t, sizeof t, "Find by name: “%s”", find);
        btn(col, find[0] ? t : "Find by name", find[0] != 0, on_find, NULL);
    }
    /* the room's own tiles; then what is shown with its device (its settings, its upkeep); then what a room leaves
     * out. Of what is in no room, what a tap runs is first too (a script, a button): that is what is picked there. */
    for (int place = 0; place < 3; place++) {
        int n = 0;
        cJSON_ArrayForEach(x, items) {
            bool first = hj_is(x, "own") || (nowhere && hj_is(x, "canTap"));
            int at = !first ? 2 : hj_is(x, "aside") ? 1 : 0;
            n += at == place && found(x);
        }
        if (!n) continue;
        char t[96], w[32];
        if (place == 2 && !every && !find[0]) {
            things(w, sizeof w, n);
            snprintf(t, sizeof t, "And %s %s", w, nowhere ? "of other kinds" : "the room leaves out by itself");
            btn(col, t, false, on_every, NULL);
            continue;
        }
        head(col, place == 0 ? (nowhere ? "IN NO ROOM" : "IN THIS ROOM") : place == 1 ? "WITH THEIR DEVICE" : nowhere ? "OF OTHER KINDS" : "LEFT OUT BY THE ROOM ITSELF");
        if (place == 1) {
            note(col, 20, DIM, "A device's own settings and upkeep (a child lock, a display, a filter). They are no tiles: they open with their "
                               "device, from the corner of its tile, and are only shown there until a tap is let in here.");
        }
        if (n > LIST_MOST) {
            snprintf(t, sizeof t, "The first %d of %d. A name finds the others.", LIST_MOST, n);
            note(col, 20, DIM, t);
        }
        int made = 0;
        cJSON_ArrayForEach(x, items) {
            bool first = hj_is(x, "own") || (nowhere && hj_is(x, "canTap"));
            int at = !first ? 2 : hj_is(x, "aside") ? 1 : 0;
            if (at != place || !found(x) || made >= LIST_MOST) continue;
            pick_row(x);
            made++;
        }
    }
}
