# Files the assistant made for the user (PDFs, services/pdf.py), downloaded from /Assistant/api/files/{id}.
# Kept until their conversation is deleted; a PDF of a long reply is a few hundred KB.
import uuid

from bson import Binary

from .client import files, now

__all__ = ['add_file', 'get_file', 'delete_conversation_files']


async def add_file(user_id: str, conversation_id: str, filename: str, content_type: str, data: bytes) -> str:
    doc = {"_id": uuid.uuid4().hex, "user_id": user_id, "conversation_id": conversation_id,
           "filename": filename, "content_type": content_type, "size": len(data), "data": Binary(data),
           "created_at": now()}
    await files.insert_one(doc)
    return doc["_id"]


async def get_file(user_id: str, file_id: str) -> dict | None:
    return await files.find_one({"_id": file_id, "user_id": user_id})


async def delete_conversation_files(user_id: str, conversation_id: str) -> None:
    await files.delete_many({"user_id": user_id, "conversation_id": conversation_id})
