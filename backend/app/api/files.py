# Downloads of files the assistant made (PDFs: services/pdf.py, tools/documents.py).
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from app import db
from app.api.auth import current_user

router = APIRouter(prefix="/Assistant/api/files", tags=["files"])


@router.get("/{file_id}")
async def download(file_id: str, user: dict = Depends(current_user)):
    doc = await db.get_file(user["id"], file_id)
    if not doc:
        raise HTTPException(status_code=404, detail="File not found")
    name = doc["filename"]
    ascii_name = name.encode("ascii", "ignore").decode().replace('"', "") or "file.pdf"
    return Response(bytes(doc["data"]), media_type=doc["content_type"], headers={
        "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, max-age=86400",
    })
