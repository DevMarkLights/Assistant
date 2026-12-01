# Long-input jobs (services/jobs.py): a long message or attached file read in parts in the
# background. A job holds its parts, how many are done, the running notes and its status:
#   queued -> running -> done | failed | cancelled   (failed can go back to queued: Retry)
# The server working on a job keeps renewing lease_until; a job whose lease ran out (its server
# restarted) is picked up again by the scheduler, from the last finished part.
import uuid
from datetime import timedelta

from pymongo import ReturnDocument

from .client import jobs, now

__all__ = ['new_job_id', 'job_out', 'add_job', 'get_job', 'jobs_by_ids', 'claim_job', 'renew_job_lease', 'save_job_progress',
           'set_job_status', 'stale_jobs', 'delete_conversation_jobs']

ACTIVE = ["queued", "running"]


def _lease(seconds: float):
    return now() + timedelta(seconds=seconds)


def job_out(doc: dict) -> dict:
    """What the frontend sees: no parts or notes."""
    return {"id": doc["_id"], "conversation_id": doc["conversation_id"], "exchange_id": doc["exchange_id"],
            "label": doc["label"], "status": doc["status"], "done": doc["done"], "total": len(doc["parts"]),
            "error": doc.get("error")}


def new_job_id() -> str:
    return uuid.uuid4().hex


async def add_job(user_id: str, job_id: str, conversation_id: str, exchange_id: str, request: str, label: str,
                  parts: list[str], lease_seconds: float, pdf: bool = False) -> dict:
    """pdf: the user asked for a PDF, so the answer is also saved as one (services/jobs.py)."""
    doc = {"_id": job_id, "pdf": pdf, "user_id": user_id, "conversation_id": conversation_id,
           "exchange_id": exchange_id, "request": request, "label": label, "parts": parts, "done": 0,
           "notes": "", "status": "queued", "error": None, "lease_until": _lease(lease_seconds),
           "created_at": now(), "updated_at": now()}
    await jobs.insert_one(doc)
    return doc


async def get_job(user_id: str, job_id: str, full: bool = False) -> dict | None:
    """full: the stored document (parts, notes); otherwise what the frontend sees."""
    doc = await jobs.find_one({"_id": job_id, "user_id": user_id})
    return doc if full or doc is None else job_out(doc)


async def jobs_by_ids(user_id: str, job_ids: list[str]) -> dict[str, dict]:
    cursor = jobs.find({"_id": {"$in": job_ids}, "user_id": user_id}, {"notes": 0})
    return {doc["_id"]: job_out(doc) async for doc in cursor}


async def claim_job(user_id: str, job_id: str, lease_seconds: float, stale_only: bool) -> dict | None:
    """Marks an active job running with a fresh lease; with stale_only, only if its lease ran out
    (so two servers never work on one job). Returns the full document, or None."""
    query = {"_id": job_id, "user_id": user_id, "status": {"$in": ACTIVE}}
    if stale_only:
        query["lease_until"] = {"$lt": now()}
    return await jobs.find_one_and_update(
        query, {"$set": {"status": "running", "lease_until": _lease(lease_seconds), "updated_at": now()}},
        return_document=ReturnDocument.AFTER)


async def renew_job_lease(user_id: str, job_id: str, lease_seconds: float) -> bool:
    result = await jobs.update_one({"_id": job_id, "user_id": user_id, "status": {"$in": ACTIVE}},
                                   {"$set": {"lease_until": _lease(lease_seconds)}})
    return result.matched_count == 1


async def save_job_progress(user_id: str, job_id: str, done: int, notes: str) -> bool:
    """False if the job was cancelled (or deleted) meanwhile: the runner then stops."""
    result = await jobs.update_one({"_id": job_id, "user_id": user_id, "status": "running"},
                                   {"$set": {"done": done, "notes": notes, "updated_at": now()}})
    return result.matched_count == 1


async def set_job_status(user_id: str, job_id: str, status: str, only_from: list[str],
                         lease_seconds: float | None = None, **fields) -> dict | None:
    """Moves a job to `status` if it's in one of `only_from`. Returns the updated full document."""
    update = {"status": status, "updated_at": now(), **fields}
    if lease_seconds is not None:
        update["lease_until"] = _lease(lease_seconds)
    return await jobs.find_one_and_update({"_id": job_id, "user_id": user_id, "status": {"$in": only_from}},
                                          {"$set": update}, return_document=ReturnDocument.AFTER)


async def stale_jobs() -> list[dict]:
    """Active jobs whose server stopped renewing their lease (scheduler only: all users)."""
    cursor = jobs.find({"status": {"$in": ACTIVE}, "lease_until": {"$lt": now()}}, {"user_id": 1})
    return [doc async for doc in cursor]


async def delete_conversation_jobs(user_id: str, conversation_id: str) -> list[str]:
    """Deletes the conversation's jobs; returns their ids (so running ones can be stopped)."""
    ids = [d["_id"] async for d in jobs.find({"user_id": user_id, "conversation_id": conversation_id}, {"_id": 1})]
    if ids:
        await jobs.delete_many({"_id": {"$in": ids}, "user_id": user_id})
    return ids
