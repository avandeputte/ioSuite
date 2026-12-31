/* Timers and alarms, and the sound: a tone made here, played on the board's speaker (its codec through the board
 * package). The sound has its own task so a ring never holds up the screen. */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "cJSON.h"
#include "bsp/esp-bsp.h"
#include "esp_codec_dev.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "wall.h"
#include "words.h"

#define RATE 16000
#define RING_MAX_S (10 * 60)   /* a ring nobody stops ends by itself after ten minutes */

wall_timer_t TIMER[TIMERS];

static esp_codec_dev_handle_t spk;
static QueueHandle_t sound_q;   /* int: ms of a beep; 0 stop; -1 ring */
static volatile bool ringing;
static int64_t ring_started;
static int64_t snooze_until;     /* esp_timer ms; 0: none */
static char ring_what[40];
static char ring_label[24];     /* of the timer that rings */
static bool ring_timer_now;     /* what rings is a timer */
static volatile bool held;      /* what rings keeps quiet: the display listens */
static int64_t held_at;
static long ring_id;            /* the family's timer that rings now; 0: an alarm, or a timer of this display alone */
static bool ring_follows;       /* and it is silent here once it is dismissed on another screen (not after a snooze) */
static long snooze_id;          /* the family's timer that rings again after the snooze */
static int last_minute = -1;    /* the minute the alarms were last looked at */

static int64_t now_ms(void) { return esp_timer_get_time() / 1000; }

/* ------------------------------------------------------------------ sound */

static int16_t *tone;            /* 100 ms of an 880 Hz tone, stereo, faded in and out */
static const int TONE_N = RATE / 10;

static void make_tone(void)
{
    tone = heap_caps_malloc(TONE_N * 2 * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    if (!tone) return;
    for (int i = 0; i < TONE_N; i++) {
        float env = 1.0f;
        int fade = RATE / 200;
        if (i < fade) env = (float)i / fade;
        if (i > TONE_N - fade) env = (float)(TONE_N - i) / fade;
        int16_t v = (int16_t)(sinf(2 * (float)M_PI * 880 * i / RATE) * 12000 * env);
        tone[2 * i] = tone[2 * i + 1] = v;
    }
}

static void play(int ms)
{
    if (!spk || !tone) return;
    for (int done = 0; done < ms; done += 100) {
        esp_codec_dev_write(spk, tone, TONE_N * 2 * sizeof(int16_t));
    }
}

static void quiet(int ms)
{
    static int16_t zero[RATE / 50 * 2];  /* 20 ms */
    if (!spk) {
        vTaskDelay(pdMS_TO_TICKS(ms));
        return;
    }
    for (int done = 0; done < ms; done += 20) esp_codec_dev_write(spk, zero, sizeof zero);
}

static void sound_task(void *arg)
{
    for (;;) {
        int what;
        if (xQueueReceive(sound_q, &what, portMAX_DELAY) != pdTRUE) continue;
        if (what > 0) {
            play(what < 100 ? 100 : what);
            continue;
        }
        while (what == -1 && ringing) {
            /* beep beep beep, a breath, and again; the breath is long enough for "Jarvis" to be heard in it */
            for (int i = 0; i < 3 && ringing && !held; i++) {
                play(200);
                quiet(120);
            }
            for (int i = 0; i < 6 && ringing && !held; i++) quiet(200);
            while (ringing && held) quiet(100);
            int next;
            if (xQueueReceive(sound_q, &next, 0) == pdTRUE && next == 0) break;
        }
    }
}

void sound_set_volume(int pct)
{
    if (spk) esp_codec_dev_set_out_vol(spk, pct < 0 ? 0 : pct > 100 ? 100 : pct);
}

void sound_pcm(const int16_t *mono, size_t n, int rate)
{
    if (!spk || !mono || rate <= 0) return;
    /* the speaker runs at RATE in stereo: each sample twice, and sound of another rate by the nearest sample */
    static int16_t out[320 * 2];
    size_t total = (size_t)((uint64_t)n * RATE / rate);
    for (size_t at = 0; at < total && !ringing;) {
        size_t k = total - at > 320 ? 320 : total - at;
        for (size_t i = 0; i < k; i++) {
            size_t src = (size_t)((uint64_t)(at + i) * rate / RATE);
            out[2 * i] = out[2 * i + 1] = mono[src < n ? src : n - 1];
        }
        esp_codec_dev_write(spk, out, (int)(k * 2 * sizeof(int16_t)));
        at += k;
    }
}

void sound_beep(int ms)
{
    if (!sound_q || ringing) return;
    xQueueSend(sound_q, &ms, 0);
}

/* ------------------------------------------------------------------ ringing */

/* timer: what rings is a timer (a minute more instead of snoozing); the ringing screen asks as it is made */
static void ring(const char *what, bool timer)
{
    strlcpy(ring_what, what && what[0] ? what : "Alarm", sizeof ring_what);
    ringing = true;
    held = false;
    ring_timer_now = timer;
    ring_id = 0;
    ring_follows = false;
    ring_started = now_ms();
    snooze_until = 0;
    int r = -1;
    if (sound_q) xQueueSend(sound_q, &r, 0);
    ui_ringing(true, ring_what);   /* alarm_tick runs holding the UI lock */
}

static void unring(void)
{
    ringing = false;
    held = false;
    int z = 0;
    if (sound_q) xQueueSend(sound_q, &z, 0);
    ui_ringing(false, NULL);
}

bool alarm_ringing(void) { return ringing; }
bool alarm_ring_timer(void) { return ringing && ring_timer_now; }
bool alarm_held(void) { return ringing && held; }

void alarm_hold(bool on)
{
    held = on && ringing;
    held_at = now_ms();
}

static void timer_send(int kind, long id, int seconds, const char *label, int64_t put_ms);
enum { T_NEW, T_GONE, T_MORE };

/* the buttons on the ringing screen (LVGL callbacks: the lock is held). A timer stopped is dismissed on every screen. */
void alarm_stop(void)
{
    snooze_until = 0;
    if (ringing && ring_id) timer_send(T_GONE, ring_id, 0, NULL, 0);
    ring_id = 0;
    unring();
}

void alarm_snooze(void)
{
    char what[32];
    strlcpy(what, ring_what, sizeof what);
    snooze_id = ring_id;
    unring();
    snooze_until = now_ms() + (int64_t)(S.snooze_min ? S.snooze_min : 9) * 60000;
    strlcpy(ring_what, what, sizeof ring_what);
}

/* ------------------------------------------------------------------ timers */

/* The family's timers that rang here, or had ended before this display looked: none rings twice. */
static long rung[12];
static int nrung;
static bool synced;        /* the start page's timers were read once since the start */
static bool sync_asked;    /* a look at them waits its turn on the taps' task */
static int64_t sync_at;

static bool was_rung(long id)
{
    for (int i = 0; i < nrung; i++) {
        if (rung[i] == id) return true;
    }
    return false;
}

static void set_rung(long id, bool on)
{
    for (int i = 0; i < nrung; i++) {
        if (rung[i] != id) continue;
        if (on) return;
        rung[i] = rung[--nrung];
        return;
    }
    if (!on) return;
    if (nrung == (int)(sizeof rung / sizeof rung[0])) memmove(rung, rung + 1, sizeof rung[0] * --nrung);
    rung[nrung++] = id;
}

static void ring_timer(const char *label, long id)
{
    char what[40];
    if (label && label[0]) snprintf(what, sizeof what, "%s timer", label);
    else strlcpy(what, "Timer done", sizeof what);
    strlcpy(ring_label, label ? label : "", sizeof ring_label);
    ring(what, true);
    ring_id = id;
    ring_follows = id != 0;
}

/* on the ringing screen, or by voice ("snooze"): the timer that rings gets a minute more, on every screen */
void alarm_more(void)
{
    if (!ringing || !ring_timer_now) return;
    long id = ring_id;
    char label[sizeof ring_label];
    strlcpy(label, ring_label, sizeof label);
    ring_id = 0;
    unring();
    if (id) {
        set_rung(id, false);
        timer_send(T_MORE, id, 60, NULL, 0);   /* it starts again from now there, and is back here with the next look */
        sync_at = 0;
    } else {
        timer_add(60, label);
    }
}

/* On the taps' task: the family's timers as the start page has them now. The start page's clock comes with them, so
 * a display whose clock is off counts down to the same second. */
static void timers_sync(void *arg)
{
    api_resp_t r = api_request("GET", "/api/timers", NULL, 16 * 1024, NULL);
    cJSON *j = r.status == 200 ? cJSON_Parse(r.body) : NULL;
    api_free(&r);
    ui_lock();
    sync_asked = false;
    sync_at = now_ms();
    const cJSON *now = cJSON_GetObjectItemCaseSensitive(j, "now"), *items = cJSON_GetObjectItemCaseSensitive(j, "items"), *x;
    if (!cJSON_IsNumber(now) || !cJSON_IsArray(items)) {
        ui_unlock();
        if (j) cJSON_Delete(j);
        return;
    }
    int64_t ms = now_ms(), off = ms - (int64_t)(now->valuedouble * 1000);
    bool rings_still = false;
    /* the ones that run here: as they are there now, or gone (stopped elsewhere, or ended) */
    for (int i = 0; i < TIMERS; i++) {
        wall_timer_t *t = &TIMER[i];
        if (!t->on || !t->id) continue;
        bool there = false;
        cJSON_ArrayForEach(x, items) {
            const cJSON *id = cJSON_GetObjectItemCaseSensitive(x, "id"), *ends = cJSON_GetObjectItemCaseSensitive(x, "endsAt");
            if (!cJSON_IsNumber(id) || (long)id->valuedouble != t->id || !cJSON_IsNumber(ends)) continue;
            there = true;
            if (ms - t->put_ms > 5000) t->ends_ms = (int64_t)(ends->valuedouble * 1000) + off;   /* not what was just set here */
        }
        if (!there && ms - t->put_ms > 5000) t->on = false;
    }
    cJSON_ArrayForEach(x, items) {
        const cJSON *idj = cJSON_GetObjectItemCaseSensitive(x, "id"), *ends = cJSON_GetObjectItemCaseSensitive(x, "endsAt");
        const cJSON *label = cJSON_GetObjectItemCaseSensitive(x, "label"), *by = cJSON_GetObjectItemCaseSensitive(x, "by");
        const cJSON *secs = cJSON_GetObjectItemCaseSensitive(x, "seconds");
        if (!cJSON_IsNumber(idj) || !cJSON_IsNumber(ends)) continue;
        long id = (long)idj->valuedouble;
        int64_t at = (int64_t)(ends->valuedouble * 1000) + off;
        /* the start page calls one without a name "Timer" */
        const char *name = cJSON_IsString(label) && strcmp(label->valuestring, "Timer") ? label->valuestring : "";
        bool ended = at <= ms;
        if (ringing && id == ring_id && at <= ms + 1500) rings_still = ended = true;   /* the one that rings: the two clocks are that close */
        if (ended) {   /* it rings here once, unless that was before this display looked */
            if (was_rung(id)) continue;
            if (ringing) continue;   /* one at a time: at a later look, when what rings now is stopped */
            set_rung(id, true);
            if (synced || at > ms - 90000) {
                ring_timer(name, id);
                rings_still = true;
            }
            continue;
        }
        set_rung(id, false);   /* one that got more time rings again when it ends */
        int slot = -1;
        for (int i = 0; i < TIMERS; i++) {
            if (TIMER[i].on && TIMER[i].id == id) slot = i;
        }
        for (int i = 0; i < TIMERS && slot < 0; i++) {
            if (!TIMER[i].on) {
                slot = i;
                TIMER[i] = (wall_timer_t){.on = true, .id = id, .ends_ms = at};
            }
        }
        if (slot < 0) continue;   /* more run than the wall has room for: it still rings */
        wall_timer_t *t = &TIMER[slot];
        t->total_s = cJSON_IsNumber(secs) ? (int)secs->valuedouble : 0;
        strlcpy(t->label, name, sizeof t->label);
        strlcpy(t->by, cJSON_IsString(by) ? by->valuestring : "", sizeof t->by);
    }
    synced = true;
    /* silenced on another screen: silent here too */
    if (ringing && ring_follows && !rings_still) {
        ring_id = 0;
        unring();
    }
    ui_unlock();
    cJSON_Delete(j);
}

typedef struct {
    int kind;
    long id;
    int seconds;
    char label[24];
    int64_t put_ms;
} timer_job_t;

/* on the taps' task: a timer started, stopped or lengthened here, told to the start page for every screen */
static void timer_job(void *arg)
{
    timer_job_t *j = arg;
    char path[48], body[96] = "";
    if (j->kind == T_NEW) {
        cJSON *b = cJSON_CreateObject();
        cJSON_AddNumberToObject(b, "seconds", j->seconds);
        if (j->label[0]) cJSON_AddStringToObject(b, "label", j->label);
        cJSON_PrintPreallocated(b, body, sizeof body, false);
        cJSON_Delete(b);
        api_resp_t r = api_request("POST", "/api/timers", body, 4096, NULL);
        cJSON *a = r.status == 200 ? cJSON_Parse(r.body) : NULL;
        const cJSON *id = cJSON_GetObjectItemCaseSensitive(a, "id");
        long got = cJSON_IsNumber(id) ? (long)id->valuedouble : 0;
        api_free(&r);
        if (a) cJSON_Delete(a);
        bool here = false;
        int more = 0;
        ui_lock();
        for (int i = 0; i < TIMERS && got; i++) {
            wall_timer_t *t = &TIMER[i];
            if (!t->on || t->id || t->made_ms != j->put_ms) continue;
            t->id = got;
            more = t->more_s;
            t->more_s = 0;
            here = true;
        }
        ui_unlock();
        /* what was done to it here before the start page had named it: stopped (or it rang), or given more time */
        if (got && !here) {
            snprintf(path, sizeof path, "/api/timers/%ld", got);
            r = api_request("DELETE", path, NULL, 4096, NULL);
            api_free(&r);
        } else if (more) {
            snprintf(path, sizeof path, "/api/timers/%ld/more", got);
            snprintf(body, sizeof body, "{\"seconds\":%d}", more);
            r = api_request("POST", path, body, 4096, NULL);
            api_free(&r);
        }
    } else if (j->kind == T_GONE) {
        snprintf(path, sizeof path, "/api/timers/%ld", j->id);
        api_resp_t r = api_request("DELETE", path, NULL, 4096, NULL);
        api_free(&r);
    } else {
        snprintf(path, sizeof path, "/api/timers/%ld/more", j->id);
        snprintf(body, sizeof body, "{\"seconds\":%d}", j->seconds);
        api_resp_t r = api_request("POST", path, body, 4096, NULL);
        api_free(&r);
    }
    free(j);
}

static void timer_send(int kind, long id, int seconds, const char *label, int64_t put_ms)
{
    if (!S.token[0]) return;
    timer_job_t *j = calloc(1, sizeof *j);
    if (!j) return;
    *j = (timer_job_t){.kind = kind, .id = id, .seconds = seconds, .put_ms = put_ms};
    strlcpy(j->label, label ? label : "", sizeof j->label);
    if (!feed_run(timer_job, j)) free(j);
}

int timer_add(int seconds, const char *label)
{
    for (int i = 0; i < TIMERS; i++) {
        if (TIMER[i].on) continue;
        TIMER[i] = (wall_timer_t){.on = true, .total_s = seconds, .put_ms = now_ms()};
        TIMER[i].made_ms = TIMER[i].put_ms;
        TIMER[i].ends_ms = TIMER[i].put_ms + (int64_t)seconds * 1000;
        strlcpy(TIMER[i].label, label ? label : "", sizeof TIMER[i].label);
        timer_send(T_NEW, 0, seconds, TIMER[i].label, TIMER[i].put_ms);
        return i;
    }
    return -1;
}

void timer_cancel(int i)
{
    if (i < 0 || i >= TIMERS || !TIMER[i].on) return;
    TIMER[i].on = false;
    if (TIMER[i].id) timer_send(T_GONE, TIMER[i].id, 0, NULL, 0);
}

void timer_more(int i, int seconds)
{
    if (i < 0 || i >= TIMERS || !TIMER[i].on) return;
    TIMER[i].ends_ms += (int64_t)seconds * 1000;
    TIMER[i].total_s += seconds;
    TIMER[i].put_ms = now_ms();
    if (TIMER[i].id) timer_send(T_MORE, TIMER[i].id, seconds, NULL, 0);
    else TIMER[i].more_s += seconds;   /* the start page has not named it yet: told when it has (timer_job) */
}

bool timer_any(void)
{
    for (int i = 0; i < TIMERS; i++) {
        if (TIMER[i].on) return true;
    }
    return false;
}

bool timer_cancel_first(void)
{
    int first = -1;
    for (int i = 0; i < TIMERS; i++) {
        if (TIMER[i].on && (first < 0 || TIMER[i].ends_ms < TIMER[first].ends_ms)) first = i;
    }
    timer_cancel(first);
    return first >= 0;
}

/* ------------------------------------------------------------------ alarms */

static bool alarm_on_day(const wall_alarm_t *a, int wday)
{
    return a->days == 0 || (a->days & (1 << wday));
}

time_t alarm_next_of(int i)
{
    if (i < 0 || i >= ALARMS || !S.alarms[i].on || !clock_is_set()) return 0;
    const wall_alarm_t *a = &S.alarms[i];
    time_t now = time(NULL);
    struct tm t;
    localtime_r(&now, &t);
    for (int d = 0; d < 8; d++) {
        struct tm c = t;
        c.tm_mday += d;
        c.tm_hour = a->hour;
        c.tm_min = a->minute;
        c.tm_sec = 0;
        c.tm_isdst = -1;
        time_t at = mktime(&c);
        if (at <= now) continue;
        struct tm w;
        localtime_r(&at, &w);
        if (!alarm_on_day(a, w.tm_wday)) continue;
        if (a->days == 0 && ALARM_DAY[i] && (uint32_t)at < ALARM_DAY[i]) continue;   /* once, on a later day */
        return at;
    }
    return 0;
}

time_t alarm_snoozed(void)
{
    if (!snooze_until || !clock_is_set()) return 0;
    return time(NULL) + (time_t)((snooze_until - now_ms()) / 1000);
}

time_t alarm_next(void)
{
    time_t best = alarm_snoozed();
    for (int i = 0; i < ALARMS; i++) {
        time_t at = alarm_next_of(i);
        if (at && (!best || at < best)) best = at;
    }
    return best;
}

int alarm_add(int hour, int minute, int days, int in_days, const char *label)
{
    int place = -1;
    /* the same alarm, switched off: on again; else a place whose alarm rang once and is through */
    for (int i = 0; i < ALARMS && place < 0; i++) {
        if (!S.alarms[i].on && S.alarms[i].hour == hour && S.alarms[i].minute == minute && S.alarms[i].days == days) place = i;
    }
    for (int i = 0; i < ALARMS && place < 0; i++) {
        if (!S.alarms[i].on && S.alarms[i].days == 0) place = i;
    }
    if (place < 0) return -1;
    wall_alarm_t *a = &S.alarms[place];
    *a = (wall_alarm_t){.hour = (uint8_t)hour, .minute = (uint8_t)minute, .days = (uint8_t)days, .on = true};
    strlcpy(a->label, label ? label : "", sizeof a->label);
    uint32_t day = 0;
    if (days == 0 && in_days > 0 && clock_is_set()) {
        time_t now = time(NULL);
        struct tm t;
        localtime_r(&now, &t);
        t.tm_mday += in_days;
        t.tm_hour = t.tm_min = t.tm_sec = 0;
        t.tm_isdst = -1;
        day = (uint32_t)mktime(&t);
    }
    ALARM_DAY[place] = day;
    settings_save();
    settings_save_days();
    return place;
}

/* ------------------------------------------------------------------ by voice */

/* "7:00 AM on weekdays", "6:45 AM tomorrow": an alarm as it is said back */
static void alarm_told(char *out, size_t n, int i, const struct tm *now)
{
    const wall_alarm_t *a = &S.alarms[i];
    char at[16], on[64];
    int in_days = -1;
    if (!a->days) {
        in_days = a->hour * 60 + a->minute > now->tm_hour * 60 + now->tm_min ? 0 : 1;
        if (ALARM_DAY[i]) {
            struct tm t = *now;
            t.tm_hour = t.tm_min = t.tm_sec = 0;
            t.tm_isdst = -1;
            long ahead = (long)ALARM_DAY[i] - (long)mktime(&t);
            if (ahead > 0) in_days = (int)((ahead + 43200) / 86400);
        }
    }
    alarm_time_said(at, sizeof at, a->hour, a->minute, S.clock24);
    alarm_days_said(on, sizeof on, a->days, in_days, now->tm_wday);
    snprintf(out, n, "%s%s%s", at, on[0] ? " " : "", on);
}

static void lower(char *s)
{
    for (; *s; s++) {
        if (*s >= 'A' && *s <= 'Z') *s = (char)(*s + 32);
    }
}

static void add(char *out, size_t n, const char *s)
{
    strlcat(out, s, n);
}

bool alarm_by_voice(const char *heard, char *said, size_t n)
{
    said[0] = 0;
    char label[sizeof ((ask_t *)0)->label], t[96];
    ask_t a = timer_words(heard, ringing, timer_any());
    strlcpy(label, a.label, sizeof label);
    lower(label);
    switch (a.kind) {
    case TIMER_START:
        if (timer_add(a.seconds, a.label) < 0) {
            strlcpy(said, "Four timers run already. Stop one first", n);
        } else {
            timer_said(t, sizeof t, a.seconds);
            snprintf(said, n, "A timer of %s%s%s", t, label[0] ? " for " : "", label);
        }
        return true;
    case TIMER_CANCEL:
        if (ringing) {
            alarm_stop();
            strlcpy(said, "Stopped", n);
        } else {
            strlcpy(said, timer_cancel_first() ? "The timer is cancelled" : "No timer is running", n);
        }
        return true;
    case TIMER_SNOOZE:
        if (alarm_ring_timer()) {
            alarm_more();
            strlcpy(said, "One more minute", n);
        } else {
            alarm_snooze();
            snprintf(said, n, "Again in %d minutes", S.snooze_min ? S.snooze_min : 9);
        }
        return true;
    case TIMER_HOW_LONG:
        strlcpy(said, "For how long? Say it in one go: “a timer for ten minutes”", n);
        return true;
    default:
        break;
    }
    /* this display's own alarms: Home Assistant has none of them */
    time_t now = time(NULL);
    struct tm tm;
    localtime_r(&now, &tm);
    a = alarm_words(heard, &tm);
    strlcpy(label, a.label, sizeof label);
    lower(label);
    switch (a.kind) {
    case ALARM_SET: {
        if (!clock_is_set()) {
            strlcpy(said, "The clock is not set yet: no alarm before it is", n);
            return true;
        }
        int i = alarm_add(a.hour, a.minute, a.days, a.in_days, a.label);
        if (i < 0) {
            snprintf(said, n, "This display keeps %d alarms and none is free. Cancel one first", ALARMS);
        } else {
            alarm_told(t, sizeof t, i, &tm);
            snprintf(said, n, "An alarm for %s%s%s", t, label[0] ? ", " : "", label);
        }
        return true;
    }
    case ALARM_CANCEL: {
        int on = 0, which = 0, last = -1;
        bool goes[ALARMS] = {false};
        for (int i = 0; i < ALARMS; i++) {
            const wall_alarm_t *x = &S.alarms[i];
            if (!x->on) continue;
            on++;
            goes[i] = !a.has_time || (x->minute == a.minute && (a.sure ? x->hour == a.hour : x->hour % 12 == a.hour));
            if (goes[i]) {
                which++;
                last = i;
            }
        }
        if (!on) {
            strlcpy(said, "No alarm is set", n);
        } else if (!which || (which > 1 && !a.all)) {
            strlcpy(said, which ? "Which one? Say its time: " : "There is no alarm at that time. Set: ", n);
            bool first = true;
            for (int i = 0; i < ALARMS; i++) {
                if (!S.alarms[i].on || (which && !goes[i])) continue;
                alarm_told(t, sizeof t, i, &tm);
                if (!first) add(said, n, ", ");
                add(said, n, t);
                first = false;
            }
        } else {
            for (int i = 0; i < ALARMS; i++) {
                if (!goes[i]) continue;
                S.alarms[i].on = false;
                ALARM_DAY[i] = 0;
            }
            settings_save();
            settings_save_days();
            if (which == 1) {
                alarm_time_said(t, sizeof t, S.alarms[last].hour, S.alarms[last].minute, S.clock24);
                snprintf(said, n, "The %s alarm is cancelled", t);
            } else {
                strlcpy(said, "All alarms are cancelled", n);
            }
        }
        return true;
    }
    case ALARM_TELL: {
        bool first = true;
        for (int i = 0; i < ALARMS; i++) {
            if (!S.alarms[i].on) continue;
            alarm_told(t, sizeof t, i, &tm);
            add(said, n, first ? "Alarms: " : ", ");
            add(said, n, t);
            first = false;
        }
        if (first) strlcpy(said, "No alarm is set", n);
        return true;
    }
    case ALARM_FOR_WHEN:
        strlcpy(said, "For what time? Say it in one go: “an alarm for seven a.m.”", n);
        return true;
    default:
        return false;
    }
}

/* every second, holding the UI lock */
void alarm_tick(void)
{
    int64_t ms = now_ms();
    for (int i = 0; i < TIMERS; i++) {
        if (TIMER[i].on && ms >= TIMER[i].ends_ms) {
            if (ringing) continue;   /* one at a time: it rings when what rings now is stopped */
            TIMER[i].on = false;
            if (TIMER[i].id) set_rung(TIMER[i].id, true);
            ring_timer(TIMER[i].label, TIMER[i].id);
        }
    }
    /* the family's timers: every few seconds while one of them runs or rings, now and then otherwise */
    bool theirs = ringing && ring_follows;
    for (int i = 0; i < TIMERS; i++) theirs |= TIMER[i].on && TIMER[i].id;
    if (S.token[0] && net_state() == NET_UP && !sync_asked && ms - sync_at >= (theirs ? 3000 : 10000)) {
        sync_asked = feed_run(timers_sync, NULL);
    }
    if (ringing && ms - ring_started > RING_MAX_S * 1000LL) unring();
    if (held && ms - held_at > 45000) held = false;   /* whatever listened did not say it was through */
    if (snooze_until && ms >= snooze_until && !ringing) {
        char what[32];
        strlcpy(what, ring_what, sizeof what);
        ring(what, false);
        ring_id = snooze_id;   /* Stop then dismisses it on every screen */
        snooze_id = 0;
    }
    if (!clock_is_set()) return;
    time_t now = time(NULL);
    struct tm t;
    localtime_r(&now, &t);
    int minute = t.tm_yday * 1440 + t.tm_hour * 60 + t.tm_min;
    if (minute == last_minute) return;
    bool first = last_minute < 0;
    last_minute = minute;
    if (first && t.tm_sec > 5) return;   /* just started, a minute half gone: not rung late */
    for (int i = 0; i < ALARMS; i++) {
        wall_alarm_t *a = &S.alarms[i];
        if (!a->on || a->hour != t.tm_hour || a->minute != t.tm_min || !alarm_on_day(a, t.tm_wday)) continue;
        if (a->days == 0 && ALARM_DAY[i] && (uint32_t)now < ALARM_DAY[i]) continue;   /* once, on a later day */
        if (a->days == 0) {
            a->on = false;   /* once: done */
            settings_save();
            if (ALARM_DAY[i]) {
                ALARM_DAY[i] = 0;
                settings_save_days();
            }
        }
        ring(a->label[0] ? a->label : "Alarm", false);
        break;
    }
}

void alarm_start(void)
{
    make_tone();
    spk = bsp_audio_codec_speaker_init();   /* I2S, the codec and the amplifier */
    if (spk) {
        esp_codec_dev_sample_info_t fs = {
            .sample_rate = RATE,
            .channel = 2,
            .bits_per_sample = 16,
        };
        if (esp_codec_dev_open(spk, &fs) != ESP_CODEC_DEV_OK) {
            ESP_LOGW(TAG_WALL, "speaker did not open");
            spk = NULL;
        } else {
            sound_set_volume(S.volume);
        }
    } else {
        ESP_LOGW(TAG_WALL, "no speaker");
    }
    sound_q = xQueueCreate(8, sizeof(int));
    xTaskCreate(sound_task, "sound", 4096, NULL, 4, NULL);
}
