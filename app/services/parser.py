import asyncio
import io
import re
from pathlib import Path

from docx import Document
from pypdf import PdfReader

ALLOWED_EXTENSIONS = {"pdf", "docx", "doc", "txt", "rtf"}


class FileParseError(Exception):
    """Raised when an uploaded file cannot be converted into readable text."""


def get_file_extension(filename: str) -> str:
    return Path(filename or "").suffix.lower().lstrip(".")


def _decode_text_bytes(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise FileParseError("Could not decode text file encoding.")


def _extract_pdf(data: bytes) -> str:
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
        text = "\n".join(p.strip() for p in pages if p.strip()).strip()
    except Exception as exc:
        raise FileParseError("Corrupt or unreadable PDF file.") from exc
    if not text:
        raise FileParseError(
            "The file appears to be a scanned image with no readable text."
        )
    return text


def _extract_docx(data: bytes) -> str:
    try:
        doc = Document(io.BytesIO(data))
        parts: list[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(
                    cell.text.strip() for cell in row.cells if cell.text.strip()
                )
                if row_text:
                    parts.append(row_text)
        text = "\n".join(parts).strip()
    except Exception as exc:
        raise FileParseError("Corrupt or unreadable DOCX file.") from exc
    if not text:
        raise FileParseError("DOCX file contains no readable text.")
    return text


def _extract_rtf(data: bytes) -> str:
    raw = _decode_text_bytes(data)
    cleaned = re.sub(r"\\'[0-9a-fA-F]{2}|\\[a-zA-Z]+-?\d* ?|[{}]", " ", raw)
    text = re.sub(r"\s+", " ", cleaned).strip()
    if not text:
        raise FileParseError("RTF file contains no readable text.")
    return text


def extract_text_sync(filename: str, data: bytes) -> tuple[str, str]:
    ext = get_file_extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise FileParseError(f"Unsupported file type: .{ext or 'unknown'}")
    if not data:
        raise FileParseError("Uploaded file is empty.")

    if ext == "pdf":
        return ext, _extract_pdf(data)
    if ext == "docx":
        return ext, _extract_docx(data)
    if ext == "txt":
        text = _decode_text_bytes(data).strip()
        if not text:
            raise FileParseError("Text file is empty.")
        return ext, text
    if ext == "rtf":
        return ext, _extract_rtf(data)

    if data[:2] == b"PK":
        return ext, _extract_docx(data)
    raise FileParseError(
        "Legacy binary .doc files are not supported; please upload PDF or DOCX."
    )


async def extract_text_async(filename: str, data: bytes) -> tuple[str, str]:
    return await asyncio.to_thread(extract_text_sync, filename, data)