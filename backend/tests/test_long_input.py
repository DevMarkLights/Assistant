# Long input: text extraction from files, splitting into parts, and the background job that reads
# the parts with running notes (services/jobs.py). The job runs against a fake Groq (the real openai
# client over httpx.MockTransport) and an in-memory stand-in for its database calls: no API calls,
# no Mongo writes. The job tests need LOCAL=false in .env.
import asyncio
import csv
import io
import json
from datetime import datetime, timezone

import httpx
import pytest
from openai import AsyncOpenAI

from app import db
from app.llm import limits, providers, router
from app.services import chunking, extract, jobs
from app.services.extract import Source

# --- extraction ---


def test_csv_rows_stay_one_per_line_even_with_newlines_in_cells():
    data = b'name,notes\nAda,"first line\nsecond line"\nBob,ok\n'
    [source] = extract.extract("people.csv", data, 10_000)
    assert source.kind == "table"
    assert source.text.split("\n") == ["name,notes", "Ada,first line second line", "Bob,ok"]


def test_xlsx_sheets_become_tables():
    from openpyxl import Workbook
    book = Workbook()
    book.active.title = "Q1"
    book.active.append(["item", "amount"])
    book.active.append(["rent", 1200])
    book.create_sheet("Q2").append(["item", "amount"])
    out = io.BytesIO()
    book.save(out)
    sources = extract.extract("budget.xlsx", out.getvalue(), 10_000)
    assert [s.name for s in sources] == ["budget.xlsx, sheet Q1", "budget.xlsx, sheet Q2"]
    assert sources[0].text == "item,amount\nrent,1200"


def _pdf(*pages: str) -> bytes:
    """A minimal PDF with one line of Helvetica text per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects)} 0 R "
                       "/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    body, offsets = b"%PDF-1.4\n", []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    body += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    body += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return body


def test_pdf_text_is_marked_with_page_numbers():
    [source] = extract.extract("slides.pdf", _pdf("Intro to graphs", "Dijkstra"), 10_000)
    assert source.text == "[Page 1]\nIntro to graphs\n\n[Page 2]\nDijkstra"


def test_a_pdf_without_text_says_it_is_probably_scanned():
    from pypdf import PdfWriter
    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(612, 792)
    writer.write(out)
    with pytest.raises(extract.ExtractError, match="scanned"):
        extract.extract("scan.pdf", out.getvalue(), 10_000)


def test_unsupported_and_too_long_files_are_refused():
    with pytest.raises(extract.ExtractError, match="isn't supported"):
        extract.extract("photo.png", b"\x89PNG", 10_000)
    with pytest.raises(extract.ExtractError, match=".xlsx"):
        extract.extract("old.xls", b"x", 10_000)
    with pytest.raises(extract.TooLong):
        extract.extract("big.txt", b"word " * 5000, 10_000)
    rows = "\n".join(f"{i},value" for i in range(5000)).encode()
    with pytest.raises(extract.TooLong):  # stops reading as soon as it's past the limit
        extract.extract("big.csv", rows, 10_000)

# --- splitting ---


def test_text_parts_break_at_paragraphs_and_stay_under_the_size():
    paragraphs = [f"Paragraph {i}. " + "word " * 40 for i in range(60)]
    parts = chunking.split([Source("notes.txt", "text", "\n\n".join(paragraphs))], 3000)
    assert len(parts) > 1
    assert all(p.startswith("[From notes.txt]\n") for p in parts)
    assert all(len(p) <= 3000 + 30 for p in parts)
    body = "\n\n".join(p.split("\n", 1)[1] for p in parts)
    assert body == "\n\n".join(p.strip() for p in paragraphs)  # nothing lost, nothing cut mid-paragraph


def test_parts_are_evened_out():
    text = "\n\n".join("x" * 99 for _ in range(130))  # ~13K: two even parts, not 12K and 1K
    sizes = [len(p) for p in chunking.split([Source("a", "text", text)], 12_000)]
    assert len(sizes) == 2 and abs(sizes[0] - sizes[1]) < 1500


def test_a_paragraph_longer_than_a_part_is_split_at_spaces():
    text = " ".join(f"w{i}" for i in range(3000))
    parts = chunking.split([Source("a", "text", text)], 2000)
    assert all(len(p) <= 2000 + 20 for p in parts)
    assert " ".join(p.split("\n", 1)[1] for p in parts).split() == text.split()


def test_every_table_part_repeats_the_header_and_says_which_rows():
    rows = "\n".join(f"{i},item {i},{i * 10}" for i in range(1, 401))
    parts = chunking.split([Source("sales.csv", "table", "id,item,amount\n" + rows)], 3000)
    assert len(parts) > 2
    for part in parts:
        label, header, *_ = part.split("\n")
        assert header == "id,item,amount"
        assert label.startswith("[From sales.csv, rows ") and label.endswith(" of 400]")
    assert parts[0].startswith("[From sales.csv, rows 1-")
    assert sum(len(p.split("\n")) - 2 for p in parts) == 400


def test_a_long_pasted_message_is_its_own_document():
    message = "Please list the main topics.\n\n" + "lecture text " * 2000
    plan = jobs.plan(message, [])
    assert plan.label == "your message" and plan.sources[0].name == "your message"
    assert "Please list the main topics." in plan.request  # the start of the message is shown as the request
    upload = {"filename": "a.pdf", "chars": 10, "sources": [{"name": "a.pdf", "kind": "text", "text": "hi"}]}
    plan = jobs.plan("What's on page 3?", [upload])
    assert plan.request == "What's on page 3?" and plan.label == "a.pdf" and len(plan.sources) == 1

# --- the job ---

needs_cloud = pytest.mark.skipif(providers.config is None, reason="LOCAL=true: no cloud models to route")
BIG, SMALL = "openai/gpt-oss-120b", "openai/gpt-oss-20b"


class FakeGroq:
    """JSON requests (reading a part) get {"notes": "notes after N parts"}; plain ones (the
    answer) get "The answer.". `limited` models answer 429 for `retry_after` seconds."""

    def __init__(self):
        self.requests: list[dict] = []
        self.limited: set[str] = set()
        self.retry_after = "30"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        if body["model"] in self.limited:
            return httpx.Response(429, headers={"retry-after": self.retry_after},
                                  json={"error": {"message": "rate limited", "code": "rate_limit_exceeded"}})
        reads = sum(1 for r in self.requests if "response_format" in r and r["model"] not in self.limited)
        content = json.dumps({"notes": f"notes after {reads} parts"}) if "response_format" in body else "The answer."
        return httpx.Response(200, json={
            "id": "1", "object": "chat.completion", "created": 1, "model": body["model"],
            "usage": {"prompt_tokens": 800, "completion_tokens": 100, "total_tokens": 900},
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}]})


class FakeDB:
    """The database calls jobs.py makes, kept in memory."""

    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.replies: dict[str, str] = {}
        self.pushes: list[tuple] = []

    def install(self, monkeypatch):
        async def add_exchange(user_id, conversation_id, user_text, assistant_text, *a, **k):
            self.replies["ex1"] = assistant_text
            return "ex1"

        async def add_job(user_id, job_id, conversation_id, exchange_id, request, label, parts, lease, pdf=False):
            self.jobs[job_id] = {"_id": job_id, "user_id": user_id, "conversation_id": conversation_id,
                                 "exchange_id": exchange_id, "request": request, "label": label, "parts": parts,
                                 "done": 0, "notes": "", "status": "queued", "error": None, "pdf": pdf}
            return dict(self.jobs[job_id])

        async def claim_job(user_id, job_id, lease, stale_only):
            job = self.jobs.get(job_id)
            if not job or job["status"] not in ("queued", "running"):
                return None
            job["status"] = "running"
            return dict(job)

        async def save_job_progress(user_id, job_id, done, notes):
            job = self.jobs.get(job_id)
            if not job or job["status"] != "running":
                return False
            job.update(done=done, notes=notes)
            return True

        async def set_job_status(user_id, job_id, status, only_from, lease_seconds=None, **fields):
            job = self.jobs.get(job_id)
            if not job or job["status"] not in only_from:
                return None
            job.update(status=status, **fields)
            return dict(job)

        async def get_job(user_id, job_id, full=False):
            job = self.jobs.get(job_id)
            return dict(job) if job else None

        async def set_exchange_reply(user_id, exchange_id, text, *a, **k):
            self.replies[exchange_id] = text

        async def renew(*a):
            return True

        async def send_push(user_id, title, body, url):
            self.pushes.append((title, body, url))
            return 1

        async def embed(text, kind):
            return [0.0]

        for name, fn in [("add_exchange", add_exchange), ("add_job", add_job), ("claim_job", claim_job),
                         ("save_job_progress", save_job_progress), ("set_job_status", set_job_status),
                         ("get_job", get_job), ("set_exchange_reply", set_exchange_reply),
                         ("renew_job_lease", renew), ("now", lambda: datetime.now(timezone.utc))]:
            monkeypatch.setattr(db, name, fn)
        monkeypatch.setattr(jobs.push, "send_push", send_push)
        monkeypatch.setattr(jobs, "embed", embed)
        return self


@pytest.fixture
def fake(monkeypatch):
    server = FakeGroq()
    groq = providers.config.providers["groq"]
    monkeypatch.setattr(groq, "client", AsyncOpenAI(api_key="x", base_url="http://fake/v1", max_retries=0,
                                                    http_client=httpx.AsyncClient(transport=httpx.MockTransport(server))))
    fresh = limits.Limiter(router.limiter.limits, router.limiter.providers, router.limiter.header_scopes)
    monkeypatch.setattr(router, "limiter", fresh)  # clean budgets, and no Mongo writes (no on_record)
    monkeypatch.setattr(router, "record_event", lambda *a: None)
    monkeypatch.setattr(jobs, "CHUNK_CHARS", 400)  # small parts keep the estimates within the fake budgets
    return server


def _document(paragraphs: int) -> str:
    return "\n\n".join(f"Paragraph {i}: " + "lecture words " * 20 for i in range(paragraphs))


def _run_job(store: FakeDB, message: str) -> dict:
    async def run():
        jobs._slot = asyncio.Semaphore(1)
        job = await jobs.start("u1", "c1", jobs.plan(message, []), message, [])
        await asyncio.gather(*jobs._running.values(), return_exceptions=True)
        return job
    return asyncio.run(run())


@needs_cloud
def test_a_long_message_is_read_part_by_part_and_answered_from_the_notes(fake, monkeypatch):
    store = FakeDB().install(monkeypatch)
    job = _run_job(store, "Summarize the key points.\n\n" + _document(6))
    total = job["total"]
    assert total > 2
    reads = [r for r in fake.requests if "response_format" in r]
    assert len(reads) == total and len(fake.requests) == total + 1  # one request per part, then the answer
    # Each part sees the notes the previous one wrote
    assert "(none yet" in reads[0]["messages"][1]["content"]
    assert "notes after 1 parts" in reads[1]["messages"][1]["content"]
    # The answer sees every part's notes, each under its own heading: none can be lost to a rewrite
    final = fake.requests[-1]["messages"][1]["content"]
    for k in range(1, total + 1):
        assert f"### Part {k} of {total}\nnotes after {k} parts" in final
    assert all(r["model"] == SMALL for r in fake.requests)  # long_input prefers gpt-oss-20b
    saved = store.jobs[job["id"]]
    assert saved["status"] == "done" and saved["done"] == total
    assert store.replies["ex1"] == "The answer."
    assert store.pushes[0][0] == "Finished reading your message" and store.pushes[0][2] == "/Assistant/?c=c1"


@needs_cloud
def test_a_rate_limited_model_hands_the_job_to_the_next(fake, monkeypatch):
    store = FakeDB().install(monkeypatch)
    fake.limited.add(SMALL)
    job = _run_job(store, _document(4))
    assert store.jobs[job["id"]]["status"] == "done"
    assert [r["model"] for r in fake.requests][:2] == [SMALL, BIG]


@needs_cloud
def test_when_limits_run_out_the_job_fails_and_retry_continues_where_it_stopped(fake, monkeypatch):
    store = FakeDB().install(monkeypatch)
    real_save = db.save_job_progress

    async def save_then_run_out(user_id, job_id, done, notes):
        ok = await real_save(user_id, job_id, done, notes)
        if done == 2:  # both models run out after two parts, for longer than a job waits
            fake.limited |= {SMALL, BIG}
            fake.retry_after = "5000"
        return ok
    monkeypatch.setattr(db, "save_job_progress", save_then_run_out)
    job = _run_job(store, _document(8))
    saved = store.jobs[job["id"]]
    assert saved["status"] == "failed" and saved["done"] == 2
    assert "Tap Retry to continue from part 3" in saved["error"]
    assert store.replies["ex1"].startswith("I couldn't finish reading your message.")

    fake.limited.clear()
    monkeypatch.setattr(router, "limiter", limits.Limiter(router.limiter.limits, router.limiter.providers,
                                                          router.limiter.header_scopes))
    before = len(fake.requests)

    async def retry():
        await jobs.retry("u1", job["id"])
        await asyncio.gather(*jobs._running.values(), return_exceptions=True)
    asyncio.run(retry())
    assert saved["status"] == "done"
    retried = fake.requests[before:]
    assert len(retried) == job["total"] - 2 + 1  # only the unread parts, then the answer
    assert "notes after 2 parts" in retried[0]["messages"][1]["content"]
    assert "Part 3 of" in retried[0]["messages"][1]["content"]


@needs_cloud
def test_cancelling_stops_the_job(fake, monkeypatch):
    store = FakeDB().install(monkeypatch)
    real_save = db.save_job_progress

    async def cancel_after_first(user_id, job_id, done, notes):
        ok = await real_save(user_id, job_id, done, notes)
        if done == 1:
            await jobs.cancel(user_id, job_id)
        return ok and store.jobs[job_id]["status"] == "running"
    monkeypatch.setattr(db, "save_job_progress", cancel_after_first)
    job = _run_job(store, _document(6))
    assert store.jobs[job["id"]]["status"] == "cancelled"
    assert store.replies["ex1"].startswith("Stopped reading your message after 1 of")
    assert len(fake.requests) <= 2 and not store.pushes


def test_each_part_gets_an_even_share_of_the_notes_and_reads_see_only_the_latest():
    assert jobs.part_budget(2) == jobs.PART_NOTES_MAX
    assert jobs.part_budget(30) == jobs.NOTES_CHARS // 30
    assert jobs.part_budget(1000) == jobs.PART_NOTES_MIN
    notes = "\n\n".join(f"### Part {k} of 30\n" + "x" * 500 for k in range(1, 31))
    recent = jobs._recent(notes)
    assert len(recent) <= jobs.CONTEXT_NOTES_CHARS + 10
    assert recent.startswith("…\n\n### Part ") and recent.endswith("x" * 500)


def test_a_runaway_list_counts_as_repetitive_but_real_notes_do_not():
    runaway = "- New tickets " + ", ".join(f"T-{n}" for n in range(1212, 1500))
    notes = ("- Part 1 introduces the triage prompt and the first 12 tickets (T-1001 to T-1012).\n"
             "- Priority rules: urgent for lockouts, repeated charges or legal threats; high for a single wrong "
             "charge or a broken paid feature; medium within days; low for questions and ideas.\n"
             "- Categories: billing_error, payment_failure, refund_request, plan_change, login_issue, bug_report.\n"
             "- Most tickets are duplicate charges and 2FA lockouts after a phone change; two mention chargebacks.\n"
             "- T-1008 and T-1011 are from the same customer, who is getting angrier.")
    assert jobs._repetitive(runaway)
    assert not jobs._repetitive(notes)


def test_notes_that_copy_earlier_notes_are_caught():
    earlier = ("### Part 3 of 5\n- Predict step adds motion mean to current mean and motion variance to current "
               "variance (prior 10 and 4, motion 12 and 4 gives 22 and 8).\n- Example: measurements 5, 6, 7, 9, 10 "
               "and motions 1, 1, 2, 1, 1, starting at mu 0 with variance 10000.")
    copy = ("- Predict step adds motion mean to current mean and motion variance to current variance.\n"
            "- Example data: measurements 5, 6, 7, 9, 10 and motions 1, 1, 2, 1, 1, starting at mu 0.")
    own = ("- Part 5 sets a programming assignment: a multidimensional Kalman filter using the matrix class.\n"
           "- The class can make zero and identity matrices, transpose, invert and print them.\n"
           "- Recap: Gaussians, measurement updates by multiplication, prediction by convolution; next week "
           "covers particle filters.")
    assert jobs._problem(copy, earlier)[0] == "repeated earlier notes"
    assert jobs._problem(own, earlier) is None
    assert jobs._problem(own, "") is None


def test_short_input_with_small_files_goes_inline():
    upload = {"filename": "todo.txt", "chars": 20, "sources": [{"name": "todo.txt", "kind": "text", "text": "buy milk"}]}
    assert not jobs.is_long("What's on my list?", [upload])
    assert jobs.inline_message("What's on my list?", [upload]) == "What's on my list?\n\n[Attached file: todo.txt]\nbuy milk"
    assert jobs.inline_message("", [upload]).startswith("Summarize this.")
    assert jobs.is_long("x" * 12_001, [])


def test_csv_module_is_used_for_quoting():  # a cell with a comma stays one cell
    [source] = extract.extract("a.csv", b'a,b\n"x, y",2\n', 1000)
    assert list(csv.reader(io.StringIO(source.text))) == [["a", "b"], ["x, y", "2"]]


@needs_cloud
def test_with_a_pdf_the_chat_reply_is_one_line_and_the_answer_is_kept_on_the_job(fake, monkeypatch):
    store = FakeDB().install(monkeypatch)

    async def make_pdf(job, answer):
        return [{"name": "create_pdf", "ok": True, "summary": "Study guide.pdf (2 pages)",
                 "detail": "/Assistant/api/files/" + "f" * 32}]

    monkeypatch.setattr(jobs, "_make_pdf", make_pdf)
    job = _run_job(store, "Make me a study guide as a PDF.\n\n" + _document(6))
    saved = store.jobs[job["id"]]
    assert saved["pdf"] and saved["answer"] == "The answer."
    assert store.replies["ex1"] == "Here's your PDF: **Study guide.pdf (2 pages)**."
