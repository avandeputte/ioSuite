/* Timers and alarms by voice (words.c): what the words heard ask of them. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <time.h>

typedef enum {
    ASK_NONE,         /* the words are about something else */
    TIMER_START,      /* a timer of `seconds`, called `label` ("" for none) */
    TIMER_CANCEL,     /* the timer that runs (or what rings) is to stop */
    TIMER_SNOOZE,     /* what rings is to be quiet for a while and ring again */
    TIMER_HOW_LONG,   /* a timer, but the words do not say how long */
    ALARM_SET,        /* an alarm at hour:minute on `days`, or once in `in_days` days when days is 0 */
    ALARM_CANCEL,     /* an alarm is to go: the one at hour:minute (has_time), the only one, or all of them */
    ALARM_TELL,       /* which alarms are set? */
    ALARM_FOR_WHEN,   /* an alarm, but the words do not say for when */
} ask_kind_t;

typedef struct {
    ask_kind_t kind;
    int seconds;
    char label[24];
    int hour, minute;
    int days;        /* bit 0 Sunday … bit 6 Saturday; 0: once */
    int in_days;     /* once: the day it rings, counted from today (0); -1: it repeats */
    bool has_time;   /* ALARM_CANCEL: a time was said */
    bool sure;       /* and morning or evening with it (else hour is 0 to 11, of either) */
    bool all;
} ask_t;

/** ringing: a timer or an alarm rings now, so a bare "stop" is for it; running: a timer runs, so "stop it" and
 *  "cancel the time" are for it. */
ask_t timer_words(const char *heard, bool ringing, bool running);
ask_t alarm_words(const char *heard, const struct tm *now);
/** "5 minutes", "1 hour 30 minutes", "90 seconds": how a timer just started is said. */
void timer_said(char *out, size_t n, int seconds);
/** "7:00 AM", or "19:05" on a 24-hour clock. */
void alarm_time_said(char *out, size_t n, int hour, int minute, bool clock24);
/** "on weekdays", "every day", "on Mondays and Wednesdays", "tomorrow", "on Friday": when an alarm rings. */
void alarm_days_said(char *out, size_t n, int days, int in_days, int wday_today);
