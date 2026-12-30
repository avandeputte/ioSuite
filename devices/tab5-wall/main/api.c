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
 * the chip agrees on keys with the server, which is two seconds of its own time for every call (measured on the 7B:
 * 2.0 to 2.4 s on a new connection, 10 to 150 ms on a kept one). A light answers a tap that much later, and the
 * screen is slower meanwhile, for the tasks share the memory's speed. A call goes out on the kept connection used
 * last that no other call is on, whichever task makes it: the timers are asked for every ten seconds, which keeps
 * that one open at the server for the feed and the photo of every minute (a connection each task kept for itself
 * was closed by the server between two feeds, measured on the 7B, and every feed agreed on keys again). Two calls
 * at once are on two connections, so none waits behind another. What the server has closed meanwhile shows when
 * the next call gets no answer at all on it: that call is made once more on a new connection.
 *
 * A client is kept only with its connection open and its last answer read to the end. After anything else it is
 * thrown away whole and the next call makes a new one, as every call did before: a client that has failed is never
 * connected again. (A build that did, and took up the TLS session it had saved, wrote over the heap on the 7B at
 * the first connection a server had closed.) */
#define KEPT 4
typedef struct {
    esp_http_client_handle_t h;
    char server[sizeof S.server];
    char type[48];      /* the answer's Content-Type, as it comes in */
    bool open;          /* the client is there, connected, its last answer read to the end */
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

/* a place among the kept connections: the one used last that is open and free, else one with nothing in it, else
 * the one unused longest; one of the caller's own (*mine: not kept after the call) when all are in use */
static kept_t *kept_take(kept_t *mine)
{
    kept_t *k = NULL, *empty = NULL;
    portENTER_CRITICAL(&kept_lock);
    for (int i = 0; i < KEPT; i++) {
        if (kept[i].busy) continue;
        if (!kept[i].open) {
            if (!empty || kept[i].used < empty->used) empty = &kept[i];
        } else if (!k || kept[i].used > k->used) {
            k = &kept[i];
        }
    }
    if (!k) k = empty;
    if (k) k->busy = true;
    portEXIT_CRITICAL(&kept_lock);
    if (!k) {
        memset(mine, 0, sizeof *mine);
        return mine;
    }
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
    portENTER_CRITICAL(&kept_lock);
    k->used = esp_timer_get_time();
    k->busy = false;
    portEXIT_CRITICAL(&kept_lock);
}

/* the client this call goes out on: the kept one, its connection open, or a new one; with the call's own headers */
static esp_http_client_handle_t client_for(kept_t *k, const char *server, const char *url, esp_http_client_method_t m,
                                           int timeout_ms, const char *authorization, const char *ctype)
{
    if (k->h && (!k->open || strcmp(k->server, server))) kept_drop(k);   /* nothing of another address either */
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
        };
        k->h = esp_http_client_init(&c);
        k->open = false;
        if (!k->h) return NULL;
        strlcpy(k->server, server, sizeof k->server);
    } else {
        esp_http_client_set_url(k->h, url);
        esp_http_client_set_method(k->h, m);
        esp_http_client_set_timeout_ms(k->h, timeout_ms);
    }
    if (authorization) esp_http_client_set_header(k->h, "Authorization", authorization);
    else esp_http_client_delete_header(k->h, "Authorization");
    esp_http_client_set_header(k->h, "Accept", "application/json, image/jpeg, audio/wav");
    if (ctype) esp_http_client_set_header(k->h, "Content-Type", ctype);
    else esp_http_client_delete_header(k->h, "Content-Type");
    return k->h;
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
    char auth[200];
    const char *as = authorization;
    if (!as && !base && S.token[0]) {
        snprintf(auth, sizeof auth, "Bearer %s", S.token);
        as = auth;
    }

    /* the request out and the answer's first lines in; once more, on a new connection, when a kept one was dead */
    esp_http_client_handle_t h;
    int64_t clen = -1;
    bool kept_one = false;
    for (int go = 0;; go++) {
        h = client_for(k, server, url, m, timeout_ms, as, body ? ctype : NULL);
        if (!h) {
            r.status = -1;
            strlcpy(r.why, "Out of memory", sizeof r.why);
            kept_give(k, &own);
            return r;
        }
        bool was_open = k->open;
        if (go == 0) kept_one = was_open;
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
        kept_drop(k);
        if (was_open && !late && go == 0) {
            r.why[0] = 0;
            r.status = 0;
            continue;
        }
        r.status = -1;
        if (failed != r.why) strlcpy(r.why, failed, sizeof r.why);
        kept_give(k, &own);
        return r;
    }
    bool hopped = false;   /* the connection is to wherever the start page sent us: not one to keep */
    /* a redirect on a GET: follow it (esp_http_client_open does not by itself) */
    for (int hop = 0; hop < 3 && (r.status == 301 || r.status == 302 || r.status == 303 || r.status == 307 || r.status == 308) && !post; hop++) {
        hopped = true;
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
        kept_drop(k);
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
    if (whole && !hopped && r.status > 0 && r.status < 300) k->open = true;
    else kept_drop(k);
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
