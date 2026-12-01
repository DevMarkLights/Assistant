# PDFs of replies (services/pdf.py, tools/documents.py): real rendering with Node and Chromium (skipped
# where they aren't installed), with the database calls faked: nothing is written to Mongo.
import asyncio
import http.server
import threading

import pytest

from app import db
from app.services import jobs, pdf
from app.tools import documents
from app.tools.registry import ToolContext

needs_pdf = pytest.mark.skipif(not pdf.available(), reason="no Chromium, Node or frontend node_modules here")

MARKDOWN = """## Gaussians

| # | Question | Answer |
|---|---|---|
| 1 | Density at \\(x=8\\)? | \\(\\frac{1}{\\sqrt{2\\pi\\cdot 4}}e^{-1/2}\\approx 0.12\\) |

\\[ K = P'H^{T}(HP'H^{T}+R)^{-1} \\]
"""


@needs_pdf
def test_markdown_with_tables_and_maths_becomes_a_pdf():
    data = asyncio.run(pdf.render("Kalman filters: practice questions", MARKDOWN, "From lecture.pdf"))
    assert data.startswith(b"%PDF") and pdf.page_count(data) == 1


@needs_pdf
def test_printing_fetches_nothing_from_the_network():
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        markdown = (f"![chart]({url}/markdown-image.png)\n\n<img src=\"{url}/html-image.png\">\n\n"
                    f"<link rel=\"stylesheet\" href=\"{url}/style.css\">\n\n[a link]({url}/link)")
        data = asyncio.run(pdf.render("Network test", markdown))
    finally:
        server.shutdown()
    assert data.startswith(b"%PDF") and hits == []


def test_filenames_are_safe():
    assert pdf.filename_for("Kalman filters: practice questions") == "Kalman filters practice questions.pdf"
    assert pdf.filename_for("../../etc/passwd") == "etcpasswd.pdf"
    assert pdf.filename_for("???") == "Document.pdf"


def _fake_db(monkeypatch, exchanges):
    saved = []

    async def list_exchanges(user_id, conversation_id):
        return exchanges

    async def add_file(user_id, conversation_id, filename, content_type, data):
        saved.append((filename, data))
        return "f" * 32

    async def get_job(user_id, job_id, full=False):
        return {"status": "running"}

    monkeypatch.setattr(db, "list_exchanges", list_exchanges)
    monkeypatch.setattr(db, "add_file", add_file)
    monkeypatch.setattr(db, "get_job", get_job)
    return saved


@needs_pdf
def test_the_tool_makes_a_pdf_of_the_previous_reply_and_the_chip_links_to_it(monkeypatch):
    saved = _fake_db(monkeypatch, [{"assistant_text": MARKDOWN, "job_id": None}])
    result = asyncio.run(documents.create_pdf(ToolContext("u1", "c1"), title="Kalman: practice questions"))
    assert "from the previous reply" in result and saved[0][0] == "Kalman practice questions.pdf"
    summary, url = documents._summarize(result)
    assert summary == "Kalman practice questions.pdf (1 page)" and url == "/Assistant/api/files/" + "f" * 32


def test_the_tool_waits_for_a_reply_that_is_still_being_written(monkeypatch):
    _fake_db(monkeypatch, [{"assistant_text": "Reading lecture.pdf in 5 parts…", "job_id": "j1"}])
    result = asyncio.run(documents.create_pdf(ToolContext("u1", "c1"), title="Study guide"))
    assert result.startswith("Error: the previous reply is still being written")


def test_the_tool_prints_a_finished_jobs_answer_not_its_one_line_reply(monkeypatch):
    _fake_db(monkeypatch, [{"assistant_text": "Here's your PDF: **Study guide.pdf (2 pages)**.", "job_id": "j1"}])
    printed = []

    async def get_job(user_id, job_id, full=False):
        job = {"status": "done", "answer": "# Study guide\n\nThe whole document."}
        return job if full else {"status": "done"}  # like db.get_job: the answer only in the full document

    async def render(title, markdown, subtitle_text=""):
        printed.append(markdown)
        return b"%PDF-1.4 /Type /Page "

    monkeypatch.setattr(db, "get_job", get_job)
    monkeypatch.setattr(documents.pdf, "render", render)
    asyncio.run(documents.create_pdf(ToolContext("u1", "c1"), title="Study guide"))
    assert printed == ["# Study guide\n\nThe whole document."]


def test_a_job_makes_a_pdf_only_when_asked():
    upload = {"filename": "lecture.pdf", "chars": 50_000, "sources": [{"name": "lecture.pdf", "kind": "text", "text": "x"}]}
    assert jobs.plan("Make me a study guide as a PDF", [upload]).pdf
    assert not jobs.plan("Make me some practice questions", [upload]).pdf
    assert jobs.plan("Create me downloadable practice questions from this lecture transcript", [upload]).pdf
    assert jobs.plan("Make a study guide I can download", [upload]).pdf
    assert jobs.plan("Make a printable cheat sheet", [upload]).pdf
    assert not jobs.plan("Explain the print statements in this code", [upload]).pdf
    # In a long pasted message only the start and end count, not "pdf" inside the document
    pasted = "Summarize this.\n\n" + "words " * 500 + "see the pdf slides " + "words " * 500
    assert not jobs.plan(pasted, []).pdf


@needs_pdf
def test_a_jobs_pdf_takes_its_title_from_the_answers_heading(monkeypatch):
    saved = _fake_db(monkeypatch, [])
    job = {"_id": "j1", "user_id": "u1", "conversation_id": "c1", "label": "lecture.pdf", "request": "study guide pdf"}
    chips = asyncio.run(jobs._make_pdf(job, "# Kalman filters: study guide\n\n" + MARKDOWN))
    assert chips[0]["ok"] and chips[0]["summary"] == "Kalman filters study guide.pdf (1 page)"
    assert chips[0]["detail"] == "/Assistant/api/files/" + "f" * 32
