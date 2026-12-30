"""The gates the editing endpoints pass before they write: face detection needs its model, and an
organize operation's failures become the HTTP answers the pages expect (409 for a refusal, 500 for a
rolled-back change)."""
from fastapi import HTTPException

from iopix.ai import models as dlmodels
from iopix.library.db import LibraryError
from iopix.faces import facedetect
from iopix.runtime import DB_ERRORS


def face_detect_allowed():
    if not facedetect.available():
        raise HTTPException(409, f"Face detection needs the {dlmodels.REGISTRY[dlmodels.chosen('face_detector')]['label']} model: download it in Settings › AI")


def run_organize(fn, *args):
    try:
        return fn(*args)
    except LibraryError as e:
        raise HTTPException(409, str(e))
    except DB_ERRORS as e:
        raise HTTPException(500, f"The change failed and was rolled back: {e}")
