/* What the wall keeps across restarts: one blob in NVS ("wall"/"cfg"). A blob of another version is not read
 * (pre-release: it starts afresh, set up again on the device). */
#include <string.h>
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "wall.h"

#define CFG_VERSION 3

wall_settings_t S;
uint32_t VIEWS_OFF;
uint8_t FRAME_MIN = 10, NIGHT_WALL;
uint32_t ALARM_DAY[ALARMS];
uint8_t VOICE_ON;
bool VOICE_STOPPED;

static void defaults(void)
{
    memset(&S, 0, sizeof S);
    S.version = CFG_VERSION;
    S.clock24 = false;
    S.night_from = 22;
    S.night_to = 6;
    S.day_bright = 90;
    S.night_bright = 12;
    S.volume = 70;
    S.auto_update = true;
    S.snooze_min = 9;
    S.alarms[0] = (wall_alarm_t){.hour = 7, .minute = 0, .days = 0x3e, .on = false, .label = "Weekdays"};
    S.alarms[1] = (wall_alarm_t){.hour = 8, .minute = 30, .days = 0x41, .on = false, .label = "Weekend"};
    S.alarms[2] = (wall_alarm_t){.hour = 6, .minute = 30, .days = 0, .on = false, .label = ""};
    S.alarms[3] = (wall_alarm_t){.hour = 12, .minute = 0, .days = 0, .on = false, .label = ""};
}

void settings_load(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }
    defaults();
    nvs_handle_t h;
    if (nvs_open("wall", NVS_READONLY, &h) != ESP_OK) {
        return;
    }
    /* a bit per view, in ui_views.c's order; the key is of the four views there are since money and health went */
    if (nvs_get_u32(h, "views_hid", &VIEWS_OFF) != ESP_OK) VIEWS_OFF = 0;
    if (nvs_get_u8(h, "voice", &VOICE_ON) != ESP_OK) VOICE_ON = 0;
    if (nvs_get_u8(h, "frame_min", &FRAME_MIN) != ESP_OK) FRAME_MIN = 10;
    if (nvs_get_u8(h, "night_wall", &NIGHT_WALL) != ESP_OK) NIGHT_WALL = 0;
    size_t days = sizeof ALARM_DAY;
    if (nvs_get_blob(h, "alarm_day", ALARM_DAY, &days) != ESP_OK || days != sizeof ALARM_DAY) memset(ALARM_DAY, 0, sizeof ALARM_DAY);
    if (VOICE_ON == 2) {   /* the last run stopped while the microphone was starting: not again by itself */
        VOICE_ON = 0;
        VOICE_STOPPED = true;
    }
    wall_settings_t got;
    size_t n = sizeof got;
    if (nvs_get_blob(h, "cfg", &got, &n) == ESP_OK && n == sizeof got && got.version == CFG_VERSION) {
        S = got;
        S.ssid[sizeof S.ssid - 1] = 0;
        S.server[sizeof S.server - 1] = 0;
        S.token[sizeof S.token - 1] = 0;
        if (S.night_bright < 1) S.night_bright = 12;   /* it is that of a screen a touch has lit: there is no "off" to it */
    } else {
        ESP_LOGI(TAG_WALL, "no settings yet (or of another version): set up on the device");
    }
    nvs_close(h);
}

/* Writing to the flash takes a few milliseconds, and many more when NVS has to clear a page first; the screens call
 * settings_save from a touch, holding the screen's lock. So the write is done by a task of its own: the screen goes
 * on at once, and what a switch, a slider let go and a row of chips set one after another goes out in as few writes
 * as it takes. */
static TaskHandle_t saver;
static volatile bool cfg_due, views_due, voice_due, days_due, rest_due;

static void write_now(void)
{
    nvs_handle_t h;
    if (nvs_open("wall", NVS_READWRITE, &h) != ESP_OK) {
        ESP_LOGE(TAG_WALL, "settings not saved: NVS");
        return;
    }
    if (cfg_due) {
        cfg_due = false;   /* before the copy: a change made while it is written is written after it */
        static wall_settings_t copy;
        copy = S;
        nvs_set_blob(h, "cfg", &copy, sizeof copy);
    }
    if (views_due) {
        views_due = false;
        nvs_set_u32(h, "views_hid", VIEWS_OFF);
    }
    if (voice_due) {
        voice_due = false;
        nvs_set_u8(h, "voice", VOICE_ON);
    }
    if (rest_due) {
        rest_due = false;
        nvs_set_u8(h, "frame_min", FRAME_MIN);
        nvs_set_u8(h, "night_wall", NIGHT_WALL);
    }
    if (days_due) {
        days_due = false;
        static uint32_t days[ALARMS];
        memcpy(days, ALARM_DAY, sizeof days);
        nvs_set_blob(h, "alarm_day", days, sizeof days);
    }
    nvs_commit(h);
    nvs_close(h);
}

static void save_loop(void *arg)
{
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        while (cfg_due || views_due || voice_due || days_due || rest_due) write_now();
    }
}

/* once the settings are read: the task that writes them (before it, a save is written where it is called) */
void settings_start(void)
{
    xTaskCreate(save_loop, "settings", 6144, NULL, 2, &saver);
}

void settings_save(void)
{
    cfg_due = true;
    if (saver) xTaskNotifyGive(saver);
    else write_now();
}

void settings_save_views(void)
{
    views_due = true;
    if (saver) xTaskNotifyGive(saver);
    else write_now();
}

void settings_save_rest(void)
{
    rest_due = true;
    if (saver) xTaskNotifyGive(saver);
    else write_now();
}

void settings_save_voice(void)
{
    voice_due = true;
    if (saver) xTaskNotifyGive(saver);
    else write_now();
}

void settings_save_days(void)
{
    days_due = true;
    if (saver) xTaskNotifyGive(saver);
    else write_now();
}

void settings_forget_sign_in(void)
{
    S.token[0] = 0;
    S.user[0] = 0;
    settings_save();
}

void settings_reset(void)
{
    defaults();
    settings_save();
    VIEWS_OFF = 0;
    settings_save_views();
    VOICE_ON = 0;
    settings_save_voice();
    FRAME_MIN = 10;
    NIGHT_WALL = 0;
    settings_save_rest();
    memset(ALARM_DAY, 0, sizeof ALARM_DAY);
    settings_save_days();
}
