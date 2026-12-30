/* HTTP to the start page: its address and the device's app password (Authorization: Bearer), JSON in and out. An
 * https:// address is checked against the usual certificate authorities (esp_crt_bundle). */
#include <ctype.h>
#include <string.h>
#include <strings.h>
#include "esp_crt_bundle.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "wall.h"

bool api_normalize(const char *in, char *out, size_t n)
{
    while (*in && isspace((unsigned char)*in)) in++;
    char tmp[160];
    strlcpy(tmp, in, sizeof tmp);
    size_t l = strlen(tmp);
    while (l && (isspace((unsigned char)tmp[l - 1]) || tmp[l - 1] == '/' || tmp[l - 1] == '#')) tmp[--l] = 0;
    if (!l || strchr(tmp, ' ')) return false;
    /* the scheme and the host in lower case ("Start.Example.com"), the rest as typed */
    char *host = strstr(tmp, "://");
    host = host ? host + 3 : tmp;
    for (char *p = tmp; *p && (p < host || *p != '/'); p++) {
        *p = (char)tolower((unsigned char)*p);
    }
    if (!strncmp(tmp, "http://", 7) || !strncmp(tmp, "https://", 8)) {
        strlcpy(out, tmp, n);
    } else {
        snprintf(out, n, "http://%s", tmp);
    }
    return strlen(out) > 8;
}

api_resp_t api_request(const char *method, const char *path, const char *body, size_t max, const char *base)
{
    return api_request_auth(method, path, body, max, base, NULL);
}

static api_resp_t request(const char *method, const char *path, const void *body, int blen, const char *ctype,
                          size_t max, const char *base, const char *authorization, int timeout_ms);

api_resp_t api_request_auth(const char *method, const char *path, const char *body, size_t max, const char *base,
                            const char *authorization)
{
    return request(method, path, body, body ? (int)strlen(body) : 0, "application/json", max, base, authorization, 15000);
}

api_resp_t api_post_data(const char *path, const void *data, size_t len, const char *ctype, size_t max, int timeout_ms)
{
    return request("POST", path, data, (int)len, ctype, max, NULL, NULL, timeout_ms);
}

/* A connection to the start page is kept for the next call. Opening one is most of what a call costs: over https
 * the chip agrees on keys with the server, which is a second or so of its own time for every call. A light answers
 * a tap that much later, and the screen is slower meanwhile, for the tasks share the memory's speed. A task that
 * calls keeps its own connection, so no call waits behind another task's; the few that are kept go to whoever
 * called last. What the server has closed meanwhile shows when the next call gets no answer at all on it: that call
 * is made once more on a new connection. */
#define KEPT 4
typedef struct {
    TaskHandle_t task;
    esp_http_client_handle_t h;
    char server[sizeof S.server];
    char type[48];      /* the answer's Content-Type, as it comes in */
    bool open;          /* the last call left the connection open, its answer read to the end */
    bool busy;
    int64_t used;
} kept_t;
static kept_t kept[KEPT];
static portMUX_TYPE kept_lock = portMUX_INITIALIZER_UNLOCKED;

static esp_err_t on_http(esp_http_client_event_t *e)
{
    kept_t *k = e->user_data;
    if (e->event_id == HTTP_EVENT_ON_HEADER && k && e->header_key && e->header_value && !strcasecmp(e->header_key, "Content-Type")) {
        strlcpy(k->type, e->header_value, sizeof k->type);
    }
    return ESP_OK;
}

/* this task's place among the kept connections; one of its own (*mine: not kept after the call) when all are in use */
static kept_t *kept_take(kept_t *mine)
{
    TaskHandle_t me = xTaskGetCurrentTaskHandle();
    kept_t *k = NULL, *oldest = NULL;
    portENTER_CRITICAL(&kept_lock);
    for (int i = 0; i < KEPT && !k; i++) {
        if (kept[i].task == me && !kept[i].busy) k = &kept[i];
    }
    for (int i = 0; i < KEPT && !k; i++) {
        if (kept[i].busy) continue;
        if (!oldest || kept[i].used < oldest->used) oldest = &kept[i];
    }
    if (!k) k = oldest;
    if (k) k->busy = true;
    portEXIT_CRITICAL(&kept_lock);
    if (!k) {
        memset(mine, 0, sizeof *mine);
        return mine;
    }
    k->task = me;
    return k;
}

static void kept_drop(kept_t *k)
{
    if (k->h) esp_http_client_cleanup(k->h);
    k->h = NULL;
    k->open = false;
}

static void kept_give(kept_t *k, kept_t *mine)
{
    if (k == mine) {
        kept_drop(k);
        return;
    }
    k->used = esp_timer_get_time();
    k->busy = false;
}

static api_resp_t request(const char *method, const char *path, const void *body, int blen, const char *ctype,
                          size_t max, const char *base, const char *authorization, int timeout_ms)
{
    api_resp_t r = {0};
    const char *server = base ? base : S.server;
    if (!server[0]) {
        r.status = -1;
        strlcpy(r.why, "No address set", sizeof r.why);
        return r;
    }
    if (net_state() != NET_UP) {
        r.status = -1;
        strlcpy(r.why, "No Wi-Fi", sizeof r.why);
        return r;
    }
    int64_t t0 = esp_timer_get_time();
    char url[384];
    snprintf(url, sizeof url, "%s%s", server, path);
    bool post = !strcmp(method, "POST");
    esp_http_client_method_t m = post ? HTTP_METHOD_POST : !strcmp(method, "PUT") ? HTTP_METHOD_PUT : !strcmp(method, "DELETE") ? HTTP_METHOD_DELETE : HTTP_METHOD_GET;
    kept_t own, *k = kept_take(&own);
    if (k->h && strcmp(k->server, server)) kept_drop(k);   /* another address: nothing of the old one */
    if (!k->h) {
        esp_http_client_config_t c = {
            .url = url,
            .method = m,
            .timeout_ms = timeout_ms,
            .buffer_size = 4096,
            .buffer_size_tx = 2048,
            .crt_bundle_attach = esp_crt_bundle_attach,
            .max_redirection_count = 3,
            .user_agent = "ioWall " BOARD_NAME,
            .keep_alive_enable = true,
            .keep_alive_idle = 30,
            .event_handler = on_http,
            .user_data = k,
#if CONFIG_ESP_TLS_CLIENT_SESSION_TICKETS
            .save_client_session = true,   /* and a new connection to the same server agrees on keys the short way */
#endif
        };
        k->h = esp_http_client_init(&c);
        k->open = false;
        strlcpy(k->server, server, sizeof k->server);
    } else {
        esp_http_client_set_url(k->h, url);
        esp_http_client_set_method(k->h, m);
        esp_http_client_set_timeout_ms(k->h, timeout_ms);
    }
    esp_http_client_handle_t h = k->h;
    if (!h) {
        r.status = -1;
        strlcpy(r.why, "Out of memory", sizeof r.why);
        kept_give(k, &own);
        return r;
    }
    char auth[200];
    if (authorization) {
        esp_http_client_set_header(h, "Authorization", authorization);
    } else if (!base && S.token[0]) {
        snprintf(auth, sizeof auth, "Bearer %s", S.token);
        esp_http_client_set_header(h, "Authorization", auth);
    } else {
        esp_http_client_delete_header(h, "Authorization");
    }
    esp_http_client_set_header(h, "Accept", "application/json, image/jpeg, audio/wav");
    if (body) esp_http_client_set_header(h, "Content-Type", ctype);
    else esp_http_client_delete_header(h, "Content-Type");

    /* the request out and the answer's first lines in; once more, on a new connection, when a kept one was dead */
    int64_t clen = -1;
    bool kept_one = k->open;
    for (int go = 0;; go++) {
        bool was_open = k->open;
        const char *failed = NULL;
        bool late = false;   /* the server was reached and did not answer in time: asking again would ask twice */
        k->type[0] = 0;
        k->open = false;
        esp_err_t e = esp_http_client_open(h, blen);
        if (e != ESP_OK) {
            snprintf(r.why, sizeof r.why, "Cannot reach %s (%s)", server, esp_err_to_name(e));
            failed = r.why;
        }
        for (int sent = 0; !failed && sent < blen;) {   /* a recording goes out a piece at a time */
            int n = esp_http_client_write(h, (const char *)body + sent, blen - sent > 16384 ? 16384 : blen - sent);
            if (n <= 0) failed = "The request was cut off";
            else sent += n;
        }
        if (!failed) {
            clen = esp_http_client_fetch_headers(h);
            r.status = esp_http_client_get_status_code(h);
            if (clen < 0 || r.status <= 0) {
                late = clen == -ESP_ERR_HTTP_EAGAIN;
                failed = late ? "The start page did not answer in time" : "The start page did not answer";
            }
        }
        if (!failed) break;
        esp_http_client_close(h);
        if (was_open && !late && go == 0) {
            r.why[0] = 0;
            continue;
        }
        r.status = -1;
        if (failed != r.why) strlcpy(r.why, failed, sizeof r.why);
        kept_give(k, &own);
        return r;
    }
    /* a redirect on a GET: follow it (esp_http_client_open does not by itself) */
    for (int hop = 0; hop < 3 && (r.status == 301 || r.status == 302 || r.status == 303 || r.status == 307 || r.status == 308) && !post; hop++) {
        esp_http_client_set_redirection(h);
        esp_http_client_close(h);
        k->type[0] = 0;
        if (esp_http_client_open(h, 0) != ESP_OK) break;
        clen = esp_http_client_fetch_headers(h);
        r.status = esp_http_client_get_status_code(h);
    }
    strlcpy(r.type, k->type, sizeof r.type);
    size_t cap = clen > 0 ? (size_t)clen + 1 : 16384;
    if (cap > max + 1) cap = max + 1;
    r.body = heap_caps_malloc(cap, MALLOC_CAP_SPIRAM);
    if (!r.body) {
        r.status = -1;
        strlcpy(r.why, "Out of memory", sizeof r.why);
        esp_http_client_close(h);
        kept_give(k, &own);
        return r;
    }
    bool whole = false;   /* the answer was read to its end: the connection is good for the next call */
    for (;;) {
        if (r.len + 1 >= cap) {
            if (cap > max) {
                break;  /* more than we take: what came is kept, cut */
            }
            size_t ncap = cap * 2 > max + 1 ? max + 1 : cap * 2;
            char *nb = heap_caps_realloc(r.body, ncap, MALLOC_CAP_SPIRAM);
            if (!nb) break;
            r.body = nb;
            cap = ncap;
        }
        int got = esp_http_client_read(h, r.body + r.len, cap - 1 - r.len);
        if (got < 0) {
            r.status = -1;
            strlcpy(r.why, "The answer was cut off", sizeof r.why);
            break;
        }
        if (got == 0) {
            whole = esp_http_client_is_complete_data_received(h);
            break;
        }
        r.len += got;
        if (clen > 0 && (int64_t)r.len >= clen) {
            whole = esp_http_client_is_complete_data_received(h);
            break;
        }
    }
    r.body[r.len] = 0;
    if (whole && r.status > 0 && r.status < 300) k->open = true;
    else esp_http_client_close(h);
    if (!strncmp(wall_version(), "pr", 2)) {
        /* a build that measures itself says what each call took */
        char what[48];
        strlcpy(what, path, sizeof what);
        char *q = strchr(what, '?');
        if (q) *q = 0;
        ESP_LOGI("api", "%s %s: %d, %u bytes in %d ms on %s connection%s", method, what, r.status, (unsigned)r.len,
                 (int)((esp_timer_get_time() - t0) / 1000), kept_one ? "a kept" : "a new", k->open ? "" : ", closed");
    }
    kept_give(k, &own);
    if (r.status >= 400 && !r.why[0]) {
        if (r.status == 401) strlcpy(r.why, "Not signed in (the app password was removed?)", sizeof r.why);
        else if (r.status == 403) strlcpy(r.why, "Not allowed for this account", sizeof r.why);
        else snprintf(r.why, sizeof r.why, "The start page answered %d", r.status);
        /* {"detail": "..."}: the start page's own words */
        char *d = strstr(r.body, "\"detail\"");
        if (d) {
            d = strchr(d + 8, '"');
            if (d) {
                char *end = strchr(d + 1, '"');
                if (end && end - d - 1 < (int)sizeof r.why) {
                    memcpy(r.why, d + 1, end - d - 1);
                    r.why[end - d - 1] = 0;
                }
            }
        }
    }
    if (r.status == 200 && strstr(r.type, "text/html")) {
        /* a sign-in page in the way: Cloudflare Access, or not the start page at all */
        r.status = -2;
        strlcpy(r.why, "A web page answered instead of the start page (Cloudflare Access?). Use its address inside your network.", sizeof r.why);
    }
    return r;
}

void api_free(api_resp_t *r)
{
    if (r->body) {
        heap_caps_free(r->body);
    }
    r->body = NULL;
    r->len = 0;
}
