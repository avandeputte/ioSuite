/* The wall at rest.
 *
 * Left alone, the wall becomes a photo frame: the photo by itself, with a small clock and the weather, until a touch.
 * Not while something counts down or the house has something to say, and only over a photo.
 *
 * At night it is the clock of a dark room: the hour and the minute as large as the screen has room for, in a blue
 * that is not bright, with the next alarm under them. The board has nothing that sees the room's light, so the night
 * is the night's hours of Settings. A touch brings the wall back for half a minute.
 *
 * In both the first touch only brings the wall back: it is not also a tap on what was under it. */
#include <stdio.h>
#include <string.h>
#include <time.h>
#include "wall.h"
#include "icons.h"

#define TEXT lv_color_white()
#define DIM lv_color_hex(0xc3c7cf)
#define NIGHT_DIGIT lv_color_hex(0x2e6ecd)
#define NIGHT_SMALL lv_color_hex(0x98a4c4)

static lv_obj_t *frame, *f_clock, *f_date, *f_icon, *f_temp, *f_caption;
static lv_obj_t *night, *n_clock, *n_alarm;
static bool framed, dark;
static int shown_min = -1;
static int tried;   /* the measuring has one of the two shown now: 1 the frame, 2 the night's clock */

static void say_time(void)
{
    time_t now = time(NULL);
    struct tm t;
    localtime_r(&now, &t);
    shown_min = t.tm_min;
    char at[48];
    if (framed) {
        fmt_time(at, sizeof at, now);
        kit_set_text(f_clock, at);
        static const char *WD[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
        static const char *MON[] = {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"};
        snprintf(at, sizeof at, "%s, %s %d", WD[t.tm_wday % 7], MON[t.tm_mon % 12], t.tm_mday);
        kit_set_text(f_date, at);
        kit_show(f_icon, FEED->has_weather);
        kit_show(f_temp, FEED->has_weather && FEED->has_temp);
        if (FEED->has_weather) {
            icon_kind_t k = icon_for_accuweather(FEED->wicon, FEED->wday);
            lv_image_set_src(f_icon, kit_icon(k, P(52)));
            lv_obj_set_style_image_recolor(f_icon, k == ICON_MOON || k == ICON_PARTLY_NIGHT ? lv_color_hex(0xe8ecff) : lv_color_hex(0xffd36b), 0);
            snprintf(at, sizeof at, "%d°", FEED->temp);
            kit_set_text(f_temp, at);
        }
        kit_set_text(f_caption, ui_wall_caption());
    }
    if (dark) {
        /* "1:45", "13:45": a clock this size says no AM or PM */
        int h = S.clock24 ? t.tm_hour : t.tm_hour % 12 ? t.tm_hour % 12 : 12;
        snprintf(at, sizeof at, "%d:%02d", h, t.tm_min);
        kit_set_text(n_clock, at);
        time_t next = alarm_next();
        at[0] = 0;
        if (next) {
            char when[16];
            fmt_time(when, sizeof when, next);
            snprintf(at, sizeof at, LV_SYMBOL_BELL "  %s", when);
        }
        kit_set_text(n_alarm, at);
    }
}

static bool night_wanted(void)
{
    if (tried) return tried == 2;
    return !NIGHT_WALL && S.night_bright > 0 && ui_night() && !alarm_ringing() && !kit_panel_open() && ui_wall_showing();
}

static bool frame_wanted(void)
{
    if (tried) return tried == 1 && ui_wall_photo_covers();
    if (!FRAME_MIN || dark || ui_views_showing() || kit_panel_open() || alarm_ringing() || timer_any()) return false;
    if (!ui_wall_photo_covers() || FEED->nalerts) return false;
    return lv_display_get_inactive_time(NULL) > (uint32_t)FRAME_MIN * 60000u;
}

static void set_frame(bool on)
{
    if (on == framed) return;
    framed = on;
    kit_show(frame, on);
    ui_wall_framed(on);
    feed_photo_reframe();
    if (on) say_time();
}

static void set_dark(bool on)
{
    if (on == dark) return;
    dark = on;
    if (on) lv_obj_move_foreground(night);   /* whatever the wall's screen got since */
    kit_show(night, on);
    if (on) say_time();
}

/* every second, holding the UI lock */
void ui_rest_tick(void)
{
    if (!frame) return;
    set_dark(night_wanted());
    set_frame(frame_wanted());
    if (!framed && !dark) return;
    if (framed) kit_set_text(f_caption, ui_wall_caption());   /* of the photo that is up now: they change within a minute */
    time_t now = time(NULL);
    struct tm t;
    localtime_r(&now, &t);
    if (t.tm_min != shown_min) say_time();
}

/* A finger comes down. True: the wall was at rest and is back, and the touch was for that alone. */
bool ui_rest_touched(void)
{
    bool was = framed || dark;
    tried = 0;
    set_frame(false);
    set_dark(false);
    return was;
}

bool ui_rest_framed(void) { return framed; }

void ui_rest_try(int what)
{
    tried = what;
    ui_rest_tick();
}

void ui_rest_init(lv_obj_t *scr)
{
    /* the frame: over the wall's own parts, which do not show under it, and under a panel */
    frame = lv_obj_create(scr);
    lv_obj_remove_style_all(frame);
    lv_obj_set_size(frame, WALL_W, WALL_H);
    lv_obj_remove_flag(frame, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(frame, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(frame, LV_OBJ_FLAG_HIDDEN);
    lv_obj_t *left = lv_obj_create(frame);
    lv_obj_remove_style_all(left);
    lv_obj_set_size(left, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(left, LV_FLEX_FLOW_COLUMN);
    lv_obj_align(left, LV_ALIGN_BOTTOM_LEFT, P(48), -P(36));
    lv_obj_remove_flag(left, LV_OBJ_FLAG_CLICKABLE);
    f_clock = kit_label(left, font_light(84), TEXT, "");
    f_date = kit_label(left, font_text(28), TEXT, "");
    lv_obj_t *right = lv_obj_create(frame);
    lv_obj_remove_style_all(right);
    lv_obj_set_size(right, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(right, LV_FLEX_FLOW_COLUMN);
    lv_obj_set_flex_align(right, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_END, LV_FLEX_ALIGN_END);
    lv_obj_align(right, LV_ALIGN_BOTTOM_RIGHT, -P(48), -P(36));
    lv_obj_remove_flag(right, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_t *wx = lv_obj_create(right);
    lv_obj_remove_style_all(wx);
    lv_obj_set_size(wx, LV_SIZE_CONTENT, LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(wx, LV_FLEX_FLOW_ROW);
    lv_obj_set_flex_align(wx, LV_FLEX_ALIGN_START, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(wx, P(10), 0);
    lv_obj_remove_flag(wx, LV_OBJ_FLAG_CLICKABLE);
    f_icon = lv_image_create(wx);
    lv_obj_set_style_image_recolor_opa(f_icon, LV_OPA_COVER, 0);
    f_temp = kit_label(wx, font_text(36), TEXT, "");
    f_caption = kit_label(right, font_text(24), DIM, "");

    /* The night's clock: black, over all of the wall's screen and a part of it. On the layer that is over every
     * screen LVGL would draw the whole wall under it first, at every minute: only a part of the screen itself that
     * is square and not see-through keeps what is under it from being drawn. */
    night = lv_obj_create(scr);
    lv_obj_remove_style_all(night);
    lv_obj_set_size(night, WALL_W, WALL_H);
    lv_obj_set_style_bg_color(night, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(night, LV_OPA_COVER, 0);
    lv_obj_remove_flag(night, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(night, LV_OBJ_FLAG_CLICKABLE);   /* nothing under it takes the touch that ends it */
    lv_obj_add_flag(night, LV_OBJ_FLAG_HIDDEN);
    n_clock = kit_label(night, font_bold(380), NIGHT_DIGIT, "");
    lv_obj_align(n_clock, LV_ALIGN_CENTER, 0, -P(40));
    n_alarm = kit_label(night, font_bold(40), NIGHT_SMALL, "");
    lv_obj_align(n_alarm, LV_ALIGN_BOTTOM_MID, 0, -P(40));
}
