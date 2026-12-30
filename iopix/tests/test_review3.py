"""The lower findings of the code review of 10 November 2026 that need no library: making a backup is a POST, every
route carries its access marker (tests/test_access.py holds the table)."""
from fastapi.routing import APIRoute

from iopix import access
from iopix.routes import backup, images, organize


def test_a_backup_is_made_by_a_post():
    """It writes a dump of hundreds of megabytes: a link or an image on another site cannot start one."""
    routes = [r for r in backup.router.routes if isinstance(r, APIRoute)]
    assert [(r.path, sorted(r.methods)) for r in routes] == [("/api/backup", ["POST"])]
    assert access.declared(routes[0])[0] == "admin"


def test_the_video_and_share_routes_declare_their_access():
    paths = {r.path: r for mod in (images, organize) for r in mod.router.routes if isinstance(r, APIRoute)}
    for p in ("/video/{photo_id}/frame", "/video/{photo_id}.mp4", "/share"):
        assert access.declared(paths[p]) is not None, p
