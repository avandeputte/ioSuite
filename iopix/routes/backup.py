"""Backups: a download of ioPix's own data (its database, the library included, and the content-search index)."""
import shutil
import time
import zipfile

from fastapi import APIRouter
from fastapi.responses import FileResponse

from iopix import access, config
from iopix.data import appdb

router = APIRouter()

BACKUP_DIR = config.DATA_DIR / "db-backups"
KEEP_BACKUPS = 10


@router.post("/api/backup", dependencies=[access.admin])
def api_backup():
    """Make a backup and send it: a dump of ioPix's database (the library, albums, favourites, settings and the
    analysis results) plus the content-search index. Admins only; the copy is also kept in db-backups, the newest
    KEEP_BACKUPS of them. A POST, since it writes a dump of hundreds of megabytes: a link on another site cannot
    start one."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dst = BACKUP_DIR / f"iopix-backup-{stamp}.zip"
    tmp = BACKUP_DIR / f".snap-{stamp}"
    tmp.mkdir(exist_ok=True)
    try:
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
            appdb.dump(tmp / "iopix.sql")
            z.write(tmp / "iopix.sql", "iopix.sql")
            for f in sorted(config.DATA_DIR.glob("embeddings*.npz")) + sorted(config.DATA_DIR.glob("embeddings*.npz.complete")):
                z.write(f, f.name)
            z.writestr("README.txt", "ioPix backup. Restore by stopping ioPix, loading iopix.sql into its MariaDB database "
                       "(mariadb <database> < iopix.sql: the library, albums, favourites, settings, and the analysis results: sharpness, "
                       "text, objects, captions, consistency report) and copying embeddings*.npz (the content-search index) into its data folder. "
                       "The photos and their sidecars are not in it: they are the photo folders themselves.\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    for old in sorted(BACKUP_DIR.glob("iopix-backup-*.zip"))[:-KEEP_BACKUPS]:
        old.unlink(missing_ok=True)
    return FileResponse(dst, media_type="application/zip", filename=dst.name, content_disposition_type="attachment")
