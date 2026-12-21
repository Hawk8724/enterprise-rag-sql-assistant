from __future__ import annotations

import io
import re
from pathlib import Path

from pypdf import PdfReader

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".txt", ".md", ".pdf"})

_ARABIC_TO_PERSIAN = str.maketrans(
    {
        "ي": "ی",
        "ى": "ی",
        "ك": "ک",
        "ة": "ه",
        "\u200c": "\u200c",
    }
)
_MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")


def normalize_text(text: str) -> str:
    """Normalize Persian/Arabic characters and clean whitespace while preserving paragraphs."""
    cleaned = (text or "").replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.translate(_ARABIC_TO_PERSIAN)
    lines = [_MULTI_SPACE_RE.sub(" ", line).strip() for line in cleaned.split("\n")]
    joined = "\n".join(lines)
    joined = _MULTI_NEWLINE_RE.sub("\n\n", joined)
    return joined.strip()


def load_document_bytes(filename: str, content: bytes) -> str:
    """Extract and normalize text from `.txt`, `.md`, or `.pdf` bytes."""
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file type '{ext}'. Allowed: {sorted(SUPPORTED_EXTENSIONS)}")

    if ext in {".txt", ".md"}:
        try:
            raw = content.decode("utf-8")
        except UnicodeDecodeError:
            raw = content.decode("utf-8-sig", errors="replace")
        normalized = normalize_text(raw)
        if not normalized:
            raise ValueError("Document contains no readable text.")
        return normalized

    reader = PdfReader(io.BytesIO(content))
    pages = [(page.extract_text() or "") for page in reader.pages]
    normalized = normalize_text("\n\n".join(pages))
    if not normalized:
        raise ValueError("PDF contains no extractable text.")
    return normalized


def load_document_file(path: Path) -> str:
    """Read and normalize a local `.txt`, `.md`, or `.pdf` file."""
    file_path = Path(path)
    return load_document_bytes(file_path.name, file_path.read_bytes())
