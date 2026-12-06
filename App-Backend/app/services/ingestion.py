import hashlib
import io
import math
import re
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from pypdf import PdfReader

from app.db.models import Policy, PolicyChunk, PolicySource
from app.retrieval.embeddings import split_for_embedding


START_MARKER = "<!-- BEGIN_CANONICAL_POLICY_M1 -->"
END_MARKER = "<!-- END_CANONICAL_POLICY_M1 -->"


@dataclass(frozen=True)
class PolicyTextChunk:
    chunk_id: str
    section: str
    page_number: int
    content: str


@dataclass(frozen=True)
class RenderedPolicy:
    pdf_bytes: bytes
    page_texts: list[str]
    page_sections: list[str]
    section_pages: dict[str, int]


def extract_canonical_policy(path: Path) -> tuple[str, str]:
    return extract_canonical_policy_text(path.read_text(encoding="utf-8"))


def extract_canonical_policy_text(document: str) -> tuple[str, str]:
    start = document.find(START_MARKER)
    end = document.find(END_MARKER)
    if start < 0 or end <= start:
        raise ValueError("Canonical policy markers are missing or out of order")
    canonical = document[start + len(START_MARKER) : end].strip()
    if not canonical:
        raise ValueError("Canonical policy section is empty")
    return canonical, hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def chunk_policy_text(
    source_text: str,
    *,
    page_by_section: dict[str, int],
    max_characters: int = 1400,
) -> list[PolicyTextChunk]:
    if max_characters < 100:
        raise ValueError("Policy chunk limit must be at least 100 characters")
    if not source_text.strip():
        raise ValueError("Policy source text must not be empty")
    sections: list[tuple[str, list[str]]] = []
    current_section = "Introduction"
    current_lines: list[str] = []
    for line in source_text.splitlines():
        heading = re.match(r"^#{1,3}\s+(.+?)\s*$", line)
        if heading:
            if current_lines:
                sections.append((current_section, current_lines))
            current_section = heading.group(1)
            current_lines = [line]
        elif line.strip():
            current_lines.append(line.strip())
    if current_lines:
        sections.append((current_section, current_lines))

    chunks = []
    for section, lines in sections:
        page = page_by_section.get(section)
        if page is None or page < 1:
            raise ValueError(f"Rendered page mapping is required for section: {section}")
        buffer = ""
        for line in lines:
            pieces = [line[index : index + max_characters] for index in range(0, len(line), max_characters)]
            for piece in pieces:
                candidate = f"{buffer}\n{piece}".strip()
                if len(candidate) > max_characters and buffer:
                    chunks.append(_make_chunk(section, page, buffer))
                    buffer = piece
                else:
                    buffer = candidate
        if buffer:
            chunks.append(_make_chunk(section, page, buffer))
    return chunks


def persist_policy_ingestion(
    db: Session,
    policy: Policy,
    *,
    source_name: str,
    source_text: str,
    chunks: list[PolicyTextChunk],
    embed: Callable[[list[str]], list[list[float]]],
    embedding_model: str,
    rendered: RenderedPolicy,
) -> PolicySource:
    if not chunks:
        raise ValueError("Policy ingestion requires at least one mapped chunk")
    source_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    vectors = embed([chunk.content for chunk in chunks])
    if len(vectors) != len(chunks) or any(
        len(vector) != 384
        or not all(math.isfinite(float(value)) for value in vector)
        or not math.isclose(
            math.sqrt(sum(float(value) ** 2 for value in vector)),
            1.0,
            rel_tol=1e-3,
            abs_tol=1e-3,
        )
        for vector in vectors
    ):
        raise ValueError("Embedding provider must return normalized 384-dimensional vectors")
    source = db.scalar(
        insert(PolicySource)
        .values(
            policy_id=policy.id,
            version=policy.version,
            source_name=source_name,
            sha256=source_hash,
            source_text=source_text,
            pdf_bytes=rendered.pdf_bytes,
            rendered_sha256=hashlib.sha256(rendered.pdf_bytes).hexdigest(),
            section_pages=rendered.section_pages,
        )
        .on_conflict_do_nothing(constraint="uq_policy_source_hash")
        .returning(PolicySource)
    )
    if source is None:
        existing = db.scalar(
            select(PolicySource).where(
                PolicySource.policy_id == policy.id,
                PolicySource.version == policy.version,
                PolicySource.sha256 == source_hash,
            )
        )
        if existing is None:
            raise ValueError("Policy source import could not be reserved")
        return existing
    for chunk, vector in zip(chunks, vectors, strict=True):
        db.add(
            PolicyChunk(
                source_id=source.id,
                policy_id=policy.id,
                chunk_id=chunk.chunk_id,
                version=policy.version,
                section=chunk.section,
                page_number=chunk.page_number,
                content=chunk.content,
                embedding_model=embedding_model,
                embedding=vector,
                effective_from=policy.effective_from,
                effective_to=policy.effective_to,
            )
        )
    return source


def _make_chunk(section: str, page_number: int, content: str) -> PolicyTextChunk:
    identity = f"{section}\n{page_number}\n{content}".encode("utf-8")
    return PolicyTextChunk(
        chunk_id=hashlib.sha256(identity).hexdigest(),
        section=section,
        page_number=page_number,
        content=content,
    )


def render_policy_pdf(source_text: str) -> RenderedPolicy:
    section_blocks = _policy_sections(source_text)
    page_texts: list[str] = []
    page_sections: list[str] = []
    section_pages: dict[str, int] = {}
    for section, body in section_blocks:
        wrapped = [section]
        for line in body:
            if line.startswith("- "):
                wrapped.extend(textwrap.wrap(line, width=94, subsequent_indent="  ") or [""])
            else:
                wrapped.extend(textwrap.wrap(line, width=94) or [""])
        for offset in range(0, len(wrapped), 48):
            page_lines = wrapped[offset : offset + 48]
            page_number = len(page_texts) + 1
            page_texts.append("\n".join(page_lines))
            page_sections.append(section)
            section_pages.setdefault(section, page_number)
    if not page_texts:
        raise ValueError("Policy source has no renderable sections")
    pdf_bytes = _build_pdf(page_texts)
    verified_pages = [page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf_bytes)).pages]
    if len(verified_pages) != len(page_texts):
        raise ValueError("Rendered policy PDF page count did not validate")
    for expected, actual in zip(page_texts, verified_pages, strict=True):
        if any(line.strip() and line.strip() not in actual for line in expected.splitlines()):
            raise ValueError("Rendered policy PDF text could not be validated")
    return RenderedPolicy(pdf_bytes, verified_pages, page_sections, section_pages)


def chunks_from_rendered_policy(
    rendered: RenderedPolicy, *, max_tokens: int = 240
) -> list[PolicyTextChunk]:
    chunks = []
    for page_number, (section, page_text) in enumerate(
        zip(rendered.page_sections, rendered.page_texts, strict=True), start=1
    ):
        content = page_text.strip()
        if not content:
            continue
        for token_chunk in split_for_embedding(content, max_tokens=max_tokens):
            chunk = _make_chunk(section, page_number, token_chunk)
            if not validate_citation(
                rendered,
                {
                    "page_number": page_number,
                    "section": section,
                    "excerpt": chunk.content,
                },
            ):
                raise ValueError("Policy chunk citation does not resolve to its rendered page")
            chunks.append(chunk)
    return chunks


def validate_citation(rendered: RenderedPolicy, citation: dict[str, object]) -> bool:
    page_number = citation.get("page_number")
    section = citation.get("section")
    excerpt = citation.get("excerpt")
    if not isinstance(page_number, int) or not 1 <= page_number <= len(rendered.page_texts):
        return False
    page_index = page_number - 1
    return (
        section == rendered.page_sections[page_index]
        and isinstance(excerpt, str)
        and bool(excerpt.strip())
        and excerpt.strip() in rendered.page_texts[page_index]
    )


def _policy_sections(source_text: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    current_title = "Policy"
    body = []
    for line in source_text.splitlines():
        heading = re.match(r"^##\s+(.+?)\s*$", line)
        if heading:
            if body or sections:
                sections.append((current_title, body))
            current_title = heading.group(1)
            body = []
        elif line.strip() and not line.startswith("<!--"):
            normalized = line.encode("cp1252", errors="replace").decode("cp1252")
            body.append(normalized.strip())
    if body or not sections:
        sections.append((current_title, body))
    return sections


def _build_pdf(page_texts: list[str]) -> bytes:
    objects: list[bytes] = []
    page_ids = [4 + 2 * index for index in range(len(page_texts))]
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(
        f"<< /Type /Pages /Kids [{' '.join(f'{page_id} 0 R' for page_id in page_ids)}] /Count {len(page_ids)} >>".encode()
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for index, text in enumerate(page_texts):
        page_id = 4 + 2 * index
        content_id = page_id + 1
        commands = []
        for line_number, line in enumerate(text.splitlines()):
            safe = line.encode("cp1252", errors="replace").decode("cp1252")
            escaped = safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            y = 790 - line_number * 15
            commands.append(f"BT /F1 10 Tf 48 {y} Td ({escaped}) Tj ET")
        stream = "\n".join(commands).encode("cp1252", errors="replace")
        page_obj = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode()
        content_obj = f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        while len(objects) < page_id - 1:
            objects.append(b"")
        objects.extend([page_obj, content_obj])

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for object_id, body in enumerate(objects, start=1):
        offsets.append(len(output))
        output.extend(f"{object_id} 0 obj\n".encode())
        output.extend(body)
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode())
    for offset in offsets[1:]:
        output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF".encode()
    )
    return bytes(output)
