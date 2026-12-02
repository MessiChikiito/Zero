"""Creación de documentos Word (.docx) dentro de carpetas permitidas."""

from pathlib import Path
from typing import Any, Dict, List

from tools.pc_control import _allowed_path
from tools.registry import tools_registry


def _require_docx():
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError("Instala python-docx: pip install python-docx") from exc
    return Document


@tools_registry.register(
    name="create_word_document",
    description="Crea un .docx con título y párrafos en una carpeta permitida.",
    parameters={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "title": {"type": "string"},
            "paragraphs": {"type": "array", "items": {"type": "string"}},
            "confirmed": {"type": "boolean"},
        },
        "required": ["path", "title", "paragraphs"],
    },
)
def create_word_document(
    path: str,
    title: str,
    paragraphs: List[str],
    confirmed: bool = False,
) -> Dict[str, Any]:
    if not path.lower().endswith(".docx"):
        raise ValueError("La ruta debe terminar en .docx")

    target = _allowed_path(path)
    Document = _require_docx()

    document = Document()
    document.add_heading(title.strip() or "Documento", level=1)

    written = 0
    for paragraph in paragraphs or []:
        text = str(paragraph).strip()
        if text:
            document.add_paragraph(text)
            written += 1

    target.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(target))

    return {
        "path": str(target),
        "paragraphs": written,
        "bytes": target.stat().st_size,
    }


@tools_registry.register(
    name="read_word_document",
    description="Lee los párrafos de un .docx existente.",
    parameters={
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
    },
)
def read_word_document(path: str) -> Dict[str, Any]:
    target = _allowed_path(path)
    if not target.is_file():
        raise FileNotFoundError(f"No existe '{target}'.")

    Document = _require_docx()
    document = Document(str(target))
    paragraphs = [p.text for p in document.paragraphs if p.text.strip()]
    return {
        "path": str(target),
        "paragraphs": paragraphs[:200],
        "count": len(paragraphs),
    }


def ensure_extension(path: str) -> str:
    return path if Path(path).suffix else f"{path}.docx"
