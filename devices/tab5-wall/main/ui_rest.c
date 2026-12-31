/* The wall at rest.
 *
 * Left alone, the wall becomes a photo frame: the photo by itself, with a small clock and the weather, until a touch.
 * Not while something counts down or the house has something to say, and only over a photo.
 *
 * At night the screen is off (ui.c), and what a touch lights for half a minute is the clock of a dark room: the hour
 * and the minute as large as the screen has room for, in a blue that is not bright, with the next alarm under them.
 * A touch on that clock brings the wall, until the screen is off again. Settings has the wall at once instead. The
 * board has nothing that sees the room's light, so the night is the night's hours of Settings.
 *
 * In both the touch that brings the wall back does only that: it is not also a tap on what was under it. */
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
static lv_obj_t *night, *n_clock, *n_alarms, *n_alarm[ALARMS + 1];   /* an alarm each, and a ring that was snoozed */
static bool framed, dark;
static bool clock_next;   /* at night: the clock is what the screen shows when it is lit next, and until a touch on it */
static int shown_min = -1;
static int tried;   /* the measuring has one of the two shown now: 1 the frame, 2 the night's clock */

/* The days of an alarm in a word or two: "weekdays", "Mon Wed". One that rings once says its day only when that is
 * not within a day from now. */
static void days_word(char *out, size_t n, const wall_alarm_t *a, time_t next, time_t now)
{
    static const char *W[] = {"Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"};
    out[0] = 0;
    if (a->days == 0x7f) strlcpy(out, "every day", n);
    else if (a->days == 0x3e) strlcpy(out, "weekdays", n);
    else if (a->days == 0x41) strlcpy(out, "weekends", n);
    else if (a->days) {
        for (int d = 1; d <= 7; d++) {   /* from Monday */
            if (!(a->days >> d % 7 & 1)) continue;
            if (out[0]) strlcat(out, " ", n);
            strlcat(out, W[d % 7], n);
        }
    } else if (next > now + 24 * 3600) {
        struct tm t;
        localtime_r(&next, &t);
        strlcpy(out, W[t.tm_wday % 7], n);
    }
}

/* Under the night's clock: every alarm that is on, the one that rings next first, and before them a ring that was
 * snoozed. */
static void say_alarms(void)
{
    time_t now = time(NULL), when[ALARMS];
    int order[ALARMS], n = 0;
    for (int i = 0; i < ALARMS; i++) {
        if (!S.alarms[i].on) continue;
        when[i] = alarm_next_of(i);
        int at = n++;
        /* one that does not ring within a week (once, on a day further off) is last */
        while (at > 0 && when[i] && (!when[order[at - 1]] || when[order[at - 1]] > when[i])) { order[at] = order[at - 1]; at--; }
        order[at] = i;
    }
    char text[64], clock[16], days[32];
    int row = 0;
    time_t snoozed = alarm_snoozed();
    if (snoozed) {
        fmt_time(clock, sizeof clock, snoozed);
        snprintf(text, sizeof text, LV_SYMBOL_BELL "  %s  snoozed", clock);
        kit_set_text(n_alarm[row], text);
        kit_show(n_alarm[row++], true);
    }
    for (int k = 0; k < n; k++) {
        const wall_alarm_t *a = &S.alarms[order[k]];
        fmt_clock(clock, sizeof clock, a->hour, a->minute);
        days_word(days, sizeof days, a, when[order[k]], now);
        snprintf(text, sizeof text, days[0] ? LV_SYMBOL_BELL "  %s  %s" : LV_SYMBOL_BELL "  %s", clock, days);
        kit_set_text(n_alarm[row], text);
        kit_show(n_alarm[row++], true);
    }
    for (; row < ALARMS + 1; row++) kit_show(n_alarm[row], false);
    /* with more than one row of them the clock makes room */
    lv_obj_update_layout(n_alarms);
    int rows_h = lv_obj_get_height(n_alarms);
    lv_obj_align(n_clock, LV_ALIGN_CENTER, 0, rows_h > P(70) ? -P(70) : -P(40));
}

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
        say_alarms();
    }
}

static bool night_wanted(void)
{
    if (tried) return tried == 2;
    /* put up while the screen is off, so that the touch that lights it finds the clock there. Not over a view or a
       panel that was left open: the touch lights those as they are. */
    if (NIGHT_WALL || !ui_night()) clock_next = false;
    else if (ui_screen_dark()) clock_next = true;
    return clock_next && !alarm_ringing() && !kit_panel_open() && ui_wall_showing();
}

static bool frame_wanted(void)
{
    if (tried) return tried == 1 && ui_wall_photo_covers();
    if (!FRAME_MIN || dark || ui_night() || ui_views_showing() || kit_panel_open() || alarm_ringing() || timer_any()) return false;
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
    if (dark && !ui_screen_dark()) say_alarms();   /* one set or stopped by voice while the clock is lit */
    time_t now = time(NULL);
    struct tm t;
    localtime_r(&now, &t);
    if (t.tm_min != shown_min) say_time();
}

/* A finger comes down, on a screen that was off or not. True: the wall was at rest, and the touch was for that alone:
 * it lit the night's clock, or it brought the wall back. */
bool ui_rest_touched(bool was_dark)
{
    bool was = framed || dark;
    tried = 0;
    set_frame(false);
    if (dark && was_dark) return true;   /* the clock comes with the light, and stays until a touch on it */
    clock_next = false;                  /* the wall, a view, a panel: the clock comes when the screen was off again */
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
    /* the alarms that are on, side by side, in a second row when one does not hold them */
    n_alarms = lv_obj_create(night);
    lv_obj_remove_style_all(n_alarms);
    lv_obj_set_size(n_alarms, WALL_W - P(80), LV_SIZE_CONTENT);
    lv_obj_set_flex_flow(n_alarms, LV_FLEX_FLOW_ROW_WRAP);
    lv_obj_set_flex_align(n_alarms, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER, LV_FLEX_ALIGN_CENTER);
    lv_obj_set_style_pad_column(n_alarms, P(56), 0);
    lv_obj_set_style_pad_row(n_alarms, P(6), 0);
    lv_obj_remove_flag(n_alarms, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_remove_flag(n_alarms, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_align(n_alarms, LV_ALIGN_BOTTOM_MID, 0, -P(36));
    for (int i = 0; i < ALARMS + 1; i++) {
        n_alarm[i] = kit_label(n_alarms, font_bold(40), NIGHT_SMALL, "");
        lv_obj_add_flag(n_alarm[i], LV_OBJ_FLAG_HIDDEN);
    }
}
