"""Ingesta y borrado de documentos para RAG (txt, md, html, jsonl y pdf opcional)."""
from __future__ import annotations

import base64
import binascii
import os
import re
import tempfile
from pathlib import Path

from rag import html_to_text

ROOT = Path(__file__).resolve().parents[1]
UPLOADS = ROOT / "docs" / "uploads"
SUPPORTED = (".txt", ".md", ".html", ".htm", ".jsonl", ".pdf")
MAX_BYTES = 5_000_000
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}")


class IngestError(ValueError):
    pass


def _safe_name(name):
    name = str(name or "").strip()
    if not NAME_RE.fullmatch(name) or name.startswith(".") or "/" in name or "\\" in name:
        raise IngestError("nombre de archivo inválido")
    if not name.lower().endswith(SUPPORTED):
        raise IngestError("extensión no soportada: " + ", ".join(SUPPORTED))
    return name


def extract_text(name, raw):
    """Devuelve texto indexable. PDF requiere el paquete opcional ``pypdf``."""
    lower = name.lower()
    if lower.endswith(".pdf"):
        try:
            from pypdf import PdfReader
        except ImportError:
            raise IngestError("soporte PDF requiere 'pypdf' (pip install pypdf)") from None
        import io
        reader = PdfReader(io.BytesIO(raw))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    text = raw.decode("utf-8", errors="replace")
    if lower.endswith((".html", ".htm")):
        return html_to_text(text)
    return text


def save(name, *, text=None, content_base64=None):
    """Guarda una subida. Acepta texto plano o base64 (para binarios como PDF)."""
    name = _safe_name(name)
    if content_base64:
        try:
            raw = base64.b64decode(content_base64, validate=True)
        except (binascii.Error, ValueError):
            raise IngestError("content_base64 inválido") from None
    elif isinstance(text, str):
        raw = text.encode("utf-8")
    else:
        raise IngestError("se requiere 'text' o 'content_base64'")
    if not raw:
        raise IngestError("documento vacío")
    if len(raw) > MAX_BYTES:
        raise IngestError(f"documento demasiado grande (máximo {MAX_BYTES} bytes)")
    extracted = extract_text(name, raw)
    if len(extracted.strip()) < 20:
        raise IngestError("el documento no contiene texto suficiente")
    UPLOADS.mkdir(parents=True, exist_ok=True)
    target = UPLOADS / name
    fd, temporary = tempfile.mkstemp(prefix=".upload-", dir=UPLOADS)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
        temporary = None
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass
    try:
        relative = str(target.relative_to(ROOT))
    except ValueError:
        relative = str(target)
    return {"name": name, "bytes": len(raw), "chars": len(extracted), "path": relative}


def delete(name):
    name = _safe_name(name)
    target = UPLOADS / name
    if not target.is_file():
        raise IngestError("documento no encontrado")
    target.unlink()
    return {"deleted": name}


def listing():
    if not UPLOADS.is_dir():
        return []
    return [{"name": path.name, "bytes": path.stat().st_size}
            for path in sorted(UPLOADS.iterdir()) if path.is_file()]
