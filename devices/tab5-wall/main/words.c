/* Timers and alarms by voice, understood on the display from the words Home Assistant's speech to text heard.
 *
 * Home Assistant runs its own timers only for a voice satellite it knows, and answers anything else with "timers are
 * not supported on this device"; of this display's alarms it knows nothing. So what was heard is read here first
 * (voice.c), and a timer asked for is the family's (the start page's), which this wall rings.
 *
 * Speech to text writes a number either way ("5", "five") and puts it either side of the word ("a timer for five
 * minutes", "a five minute timer"), and hears "time" for "timer" often enough. A time without morning or evening
 * ("an alarm for seven") is the next time the clock shows it; with a day ("tomorrow at seven", "on weekdays at
 * seven") it is the morning from six to eleven, and the afternoon from one to five.
 *
 * Nothing of the board here: tools/words_test.c runs it on a PC. */
#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "words.h"

#define MOST 48
#define LEN 24

typedef struct {
    char w[MOST][LEN];
    int n;
} words_t;

static void copy(char *out, size_t n, const char *s)
{
    snprintf(out, n, "%s", s);
}

/* the words, lower case: "Set a 5-minute timer." is set, a, 5, minute, timer */
static void words_of(const char *heard, words_t *out)
{
    out->n = 0;
    char cur[LEN];
    int len = 0;
    char before = 0;
    for (const unsigned char *p = (const unsigned char *)heard;; p++) {
        char c = *p < 128 ? (char)tolower(*p) : ' ';
        bool part = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '.' || c == '\'';
        /* "5min" is two words */
        bool split = part && len && before >= '0' && before <= '9' && c >= 'a' && c <= 'z';
        if (!part || split || !*p) {
            cur[len] = 0;
            char *s = cur;
            while (*s == '.' || *s == '\'') s++;
            size_t l = strlen(s);
            while (l && (s[l - 1] == '.' || s[l - 1] == '\'')) s[--l] = 0;
            if (l && out->n < MOST) copy(out->w[out->n++], LEN, s);
            len = 0;
        }
        if (!*p) break;
        if (part && len < LEN - 1) cur[len++] = c;
        before = c;
    }
}

static const char *at(const words_t *w, int i) { return i >= 0 && i < w->n ? w->w[i] : ""; }
static bool is(const words_t *w, int i, const char *word) { return i >= 0 && i < w->n && !strcmp(w->w[i], word); }

/* word is one of a list of words with a space between */
static bool in(const char *word, const char *list)
{
    size_t n = strlen(word);
    if (!n) return false;
    for (const char *p = list; *p;) {
        const char *e = strchr(p, ' ');
        size_t l = e ? (size_t)(e - p) : strlen(p);
        if (l == n && !memcmp(p, word, n)) return true;
        p += l + (e ? 1 : 0);
    }
    return false;
}

static bool any_in(const words_t *w, const char *list)
{
    for (int i = 0; i < w->n; i++) {
        if (in(w->w[i], list)) return true;
    }
    return false;
}

static bool has(const words_t *w, const char *word)
{
    for (int i = 0; i < w->n; i++) {
        if (!strcmp(w->w[i], word)) return true;
    }
    return false;
}

static int ones(const char *word)
{
    static const char *const N[] = {"zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
                                    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"};
    if (!strcmp(word, "a") || !strcmp(word, "an")) return 1;
    for (int i = 0; i < 20; i++) {
        if (!strcmp(word, N[i])) return i;
    }
    return -1;
}

static int tens(const char *word)
{
    static const char *const N[] = {"twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"};
    for (int i = 0; i < 8; i++) {
        if (!strcmp(word, N[i])) return 20 + 10 * i;
    }
    return -1;
}

static bool a_or_an(const char *word) { return !strcmp(word, "a") || !strcmp(word, "an"); }

static bool digits(const char *word)
{
    if (!*word) return false;
    for (const char *p = word; *p; p++) {
        if (*p < '0' || *p > '9') return false;
    }
    return true;
}

/* "5", "1.5" */
static bool number(const char *word, double *out)
{
    bool dot = false, digit = false;
    for (const char *p = word; *p; p++) {
        if (*p == '.' && !dot) dot = true;
        else if (*p >= '0' && *p <= '9') digit = true;
        else return false;
    }
    if (!digit || strlen(word) > 9) return false;
    *out = strtod(word, NULL);
    return true;
}

static int unit(const char *word)
{
    if (in(word, "second seconds sec secs")) return 1;
    if (in(word, "minute minutes min mins")) return 60;
    if (in(word, "hour hours hr hrs")) return 3600;
    return 0;
}

#define STOP "cancel stop clear delete remove dismiss end kill"

/* The number that ends just before word i, and where it starts: 5 from 3 of "for five minutes", 45 from 2 of "forty
 * five", 0.5 of "half an hour", 1.5 of "one and a half hours". */
static bool amount(const words_t *w, int i, double *v, int *from)
{
    int j = i - 1;
    if (j < 0) return false;
    const char *word = w->w[j];
    if (a_or_an(word) && is(w, j - 1, "half")) {
        *v = 0.5;
        *from = j - 1;
        return true;
    }
    if (!strcmp(word, "half")) {
        if (is(w, j - 1, "a") && is(w, j - 2, "and")) {
            if (!amount(w, j - 2, v, from)) {
                *v = 0.5;
                *from = j;
                return true;
            }
            *v += 0.5;
            return true;
        }
        *v = 0.5;
        *from = is(w, j - 1, "a") ? j - 1 : j;
        return true;
    }
    if (!strcmp(word, "of") && is(w, j - 1, "couple")) {
        *v = 2;
        *from = j - 1;
        return true;
    }
    if (!strcmp(word, "couple")) {
        *v = 2;
        *from = j;
        return true;
    }
    if (number(word, v)) {
        *from = j;
        return true;
    }
    int one = ones(word);
    if (one >= 0) {
        int ten = tens(at(w, j - 1));
        if (ten > 0 && one >= 1 && one <= 9 && !a_or_an(word)) {
            *v = ten + one;
            *from = j - 1;
        } else {
            *v = one;
            *from = j;
        }
        return true;
    }
    int ten = tens(word);
    if (ten > 0) {
        *v = ten;
        *from = j;
        return true;
    }
    return false;
}

/* how long the words say ("an hour and a half": 5400), the last word of it, and which words it took */
static int length(const words_t *w, int *last, bool used[MOST])
{
    double total = 0;
    *last = -1;
    memset(used, 0, MOST * sizeof(bool));
    for (int i = 0; i < w->n; i++) {
        int u = unit(w->w[i]), from;
        double v;
        if (!u || !amount(w, i, &v, &from)) continue;
        int to = i;
        if (is(w, i + 1, "and") && is(w, i + 2, "a") && is(w, i + 3, "half")) {   /* "an hour and a half" */
            v += 0.5;
            to = i + 3;
        }
        total += v * u;
        for (int k = from; k <= to; k++) used[k] = true;
        if (to > *last) *last = to;
    }
    return total > 1e8 ? 100000000 : (int)floor(total + 0.5);
}

/* the words from..to as one label, at most four of them, its first letter a capital */
static void label_of(char *out, size_t n, const words_t *w, const int *which, int count)
{
    out[0] = 0;
    for (int i = 0; i < count && i < 4; i++) {
        size_t l = strlen(out);
        snprintf(out + l, n - l, "%s%s", l ? " " : "", w->w[which[i]]);
    }
    if (out[0] >= 'a' && out[0] <= 'z') out[0] = (char)(out[0] - 32);
}

ask_t timer_words(const char *heard, bool ringing, bool running)
{
    static const char *const HUSH = STOP " off quiet enough silence hush okay ok thanks thank shut done";
    /* "cancel the alarm" while none rings is about an alarm that is set, not about the timer that runs */
    static const char *const WHAT_RINGS = "timer timers time countdown it that";
    static const char *const NAMES = "for called named labeled labelled";
    static const char *const FILLER = "set start a an the new my please can could would you me create add make begin put on for of hey jarvis "
                                      "with and to another one up us timer timers";
    ask_t a = {0};
    words_t w;
    words_of(heard, &w);
    bool starts = has(&w, "set") || has(&w, "start");
    if (ringing && !starts) {
        /* while something rings fewer words are needed, and none of them "timer": "stop", "that's enough" */
        if (any_in(&w, "snooze later")) {
            a.kind = TIMER_SNOOZE;
            return a;
        }
        if (any_in(&w, HUSH)) {
            a.kind = TIMER_CANCEL;
            return a;
        }
    }
    if (running && !starts && any_in(&w, STOP) && any_in(&w, WHAT_RINGS)) {
        a.kind = TIMER_CANCEL;
        return a;
    }
    int timer = -1;
    for (int i = 0; i < w.n && timer < 0; i++) {
        if (in(w.w[i], "timer timers")) timer = i;
    }
    /* "set a time for five minutes", "start a countdown of ten minutes" */
    bool meant = timer >= 0 || has(&w, "countdown");
    for (int i = 0; i < w.n && !meant; i++) {
        if (strcmp(w.w[i], "time") || !in(at(&w, i + 1), "for of")) continue;
        for (int k = 0; k < i; k++) meant |= in(w.w[k], "set start");
    }
    if (!meant) return a;
    bool used[MOST];
    int last, seconds = length(&w, &last, used);
    if (seconds <= 0) {
        if (timer >= 0 && any_in(&w, STOP)) a.kind = TIMER_CANCEL;
        else if (timer >= 0 && starts) a.kind = TIMER_HOW_LONG;
        return a;
    }
    if (seconds > 24 * 3600) {
        a.kind = TIMER_HOW_LONG;
        return a;
    }
    /* what it is for: "… for the pasta", or "a pasta timer" */
    int which[MOST], count = 0, named = -1;
    int tries[2] = {last + 1, timer + 1};
    for (int t = 0; t < 2 && named < 0; t++) {
        if (tries[t] > last && tries[t] < w.n && in(w.w[tries[t]], NAMES)) named = tries[t];
    }
    if (named >= 0) {
        int k = named + 1;
        while (k < w.n && in(w.w[k], "the my a")) k++;
        for (; k < w.n; k++) which[count++] = k;
    }
    if (!count && timer > 0) {
        int k = timer - 1, from = timer;
        while (k >= 0 && !used[k] && !in(w.w[k], FILLER) && timer - k <= 3) from = k--;
        for (k = from; k < timer; k++) which[count++] = k;
    }
    int kept = 0;
    for (int i = 0; i < count; i++) {
        if (!in(w.w[which[i]], "timer timers")) which[kept++] = which[i];
    }
    a.kind = TIMER_START;
    a.seconds = seconds;
    label_of(a.label, sizeof a.label, &w, which, kept);
    return a;
}

void timer_said(char *out, size_t n, int seconds)
{
    int h = seconds / 3600, m = seconds % 3600 / 60, s = seconds % 60;
    if (h == 0 && seconds < 120 && s != 0) {
        snprintf(out, n, "%d seconds", seconds);
        return;
    }
    out[0] = 0;
    const int v[3] = {h, m, s};
    static const char *const U[3] = {"hour", "minute", "second"};
    for (int i = 0; i < 3; i++) {
        if (!v[i]) continue;
        size_t l = strlen(out);
        snprintf(out + l, n - l, "%s%d %s%s", l ? " " : "", v[i], U[i], v[i] == 1 ? "" : "s");
    }
}

/* ------------------------------------------------------------------ alarms */

#define EVERY_DAY 0x7f
#define WEEKDAYS 0x3e
#define WEEKENDS 0x41
#define MORNING "morning mornings"
#define EVENING "afternoon afternoons evening evenings tonight night nights"
#define EVERY "every each"

static const char *const DAY[7] = {"sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"};

/* a time as the words gave it; sure: morning or evening is known (else hour is 1 to 12 of either) */
typedef struct {
    int hour, minute, from, to;
    bool sure;
} clock_words_t;

/* "thirty", "forty five", "15", "oh five" from word i: the minutes, and the word after them */
static bool minutes(const words_t *w, int i, int *m, int *next)
{
    if (i < 0 || i >= w->n) return false;
    const char *word = w->w[i];
    if (!strcmp(word, "o'clock") || !strcmp(word, "oclock")) {
        *m = 0;
        *next = i + 1;
        return true;
    }
    if (!strcmp(word, "o") && is(w, i + 1, "clock")) {
        *m = 0;
        *next = i + 2;
        return true;
    }
    if (!strcmp(word, "hundred")) {
        *m = 0;
        *next = is(w, i + 1, "hours") ? i + 2 : i + 1;
        return true;
    }
    if (!strcmp(word, "oh") || !strcmp(word, "o")) {
        const char *after = at(w, i + 1);
        int one = ones(after);
        if (one < 0 && digits(after) && strlen(after) < 4) one = atoi(after);
        if (one < 1 || one > 9) return false;
        *m = one;
        *next = i + 2;
        return true;
    }
    if (strlen(word) == 2 && digits(word)) {
        if (atoi(word) > 59) return false;
        *m = atoi(word);
        *next = i + 1;
        return true;
    }
    int ten = tens(word);
    if (ten > 0 && ten <= 50) {
        const char *after = at(w, i + 1);
        int one = ones(after);
        if (one >= 1 && one <= 9 && !a_or_an(after)) {
            *m = ten + one;
            *next = i + 2;
        } else {
            *m = ten;
            *next = i + 1;
        }
        return true;
    }
    int one = ones(word);
    if (one >= 10 && one <= 19) {
        *m = one;
        *next = i + 1;
        return true;
    }
    return false;
}

/* the hour word i names, 0 to 23, or -1 */
static int hour_of(const words_t *w, int i)
{
    if (i < 0 || i >= w->n) return -1;
    const char *word = w->w[i];
    int one = ones(word);
    if (one >= 1 && one <= 12 && !a_or_an(word)) return one;
    if (strlen(word) <= 2 && digits(word) && atoi(word) <= 23) return atoi(word);
    return -1;
}

/* a number of minutes before "past" or "to": "ten", "twenty five", "5" */
static bool few(const words_t *w, int i, int *m, int *next)
{
    if (i < 0 || i >= w->n) return false;
    const char *word = w->w[i];
    if (!strcmp(word, "quarter")) {
        *m = 15;
        *next = i + 1;
        return true;
    }
    if (!strcmp(word, "half")) {
        *m = 30;
        *next = i + 1;
        return true;
    }
    if (!minutes(w, i, m, next) || *m <= 0) {
        int one = ones(word);
        if (one >= 1 && one <= 9 && !a_or_an(word)) *m = one;
        else if (digits(word) && strlen(word) < 4 && atoi(word) >= 1 && atoi(word) <= 59) *m = atoi(word);
        else return false;
        *next = i + 1;
    }
    if (in(at(w, *next), "minutes minute")) (*next)++;
    return true;
}

static bool clock_of(const words_t *w, const bool taken[MOST], clock_words_t *c)
{
    for (int i = 0; i < w->n; i++) {
        if (taken[i]) continue;
        const char *word = w->w[i];
        if (!strcmp(word, "noon") || !strcmp(word, "midday")) {
            *c = (clock_words_t){12, 0, i, i, true};
            return true;
        }
        if (!strcmp(word, "midnight")) {
            *c = (clock_words_t){0, 0, i, i, true};
            return true;
        }
        /* "half past six", "a quarter to eight", "ten past seven" */
        int n, j;
        if (few(w, i, &n, &j)) {
            int h = hour_of(w, j + 1);
            const char *way = at(w, j);
            bool after = in(way, "past after"), before = in(way, "to till til until before of");
            if (h >= 1 && h <= 12 && (after || before)) {
                if (after) *c = (clock_words_t){h, n, i, j + 1, false};
                else *c = (clock_words_t){h == 1 ? 12 : h - 1, 60 - n, i, j + 1, false};
                return true;
            }
        }
        size_t len = strlen(word);
        const char *dot = strchr(word, '.');
        if (dot && dot != word && dot - word <= 2 && strlen(dot + 1) == 2 && !strchr(dot + 1, '.')) {   /* "6.30" */
            char hh[4] = "";
            memcpy(hh, word, (size_t)(dot - word));
            if (digits(hh) && digits(dot + 1)) {
                int h = atoi(hh), min = atoi(dot + 1);
                if (h <= 23 && min <= 59) {
                    *c = (clock_words_t){h, min, i, i, h == 0 || h > 12};
                    return true;
                }
            }
        }
        if ((len == 3 || len == 4) && digits(word)) {   /* "630", "1945" */
            int v = atoi(word);
            if (v / 100 <= 23 && v % 100 <= 59) {
                *c = (clock_words_t){v / 100, v % 100, i, i, v / 100 == 0 || v / 100 > 12 || word[0] == '0'};
                return true;
            }
            continue;
        }
        int h = hour_of(w, i);
        if (h < 0) continue;
        if (in(at(w, i + 1), "alarm alarms")) continue;   /* "one alarm", "two alarms" */
        int m = 0, next = i + 1;
        if (!minutes(w, i + 1, &m, &next)) {
            m = 0;
            next = i + 1;
        }
        *c = (clock_words_t){h, m, i, next - 1, h == 0 || h > 12};
        return true;
    }
    return false;
}

/* what the alarm is for: "… called school", or "a school alarm" */
static void alarm_label(char *out, size_t n, const words_t *w, int alarm, const bool used[MOST])
{
    static const char *const FILLER = "set start a an the new my please can could would you me create add make put on for of hey jarvis with and "
                                      "to another one up us at in this that alarm alarms cancel stop clear delete remove dismiss off turn switch "
                                      "disable";
    int which[MOST], count = 0, named = -1;
    for (int i = 0; i < w->n && named < 0; i++) {
        if (in(w->w[i], "called named labeled labelled")) named = i;
    }
    if (named >= 0) {
        int k = named + 1;
        while (k < w->n && in(w->w[k], "the my a")) k++;
        for (; k < w->n; k++) {
            if (strcmp(w->w[k], "alarm")) which[count++] = k;
        }
    }
    if (!count && alarm > 0) {
        int k = alarm - 1, from = alarm;
        while (k >= 0 && !used[k] && !in(w->w[k], FILLER) && alarm - k <= 3) from = k--;
        for (k = from; k < alarm; k++) which[count++] = k;
    }
    label_of(out, n, w, which, count);
}

ask_t alarm_words(const char *heard, const struct tm *now)
{
    static const char *const MAKES = "set start create add make new wake put need want";
    static const char *const ASKS = "what which when any list is are do does have show tell";
    /* the house's own alarm (Home Assistant's alarm panel) is not this one */
    static const char *const THE_HOUSE = "arm armed disarm disarmed security burglar smoke fire siren";
    ask_t a = {0};
    words_t w;
    words_of(heard, &w);
    int alarm = -1;
    for (int i = 0; i < w.n && alarm < 0; i++) {
        if (in(w.w[i], "alarm alarms")) alarm = i;
    }
    bool wake = has(&w, "wake") && (has(&w, "me") || has(&w, "us"));
    if (alarm < 0 && !wake) return a;
    if (any_in(&w, THE_HOUSE)) return a;
    bool stops = any_in(&w, STOP);
    const char *first = "";
    for (int i = 0; i < w.n && !first[0]; i++) {
        if (!in(w.w[i], "hey jarvis please ok okay")) first = w.w[i];
    }
    int now_min = now->tm_hour * 60 + now->tm_min;

    /* in so long: "an alarm in twenty minutes", "wake me in an hour" */
    bool used[MOST];
    int last, seconds = length(&w, &last, used);
    if (seconds > 0 && !stops) {
        if (seconds > 24 * 3600) {
            a.kind = ALARM_FOR_WHEN;
            return a;
        }
        int total = now->tm_hour * 3600 + now->tm_min * 60 + now->tm_sec + seconds;
        int min = (total + 59) / 60;   /* the minute it is over in */
        a.kind = ALARM_SET;
        a.in_days = min / 1440;
        a.hour = min % 1440 / 60;
        a.minute = min % 60;
        alarm_label(a.label, sizeof a.label, &w, alarm, used);
        return a;
    }
    memset(used, 0, sizeof used);

    /* the days: "on weekdays", "every monday", "tomorrow" */
    int days = 0, once = -1, named = 0;
    bool tomorrow = false, repeats = false;
    for (int i = 0; i < w.n; i++) {
        const char *word = w.w[i];
        size_t len = strlen(word);
        bool plural = len > 1 && word[len - 1] == 's';
        int day = -1;
        for (int d = 0; d < 7; d++) {
            size_t dl = strlen(DAY[d]);
            if (!strncmp(word, DAY[d], dl) && (len == dl || (len == dl + 1 && plural))) day = d;
        }
        if (day >= 0) {
            used[i] = true;
            named++;
            days |= 1 << day;
            if (plural || in(at(&w, i - 1), EVERY)) repeats = true;
            else once = day;
        } else if (in(word, "weekdays weekday") || (!strcmp(word, "week") && in(at(&w, i + 1), "days day"))) {
            used[i] = true;
            days |= WEEKDAYS;
            repeats = true;
        } else if (in(word, "weekends weekend")) {
            used[i] = true;
            days |= WEEKENDS;
            repeats = true;
        } else if (in(word, "daily everyday") || (in(word, EVERY) && (is(&w, i + 1, "day") || in(at(&w, i + 1), MORNING " " EVENING)))) {
            used[i] = true;
            days = EVERY_DAY;
            repeats = true;
        } else if (!strcmp(word, "tomorrow")) {
            used[i] = true;
            tomorrow = true;
        } else if (in(word, "today day days " EVERY)) {
            used[i] = true;
        }
    }
    if (named > 1) repeats = true;
    if (!repeats) days = 0;

    clock_words_t c;
    bool timed = clock_of(&w, used, &c);
    int morning = -1;   /* 1: the morning, 0: the afternoon or evening, -1: not said */
    if (timed) {
        for (int k = c.from; k <= c.to; k++) used[k] = true;
        const char *after = at(&w, c.to + 1);
        if (in(after, "am a.m")) {
            morning = 1;
            used[c.to + 1] = true;
        } else if (in(after, "pm p.m")) {
            morning = 0;
            used[c.to + 1] = true;
        } else if (in(after, "a p") && is(&w, c.to + 2, "m")) {
            morning = after[0] == 'a';
            used[c.to + 1] = used[c.to + 2] = true;
        }
    }
    for (int i = 0; i < w.n; i++) {
        bool am = in(w.w[i], MORNING), pm = in(w.w[i], EVENING);
        if (!am && !pm) continue;
        used[i] = true;
        if (morning < 0) morning = am;
    }

    if (!timed) {
        if (stops) {
            a.kind = ALARM_CANCEL;
            a.all = has(&w, "all") || has(&w, "every") || has(&w, "alarms");
        } else if (alarm >= 0 && (in(first, ASKS) || any_in(&w, "what which when any list"))) {
            a.kind = ALARM_TELL;
        } else if (any_in(&w, MAKES)) {
            a.kind = ALARM_FOR_WHEN;
        }
        return a;
    }

    int hour = c.hour;
    bool sure = c.sure;
    if (!sure && morning >= 0) {
        hour = morning ? hour % 12 : hour % 12 + 12;
        sure = true;
    }
    if (stops || (has(&w, "off") && (has(&w, "turn") || has(&w, "switch")))) {
        a.kind = ALARM_CANCEL;
        a.has_time = true;
        a.hour = sure ? hour : hour % 12;
        a.minute = c.minute;
        a.sure = sure;
        return a;
    }
    if (alarm >= 0 && in(first, ASKS)) {
        a.kind = ALARM_TELL;
        return a;
    }

    bool told = tomorrow || once >= 0 || repeats;
    if (!sure) {
        if (told) {
            /* a day was said and no half of it: the morning from six, the afternoon before */
            hour = hour == 12 ? 12 : hour < 6 ? hour + 12 : hour;
        } else {
            /* the next time the clock shows it */
            int one = hour % 12 * 60 + c.minute, two = one + 720;
            hour = one > now_min ? one / 60 : two > now_min ? two / 60 : one / 60;
        }
    }
    int at_min = hour * 60 + c.minute;
    a.kind = ALARM_SET;
    a.hour = hour;
    a.minute = c.minute;
    a.days = days;
    if (repeats) {
        a.in_days = -1;
    } else if (tomorrow) {
        a.in_days = 1;
    } else if (once >= 0) {
        int d = 0;
        while ((now->tm_wday + d) % 7 != once || (d == 0 && at_min <= now_min)) d++;
        a.in_days = d;
    } else {
        a.in_days = at_min > now_min ? 0 : 1;
    }
    alarm_label(a.label, sizeof a.label, &w, alarm, used);
    return a;
}

void alarm_time_said(char *out, size_t n, int hour, int minute, bool clock24)
{
    if (clock24) snprintf(out, n, "%d:%02d", hour, minute);
    else snprintf(out, n, "%d:%02d %s", hour % 12 == 0 ? 12 : hour % 12, minute, hour < 12 ? "AM" : "PM");
}

void alarm_days_said(char *out, size_t n, int days, int in_days, int wday_today)
{
    out[0] = 0;
    if (days == EVERY_DAY) {
        copy(out, n, "every day");
    } else if (days == WEEKDAYS) {
        copy(out, n, "on weekdays");
    } else if (days == WEEKENDS) {
        copy(out, n, "on weekends");
    } else if (days) {
        int count = 0, said = 0;
        for (int d = 0; d < 7; d++) count += days >> d & 1;
        copy(out, n, "on ");
        for (int d = 0; d < 7; d++) {
            if (!(days >> d & 1)) continue;
            size_t l = strlen(out);
            snprintf(out + l, n - l, "%s%c%ss", !said ? "" : said == count - 1 ? " and " : ", ", DAY[d][0] - 32, DAY[d] + 1);
            said++;
        }
    } else if (in_days == 0) {
        copy(out, n, "today");
    } else if (in_days == 1) {
        copy(out, n, "tomorrow");
    } else if (in_days > 1) {
        const char *d = DAY[(wday_today + in_days) % 7];
        snprintf(out, n, "on %c%s", d[0] - 32, d + 1);
    }
}
