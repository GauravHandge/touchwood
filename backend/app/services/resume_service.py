import re
import uuid
from pathlib import Path
from typing import Tuple
from fastapi import HTTPException, UploadFile, status

from app.core.config import get_settings

settings = get_settings()

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt"}
ALLOWED_MIME_PREFIXES = (
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
    "text/plain",
    "application/octet-stream",
)


def sanitize_filename(filename: str) -> str:
    clean = Path(filename or "resume.pdf").name
    clean = re.sub(r"[^a-zA-Z0-9._-]", "_", clean)
    return clean[:120]


def extract_text_from_file(file_path: Path, ext: str) -> str:
    ext = ext.lower()
    if ext == ".pdf":
        try:
            import fitz  # PyMuPDF
            doc = fitz.open(str(file_path))
            parts = [page.get_text("text") for page in doc]
            doc.close()
            return "\n".join(parts).strip()
        except Exception as e:
            return f"[PDF text extraction unavailable: {e}]"

    if ext == ".docx":
        try:
            import docx
            document = docx.Document(str(file_path))
            lines = [p.text for p in document.paragraphs if p.text.strip()]
            for table in document.tables:
                for row in table.rows:
                    lines.append(" | ".join(cell.text.strip() for cell in row.cells if cell.text.strip()))
            return "\n".join(lines).strip()
        except Exception as e:
            return f"[DOCX text extraction unavailable: {e}]"

    if ext == ".txt":
        try:
            return file_path.read_text(encoding="utf-8", errors="ignore").strip()
        except Exception:
            return ""
    return ""


async def save_resume_upload(upload: UploadFile) -> Tuple[str, str, str, int, str]:
    """Validate and save uploaded resume securely. Returns (original, stored, mime, size, extracted_text)."""
    original = sanitize_filename(upload.filename or "resume.pdf")
    ext = Path(original).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file format '{ext}'. Allowed formats: PDF, DOCX, DOC, TXT.",
        )

    content = await upload.read()
    size = len(content)
    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    if size == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if size > max_bytes:
        raise HTTPException(
            status_code=400,
            detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_MB} MB.",
        )

    # Basic magic byte safety check for PDF / DOCX zip
    if ext == ".pdf" and not content.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Invalid PDF file header.")
    if ext == ".docx" and not content.startswith(b"PK"):
        raise HTTPException(status_code=400, detail="Invalid DOCX file header.")

    stored = f"{uuid.uuid4().hex}{ext}"
    target = settings.upload_path / stored
    target.write_bytes(content)

    mime = upload.content_type or "application/octet-stream"
    extracted_text = extract_text_from_file(target, ext)
    return original, stored, mime, size, extracted_text

