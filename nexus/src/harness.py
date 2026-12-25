"""Arnés determinista de NEXUS.

Cuando no hay motor LLM (por ejemplo en Android, donde no existe `torch`), el
servidor sigue respondiendo con reglas exactas: aritmética, porcentajes, mcm/mcd,
conversiones de unidades, fecha/hora y búsqueda en el corpus. No es un modelo de
lenguaje: se identifica como `harness` en el estado y en cada respuesta.
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import tools  # noqa: E402

_DATE_QUESTION = re.compile(
    r"\b(qu[eé] hora|fecha de hoy|qu[eé] d[ií]a es|hoy es|d[ií]a actual)\b", re.I)
_SEARCH_QUESTION = re.compile(
    r"\b(busca|b[uú]scame|encuentra|qu[ií]en es|qui[eé]n fue|qu[eé] es|d[oó]nde)\b", re.I)
_NOT_FOUND = "[sin expresion resoluble]"


def clean_question(text):
    """Quita el envoltorio que añaden el servidor y el agente antes de responder."""
    value = (text or "").strip()
    for marker in ("Instrucciones del sistema:", "Contexto:", "Pregunta:"):
        if marker in value:
            value = value.split(marker, 1)[0] if marker != "Pregunta:" else value.split(marker, 1)[1]
    return value.strip()[:2000]


def question_from_messages(messages):
    for item in reversed(messages or []):
        if isinstance(item, dict) and item.get("role") == "user" and isinstance(item.get("content"), str):
            return clean_question(item["content"])
    return ""


def answer(question, index=None):
    """Devuelve {"answer", "via"} o ``None`` si el arnés no sabe responder."""
    q = clean_question(question)
    if not q:
        return None
    if _DATE_QUESTION.search(q):
        return {"answer": tools.now(), "via": "now"}
    try:
        value = str(tools.calc_nl(q))
    except Exception:
        value = _NOT_FOUND
    if value and value != _NOT_FOUND and not value.startswith("[error"):
        return {"answer": value, "via": "calc"}
    try:
        import mini as _mini
        model = _mini.load_default()
    except Exception:
        model = None
    if model is not None:
        found = model.answer(q)
        if found:
            return {"answer": found["answer"], "via": "mini"}
    if index is not None and _SEARCH_QUESTION.search(q):
        try:
            found = tools.kb_search(q, index=index, k=3)
        except Exception:
            found = "sin coincidencias"
        if found and found != "sin coincidencias":
            return {"answer": found[:1200], "via": "rag"}
    return None


def stream_pieces(text, size=24):
    """Trocea la respuesta para que la UI la muestre como streaming."""
    text = text or ""
    for start in range(0, len(text), size):
        yield text[start:start + size]
