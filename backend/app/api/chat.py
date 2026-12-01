# Conversation and chat endpoints: create/list/rename/delete conversations, save/retrieve exchanges,
# and stream replies (tool loop, memory retrieval, auto titles) as newline-delimited JSON events.
# What the model sees is built in app/services/chat_context.py.
import asyncio
import json
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app import db, tools
from app.api.auth import current_user
from app.api.schemas import ChatRequest, ExchangeIn, TitleUpdate
from app.core.config import (ALL_FACTS_LIMIT, EMBED_MODEL, FACT_TOP_K, HISTORY_TURNS, LONG_INPUT_MAX_CHARS,
                             MIN_SIMILARITY, TOP_K)
from app.core.logs import get_logger
from app.llm.client import ReplyInterrupted, chat_stream
from app.llm import router
from app.llm.router import AllModelsBusy
from app.llm.embeddings import embed
from app.memory import retrieval, titles
from app.memory import writer as memory_writer
from app.services import jobs, usertime
from app.services.chat_context import build_messages
from app.tools import groups as tool_groups

log = get_logger("chat")

router = APIRouter(prefix="/Assistant/api/conversations", tags=["conversations"],
                   dependencies=[Depends(current_user)])

@router.post("")
async def new_conversation(user: dict = Depends(current_user)):
    return await db.create_conversation(user["id"])

@router.get("")
async def get_conversations(user: dict = Depends(current_user)):
    return await db.list_conversations(user["id"])

@router.post("/{conversation_id}/exchanges")
async def save_exchange(conversation_id: str, body: ExchangeIn,
                        user: dict = Depends(current_user)):
    if not await db.get_conversation(user["id"], conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    text = f"User: {body.user_text}\nAssistant: {body.assistant_text}"
    vec = await embed(text, "document")
    eid = await db.add_exchange(user["id"], conversation_id, body.user_text, body.assistant_text, vec, EMBED_MODEL)
    return {"id": eid}

@router.get("/{conversation_id}/exchanges")
async def get_exchanges(conversation_id: str, user: dict = Depends(current_user)):
    exchanges = await db.list_exchanges(user["id"], conversation_id)
    # Replies written by a long-input job carry its progress, for the chat's progress line
    if job_ids := [ex["job_id"] for ex in exchanges if ex["job_id"]]:
        found = await db.jobs_by_ids(user["id"], job_ids)
        for ex in exchanges:
            ex["job"] = found.get(ex["job_id"])
    return exchanges


def _event(data: dict, ndjson: bool) -> str:
    """One streamed event. Only clients that ask for it (Accept: application/x-ndjson) get events.
    Anything else, such as a browser tab still running the frontend from before a deploy, gets the
    reply as plain text."""
    if ndjson:
        return json.dumps(data) + "\n"
    if data["type"] == "text":
        return data["text"]
    if data["type"] == "retract":
        return "\n\n"  # plain text can't be taken back; at least separate the drafts
    return "\n\n[Something went wrong generating a reply.]" if data["type"] == "error" else ""

@router.post("/{conversation_id}/chat")
async def chat(conversation_id: str, req: ChatRequest, request: Request,
               user: dict = Depends(current_user)):
    started = time.perf_counter()
    user_id = user["id"]
    ndjson = "application/x-ndjson" in request.headers.get("accept", "")
    uploads = []
    if req.attachment_ids:
        uploads = await db.get_uploads(user_id, req.attachment_ids)
        if uploads is None:
            raise HTTPException(status_code=400, detail="An attached file has expired. Attach it again.")
    if not req.message.strip() and not uploads:
        raise HTTPException(status_code=422, detail="The message is empty.")
    attachments = [{"filename": u["filename"], "chars": u["chars"]} for u in uploads]
    if len(req.message) + sum(a["chars"] for a in attachments) > LONG_INPUT_MAX_CHARS:
        raise HTTPException(status_code=413, detail=f"That's more than {LONG_INPUT_MAX_CHARS // 1000}K characters, "
                                                    "more than can be read at once. Send it in smaller pieces.")
    # Too long for one request: read in parts by a background job (services/jobs.py)
    if jobs.is_long(req.message, uploads):
        return await _long_input(conversation_id, user, req, uploads, attachments, ndjson)
    # Small attachments go straight into the message the model sees; what's saved (and searched,
    # and mined for facts) is what the user typed
    message = jobs.inline_message(req.message, uploads)
    query_text = req.message.strip() or ", ".join(a["filename"] for a in attachments)
    # Independent lookups run at the same time. Facts: one past the limit, to learn whether the
    # user has more facts than fit in the prompt.
    conversation, history, query_vec, facts, last_vec = await asyncio.gather(
        db.get_conversation(user_id, conversation_id),
        db.list_exchanges(user_id, conversation_id),
        embed(query_text, "query"),
        db.list_facts(user_id, limit=ALL_FACTS_LIMIT + 1),
        db.last_exchange_embedding(user_id, conversation_id),
    )
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    recent = history[-HISTORY_TURNS:]
    all_facts = len(facts) <= ALL_FACTS_LIMIT

    # Untitled chats get a title from their first message, generated while the reply streams
    title_task = None
    if conversation["title"] is None:
        first_message = history[0]["user_text"] if history else query_text
        title_task = asyncio.create_task(titles.generate(first_message))

    # Second wave, also in parallel: memory search, the user's timezone (reusing the facts just
    # loaded when they're all there), the relevant facts if there are too many to send them all, and
    # which tools to send (only the groups this message needs; see tools/groups.py)
    memories, tz, relevant_facts, tool_choice = await asyncio.gather(
        retrieval.recall_exchanges(user_id, query_text, query_vec, top_k=TOP_K, min_similarity=MIN_SIMILARITY,
                                   exclude_ids=[ex["id"] for ex in recent]),
        usertime.user_zone(user_id, facts if all_facts else None),
        retrieval.recall_facts(user_id, query_text, query_vec, FACT_TOP_K, MIN_SIMILARITY)
        if not all_facts else asyncio.sleep(0, result=None),
        tool_groups.select(query_vec, last_vec, recent),
    )
    if not all_facts:
        facts = relevant_facts

    log.debug("context: %d recent turns, %d facts (all=%s), %d past exchanges",
              len(recent), len(facts), all_facts, len(memories))
    messages = build_messages(recent, facts, all_facts, memories, message, tz, req.voice, tool_choice.rules)
    setup_seconds = time.perf_counter() - started

    ctx = tools.ToolContext(user_id=user_id, conversation_id=conversation_id, username=user["username"], tz=tz,
                            offered=tool_choice.tools)
    log.info("tools offered: %s", ", ".join(tool_choice.reasons))

    # Streams newline-delimited JSON events:
    #   {"type": "text", "text": ...}       a piece of the reply
    #   {"type": "tool_start", ...}         a tool began (id, name, label)
    #   {"type": "tool_end", ...}           a tool finished (id, name, ok, summary, detail)
    #   {"type": "retract", "chars": n}     drop the last n characters of text (a pre-tool draft)
    #   {"type": "title", "title": ...}     the conversation was given an auto-generated title
    #   {"type": "error", "message": ...}   generation failed; nothing is saved
    #   {"type": "job", "job": {...}}       (long input only) the background job writing the reply

    def event(data: dict) -> str:
        return _event(data, ndjson)

    async def generate():
        reply, tool_calls, first_text = "", [], None
        try:
            async for piece in chat_stream(messages, tools=tools.registry, ctx=ctx):
                if isinstance(piece, str):
                    if first_text is None:
                        first_text = time.perf_counter() - started
                    reply += piece
                    yield event({"type": "text", "text": piece})
                else:
                    if piece["type"] == "retract":
                        reply = reply[: max(0, len(reply) - piece["chars"])]
                    if piece["type"] == "tool_end":
                        tool_calls.append({k: piece[k] for k in ("name", "ok", "summary", "detail")})
                    if out := event(piece):
                        yield out
        except ReplyInterrupted as e:
            log.warning("reply interrupted: %s", e)
            router.record_event("interrupted", "chat_tools", None, str(e))
            yield event({"type": "error", "message": "The reply was cut off by an error from the AI service. Please try again."})
            if title_task:
                title_task.cancel()
            return
        except AllModelsBusy as e:
            log.warning("no chat model available: %s", e)
            router.record_event("busy", "chat_tools", None, "; ".join(e.reasons))
            yield event({"type": "error", "message": e.user_message()})
            if title_task:
                title_task.cancel()
            return
        except Exception:
            log.exception("reply generation failed")
            yield event({"type": "error", "message": "Something went wrong generating a reply."})
            if title_task:
                title_task.cancel()
            return

        if title_task and (title := await title_task):
            # Skipped if the user renamed the chat while the reply was streaming
            if await db.set_title_if_empty(user_id, conversation_id, title):
                log.info("titled conversation %s: %s", conversation_id, title)
                if out := event({"type": "title", "title": title}):
                    yield out

        log.info("timing: first text after %s, done in %.1fs (setup %.0fms, tools %.1fs%s)",
                 f"{first_text:.1f}s" if first_text is not None else "-", time.perf_counter() - started,
                 setup_seconds * 1000, ctx.tool_seconds, f", {', '.join(ctx.calls)}" if ctx.calls else "")
        # Saving happens after the stream closes, so the user can type again right away
        _spawn(_save_exchange(user_id, conversation_id, req.message.strip(), reply.strip(), tool_calls,
                              list(ctx.calls), attachments))

    return StreamingResponse(generate(), media_type="application/x-ndjson" if ndjson else "text/plain")


async def _long_input(conversation_id: str, user: dict, req: ChatRequest, uploads: list[dict],
                      attachments: list[dict], ndjson: bool) -> StreamingResponse:
    """Starts a background job for input too long for one request. The stream says so right away
    (with a "job" event for the progress line); the job writes the answer into the same exchange."""
    user_id = user["id"]
    conversation = await db.get_conversation(user_id, conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    plan = jobs.plan(req.message, uploads)
    title_task = None
    if conversation["title"] is None:
        title_task = asyncio.create_task(titles.generate(req.message.strip()[:1000] or f"Attached: {plan.label}"))
    job = await jobs.start(user_id, conversation_id, plan, req.message.strip(), attachments)

    async def generate():
        yield _event({"type": "text", "text": jobs.placeholder(plan.label, job["total"])}, ndjson)
        if out := _event({"type": "job", "job": job}, ndjson):
            yield out
        if title_task and (title := await title_task):
            if await db.set_title_if_empty(user_id, conversation_id, title):
                if out := _event({"type": "title", "title": title}, ndjson):
                    yield out

    return StreamingResponse(generate(), media_type="application/x-ndjson" if ndjson else "text/plain")


_background: set[asyncio.Task] = set()  # keeps post-reply saves alive until they finish


def _spawn(coro) -> None:
    task = asyncio.create_task(coro)
    _background.add(task)
    task.add_done_callback(_background.discard)


async def _save_exchange(user_id: str, conversation_id: str, user_text: str, reply: str,
                         tool_calls: list[dict], calls: list[str], attachments: list[dict]) -> None:
    """Embeds and stores the exchange, then starts memory extraction. Never raises."""
    try:
        vec = await embed(f"User: {user_text}\nAssistant: {reply}", "document")
        await db.add_exchange(user_id, conversation_id, user_text, reply, vec, EMBED_MODEL, tool_calls, attachments)
    except Exception:
        log.exception("saving the exchange failed (conversation %s)", conversation_id)
        return
    # An explicit remember/forget already updated memory; running the background extractor on
    # the same message could undo it (e.g. saving "The user wants to forget X" after a forget)
    if tools.MEMORY_TOOLS.intersection(calls):
        log.info("skipping background extraction: memory tools ran this turn")
    elif attachments:  # facts about a document aren't facts about the user
        log.info("skipping background extraction: files were attached")
    else:
        memory_writer.schedule(user_id, conversation_id, user_text, reply)

@router.patch("/{conversation_id}")
async def rename_conversation(conversation_id: str, body: TitleUpdate,
                              user: dict = Depends(current_user)):
    # An empty title clears it, so the UI falls back to showing the date
    conv = await db.rename_conversation(user["id"], conversation_id, body.title.strip() or None)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: str, user: dict = Depends(current_user)):
    if not await db.delete_conversation(user["id"], conversation_id):
        raise HTTPException(status_code=404, detail="Conversation not found")
    jobs.stop(await db.delete_conversation_jobs(user["id"], conversation_id))
    await db.delete_conversation_files(user["id"], conversation_id)

