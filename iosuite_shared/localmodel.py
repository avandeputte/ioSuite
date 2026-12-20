"""A small language model that runs on this server, inside the suite (llama.cpp, through llama-cpp-python): what an
app asks when its own rules cannot read something (ioRecipe: a web page with no recipe data; ioStart: mail with no
invitation). Nothing leaves the server: there is no AI service behind this.

    MODEL = localmodel.Model(on=lambda: config.AI, named=lambda: config.AI_MODEL, timeout=lambda: config.AI_TIMEOUT)
    MODEL.start()                       # at the app's start: the model on its way, where it is wanted and not there
    MODEL.available()                   # the runtime is installed, the app's switch is on, the model is here
    MODEL.ask(system, head, text, schema)   # the model's answer as the schema's object, or None when it gave none

The runtime is the optional `local-ai` set of packages (`iosuite install --extras local-ai`); without it every app
goes without. The model is one file (GGUF, about 1 GB), fetched once into <the machine's DATA_DIR>/models when an app
that wants it first starts, and the same file for every app that names the same model. An app's AI_MODEL names
another: a file on this server, or the web address of one.

The model is loaded for one question and let go again, in a process of its own (`python -m iosuite_shared.localmodel`):
an answer takes a minute or so of the server's processor, and a model the processor cannot run takes that process
down, not the app.
"""
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from iosuite_shared import config as machine
from iosuite_shared.errors import Invalid

log = logging.getLogger("iosuite.localmodel")
# Qwen2.5 1.5B Instruct, 4-bit (Apache 2.0): small enough for a home server's processor, and it reads the languages
# a family's pages and mail come in
DEFAULT_MODEL = "https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf"
CONTEXT = 8192     # tokens the model looks at: the text and its answer
ANSWER = 1800      # tokens of the answer at most
_fetching: dict = {}   # model file: the lock held while it is fetched
_failed: dict = {}     # model file: why it could not be fetched, when it could not
_guard = threading.Lock()


def runtime() -> bool:
    """Whether llama-cpp-python is installed here."""
    return importlib.util.find_spec("llama_cpp") is not None


class Model:
    """One app's use of the model: on() is the app's switch, named() its AI_MODEL ("" for the suite's own model),
    timeout() how many seconds one question may take."""

    def __init__(self, on, named, timeout=lambda: 300):
        self.on, self.named, self.timeout = on, named, timeout

    def file(self) -> Path:
        """Where the model is, or is to be: AI_MODEL as a file on this server, else <DATA_DIR>/models/<the name in its address>."""
        m = self.named() or DEFAULT_MODEL
        if not re.match(r"https?://", m, re.I):
            return Path(m).expanduser()
        return machine.DATA_DIR / "models" / (m.split("?")[0].rstrip("/").rsplit("/", 1)[-1] or "model.gguf")

    def _lock(self) -> threading.Lock:
        with _guard:
            return _fetching.setdefault(str(self.file()), threading.Lock())

    def state(self) -> str:
        """"off" (the app's switch, or the runtime is not installed), "ready", "fetching" (the model is on its way) or "missing"."""
        if not self.on() or not runtime():
            return "off"
        if self.file().is_file():
            return "ready"
        return "fetching" if self._lock().locked() else "missing"

    def available(self) -> bool:
        return self.state() == "ready"

    def why_not(self) -> str:
        """For somebody whose text was not read: what stands between this server and reading it with AI."""
        s = self.state()
        if s == "fetching":
            return "The AI model is still being fetched to this server: try again in a few minutes."
        if s == "missing":
            return f"The AI model could not be fetched to this server ({_failed.get(str(self.file())) or 'see the log'})."
        return ""

    def fetch(self) -> None:
        """Fetches the model when it is not there yet (once, at the start, off the request path). The file appears
        under its name only when it is whole."""
        m = self.named() or DEFAULT_MODEL
        dest, lock = self.file(), self._lock()
        if self.state() == "off" or dest.is_file() or not re.match(r"https?://", m, re.I) or not lock.acquire(blocking=False):
            return
        part = dest.with_name(dest.name + ".part")
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            log.info("Fetching the AI model %s (once; about 1 GB)", m)
            req = urllib.request.Request(m, headers={"User-Agent": "ioSuite"})
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
                if r.read(4) != b"GGUF":
                    raise ValueError("that address does not give a GGUF model")
                f.write(b"GGUF")
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            os.replace(part, dest)
            _failed.pop(str(dest), None)
            log.info("The AI model is in place: %s", dest)
        except (OSError, ValueError) as e:
            _failed[str(dest)] = str(getattr(e, "reason", e))[:200]
            log.warning("The AI model could not be fetched (%s): the apps go without it", _failed[str(dest)])
            part.unlink(missing_ok=True)
        finally:
            lock.release()

    def start(self) -> None:
        """At the app's start: the model on its way in the background, where it is wanted and not there."""
        if self.state() == "missing":
            threading.Thread(target=self.fetch, name="ai-model", daemon=True).start()

    def ask(self, system: str, head: str, text: str, schema: dict, anchor: str = "") -> dict | None:
        """The model's answer as the schema's object, from a process of its own; None when it gave none. head: one
        line said before the text. A text longer than the model takes in is cut at its end, or (anchor: a regular
        expression) begins a little before its first line that starts so. Invalid when the model cannot be asked."""
        ask = {"system": system, "head": head, "text": text, "schema": schema, "anchor": anchor}
        try:
            p = subprocess.run([sys.executable, "-m", "iosuite_shared.localmodel", str(self.file())], input=json.dumps(ask).encode(),
                               capture_output=True, timeout=self.timeout(), cwd=str(Path(__file__).resolve().parent.parent))  # the program folder: -m is found from there
        except subprocess.TimeoutExpired as e:
            raise Invalid("Reading that with AI took too long on this server") from e
        except OSError as e:
            raise Invalid("The AI model could not be started on this server") from e
        if p.returncode != 0:
            log.warning("The AI model stopped with %s: %s", p.returncode, p.stderr.decode("utf-8", "replace")[-400:])
            return None
        try:
            got = json.loads(p.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        except (ValueError, IndexError):
            return None
        return got if isinstance(got, dict) else None


def words(s: str) -> list[str]:
    return re.findall(r"[^\W_]+", s.lower())


def grounded(line: str, text_words: set[str]) -> bool:
    """Whether a line is the text's own: a small model sometimes writes what such a text usually says, not what this
    one does. text_words: set(words(the text))."""
    w = words(line)
    return bool(w) and sum(1 for x in w if x in text_words) >= 0.8 * len(w)


# ---- the process that holds the model: `python -m iosuite_shared.localmodel <model file>`, the question as JSON on stdin, the answer on stdout

def window(lines: list[str], count, budget: int, anchor: str = "") -> str:
    """The part of a text the model can take in: all of it when it fits, else from a little before its first line
    that starts as anchor says (or from the top), as many lines as fit."""
    if count("\n".join(lines)) <= budget:
        return "\n".join(lines)
    start = next((i for i, ln in enumerate(lines) if re.match(anchor, ln.lstrip("# *_"), re.I)), 0) if anchor else 0
    out: list[str] = []
    used = 0
    for ln in lines[max(0, start - 25):]:
        used += count(ln) + 1
        if used > budget:
            break
        out.append(ln)
    return "\n".join(out)


def main() -> None:
    from llama_cpp import Llama

    ask = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    llm = Llama(model_path=sys.argv[1], n_ctx=CONTEXT, n_threads=max(1, (os.cpu_count() or 2) - 1), verbose=False)
    count = lambda s: len(llm.tokenize(s.encode("utf-8"), add_bos=False))  # noqa: E731
    text = window(ask["text"].split("\n"), count, CONTEXT - ANSWER - count(ask["system"]) - 200, ask.get("anchor") or "")
    r = llm.create_chat_completion(
        messages=[{"role": "system", "content": ask["system"]}, {"role": "user", "content": f"{ask['head']}\n\n{text}"}],
        response_format={"type": "json_object", "schema": ask["schema"]}, temperature=0, max_tokens=ANSWER)
    sys.stdout.write("\n" + json.dumps(json.loads(r["choices"][0]["message"]["content"])) + "\n")


if __name__ == "__main__":
    main()
