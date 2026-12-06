import hashlib
import io
import os
import uuid
from pathlib import PureWindowsPath

from fastapi import HTTPException, UploadFile
from PIL import Image
from pypdf import PdfReader

from app.core.config import get_settings

ALLOWED_TYPES = {"image/jpeg", "image/png", "application/pdf"}


def save_upload(upload: UploadFile) -> tuple[str, str, int, str, str]:
    settings = get_settings()
    content = upload.file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if not content or len(content) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(
            status_code=413, detail="File is empty or exceeds the per-file size limit"
        )

    actual_type = detect_type(content)
    if actual_type not in ALLOWED_TYPES or upload.content_type != actual_type:
        raise HTTPException(
            status_code=422, detail="File content does not match an allowed type"
        )
    validate_readable(content, actual_type)

    object_key = uuid.uuid4().hex
    root = settings.upload_dir.resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = root / object_key
    try:
        file_descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(file_descriptor, "wb") as stored_file:
            stored_file.write(content)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    base_name = PureWindowsPath((upload.filename or "evidence").replace("/", "\\")).name
    original_name = (
        "".join(
            character
            for character in base_name
            if character >= " " and character != "\x7f"
        )[:255]
        or "evidence"
    )
    checksum = hashlib.sha256(content).hexdigest()
    return object_key, original_name, len(content), checksum, actual_type


def detect_type(content: bytes) -> str | None:
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def validate_readable(content: bytes, content_type: str) -> None:
    try:
        if content_type.startswith("image/"):
            with Image.open(io.BytesIO(content)) as image:
                image.verify()
        else:
            reader = PdfReader(io.BytesIO(content), strict=True)
            if not reader.pages:
                raise ValueError("PDF has no pages")
            if not any(page.extract_text().strip() for page in reader.pages):
                raise ValueError("PDF contains no readable text")
    except Exception as exc:
        raise HTTPException(
            status_code=422, detail="File is unreadable or damaged"
        ) from exc


def delete_upload(object_key: str) -> None:
    path = get_settings().upload_dir.resolve() / object_key
    if path.parent == get_settings().upload_dir.resolve():
        path.unlink(missing_ok=True)
