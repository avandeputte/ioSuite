"""Home Assistant's voice assistant (Assist) from the start page: a question typed or spoken, its answer, read aloud
when wanted.

This server is the bridge. The page (and, in time, the wall display's firmware) sends the words, or what the
microphone heard, here; this server runs them through Home Assistant's Assist pipeline over its websocket
(`assist_pipeline/run`) with the one saved token, and answers with what Home Assistant heard, what it said, and where
its spoken answer can be fetched (through this server too: the browser never talks to Home Assistant).

- typed: the pipeline starts at `intent` with the text;
- spoken: it starts at `stt`. The sound is 16-bit mono PCM (little-endian), sent as binary messages that each begin with
  the byte Home Assistant names in `run-start` (stt_binary_handler_id); a message of that byte alone ends the sound;
- the answer aloud: the pipeline ends at `tts` instead of `intent`, and `tts-end` names the sound's address.
- spoken after a wake word, with the wake word in the sound (a device that listens by itself: `wake`): the pipeline
  first runs `stt` alone, and goes on from `intent` with the words after the wake word only when the wake word is
  among the words. A wake word's model mistakes talk that sounds alike for it; the words tell, before anything is
  asked of Home Assistant or done by it.

Home Assistant decides nothing per person here: Assist reaches whatever is exposed to Assist in Home Assistant, as the
token's user. An admin may switch the whole thing off (Settings › Home Assistant).
"""
import json
import re
import time

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect as _ws_connect

TIMEOUT = 30            # seconds for one question, start to answer
MAX_TEXT = 500          # characters of a typed question
MAX_AUDIO = 1_500_000   # bytes of sound (about 45 seconds at 16 kHz)
RATES = (8000, 16000, 22050, 24000, 32000, 44100, 48000)
CHUNK = 8192            # bytes of sound per message
_SAY_RE = re.compile(r"^[A-Za-z0-9_\-]{1,200}\.(mp3|wav|ogg|flac)$")
_SAY_TYPES = {"mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "flac": "audio/flac"}

# what Home Assistant's pipeline answers when it could not go on, said the way a person would
_WHY = {
    "stt-no-text-recognized": "I did not catch that.",
    "stt-stream-failed": "Home Assistant could not turn the sound into words.",
    "stt-provider-missing": "Home Assistant has no speech-to-text set up for this assistant.",
    "stt-provider-unsupported-metadata": "Home Assistant's speech-to-text does not take this sound.",
    "tts-not-supported": "Home Assistant has no voice set up for this assistant.",
    "tts-failed": "Home Assistant could not say its answer.",
    "intent-not-supported": "Home Assistant has no conversation agent set up for this assistant.",
    "intent-failed": "Home Assistant could not work that out.",
    "pipeline-not-found": "That assistant is no longer in Home Assistant: pick another in Settings › Home Assistant.",
    "timeout": "Home Assistant took too long to answer.",
}


def _ha():
    from iostart import homeassistant
    return homeassistant


def _connect():
    """A websocket to Home Assistant, signed in. Replaced in the tests."""
    ha = _ha()
    base, tok = ha.url(), ha.token()
    if not base or not tok:
        raise ha.HAError("Home Assistant is not set up", 400)
    addr = ("wss://" if base.startswith("https://") else "ws://") + base.split("://", 1)[-1] + "/api/websocket"
    ws = _ws_connect(addr, open_timeout=6, close_timeout=2, max_size=4 * 1024 * 1024)
    try:
        if json.loads(ws.recv(timeout=6)).get("type") != "auth_required":
            raise ha.HAError("That is not Home Assistant's websocket")
        ws.send(json.dumps({"type": "auth", "access_token": tok}))
        if json.loads(ws.recv(timeout=6)).get("type") != "auth_ok":
            raise ha.HAError("Home Assistant refused the token")
    except BaseException:
        ws.close()
        raise
    return ws


def _session(fn):
    """fn(ws) on a fresh connection; whatever goes wrong on the way is an HAError the API answers."""
    ha = _ha()
    try:
        ws = _connect()
        try:
            return fn(ws)
        finally:
            try:
                ws.close()
            except (OSError, WebSocketException):
                pass
    except ha.HAError:
        raise
    except TimeoutError:
        raise ha.HAError(_WHY["timeout"], 504)
    except (OSError, WebSocketException, ValueError, KeyError, TypeError) as e:
        raise ha.HAError(f"Could not reach Home Assistant: {str(e)[:120] or e.__class__.__name__}")


def _recv(ws, until: float) -> dict:
    left = until - time.monotonic()
    if left <= 0:
        raise TimeoutError()
    raw = ws.recv(timeout=left)
    return json.loads(raw) if isinstance(raw, str) else {}


def pipelines() -> dict:
    """The assistants set up in Home Assistant: {pipelines: [{id, name, language}], preferred: id}."""
    def ask(ws):
        ws.send(json.dumps({"id": 1, "type": "assist_pipeline/pipeline/list"}))
        until = time.monotonic() + 8
        while True:
            m = _recv(ws, until)
            if m.get("type") == "result" and m.get("id") == 1:
                if not m.get("success"):
                    raise _ha().HAError(f"Home Assistant: {(m.get('error') or {}).get('message') or 'no assistants'}")
                r = m.get("result") or {}
                return {"pipelines": [{"id": str(p.get("id")), "name": str(p.get("name") or p.get("id")), "language": str(p.get("language") or "")}
                                      for p in r.get("pipelines") or [] if isinstance(p, dict) and p.get("id")],
                        "preferred": str(r.get("preferred_pipeline") or "")}
    return _session(ask)


def pcm(data: bytes, rate: int) -> tuple[bytes, int]:
    """The sound as bare 16-bit mono PCM and its rate: a WAV file loses its header (and says its own rate)."""
    ha = _ha()
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        at, fmt = 12, None
        while at + 8 <= len(data):
            name, size = data[at:at + 4], int.from_bytes(data[at + 4:at + 8], "little")
            body = data[at + 8:at + 8 + size]
            if name == b"fmt " and len(body) >= 16:
                fmt = (int.from_bytes(body[0:2], "little"), int.from_bytes(body[2:4], "little"),
                       int.from_bytes(body[4:8], "little"), int.from_bytes(body[14:16], "little"))
            elif name == b"data":
                if not fmt or fmt[0] != 1 or fmt[1] != 1 or fmt[3] != 16:
                    raise ha.HAError("The sound: 16-bit mono PCM", 400)
                data, rate = body, fmt[2]
                break
            at += 8 + size + (size & 1)
        else:
            raise ha.HAError("The sound: a WAV file without sound in it", 400)
    if rate not in RATES:
        raise ha.HAError(f"The sound's rate: one of {', '.join(map(str, RATES))}", 400)
    data = data[:len(data) - (len(data) & 1)]
    if len(data) < rate // 5:   # under a tenth of a second
        raise ha.HAError("I did not hear anything.", 400)
    return data, rate


def _wav(ws, until: float, said: str, pipeline: str) -> str:
    """The answer said as a WAV file (16 kHz, 16-bit, mono) → its name, or "". For a device that plays bare sound and
    decodes no MP3: Home Assistant's text-to-speech is asked for that form (POST /api/tts_get_url), with the voice of
    the assistant that answered. The pipeline's own spoken answer comes in the form Home Assistant prefers (MP3)."""
    ha = _ha()
    ws.send(json.dumps({"id": 9, "type": "assist_pipeline/pipeline/list"}))
    while True:
        m = _recv(ws, until)
        if m.get("type") == "result" and m.get("id") == 9:
            break
    r = (m.get("result") or {}) if m.get("success") else {}
    want = pipeline or r.get("preferred_pipeline")
    pipe = next((p for p in r.get("pipelines") or [] if isinstance(p, dict) and p.get("id") == want), None)
    if not pipe or not pipe.get("tts_engine"):
        return ""
    options = {"preferred_format": "wav", "preferred_sample_rate": 16000, "preferred_sample_channels": 1, "preferred_sample_bytes": 2}
    if pipe.get("tts_voice"):
        options["voice"] = pipe["tts_voice"]
    body = {"engine_id": pipe["tts_engine"], "message": said, "options": options}
    if pipe.get("tts_language"):
        body["language"] = pipe["tts_language"]
    try:
        got = ha._call("POST", "/api/tts_get_url", body)
    except ha.HAError:
        return ""   # the words are there; only their sound is not
    path = str((got or {}).get("path") or "") if isinstance(got, dict) else ""
    name = path.rsplit("/", 1)[-1]
    return name if path.startswith("/api/tts_proxy/") and _SAY_RE.match(name) and name.endswith(".wav") else ""


WAKE = re.compile(r"[a-z]+( [a-z]+){0,3}")   # a wake phrase: up to four words
WAKE_WORD = 4                                # letters its last word has at least: that word is looked for
_WORD = re.compile(r"[^\W\d_]+")


def _alike(a: str, b: str) -> bool:
    """The same word but for one letter (changed, missing or added): "jervis", "javis", "jarvus" for "jarvis". Not
    more: "davis" and "harris" are two away, and they are other people."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


def after_wake(heard: str, wake: str) -> str | None:
    """What was said after the wake word, or None when the words heard do not have it. The wake phrase's last word is
    what is looked for ("jarvis" of "hey jarvis"), as speech-to-text may write it: with a letter off, or in two
    words ("jar vis"); "Jarvis's" and "Jarvis," are it too."""
    key = wake.split()[-1]
    words = [(m.group().lower(), m.end()) for m in _WORD.finditer(heard)]
    for i, (w, end) in enumerate(words):
        if w == "s" and i:   # the s of "Jarvis's"
            continue
        if _alike(w, key):
            cut = end
        elif i + 1 < len(words) and _alike(w + words[i + 1][0], key):
            cut = words[i + 1][1]
        else:
            continue
        return re.sub(r"^('s\b|’s\b)?[\s,.!?;:…–—-]*", "", heard[cut:]).strip()
    return None


def ask(text: str = "", audio: bytes | None = None, rate: int = 16000, conversation: str = "", speak: bool = False,
        pipeline: str = "", wake: str = "", wav: bool = False) -> dict:
    """One question to Assist → {heard, said, conversation, more, audio}. heard: the question as Home Assistant took
    it (what it made of the sound, when spoken); said: its answer; conversation: what to send back with a follow-up;
    more: Home Assistant asked something and waits for the answer; audio: the name of the spoken answer (fetched with
    `say`), or "" when not asked for or there is no voice. wav: the spoken answer as a WAV file (see _wav).

    wake (with sound): the wake phrase the sound begins with, as a device heard it ("hey jarvis"). The answer then
    has `wake` too: False when the words heard do not have the wake word, and nothing was asked (said is ""); True
    when they do, and heard is what came after it."""
    ha = _ha()
    text = " ".join(str(text or "").split())[:MAX_TEXT]
    wake = " ".join(str(wake or "").lower().split())
    if wake and (audio is None or not WAKE.fullmatch(wake) or len(wake.split()[-1]) < WAKE_WORD):
        raise ha.HAError("wake: the wake phrase the sound begins with, in letters, its last word of four or more", 400)
    if audio is None and not text:
        raise ha.HAError("Ask something first", 400)
    if audio is not None:
        if len(audio) > MAX_AUDIO:
            raise ha.HAError("That was too long: a sentence or two at a time", 413)
        audio, rate = pcm(audio, int(rate or 16000))
    base = {"type": "assist_pipeline/run", "timeout": TIMEOUT} | ({"pipeline": pipeline} if pipeline else {})
    last = "tts" if speak and not wav else "intent"

    def run(ws, rid: int, out: dict, until: float, first: str, end: str, words: str = "") -> None:
        """One run of the pipeline, from `first` (stt: the sound; intent: the words) to `end`; what it gave, into out."""
        m = base | {"id": rid, "start_stage": first, "end_stage": end, "input": {"sample_rate": rate} if first == "stt" else {"text": words}}
        if out["conversation"]:
            m["conversation_id"] = out["conversation"][:64]
        ws.send(json.dumps(m))
        sent = first != "stt"
        while True:
            m = _recv(ws, until)
            if m.get("id") != rid:
                continue
            if m.get("type") == "result":
                if not m.get("success"):
                    err = m.get("error") or {}
                    raise ha.HAError(_WHY.get(err.get("code")) or f"Home Assistant: {err.get('message') or 'refused'}")
                continue
            ev = m.get("event") or {}
            kind, data = ev.get("type"), ev.get("data") or {}
            if kind == "run-start":
                out["conversation"] = str(data.get("conversation_id") or out["conversation"])
                if not sent:
                    handler = bytes([int((data.get("runner_data") or {})["stt_binary_handler_id"])])
                    for i in range(0, len(audio), CHUNK):
                        ws.send(handler + audio[i:i + CHUNK])
                    ws.send(handler)
                    sent = True
            elif kind == "stt-end":
                out["heard"] = str((data.get("stt_output") or {}).get("text") or "").strip()
            elif kind == "intent-end":
                io = data.get("intent_output") or {}
                speech = ((io.get("response") or {}).get("speech") or {}).get("plain") or {}
                out["said"] = str(speech.get("speech") or "").strip()
                out["conversation"] = str(io.get("conversation_id") or out["conversation"])
                out["more"] = bool(io.get("continue_conversation"))
            elif kind == "tts-end":
                path = str((data.get("tts_output") or {}).get("url") or "")
                name = path.rsplit("/", 1)[-1]
                if path.startswith("/api/tts_proxy/") and _SAY_RE.match(name):
                    out["audio"] = name
            elif kind == "error":
                code = data.get("code")
                if code == "stt-no-text-recognized":
                    raise ha.HAError(_WHY[code], 422)
                if out["said"]:   # the answer is there, only its voice failed
                    return
                raise ha.HAError(_WHY.get(code) or f"Home Assistant: {data.get('message') or code or 'an error'}")
            elif kind == "run-end":
                return

    def go(ws):
        until = time.monotonic() + TIMEOUT
        out = {"heard": text, "said": "", "conversation": str(conversation or ""), "more": False, "audio": ""}
        if audio is None:
            run(ws, 1, out, until, "intent", last, text)
        elif not wake:
            run(ws, 1, out, until, "stt", last)
        else:
            # the words first, and only those after the wake word are asked: what merely sounded like it to the
            # device's wake word model is neither answered nor done
            run(ws, 1, out, until, "stt", "stt")
            rest = after_wake(out["heard"], wake)
            if rest is None:
                return out | {"wake": False}
            if not rest:
                raise ha.HAError(_WHY["stt-no-text-recognized"], 422)
            out["heard"] = rest[:MAX_TEXT]
            run(ws, 2, out, until, "intent", last, out["heard"])
            out["wake"] = True
        if speak and wav and out["said"]:
            out["audio"] = _wav(ws, until, out["said"], pipeline)
        return out
    return _session(go)


def say(name: str) -> tuple[bytes, str]:
    """The spoken answer Home Assistant made (its /api/tts_proxy/<name>) → (the sound, its type)."""
    import urllib.error
    import urllib.request
    from iosuite_shared import links
    ha = _ha()
    if not _SAY_RE.match(name or ""):
        raise ha.HAError("Not found", 404)
    if not ha.enabled():
        raise ha.HAError("Home Assistant is not set up", 400)
    req = urllib.request.Request(f"{ha.url()}/api/tts_proxy/{name}", headers={"User-Agent": "iostart"})
    try:
        with links.call(req, timeout=15) as r:
            data = r.read(8 * 1024 * 1024)
    except urllib.error.HTTPError as e:
        raise ha.HAError("That answer is no longer there" if e.code == 404 else f"Home Assistant answered {e.code}", 404 if e.code == 404 else 502)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ha.HAError(f"Could not reach Home Assistant: {str(e)[:120]}")
    return data, _SAY_TYPES[name.rsplit(".", 1)[-1]]
