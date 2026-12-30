/* "Jarvis": the board's microphone, the wake word, and a question for Home Assistant.
 *
 * The wake word is heard here, on the device (Espressif's WakeNet, the model "Jarvis", which "hey Jarvis" holds):
 * nothing of the room leaves the device until it is said. Then the question is recorded until a pause and sent to the
 * start page (POST /api/ha/assist/audio, 16 kHz 16-bit mono), which runs it through Home Assistant's assistant and
 * answers with the words heard, the words said, and the address of the answer as sound (a WAV file), played on the
 * speaker. When Home Assistant asks something back, the device listens again.
 *
 * The model's file is carried inside the app (the build packs it and embeds it, ../main/CMakeLists.txt): esp-sr
 * would read it from a flash partition of its own, and a new partition cannot come with an update over the air.
 *
 * Built for the boards whose microphone is known to this code (WALL_VOICE): elsewhere the calls do nothing.
 * Listening is off until it is switched on in Settings. */
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/idf_additions.h"
#include "freertos/task.h"
#include "wall.h"

#if WALL_VOICE

#include "bsp/esp-bsp.h"
#include "cJSON.h"
#include "esp_codec_dev.h"
#include "esp_wn_iface.h"
#include "esp_wn_models.h"
#include "model_path.h"

#define RATE 16000
#define MIC_CH 2                 /* the board's two microphones, read as left and right */
#define MIC_GAIN_DB 30.0f
#define QUESTION_MAX_S 10
#define QUIET_MS 900             /* this long without a word after some: the question is over */
#define NOTHING_MS 6000          /* no word at all for this long: nobody is asking */
#define TURNS 3                  /* a question, and Home Assistant asking back twice at most */

extern const uint8_t models_start[] asm("_binary_srmodels_bin_start");
extern const uint8_t models_end[] asm("_binary_srmodels_bin_end");

static esp_codec_dev_handle_t mic;
static const esp_wn_iface_t *wn;
static model_iface_data_t *wn_model;
static int chunk;                /* samples the wake word takes at a time */
static int16_t *raw, *mono;      /* a chunk as read (both microphones) and as one */
static int16_t *question;        /* what is recorded after the wake word */
static volatile bool ask_now, ready;
static volatile int level, heard;   /* the microphone now (percent of full), times the wake word was heard */
static char state[64] = "Off";
static int ambient = 100;        /* the room when nobody speaks, as read_chunk says loud: kept while listening */

static void say(const char *text, int ms)
{
    ui_lock();
    ui_wake();
    ui_toast_ms(text, ms);
    ui_unlock();
}

/* a chunk from both microphones as one: their mean. Returns how loud it is (root mean square, of 32768) */
static int read_chunk(int n)
{
    if (esp_codec_dev_read(mic, raw, n * MIC_CH * (int)sizeof(int16_t)) != ESP_CODEC_DEV_OK) {
        vTaskDelay(pdMS_TO_TICKS(20));
        memset(mono, 0, n * sizeof(int16_t));
        return 0;
    }
    uint64_t sum = 0;
    for (int i = 0; i < n; i++) {
        int v = (raw[MIC_CH * i] + raw[MIC_CH * i + 1]) / 2;
        mono[i] = (int16_t)v;
        sum += (uint64_t)(v * v);
    }
    int rms = (int)sqrtf((float)(sum / (uint64_t)n));
    level = rms * 100 / 32768;
    return rms;
}

/* how much of the short memory inside each step of the start takes: said in the log */
static void inside(const char *after)
{
    ESP_LOGI(TAG_WALL, "voice: %s, %u K free inside (%u in one piece)", after,
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
             (unsigned)(heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL) / 1024));
}

static bool open_all(void)
{
    if (ready) return true;
    inside("before the microphone");
    /* a start that stops the display is not tried again by itself (settings.c reads the 2 back as off) */
    uint8_t was = VOICE_ON;
    if (was) {
        VOICE_ON = 2;
        settings_save_voice();
    }
    strlcpy(state, "Starting the microphone", sizeof state);
    mic = bsp_audio_codec_microphone_init();
    esp_codec_dev_sample_info_t fs = {.sample_rate = RATE, .channel = MIC_CH, .bits_per_sample = 16};
    if (!mic || esp_codec_dev_open(mic, &fs) != ESP_CODEC_DEV_OK) {
        strlcpy(state, "The microphone did not start", sizeof state);
        ESP_LOGW(TAG_WALL, "voice: no microphone");
        mic = NULL;
        goto out;
    }
    esp_codec_dev_set_in_gain(mic, MIC_GAIN_DB);
    inside("microphone open");

    /* the models, moved to memory that starts on a 16-byte line (the embedded file need not) */
    size_t size = (size_t)(models_end - models_start);
    void *copy = heap_caps_aligned_alloc(16, size, MALLOC_CAP_SPIRAM);
    if (!copy) {
        strlcpy(state, "Out of memory for the wake word", sizeof state);
        goto out;
    }
    memcpy(copy, models_start, size);
    srmodel_list_t *models = srmodel_load(copy);
    inside("models read");
    char *name = models ? esp_srmodel_filter(models, ESP_WN_PREFIX, NULL) : NULL;
    wn = name ? esp_wn_handle_from_name(name) : NULL;
    wn_model = wn ? wn->create(name, DET_MODE_95) : NULL;
    if (!wn_model) {
        strlcpy(state, "The wake word did not load", sizeof state);
        ESP_LOGW(TAG_WALL, "voice: no wake word model (%s)", name ? name : "none in the app");
        goto out;
    }
    inside("wake word made");
    chunk = wn->get_samp_chunksize(wn_model);
    raw = heap_caps_malloc(chunk * MIC_CH * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    mono = heap_caps_malloc(chunk * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    question = heap_caps_malloc((size_t)RATE * QUESTION_MAX_S * sizeof(int16_t), MALLOC_CAP_SPIRAM);
    if (!raw || !mono || !question) {
        strlcpy(state, "Out of memory for the microphone", sizeof state);
        goto out;
    }
    for (int i = 0; i < RATE / chunk; i++) read_chunk(chunk);   /* a second of it: it runs */
    ready = true;
    ESP_LOGI(TAG_WALL, "voice: listening for %s, %d samples at a time", name, chunk);
out:
    if (was) {
        VOICE_ON = ready ? 1 : 0;
        settings_save_voice();
    }
    return ready;
}

/* the question, until a pause: how many samples of it are in `question` (0: nothing was said) */
static size_t record(void)
{
    const size_t max = (size_t)RATE * QUESTION_MAX_S;
    size_t n = 0;
    /* the room's noise is known from before the wake word: measured here, the beep and a quick first word were
       taken for it, and nothing after them was loud enough to be a voice */
    const int loud = ambient * 5 / 2 + 60;
    int spoke = 0, quiet = 0, total = 0, peak = 0;
    const int ms = chunk * 1000 / RATE;
    /* the beep that says "listening" is still in the air: let it pass */
    for (int t = 0; t < 250; t += ms) read_chunk(chunk);
    while (n + chunk <= max) {
        int rms = read_chunk(chunk);
        memcpy(question + n, mono, chunk * sizeof(int16_t));
        n += chunk;
        total += ms;
        if (rms > peak) peak = rms;
        if (rms > loud) {
            spoke += ms;
            quiet = 0;
        } else {
            quiet += ms;
        }
        if (spoke > 150 && quiet > QUIET_MS) break;
        if (!spoke && total > NOTHING_MS) break;
        if (alarm_ringing() && !alarm_held()) return 0;   /* a ring begins: the question is dropped */
    }
    ESP_LOGI(TAG_WALL, "voice: a question of %d ms, %d of it a voice; the room %d, a voice above %d, loudest %d", total, spoke, ambient, loud, peak);
    return spoke > 150 ? n : 0;
}

/* a WAV file's sound: where it starts, how many samples, its rate; false when it is not 16-bit PCM */
static bool wav_sound(const uint8_t *d, size_t len, const int16_t **pcm, size_t *n, int *rate, int *channels)
{
    if (len < 44 || memcmp(d, "RIFF", 4) || memcmp(d + 8, "WAVE", 4)) return false;
    size_t at = 12;
    bool fmt = false;
    while (at + 8 <= len) {
        uint32_t size = d[at + 4] | d[at + 5] << 8 | d[at + 6] << 16 | (uint32_t)d[at + 7] << 24;
        if (!memcmp(d + at, "fmt ", 4) && at + 24 <= len) {
            int kind = d[at + 8] | d[at + 9] << 8, bits = d[at + 22] | d[at + 23] << 8;
            *channels = d[at + 10] | d[at + 11] << 8;
            *rate = d[at + 12] | d[at + 13] << 8 | d[at + 14] << 16 | d[at + 15] << 24;
            if (kind != 1 || bits != 16 || *channels < 1 || *channels > 2) return false;
            fmt = true;
        } else if (!memcmp(d + at, "data", 4)) {
            if (!fmt) return false;
            size_t rest = len - at - 8;   /* a file made as it is sent says a length that is not its own */
            if (size < rest) rest = size;
            *pcm = (const int16_t *)(d + at + 8);
            *n = rest / sizeof(int16_t);
            return *n > 0;
        }
        at += 8 + size + (size & 1);
    }
    return false;
}

static void play_answer(const char *path)
{
    char p[200];
    snprintf(p, sizeof p, "/%s", path);
    api_resp_t r = api_request("GET", p, NULL, 2 * 1024 * 1024, NULL);
    const int16_t *pcm;
    size_t n;
    int rate, channels;
    if (r.status == 200 && r.body && wav_sound((const uint8_t *)r.body, r.len, &pcm, &n, &rate, &channels)) {
        if (channels == 2) {   /* the left of each pair, in place */
            int16_t *w = (int16_t *)pcm;
            for (size_t i = 0; i < n / 2; i++) w[i] = pcm[2 * i];
            n /= 2;
        }
        sound_pcm(pcm, n, rate);
    } else {
        ESP_LOGW(TAG_WALL, "voice: no sound for the answer (%d %s)", r.status, r.why);
    }
    api_free(&r);
}

static void jtext(const cJSON *o, const char *key, char *out, size_t n)
{
    const cJSON *v = cJSON_GetObjectItem(o, key);
    strlcpy(out, cJSON_IsString(v) && v->valuestring ? v->valuestring : "", n);
}

/* one question and its answer; true when Home Assistant asked something back and waits */
static bool converse(char *conversation, size_t cn)
{
    strlcpy(state, "Listening to a question", sizeof state);
    sound_beep(100);
    say("Listening…", (QUESTION_MAX_S + 2) * 1000);
    size_t n = record();
    if (!n) {
        say("I did not hear anything.", 3000);
        return false;
    }
    strlcpy(state, "Asking Home Assistant", sizeof state);
    say("Asking Home Assistant…", 40000);
    char path[200];
    snprintf(path, sizeof path, "/api/ha/assist/audio?rate=%d&speak=1&format=wav&conversation=%s", RATE, conversation);
    api_resp_t r = api_post_data(path, question, n * sizeof(int16_t), "application/octet-stream", 16384, 40000);
    ESP_LOGI(TAG_WALL, "voice: %u bytes sent, the start page answered %d with %u bytes", (unsigned)(n * sizeof(int16_t)), r.status, (unsigned)r.len);
    if (r.status != 200 || !r.body) {
        say(r.why[0] ? r.why : "The start page did not answer.", 5000);
        api_free(&r);
        return false;
    }
    char said[400] = "", audio[160] = "", words[240] = "", here[400];
    bool more = false;
    cJSON *root = cJSON_ParseWithLength(r.body, r.len);
    if (root) {
        jtext(root, "heard", words, sizeof words);
        jtext(root, "said", said, sizeof said);
        jtext(root, "audio", audio, sizeof audio);
        jtext(root, "conversation", conversation, cn);
        more = cJSON_IsTrue(cJSON_GetObjectItem(root, "more"));
        cJSON_Delete(root);
    }
    api_free(&r);
    ESP_LOGI(TAG_WALL, "voice: the words heard: \"%s\"", words);
    /* "set a timer for ten minutes", "an alarm for seven", "stop": the family's timers and this display's alarms are
       not Home Assistant's, which says so of the timers. Understood here from what it heard, and its answer is left. */
    ui_lock();
    bool mine = words[0] && alarm_by_voice(words, here, sizeof here);
    ui_unlock();
    if (mine) {
        ESP_LOGI(TAG_WALL, "voice: answered here: %s", here);
        say(here, 4000 + (int)strlen(here) * 70);
        sound_beep(100);
        return false;
    }
    /* on the screen for as long as it takes to read, and at least as long as it is said */
    say(said[0] ? said : "Done.", 4000 + (int)strlen(said) * 70);
    if (audio[0]) play_answer(audio);
    feed_refresh();   /* what it switched shows on the wall */
    return more;
}

static void voice_task(void *arg)
{
    for (;;) {
        if (!VOICE_ON && !ask_now) {
            if (!ready) strlcpy(state, VOICE_STOPPED ? "Off: the display stopped when the microphone last started" : "Off", sizeof state);
            else strlcpy(state, "Off", sizeof state);
            level = 0;
            vTaskDelay(pdMS_TO_TICKS(300));
            continue;
        }
        if (!open_all()) {
            ask_now = false;
            vTaskDelay(pdMS_TO_TICKS(5000));
            continue;
        }
        bool asked = ask_now;
        ask_now = false;
        if (!asked) {
            strlcpy(state, "Listening", sizeof state);
            int rms = read_chunk(chunk);
            /* the room: down to a quiet moment at once, up to a louder room slowly (a word is not the room) */
            if (alarm_ringing()) {
                /* what rings is not the room */
            } else if (rms < ambient) {
                ambient = (ambient * 3 + rms) / 4;
            } else {
                ambient += (rms - ambient + 199) / 200;
            }
            if (!VOICE_ON) continue;
            if (wn->detect(wn_model, mono) != WAKENET_DETECTED) continue;
            heard++;
            ESP_LOGI(TAG_WALL, "voice: heard the wake word%s", alarm_ringing() ? " over what rings" : "");
        }
        /* what rings keeps quiet while the question is heard ("stop", "snooze"), and rings on when it was not for it */
        if (alarm_ringing()) alarm_hold(true);
        /* asked whatever the start page said it can: its own answer says why not, when it cannot.
           The wake word's memory is left as it is after one: its clean() falls over in this model. */
        char conversation[80] = "";
        for (int turn = 0; turn < TURNS && converse(conversation, sizeof conversation); turn++) {
        }
        alarm_hold(false);
    }
}

void voice_start(void)
{
    /* its stack in PSRAM: the wake word and an HTTPS call both want a deep one, and internal memory is short */
    if (xTaskCreatePinnedToCoreWithCaps(voice_task, "voice", 16384, NULL, 3, NULL, 1, MALLOC_CAP_SPIRAM) != pdPASS) {
        strlcpy(state, "Could not start", sizeof state);
    }
}

bool voice_built(void) { return true; }

void voice_set(bool on)
{
    VOICE_ON = on ? 1 : 0;
    VOICE_STOPPED = false;
    settings_save_voice();
}

void voice_ask(void) { ask_now = true; }

void voice_text(char *out, size_t n)
{
    if (ready && VOICE_ON) snprintf(out, n, "%s · microphone %d%% · heard “Jarvis” %d time%s", state, level, heard, heard == 1 ? "" : "s");
    else snprintf(out, n, "%s", state);
}

#else

void voice_start(void) {}
bool voice_built(void) { return false; }
void voice_set(bool on) { (void)on; }
void voice_ask(void) {}
void voice_text(char *out, size_t n) { if (n) out[0] = 0; }

#endif
