# create_pdf: a downloadable PDF of a study guide, practice questions, notes... (services/pdf.py).
# Either of the previous reply in this chat (no tokens spent rewriting it) or of a document the
# model writes into `content`. The chat shows a download button for it (the tool chip links to
# /Assistant/api/files/{id}), saved with the exchange so it's still there when the chat is reopened.
import re

from app import db
from app.core.logs import get_logger
from app.services import pdf
from app.tools.registry import ToolContext, registry

log = get_logger("tools")

FILE_URL = re.compile(r"/Assistant/api/files/[0-9a-f]{32}")


def _summarize(result: str) -> tuple[str, str]:
    """The chip: "Kalman filters - practice questions.pdf (3 pages)", linking to the file."""
    url = FILE_URL.search(result)
    name = re.search(r'PDF "([^"]+)"', result)
    pages = re.search(r"\((\d+ pages?)[,)]", result)
    summary = (name.group(1) if name else "PDF") + (f" ({pages.group(1)})" if pages else "")
    return summary, url.group(0) if url else ""


@registry.tool(
    description=("Make a downloadable PDF (study guide, practice questions, notes, handout). Leave out "
                 "content to make it from your previous reply in this chat; otherwise write the whole "
                 "document in content."),
    parameters={
        "type": "object",
        "properties": {
            "title": {"type": "string", "description": "The document's title, e.g. 'Kalman filters: practice questions'."},
            "content": {"type": "string", "description": "The document in Markdown (tables and LaTeX maths work)."},
        },
        "required": ["title"],
    },
    running="Making the PDF",
    summarize=_summarize,
    available=lambda ctx: pdf.available(),
)
async def create_pdf(ctx: ToolContext, title: str, content: str | None = None) -> str:
    title = " ".join(str(title or "").split())[:120] or "Document"
    source = "new"
    if not (content and content.strip()):
        exchanges = await db.list_exchanges(ctx.user_id, ctx.conversation_id)
        previous = next((ex for ex in reversed(exchanges) if ex["assistant_text"].strip()), None)
        if previous is None:
            return "Error: there's no previous reply in this chat to make a PDF of. Write the document in content."
        content, source = previous["assistant_text"], "previous reply"
        if previous.get("job_id"):
            job = await db.get_job(ctx.user_id, previous["job_id"], full=True)
            if job and job["status"] in ("queued", "running"):
                return "Error: the previous reply is still being written (a long document is being read). Try again when it's done."
            # A job that made a PDF only says so in the chat; its answer is kept on the job
            content = (job or {}).get("answer") or content
    try:
        data = await pdf.render(title, content, pdf.subtitle(tz=ctx.tz))
    except pdf.PdfError as e:
        return f"Error: {e}"
    filename = pdf.filename_for(title)
    file_id = await db.add_file(ctx.user_id, ctx.conversation_id, filename, "application/pdf", data)
    pages = pdf.page_count(data)
    return (f'Created the PDF "{filename}" ({pages} page{"s" if pages != 1 else ""}, from the {source}) at '
            f"/Assistant/api/files/{file_id}. The user downloads it from the button shown with your reply, "
            "so don't include a link or repeat the document: just say it's ready.")
