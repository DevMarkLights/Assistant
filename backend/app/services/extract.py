# Text from attached files, for long-input jobs (jobs.py) and the chat. Each file becomes one or more
# Sources: running text (plain text, Markdown, subtitles, PDFs with [Page n] markers) or a table
# (CSV and each spreadsheet sheet, one row per line as CSV), which chunking.py splits so that every
# part repeats the header row. Extraction stops as soon as the text passes `max_chars`, so a huge
# or compressed file can't make the server do unbounded work.
import csv
import io
from dataclasses import dataclass
from pathlib import PurePath

TEXT_TYPES = {".txt", ".md", ".markdown", ".srt", ".vtt", ".log"}
TABLE_TYPES = {".csv", ".tsv"}
SUPPORTED = sorted(TEXT_TYPES | TABLE_TYPES | {".pdf", ".xlsx", ".xlsm"})


@dataclass
class Source:
    name: str  # what the model is told it's reading: "notes.pdf", "sales.xlsx, sheet Q3"
    kind: str  # "text" or "table" (first line is the header)
    text: str

    def as_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "text": self.text}


class ExtractError(Exception):
    """A file that can't be read; the message is shown to the user."""


class TooLong(ExtractError):
    pass


def extract(filename: str, data: bytes, max_chars: int) -> list[Source]:
    """Raises ExtractError (unsupported, unreadable, or no text) or TooLong."""
    ext = PurePath(filename).suffix.lower()
    if ext in TEXT_TYPES:
        sources = [Source(filename, "text", _decode(data))]
    elif ext in TABLE_TYPES:
        sources = [_table(filename, csv.reader(io.StringIO(_decode(data), newline=""),
                                               delimiter="\t" if ext == ".tsv" else ","), max_chars)]
    elif ext == ".pdf":
        sources = [_pdf(filename, data, max_chars)]
    elif ext in {".xlsx", ".xlsm"}:
        sources = _xlsx(filename, data, max_chars)
    elif ext == ".xls":
        raise ExtractError("Old .xls spreadsheets aren't supported. Save it as .xlsx and attach that.")
    else:
        raise ExtractError(f"{ext or 'That file type'} isn't supported. Try {', '.join(SUPPORTED)}.")
    sources = [s for s in sources if s.text.strip()]
    if not sources:
        raise ExtractError(f"{filename} has no text in it.")
    if sum(len(s.text) for s in sources) > max_chars:
        raise TooLong(_too_long(filename, max_chars))
    return sources


def _too_long(filename: str, max_chars: int) -> str:
    return (f"{filename} has more than {max_chars // 1000}K characters of text, which is more than "
            "can be read at once. Split it into smaller files.")


def _decode(data: bytes) -> str:
    if b"\x00" in data[:4096]:
        raise ExtractError("That file doesn't look like text.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("latin-1")


def _row_line(row) -> str:
    """One row as a single CSV line: newlines inside cells become spaces, trailing blanks go."""
    cells = ["" if c is None else " ".join(str(c).split()) for c in row]
    while cells and not cells[-1]:
        cells.pop()
    out = io.StringIO()
    csv.writer(out, lineterminator="").writerow(cells)
    return out.getvalue()


def _table(name: str, rows, max_chars: int) -> Source:
    lines, size = [], 0
    for row in rows:
        line = _row_line(row)
        if not line:
            continue
        lines.append(line)
        size += len(line) + 1
        if size > max_chars:
            raise TooLong(_too_long(name, max_chars))
    return Source(name, "table", "\n".join(lines))


def _pdf(filename: str, data: bytes, max_chars: int) -> Source:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractError(f"{filename} is password-protected.")
        pages, size = [], 0
        for number, page in enumerate(reader.pages, 1):
            text = (page.extract_text() or "").strip()
            if text:
                pages.append(f"[Page {number}]\n{text}")
                size += len(pages[-1])
            if size > max_chars:
                raise TooLong(_too_long(filename, max_chars))
    except ExtractError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as e:
        raise ExtractError(f"{filename} couldn't be read as a PDF.") from e
    if not pages:
        raise ExtractError(f"{filename} has no text layer (it's probably scanned images), and "
                           "reading scanned pages isn't supported.")
    return Source(filename, "text", "\n\n".join(pages))


def _xlsx(filename: str, data: bytes, max_chars: int) -> list[Source]:
    from openpyxl import load_workbook
    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:  # openpyxl raises many types for a bad file (zip, XML, KeyError)
        raise ExtractError(f"{filename} couldn't be read as a spreadsheet.") from e
    try:
        sources, used = [], 0
        for sheet in book.worksheets:
            name = filename if len(book.worksheets) == 1 else f"{filename}, sheet {sheet.title}"
            source = _table(name, sheet.iter_rows(values_only=True), max_chars - used)
            used += len(source.text)
            sources.append(source)
        return sources
    finally:
        book.close()
