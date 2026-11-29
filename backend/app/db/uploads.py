# Uploads: text pulled out of an attached file (services/extract.py), kept until the message that
# uses it is sent. A job copies what it needs, so uploads expire a day after they're made (TTL index).
import uuid

from .client import now, uploads

__all__ = ['add_upload', 'get_uploads']


async def add_upload(user_id: str, filename: str, sources: list[dict], chars: int) -> str:
    doc = {"_id": uuid.uuid4().hex, "user_id": user_id, "filename": filename, "sources": sources,
           "chars": chars, "created_at": now()}
    await uploads.insert_one(doc)
    return doc["_id"]


async def get_uploads(user_id: str, upload_ids: list[str]) -> list[dict] | None:
    """The user's uploads in the order asked for, or None if any is missing (or not theirs)."""
    found = {doc["_id"]: doc async for doc in uploads.find({"_id": {"$in": upload_ids}, "user_id": user_id})}
    if len(found) != len(set(upload_ids)):
        return None
    return [found[i] for i in dict.fromkeys(upload_ids)]
