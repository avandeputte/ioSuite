"""The Tesserae this machine runs: started beside the copy, watched, started again when it ends, stopped with the app.

One thread does it all, in this order, for as long as the app runs: put the program in place when the version the
suite names is not there (iostart/tesserae/program.py), start it, wait until it answers, give it its admin password when it
has none (iostart/tesserae/client.py: set_up), then wait for it to end. One that ends is started again, a little later each
time it ends soon after its start. What it writes goes to the copy's log (the logger iostart.tesserae.server), and the last
lines are kept for the app's page.

Nothing runs when Tesserae is elsewhere (the setting ADDRESS): the thread only looks whether it answers.
"""
import collections
import logging
import os
import signal
import subprocess
import threading
import time

from iostart.tesserae import category, client, config, keys, program, public, weather, widgets

log = logging.getLogger("iostart.tesserae.runner")
out = logging.getLogger("iostart.tesserae.server")
START_S = 180        # how long a start may take before it is given up (the first one makes Tesserae's folders)
LOOK_S = 30          # how often a Tesserae elsewhere is looked at
SOON_S = 60          # one that ends within this of its start waits longer before the next
AGAIN_S = 5          # the shortest wait before one that ended is started again


class Runner:
    def __init__(self):
        self.stage = "off"         # off | installing | starting | up | down | failed | elsewhere
        self.step = ""             # what is being done now, in words
        self.error = ""            # why it is down or failed
        self.since = time.time()
        self.lines = collections.deque(maxlen=120)
        self.proc = None
        self._stop, self._wake = threading.Event(), threading.Event()
        self._thread = None
        self._again = False
        self._new_password = False
        self.updating = ""         # the newer version being put in place, while the one that runs goes on
        self.update_error = ""

    # ---- what the app calls
    def start(self):
        if self._thread and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="tesserae", daemon=True)
        self._thread.start()
        return self

    def close(self):   # iosuite_shared.application closes what `start` returned as the app stops
        """Asked to end, then made to: the copy does not wait long for it."""
        self._stop.set()
        self._wake.set()
        self._end(patience=(3, 1))

    def restart(self, reinstall: bool = False, new_password: bool = False):
        """Start it again now; `reinstall`: with its program put in place again first (its data stays);
        `new_password`: with its admin password cleared first (Tesserae's own `--reset-password`), so the suite
        makes a new one as it comes up: for when nobody knows it any more."""
        if reinstall:
            program.forget()
        self._new_password = self._new_password or new_password
        self._again = True
        self._wake.set()
        self._end()

    def update(self, version: str):
        """Move to this newer version of Tesserae: put in place beside the one that runs, which goes on until the
        new one is whole and is then replaced by it (its data stays). One that cannot be put in place changes
        nothing."""
        if self.updating:
            return
        self.updating, self.update_error = version, ""
        threading.Thread(target=self._update, args=(version,), name="tesserae-update", daemon=True).start()

    def _update(self, version: str):
        try:
            self._say(f"Putting Tesserae {version} in place")
            program.install(self._say, version)
        except (program.Failed, OSError) as e:
            self.update_error = f"Tesserae {version} could not be put in place, so {program.current()} runs on. {e}"
            log.error("%s", self.update_error)
            return
        finally:
            self.updating = ""
        self._say(f"Starting Tesserae {version}")
        self.restart()

    def state(self) -> dict:
        return {"stage": self.stage, "step": self.step, "error": self.error, "since": int(self.since),
                "version": program.current(), "updating": self.updating, "updateError": self.update_error, "pid": self.proc.pid if self.proc and self.proc.poll() is None else None,
                "lines": list(self.lines)[-40:]}

    # ---- the thread
    def _set(self, stage: str, step: str = "", error: str = ""):
        if stage != self.stage:
            self.since = time.time()
        self.stage, self.step, self.error = stage, step, error

    def _say(self, text: str):
        self.step = text
        self.lines.append(text)
        log.info("%s", text)

    def _loop(self):
        soon = 0
        while not self._stop.is_set():
            self._wake.clear()
            self._again = False
            if client.elsewhere():
                self._elsewhere()
                continue
            began = time.time()
            try:
                if not program.ready():
                    self._set("installing", "Putting Tesserae in place")
                    program.install(self._say)
                if self._new_password:
                    self._clear_password()
                program.tidy()
                weather.point()
                category.point()
                public.point()
                self._set("starting", "Starting Tesserae")
                self._spawn()
                self._until_up()
                self._set("up")
                try:
                    client.set_up()
                    widgets.install()
                except client.Away as e:
                    self.error = str(e)
                code = self._until_gone()
                if self._stop.is_set():
                    break
                if not self._again:
                    self._set("down", error=f"Tesserae ended (exit code {code})")
                    log.warning("Tesserae ended (exit code %s); starting it again", code)
            except (program.Failed, client.Away, OSError) as e:
                self._end()
                self._set("failed", error=str(e))
                log.error("Tesserae: %s", e)
            if self._again or self._stop.is_set():
                soon = 0
                continue
            soon = soon + 1 if time.time() - began < SOON_S else 0
            self._wake.wait(min(600, AGAIN_S * 2 ** min(soon, 7)) if self.stage != "failed" else min(1800, 12 * AGAIN_S * 2 ** min(soon, 5)))
        self._end()
        self._set("off")

    def _elsewhere(self):
        self._end()
        ok = client.up()
        self._set("elsewhere", error="" if ok else f"Tesserae does not answer at {client.elsewhere()}")
        self._wake.wait(LOOK_S)

    def _clear_password(self):
        self._new_password = False
        self._say("Clearing its admin password")
        try:
            got = subprocess.run([*program.command(config.PORT_OF_TESSERAE), "--reset-password"], cwd=str(program.source()), env=program.run_env(),
                                 capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            raise client.Away("Tesserae's admin password could not be cleared: its program did not answer") from None
        if got.returncode != 0:
            raise client.Away("Tesserae's admin password could not be cleared: " + (got.stderr or got.stdout).strip()[-300:])
        keys.put(keys.PASSWORD, "")
        client.forget()

    def _spawn(self):
        self._kill_left_behind()
        (config.HOME / "data").mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(program.command(config.PORT_OF_TESSERAE), cwd=str(program.source()), env=program.run_env(),
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                     start_new_session=True, preexec_fn=program.ends_with_the_copy)
        (config.HOME / "pid").write_text(str(self.proc.pid))
        threading.Thread(target=self._read, args=(self.proc,), name="tesserae-log", daemon=True).start()

    def _read(self, proc):
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                self.lines.append(line)
                out.info("%s", line)

    def _until_up(self):
        until = time.time() + START_S
        while time.time() < until and not self._stop.is_set() and not self._again:
            if self.proc.poll() is not None:
                raise client.Away("Tesserae ended as it started (exit code %s): %s" % (self.proc.returncode, " / ".join(list(self.lines)[-3:])))
            if client.up(2):
                return
            time.sleep(0.5)
        if not self._stop.is_set() and not self._again:
            raise client.Away(f"Tesserae did not answer on port {config.PORT_OF_TESSERAE} within {START_S // 60} minutes")

    def _until_gone(self):
        looked = time.time()
        while self.proc.poll() is None and not self._stop.is_set() and not self._again:
            self._wake.wait(1)
            self._wake.clear()
            if time.time() - looked > 20:   # its address for people was changed in the settings: it reads it as it starts
                looked = time.time()
                if public.due():
                    log.info("Tesserae's own address was changed: starting it again")
                    self._again = True
        if self.proc.poll() is None:
            self._end()
        return self.proc.returncode if self.proc else None

    def _end(self, patience=(8, 5)):
        """End the process and what it started (the browser): asked first, then made to."""
        proc = self.proc
        if proc is None or proc.poll() is not None:
            return
        for sig, wait in ((signal.SIGTERM, patience[0]), (signal.SIGKILL, patience[1])):
            try:
                os.killpg(proc.pid, sig)
            except (OSError, ProcessLookupError):
                break
            try:
                proc.wait(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue

    def _kill_left_behind(self):
        """A Tesserae a copy that was killed left running holds the port: ended, when it is ours (started from the
        program folder)."""
        try:
            pid = int((config.HOME / "pid").read_text().strip())
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                ours = str(config.HOME).encode() in f.read()
        except (OSError, ValueError):
            return
        if not ours:
            return
        log.info("ending the Tesserae an earlier copy left running (pid %s)", pid)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(pid, sig)
            except (OSError, ProcessLookupError):
                return
            for _ in range(50):
                if not _alive(pid):
                    return
                time.sleep(0.1)


def _alive(pid: int) -> bool:
    """Whether the process still runs (one that ended and waits to be collected does not)."""
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[-1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


RUNNER = Runner()
