"""What goes when a photo leaves the library for good (the trash emptied, a person's library taken out of ioPix):
its rows in the library, and everything ioPix keeps about it.

- drop_rows(con, ids): inside the caller's transaction, the photo's row and every row about it (camera, position,
  video, credits, properties, tags, faces, versions); it is cleared as a tag's or a folder's picture.
- forget(ids): favorites, albums, AI results, face vectors, look-alike pairs, the consistency report, search
  embeddings, offers.
The files are the caller's to remove, after the rows: a refused write then changes nothing.
"""
import logging

from iopix import config, events
from iopix.data import appdb
from iopix.library.db import chunked
from iopix.ai import semantic

log = logging.getLogger("iopix.photos.deletion")
PHOTO_TABLES = ("pix_photo_camera", "pix_photo_positions", "pix_photo_video", "pix_photo_credits", "pix_photo_properties", "pix_photo_tags", "pix_faces")
VIEWER_TABLES = (("pix_favorite_photos", "photo_id"), ("pix_album_photos", "photo_id"), ("pix_ai_scans", "photo_id"), ("pix_ai_quality", "photo_id"),
                 ("pix_ai_text", "photo_id"), ("pix_ai_face_count", "photo_id"), ("pix_ai_objects", "photo_id"), ("pix_ai_descriptions", "photo_id"), ("pix_ai_looks", "photo_id"), ("pix_ai_face_ages", "photo_id"),
                 ("pix_ai_face_embeddings", "photo_id"), ("pix_ai_person_references", "photo_id"), ("pix_metadata_check", "photo_id"), ("pix_image_data_checksums", "photo_id"), ("pix_quality_accepted", "photo_id"),
                 ("pix_ai_similar_photos", "photo_id"), ("pix_ai_similar_photos", "similar_photo_id"), ("pix_face_rejections", "photo_id"), ("pix_offers", "photo_id"))


def drop_rows(con, ids: list):
    """Every row of these photos in the library, inside the caller's transaction: the photo's row and the rows that hang from it."""
    ids = [int(i) for i in ids]
    for part in chunked(ids, 300):
        chunk = ",".join(map(str, part))
        for t in PHOTO_TABLES:
            con.execute(f"DELETE FROM {t} WHERE photo_id IN ({chunk})")
        con.execute(f"DELETE FROM pix_photo_versions WHERE photo_id IN ({chunk}) OR original_id IN ({chunk})")  # the links to its versions
        con.execute(f"UPDATE pix_tags SET cover_id = NULL WHERE cover_id IN ({chunk})")
        con.execute(f"UPDATE pix_folders SET cover_id = NULL WHERE cover_id IN ({chunk})")
        con.execute(f"DELETE FROM pix_photos WHERE id IN ({chunk})")


def forget(ids: list):
    """Everything the viewer keeps about these photos."""
    if not ids:
        return
    with appdb.writer() as con:
        for part in chunked(ids, 300):
            chunk = ",".join(str(int(x)) for x in part)
            for table, col in VIEWER_TABLES:
                con.execute(f"DELETE FROM {table} WHERE {col} IN ({chunk})")
    events.offers_changed()  # an offer of one of them went with it
    try:
        semantic.remove_ids(ids)
    except Exception as e:
        log.warning("search embeddings of deleted photos were not removed: %s", e)
    for pid in ids:  # thumbnails, previews and what is cut from them: <kind>/<id % 256>/<id>-<stamp>....jpg
        for d in ("t", "p", "c", "s", "vf"):
            folder = config.CACHE_DIR / d / f"{int(pid) % 256:02x}"
            for f in folder.glob(f"{int(pid)}-*.jpg") if folder.exists() else []:
                try:
                    f.unlink()
                except OSError:
                    pass
