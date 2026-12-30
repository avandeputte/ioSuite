/* What the Home view's parts share (ui_home.c the tiles, ui_home_thing.c one thing whole,
 * ui_home_choose.c what the display shows). All of it under the UI lock, as every screen. */
#pragma once

#include "cJSON.h"
#include "lvgl.h"
#include "home_icons.h"

/** The start page's /api/ha/display as it last came, or NULL; and why not, or what it says is wrong. */
extern cJSON *HOME;
extern char HOME_WHY[120];

/* reading it */
const char *hj_str(const cJSON *o, const char *k);            /* "" when it is not there */
bool hj_num(const cJSON *o, const char *k, double *out);      /* false, and out untouched, when it is not there */
bool hj_is(const cJSON *o, const char *k);
const cJSON *hj_obj(const cJSON *o, const char *k);
const cJSON *hj_list(const cJSON *o, const char *k);
bool home_in(const char *s, const char *set);                 /* set: words with a space between */
cJSON *home_item(const char *id);
bool home_gone(const cJSON *it);    /* it does not answer Home Assistant */
bool home_may(const cJSON *it);     /* a tap is let in, and it answers */
bool home_on(const cJSON *it);
void home_short(char *out, size_t n, const char *name, const char *room);
home_icon_t home_icon_of(const char *domain, const char *kind);
void home_degrees(char *out, size_t n, double v);

/* parts */
lv_obj_t *home_box(lv_obj_t *parent);
lv_obj_t *home_row(lv_obj_t *parent, int gap);
lv_obj_t *home_line(lv_obj_t *parent, const lv_font_t *f, lv_color_t c, const char *text);
lv_obj_t *home_image(lv_obj_t *parent, home_icon_t which, home_icon_size_t size, lv_color_t c);
lv_obj_t *home_slider(lv_obj_t *parent, int from, int to, int value, lv_color_t main);
void home_slider_color(lv_obj_t *s, lv_color_t main);

/* a finger */
int64_t home_ms(void);
bool home_pressed(void);
void home_touched(int ms);          /* nothing is built anew under the finger for this long */
bool home_busy(void);

/* asking the house */
void home_act(const char *id, const char *action);             /* toggle | on | off */
void home_set(const char *id, cJSON *body);                    /* takes body */
void home_set_number(const char *id, const char *key, double v);
void home_set_word(const char *id, const char *key, const char *v);

/* ui_home.c, for the views (ui_views.c) and the feed's task */
void ui_home_build(lv_obj_t *body);
const char *ui_home_title(void);
bool ui_home_has(void);             /* the start page has a Home Assistant */
void ui_home_poll(bool wanted);
void ui_home_fetch(void *arg);
void ui_home_ask(void);
void ui_home_take(cJSON *j);
void ui_home_changed(void);
void ui_home_reset(void);
void ui_home_tick(bool showing);
void ui_views_named(void);          /* the view's name may be another one now */

/* ui_home_thing.c */
void ui_home_open_thing(const char *id);
bool ui_home_thing_open(void);
void ui_home_thing_changed(void);
void ui_home_thing_tick(void);

/* ui_home_choose.c */
void ui_home_open_choose(void);
