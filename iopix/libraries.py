"""Whose library a piece of work is about: the family's, or one person's own.

ioPix holds the family's library and, beside it, a library of their own for each person who uses one. They share
the tables (a library folder says whose it is, library/tables.py), the family's tags and people, and nothing else:
each has its own folders on the server, its own search index and its own version.

Every request and every background pass runs for one library, named by `current`: 0 for the family's, an
account's id for that person's. The search index, the library's folders, its tags and its version are all asked for
the current library, so a page that shows the family's photos never reads a person's own, and the other way round.
Background work that nobody set a library for is the family's. Nothing here knows HTTP: main sets `current` for a
request (the page's Family / Mine switch) and says who asks; an image address in a page carries no such choice,
so a photo named by its number alone is looked for in the family's library and then in the asker's own (readable()).
"""
import contextlib
import contextvars
import sqlite3
import threading
import weakref
from collections.abc import MutableMapping
from pathlib import Path
from urllib.parse import quote

from iopix import config

FAMILY = 0
current: contextvars.ContextVar = contextvars.ContextVar("iopix_library", default=FAMILY)
asker: contextvars.ContextVar = contextvars.ContextVar("iopix_asker", default=None)  # the account a request is from (its id); None: a visitor, or background work
# the page, app or tool a request is from: the id an open page gives itself and sends with every call, else what kind
# of caller it is. "": background work (a job, the file scanner). A change to a library records it (library/tables.py),
# so a page can tell its own changes from someone else's.
client: contextvars.ContextVar = contextvars.ContextVar("iopix_client", default="")
INDEX_DIR = config.DATA_DIR / "index-personal"  # the search indexes of the personal libraries: <account id>.db


@contextlib.contextmanager
def use(library: int):
    """Run the block for this library (0: the family's)."""
    token = current.set(int(library or FAMILY))
    try:
        yield
    finally:
        current.reset(token)


def index_path(library: int = None) -> Path:
    """The search index of a library: the current one when none is named."""
    lib = current.get() if library is None else int(library)
    return config.INDEX_DB if lib == FAMILY else INDEX_DIR / f"{lib}.db"


def key(name: str) -> str:
    """The name something kept per library goes under: the name itself for the family's library, `name.<account id>`
    for a person's own (a note in pix_state, a cache entry)."""
    lib = current.get()
    return name if lib == FAMILY else f"{name}.{lib}"


def readable() -> list:
    """The libraries a photo named by its number alone may be read from: the one the request is for and, when that
    is the family's (an <img> address says nothing else), the asker's own once it has been started. Never another
    person's."""
    here, who = current.get(), asker.get()
    if here == FAMILY and who and index_path(who).exists():
        return [here, int(who)]
    return [here]


def known() -> list:
    """Every library that has a search index, the family's first: what work for the whole server goes through."""
    people = sorted(int(p.stem) for p in INDEX_DIR.glob("*.db") if p.stem.isdigit())
    return ([FAMILY] if config.INDEX_DB.exists() else []) + people


def grouped(rows, of=None) -> list:
    """[(library, its rows)] for rows that say which library they are of (under "library", or as of(row) tells; one
    that says none is of the current library), in the order the libraries first appear."""
    here, out = current.get(), {}
    for r in rows:
        lib = of(r) if of else r.get("library")
        out.setdefault(here if lib is None else int(lib), []).append(r)
    return list(out.items())


def every_index():
    """A read-only connection to the index of each library that has one, the family's first, each closed as the
    next is asked for: for the background jobs, which work on photos by id, whichever library they are in."""
    for path in (config.INDEX_DB, *sorted(INDEX_DIR.glob("*.db"))):
        if not path.exists():
            continue
        con = sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True)
        try:
            yield con
        finally:
            con.close()


_kept = weakref.WeakSet()  # every Each: what forget() empties


def forget(library: int):
    """A person's library is gone, or its index was taken away: what the modules remember about it is dropped (it
    is all made again if that library is opened once more) and its index file removed."""
    lib = int(library)
    if lib == FAMILY:
        return
    for each in list(_kept):
        each.drop(lib)
    for suffix in ("", "-wal", "-shm"):
        Path(str(index_path(lib)) + suffix).unlink(missing_ok=True)


class Each:
    """A value of its own for each library, made the first time that library asks for it: what a module used to keep
    once (what the index was last built from, the writes it has not taken in yet) when there was one library."""

    def __init__(self, make):
        self._make, self._by, self._lock = make, {}, threading.Lock()
        _kept.add(self)

    def drop(self, library: int):
        with self._lock:
            self._by.pop(int(library), None)

    def __call__(self, library: int = None):
        lib = current.get() if library is None else int(library)
        with self._lock:
            if lib not in self._by:
                self._by[lib] = self._make()
            return self._by[lib]

    def known(self) -> list:
        """The libraries that have asked so far."""
        with self._lock:
            return sorted(self._by)


class Own(MutableMapping):
    """A dict that is each library's own: every read and write goes to the current library's. What a module keeps
    about "the library" (the state the pages poll, what the index was built from) is kept in one of these."""

    def __init__(self, make=dict):
        self._each = Each(make)

    def __getitem__(self, key): return self._each()[key]
    def __setitem__(self, key, value): self._each()[key] = value
    def __delitem__(self, key): del self._each()[key]
    def __iter__(self): return iter(self._each())
    def __len__(self): return len(self._each())


def thread(target, *args, name: str = None) -> threading.Thread:
    """A daemon thread that works for the library its starter works for (a plain thread starts for the family's)."""
    ctx = contextvars.copy_context()
    return threading.Thread(target=ctx.run, args=(target, *args), name=name, daemon=True)
