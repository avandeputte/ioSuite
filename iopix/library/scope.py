"""What a request may name: the photos, folders, faces and tags of the library it is for, and no other.

A photo, a folder, a face or a tag reaches the server as a number, and the numbers are one series for every library
(they share the tables, library/tables.py). The pages only ever show the numbers of the library on screen, but a
request can carry any number. So every route (and every MCP tool) that takes one asks here before it reads or
changes anything by it, and what is not in the library the request is for (iopix/libraries.py) is treated exactly as
what does not exist: left out of a list, NotHere (a 404) for a single one. That is the whole of the rule that keeps a
person's own library theirs: an editor of the family's library cannot name a photo of somebody's own, and nobody can
name the family's photos, or another person's, from their own library.

Tags are the one thing two libraries share: the family's tags and people can be put on a person's own photos, so
`tags` lets the family's and the library's own through, and `own_tags` only those the library may change (the
family's in the family's library, a person's own in theirs).

Work that is not a request (the scanner, the background jobs) names photos it found itself and does not ask; when it
holds photos of several libraries it takes them one library at a time (by_library).
"""
from iopix import libraries
from iopix.library import db as libdb
from iopix.library.db import LibraryError, in_chunks

# a photo's library folder: its folder's, or (a photo in the trash has no folder any more) the one its trash record names
_OF_ROOT = ("LEFT JOIN pix_folders f ON f.id = p.folder_id LEFT JOIN pix_trash t ON t.photo_id = p.id "
            "JOIN pix_roots r ON r.id = COALESCE(f.root_id, t.root_id)")
_SQL = {
    "photo": f"SELECT p.id FROM pix_photos p {_OF_ROOT} WHERE r.owner_id = ? AND p.id IN ({{ids}})",
    "folder": "SELECT f.id FROM pix_folders f JOIN pix_roots r ON r.id = f.root_id WHERE r.owner_id = ? AND f.id IN ({ids})",
    "face": f"SELECT x.id FROM pix_faces x JOIN pix_photos p ON p.id = x.photo_id {_OF_ROOT} WHERE r.owner_id = ? AND x.id IN ({{ids}})",
    "own tag": "SELECT id FROM pix_tags WHERE owner_id = ? AND id IN ({ids})",
    "tag": "SELECT id FROM pix_tags WHERE owner_id IN (0, ?) AND id IN ({ids})",
}


class NotHere(LibraryError):
    """Named in a request, and not in the library the request is for: for the asker it does not exist."""


def _numbers(ids) -> list:
    try:
        return [int(i) for i in ids or []]
    except (TypeError, ValueError):
        raise LibraryError("Photos, folders, faces and tags are named by their numbers.")


def _here(kind: str, ids) -> list:
    """The numbers among `ids` that are this kind of thing in the current library, in the order given."""
    ids = _numbers(ids)
    if not ids:
        return []
    with libdb.reader() as con:
        found = {r[0] for r in in_chunks(con, _SQL[kind], ids, params_before=(libraries.current.get(),), size=2000)}
    return [i for i in ids if i in found]


def _one(kind: str, number) -> int:
    kept = _here(kind, [number])
    if not kept:
        raise NotHere(f"There is no such {kind.replace('own ', '')} in this library.")
    return kept[0]


def photos(ids) -> list:
    """The photos among these numbers that are in the library the request is for (in its trash too)."""
    return _here("photo", ids)


def photo(number) -> int:
    return _one("photo", number)


def folders(ids) -> list:
    return _here("folder", ids)


def folder(number) -> int:
    return _one("folder", number)


def faces(ids) -> list:
    """The faces among these numbers that are on photos of the library the request is for."""
    return _here("face", ids)


def face(number) -> int:
    return _one("face", number)


def tags(ids) -> list:
    """The tags among these numbers that the library can use: the family's, and its own."""
    return _here("tag", ids)


def tag(number) -> int:
    return _one("tag", number)


def own_tags(ids) -> list:
    """The tags among these numbers that the library may change: the family's in the family's library, a person's
    own in theirs."""
    return _here("own tag", ids)


def own_tag(number) -> int:
    return _one("own tag", number)


def library_of(photo_ids) -> dict:
    """{photo: the library it is in} for those of these photos the library knows."""
    ids = _numbers(photo_ids)
    if not ids:
        return {}
    with libdb.reader() as con:
        return {pid: int(owner) for pid, owner in in_chunks(con, f"SELECT p.id, r.owner_id FROM pix_photos p {_OF_ROOT} WHERE p.id IN ({{ids}})", ids, size=2000)}


def by_library(photo_ids) -> dict:
    """{library: its photos among these, in the order given}: for work that holds photos of several libraries (a
    queue of sidecars to rewrite, the faces a detection run found) and does to each library's what it does for its
    own, under `libraries.use(library)`."""
    whose = library_of(photo_ids)
    out = {}
    for pid in _numbers(photo_ids):
        if pid in whose:
            out.setdefault(whose[pid], []).append(pid)
    return dict(sorted(out.items()))
