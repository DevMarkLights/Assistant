# Long-input jobs (services/jobs.py): progress for the chat's progress line, and Cancel and Retry.
from fastapi import APIRouter, Depends, HTTPException

from app import db
from app.api.auth import current_user
from app.services import jobs

router = APIRouter(prefix="/Assistant/api/jobs", tags=["jobs"])


@router.get("/{job_id}")
async def get_job(job_id: str, user: dict = Depends(current_user)):
    job = await db.get_job(user["id"], job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: str, user: dict = Depends(current_user)):
    job = await jobs.cancel(user["id"], job_id)
    if not job:
        raise HTTPException(status_code=409, detail="That job isn't running.")
    return job


@router.post("/{job_id}/retry")
async def retry_job(job_id: str, user: dict = Depends(current_user)):
    job = await jobs.retry(user["id"], job_id)
    if not job:
        raise HTTPException(status_code=409, detail="Only a job that failed can be retried.")
    return job
