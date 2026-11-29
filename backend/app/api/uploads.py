# Attached files: the text is pulled out here (services/extract.py) and stored, and the message
# that's sent next names the upload by id (ChatRequest.attachment_ids). Small files go straight into
# the chat message; long ones are read in parts by a background job (services/jobs.py).
import asyncio

from fastapi import APIRouter, Depends, HTTPException, UploadFile

from app import db
from app.api.auth import current_user
from app.core.config import CHUNK_CHARS, LONG_INPUT_CHARS, LONG_INPUT_MAX_CHARS, UPLOAD_MAX_MB
from app.core.logs import get_logger
from app.services import chunking, extract

log = get_logger("uploads")

router = APIRouter(prefix="/Assistant/api/uploads", tags=["uploads"])


@router.post("")
async def upload(file: UploadFile, user: dict = Depends(current_user)):
    max_bytes = UPLOAD_MAX_MB * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Files can be at most {UPLOAD_MAX_MB} MB.")
    if not data:
        raise HTTPException(status_code=400, detail="That file is empty.")
    filename = (file.filename or "file").rsplit("/", 1)[-1][:200]
    try:
        # PDFs and spreadsheets take a moment to parse on the Pi; keep the server responsive
        sources = await asyncio.to_thread(extract.extract, filename, data, LONG_INPUT_MAX_CHARS)
    except extract.TooLong as e:
        raise HTTPException(status_code=413, detail=str(e))
    except extract.ExtractError as e:
        raise HTTPException(status_code=415, detail=str(e))
    chars = sum(len(s.text) for s in sources)
    upload_id = await db.add_upload(user["id"], filename, [s.as_dict() for s in sources], chars)
    parts = chunking.count(sources, CHUNK_CHARS) if chars > LONG_INPUT_CHARS else 0
    log.info("upload %s for %s: %d KB -> %d chars (%d parts)", filename, user["username"], len(data) // 1024,
             chars, parts)
    return {"id": upload_id, "filename": filename, "chars": chars, "parts": parts}
