# PDFs of replies (study guides, practice questions, notes). Two steps, both as subprocesses:
#   1. Node runs frontend/pdf/render.mjs, which renders the Markdown with the chat's own setup
#      (frontend/src/markdown.js: tables, sanitized HTML, KaTeX maths) into a printable HTML page;
#   2. headless Chromium prints that page to PDF (US Letter, styles in frontend/pdf/print.css).
# So a PDF looks like the reply does in the chat, with selectable text. The Pi needs Chromium
# (`sudo apt install chromium`) and the frontend's node_modules (deploy.sh's npm ci).
#
# The Markdown comes from the model, which may have read web pages, so the page is printed with no
# network: images are dropped by render.mjs and Chromium gets an unusable proxy, so nothing on the
# internet or the home network can be fetched. Only the local KaTeX stylesheet and fonts load.
# One PDF at a time: Chromium takes ~200 MB of RAM for a few seconds.
import asyncio
import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from app.core.config import CHROMIUM_PATH, FRONTEND_DIR, NODE_BIN
from app.core.logs import get_logger

log = get_logger("pdf")

RENDER_SCRIPT = FRONTEND_DIR / "pdf" / "render.mjs"
RENDER_TIMEOUT = 30
PRINT_TIMEOUT = 90  # the Pi is slow to start Chromium
MAX_MARKDOWN = 200_000

_lock = asyncio.Semaphore(1)
_chromium: str | None = None


class PdfError(Exception):
    """The PDF couldn't be made; the message says why."""


def chromium() -> str | None:
    """The Chromium (or Chrome) to print with, or None if there isn't one."""
    global _chromium
    if _chromium is None:
        candidates = [CHROMIUM_PATH] if CHROMIUM_PATH else [
            "chromium", "chromium-browser", "google-chrome",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium"]
        _chromium = next((found for c in candidates if (found := shutil.which(c) or (c if Path(c).is_file() else None))), "")
    return _chromium or None


def available() -> bool:
    return bool(chromium()) and RENDER_SCRIPT.is_file() and (FRONTEND_DIR / "node_modules").is_dir() \
        and shutil.which(NODE_BIN) is not None


def filename_for(title: str) -> str:
    name = re.sub(r"[^\w\s.,()&+-]", "", title).strip()
    name = re.sub(r"\s+", " ", name)[:80].strip(" .") or "Document"
    return f"{name}.pdf"


def subtitle(source: str = "", tz: ZoneInfo | None = None) -> str:
    today = datetime.now(tz) if tz else datetime.now()
    return " · ".join(part for part in (f"From {source}" if source else "", f"{today:%b %-d, %Y}") if part)


def page_count(data: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page[^s]", data))


async def render(title: str, markdown: str, subtitle_text: str = "") -> bytes:
    """Raises PdfError."""
    if not available():
        raise PdfError("PDFs aren't set up on this server (it needs Chromium and the frontend's node_modules).")
    if len(markdown) > MAX_MARKDOWN:
        raise PdfError("That's too long for one PDF.")
    async with _lock:
        with tempfile.TemporaryDirectory(prefix="assistant-pdf-") as tmp:
            page, out = Path(tmp) / "page.html", Path(tmp) / "out.pdf"
            started = asyncio.get_running_loop().time()
            html = await _run([NODE_BIN, str(RENDER_SCRIPT)], RENDER_TIMEOUT, "rendering the page",
                              json.dumps({"title": title, "subtitle": subtitle_text, "markdown": markdown}).encode(),
                              cwd=FRONTEND_DIR)
            page.write_bytes(html)
            await _run([chromium(), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
                        "--no-pdf-header-footer", f"--user-data-dir={Path(tmp) / 'profile'}",
                        # No network: every request goes to a proxy that isn't there (file:// is unaffected)
                        "--proxy-server=127.0.0.1:9", "--proxy-bypass-list=<-loopback>",
                        "--virtual-time-budget=5000",  # wait for the KaTeX fonts
                        f"--print-to-pdf={out}", page.as_uri()],
                       PRINT_TIMEOUT, "printing the PDF", cwd=Path(tmp))
            if not out.is_file() or not out.read_bytes().startswith(b"%PDF"):
                raise PdfError("Chromium didn't produce a PDF.")
            data = out.read_bytes()
    log.info("pdf %r: %d chars -> %d pages, %d KB in %.1fs", title, len(markdown), page_count(data),
             len(data) // 1024, asyncio.get_running_loop().time() - started)
    return data


async def _run(args: list[str], timeout: float, what: str, stdin: bytes | None = None, cwd: Path | None = None) -> bytes:
    proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.PIPE if stdin is not None else None,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, cwd=cwd)
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise PdfError(f"{what} took too long.")
    if proc.returncode != 0:
        log.warning("%s failed (exit %s): %s", what, proc.returncode, stderr.decode(errors="replace")[-800:])
        raise PdfError(f"{what} failed.")
    return stdout
