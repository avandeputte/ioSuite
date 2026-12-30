/* main/words.c on a PC: what was heard, and what it must ask of the timers and the alarms.
 *   gcc -Wall -I../main words_test.c ../main/words.c -lm -o /tmp/words_test && /tmp/words_test */
#include <stdio.h>
#include <string.h>
#include "words.h"

static int bad, done;

static void same_n(const char *what, long want, long got)
{
    done++;
    if (want == got) return;
    bad++;
    printf("%s: %ld, and not %ld\n", what, got, want);
}

static void same_s(const char *what, const char *want, const char *got)
{
    done++;
    if (!strcmp(want, got)) return;
    bad++;
    printf("%s: \"%s\", and not \"%s\"\n", what, got, want);
}

/* a Monday, at 2:30 in the afternoon */
static struct tm NOW = {.tm_year = 126, .tm_mon = 10, .tm_mday = 30, .tm_hour = 14, .tm_min = 30, .tm_sec = 20, .tm_wday = 1};

static ask_t t(const char *heard) { return timer_words(heard, false, false); }
static ask_t a(const char *heard) { return alarm_words(heard, &NOW); }

static void at(const char *heard, const char *time)
{
    ask_t x = a(heard);
    char got[16] = "-";
    if (x.kind == ALARM_SET) snprintf(got, sizeof got, "%d:%02d", x.hour, x.minute);
    same_s(heard, time, got);
}

static void cancel(const char *heard, bool has_time, int hour, int minute, bool sure, bool all)
{
    ask_t x = a(heard);
    same_n(heard, ALARM_CANCEL, x.kind);
    same_n(heard, has_time, x.has_time);
    if (has_time) same_n(heard, hour * 60 + minute, x.hour * 60 + x.minute);
    same_n(heard, sure, x.sure);
    same_n(heard, all, x.all);
}

int main(void)
{
    static const struct { const char *heard; int seconds; } LONG[] = {
        {"Set a timer for 5 minutes.", 300}, {"Set a timer for five minutes.", 300}, {"set a time for 5 minutes", 300},
        {"Set a time for five minutes", 300}, {"Set a 5 minute timer", 300}, {"Set a 5-minute timer.", 300},
        {"start a five minute timer", 300}, {"timer for 5 min", 300}, {"timer 5min", 300},
        {"Set a timer for forty-five minutes", 2700}, {"set a timer for forty five minutes", 2700},
        {"Set a timer for twenty minutes.", 1200}, {"Timer for 90 seconds", 90}, {"Set a timer for an hour", 3600},
        {"set a timer for one hour and thirty minutes", 5400}, {"set a timer for 1 hour 30 minutes", 5400},
        {"set a timer for an hour and a half", 5400}, {"set a timer for one and a half hours", 5400},
        {"set a timer for half an hour", 1800}, {"set a timer for a minute and 30 seconds", 90},
        {"Set a timer for 1.5 hours", 5400}, {"set a timer for a couple of minutes", 120}, {"Start a countdown of ten minutes", 600},
    };
    for (size_t i = 0; i < sizeof LONG / sizeof LONG[0]; i++) {
        ask_t x = t(LONG[i].heard);
        same_n(LONG[i].heard, TIMER_START, x.kind);
        same_n(LONG[i].heard, LONG[i].seconds, x.seconds);
    }
    same_s("label", "", t("Set a timer for five minutes.").label);
    same_s("label", "", t("Set a 5 minute timer").label);
    same_s("label", "Pasta", t("Set a timer for 10 minutes for the pasta").label);
    same_s("label", "Pasta", t("set a pasta timer for ten minutes").label);
    same_s("label", "Tea", t("Start a 3 minute timer called tea.").label);
    same_s("label", "Pizza", t("Set a 12 minute pizza timer").label);

    same_n("cancel", TIMER_CANCEL, t("Cancel the timer.").kind);
    same_n("stop", TIMER_CANCEL, t("stop the timer").kind);
    same_n("how long", TIMER_HOW_LONG, t("Set a timer").kind);
    same_n("the time", ASK_NONE, t("What time is it?").kind);
    same_n("a light", ASK_NONE, t("Turn off the kitchen light in five minutes").kind);
    same_n("left", ASK_NONE, t("How long is left on the timer?").kind);
    /* while it rings a word is enough, and none of them "timer" */
    static const char *const HUSH[] = {"Stop.", "stop it", "Cancel", "That's enough", "okay, thanks", "dismiss", "Turn it off", "be quiet"};
    for (size_t i = 0; i < sizeof HUSH / sizeof HUSH[0]; i++) same_n(HUSH[i], TIMER_CANCEL, timer_words(HUSH[i], true, false).kind);
    same_n("snooze", TIMER_SNOOZE, timer_words("Snooze", true, false).kind);
    same_n("set while ringing", 300, timer_words("Set a timer for five minutes", true, false).seconds);
    same_n("weather while ringing", ASK_NONE, timer_words("What's the weather tomorrow?", true, false).kind);
    /* nothing rings: the same words are not about a timer */
    same_n("stop", ASK_NONE, t("Stop.").kind);
    same_n("off", ASK_NONE, t("Turn it off").kind);
    same_n("thanks", ASK_NONE, timer_words("okay, thanks", false, true).kind);
    /* a timer runs: what stops "it", or "the time" as speech to text hears "the timer" */
    same_n("the time", TIMER_CANCEL, timer_words("Stop the time.", false, true).kind);
    same_n("it", TIMER_CANCEL, timer_words("cancel it", false, true).kind);
    same_n("countdown", TIMER_CANCEL, timer_words("dismiss the countdown", false, true).kind);
    same_n("music", ASK_NONE, timer_words("Stop the music", false, true).kind);
    char s[80];
    timer_said(s, sizeof s, 300);
    same_s("said", "5 minutes", s);
    timer_said(s, sizeof s, 5400);
    same_s("said", "1 hour 30 minutes", s);
    timer_said(s, sizeof s, 90);
    same_s("said", "90 seconds", s);
    timer_said(s, sizeof s, 60);
    same_s("said", "1 minute", s);

    /* alarms */
    at("Set an alarm for 7 a.m.", "7:00");
    at("Set an alarm for 7 AM", "7:00");
    at("set an alarm for 7am", "7:00");
    at("Set an alarm for 7:30 a.m.", "7:30");
    at("Set an alarm for 7:30 PM.", "19:30");
    at("set an alarm for seven thirty in the morning", "7:30");
    at("set an alarm for seven thirty p m", "19:30");
    at("set an alarm for six forty five a.m.", "6:45");
    at("Set an alarm for 6.30 am", "6:30");
    at("set an alarm for 630 am", "6:30");
    at("Set an alarm for 19:45", "19:45");
    at("wake me up at half past six in the morning", "6:30");
    at("Wake me up at a quarter to eight tomorrow.", "7:45");
    at("wake us at ten past seven tomorrow", "7:10");
    at("set an alarm for seven o'clock tomorrow", "7:00");
    at("set an alarm for seven o\xe2\x80\x99""clock tomorrow", "7:00");
    at("set an alarm for seven oh five am", "7:05");
    at("Set an alarm for noon.", "12:00");
    at("set an alarm for midnight", "0:00");
    at("set an alarm for 12 am", "0:00");
    at("set an alarm for 12 pm", "12:00");
    at("set a 6 am alarm", "6:00");
    at("alarm at 8 tonight", "20:00");
    /* no morning or evening said: the next time the clock shows it (it is 2:30 PM) */
    at("set an alarm for 7", "19:00");
    at("set an alarm for five", "17:00");
    at("set an alarm for 2", "2:00");
    at("set an alarm for 2 45", "14:45");
    /* with a day and none said: the morning from six, the afternoon before */
    at("set an alarm for 7 tomorrow", "7:00");
    at("set an alarm for 3 tomorrow", "15:00");
    at("alarm on weekdays at 6 30", "6:30");
    /* in so long */
    at("set an alarm in 20 minutes", "14:51");
    at("wake me up in an hour and a half", "16:01");
    struct tm keep = NOW;
    NOW.tm_hour = 21, NOW.tm_min = 0, NOW.tm_sec = 0;
    at("set an alarm for 7", "7:00");
    NOW.tm_hour = 23;
    at("set an alarm for 11 30", "23:30");
    NOW = keep;

    same_n("weekdays", 0x3e, a("set an alarm for 7 am on weekdays").days);
    same_n("weekday", 0x3e, a("Set a weekday alarm for 6:30 AM.").days);
    same_n("weekends", 0x41, a("set an alarm for 9 am on weekends").days);
    same_n("every day", 0x7f, a("set an alarm for 7 am every day").days);
    same_n("every morning", 0x7f, a("wake me up every morning at 6").days);
    same_n("every morning at", 6, a("wake me up every morning at 6").hour);
    same_n("every Monday", 0x02, a("set an alarm for 7 am every Monday").days);
    same_n("Mondays and Wednesdays", 0x0a, a("set an alarm for 7 am on Mondays and Wednesdays").days);
    same_n("Wednesday and Friday", 0x28, a("alarm at 8 am Wednesday and Friday").days);
    /* once */
    same_n("once", 0, a("set an alarm for 7 am").days);
    same_n("7 am", 1, a("set an alarm for 7 am").in_days);
    same_n("7 pm", 0, a("set an alarm for 7 pm").in_days);
    same_n("7", 0, a("set an alarm for 7").in_days);
    same_n("7 pm tomorrow", 1, a("set an alarm for 7 pm tomorrow").in_days);
    same_n("on Friday", 0, a("set an alarm for 7 am on Friday").days);
    same_n("on Friday", 4, a("set an alarm for 7 am on Friday").in_days);
    same_n("on Monday", 7, a("set an alarm for 7 am on Monday").in_days);   /* this Monday's seven is past */
    same_n("7 pm on Monday", 0, a("set an alarm for 7 pm on Monday").in_days);
    same_n("in 20 minutes", 0, a("set an alarm in 20 minutes").in_days);
    same_n("in 12 hours", 1, a("wake me up in 12 hours").in_days);
    same_n("on weekdays", -1, a("set an alarm for 7 am on weekdays").in_days);

    same_s("label", "School", a("set a school alarm for 7 am").label);
    same_s("label", "Swim practice", a("set an alarm for 6 am called swim practice").label);
    same_s("label", "", a("set an alarm for 7 am").label);
    same_s("label", "", a("set a 7 am alarm on weekdays").label);
    same_s("label", "", a("wake me up at 7 tomorrow morning").label);

    cancel("Cancel the alarm.", false, 0, 0, false, false);
    cancel("cancel all alarms", false, 0, 0, false, true);
    cancel("cancel the 7 am alarm", true, 7, 0, true, false);
    cancel("delete the alarm at 7:30 pm", true, 19, 30, true, false);
    cancel("remove the seven o'clock alarm", true, 7, 0, false, false);
    cancel("cancel the 12 o'clock alarm", true, 0, 0, false, false);
    cancel("turn off the 6:30 am alarm", true, 6, 30, true, false);
    same_n("tell", ALARM_TELL, a("What alarms are set?").kind);
    same_n("tell", ALARM_TELL, a("do I have any alarms").kind);
    same_n("tell", ALARM_TELL, a("when is my alarm").kind);
    same_n("tell", ALARM_TELL, a("is there an alarm at 7").kind);
    same_n("for when", ALARM_FOR_WHEN, a("set an alarm").kind);
    same_n("for when", ALARM_FOR_WHEN, a("set an alarm for tomorrow morning").kind);
    same_n("for when", ALARM_FOR_WHEN, a("wake me up tomorrow").kind);
    /* not this display's alarms */
    static const char *const NOT[] = {"turn on the kitchen light", "arm the alarm", "disarm the alarm at 7", "is the security alarm on",
                                      "turn off the alarm", "what time is it", "set a timer for 5 minutes"};
    for (size_t i = 0; i < sizeof NOT / sizeof NOT[0]; i++) same_n(NOT[i], ASK_NONE, a(NOT[i]).kind);
    /* and an alarm is not a timer */
    same_n("an alarm", ASK_NONE, t("set an alarm for 5 minutes").kind);
    same_n("an alarm", ASK_NONE, timer_words("cancel the alarm", false, true).kind);
    same_n("an alarm", TIMER_CANCEL, timer_words("cancel the alarm", true, false).kind);

    alarm_time_said(s, sizeof s, 7, 0, false);
    same_s("said", "7:00 AM", s);
    alarm_time_said(s, sizeof s, 0, 5, false);
    same_s("said", "12:05 AM", s);
    alarm_time_said(s, sizeof s, 12, 0, false);
    same_s("said", "12:00 PM", s);
    alarm_time_said(s, sizeof s, 19, 5, true);
    same_s("said", "19:05", s);
    alarm_days_said(s, sizeof s, 0x3e, -1, 1);
    same_s("said", "on weekdays", s);
    alarm_days_said(s, sizeof s, 0x7f, -1, 1);
    same_s("said", "every day", s);
    alarm_days_said(s, sizeof s, 0x0a, -1, 1);
    same_s("said", "on Mondays and Wednesdays", s);
    alarm_days_said(s, sizeof s, 0x2a, -1, 1);
    same_s("said", "on Mondays, Wednesdays and Fridays", s);
    alarm_days_said(s, sizeof s, 0x02, -1, 1);
    same_s("said", "on Mondays", s);
    alarm_days_said(s, sizeof s, 0, 0, 1);
    same_s("said", "today", s);
    alarm_days_said(s, sizeof s, 0, 1, 1);
    same_s("said", "tomorrow", s);
    alarm_days_said(s, sizeof s, 0, 4, 1);
    same_s("said", "on Friday", s);
    alarm_days_said(s, sizeof s, 0, -1, 1);
    same_s("said", "", s);

    printf("%d checks, %d wrong\n", done, bad);
    return bad != 0;
}
