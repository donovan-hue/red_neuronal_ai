"""BM25 + vectores dispersos con hash (busqueda hibrida) y cache persistente.

- ``rag.mode = hybrid`` combina BM25 y similitud coseno de vectores con hash de
  tokens (sin dependencias externas) y fusiona por rango recíproco.
- Cada fragmento tiene un ``id`` estable para poder citarlo.
- La cache se invalida por huella SHA-256 de todas las fuentes, incluidas las
  subidas a ``docs/uploads``.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import math
import os
import re
import tempfile
import threading
from collections import Counter
from html.parser import HTMLParser

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORD = re.compile(r"[a-záéíóúüñ0-9']+", re.I)
_CACHE = {}
_CACHE_LOCK = threading.RLock()
HASH_DIMS = 512
LOG = logging.getLogger("nexus.rag")
UPLOAD_SUFFIXES = (".txt", ".md", ".html", ".htm", ".jsonl", ".pdf")


def tokenize(text):
    return [word.lower() for word in WORD.findall(text)]


class _HTMLText(HTMLParser):
    SKIP = {"script", "style", "noscript"}

    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

    def text(self):
        return re.sub(r"\s+", " ", " ".join(self.parts)).strip()


def html_to_text(raw):
    parser = _HTMLText()
    parser.feed(raw)
    parser.close()
    return parser.text()


def _source_paths(cfg):
    paths = []
    data_dir = os.path.join(ROOT, cfg["data"]["dir"])
    if os.path.isdir(data_dir):
        paths.extend(os.path.join(data_dir, name) for name in sorted(os.listdir(data_dir))
                     if name.endswith(".txt"))
    for extra in (os.path.join(ROOT, "docs", "knowledge.jsonl"),):
        if os.path.isfile(extra):
            paths.append(extra)
    uploads = os.path.join(ROOT, "docs", "uploads")
    if os.path.isdir(uploads):
        paths.extend(os.path.join(uploads, name) for name in sorted(os.listdir(uploads))
                     if name.lower().endswith(UPLOAD_SUFFIXES))
    return paths


def _source_fingerprint(cfg):
    sig = []
    for path in _source_paths(cfg):
        digest = hashlib.sha256()
        with open(path, "rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        sig.append((os.path.relpath(path, ROOT), digest.hexdigest()))
    payload = {"files": sig, "chunk_chars": cfg["rag"]["chunk_chars"],
               "overlap": cfg["rag"].get("overlap", 0),
               "mode": cfg["rag"].get("mode", "hybrid")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _doc_id(src, index, text):
    return hashlib.sha1(f"{src}|{index}|{text[:200]}".encode()).hexdigest()[:12]


def _docs_from_books(cfg, max_docs=9000):
    ddir = os.path.join(ROOT, cfg["data"]["dir"])
    out = []
    if not os.path.isdir(ddir):
        return out
    chunk = int(cfg["rag"]["chunk_chars"])
    step = max(1, chunk - int(cfg["rag"].get("overlap", 0)))
    for fn in sorted(os.listdir(ddir)):
        if not fn.endswith(".txt"):
            continue
        try:
            with open(os.path.join(ddir, fn), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        text = re.sub(r"\r\n?", "\n", text)
        start = re.search(r"Start of (the )?Project Gutenberg.*?[*]{3,}\s*", text, re.S)
        if start:
            text = text[start.end():]
        end = re.search(r"[*]{3,}\s*END (OF|of) THE PROJECT GUTENBERG.*", text, re.S)
        if end:
            text = text[:end.start()]
        n = 0
        for i in range(0, min(len(text), 1_400_000), step):
            content = re.sub(r"\s+", " ", text[i:i + chunk]).strip()
            if len(content) > 200:
                out.append({"id": _doc_id(fn, n, content), "src": fn, "text": content})
                n += 1
                if len(out) >= max_docs:
                    return out
    return out


def _docs_from_extra():
    path = os.path.join(ROOT, "docs", "knowledge.jsonl")
    if not os.path.isfile(path):
        return []
    docs = []
    with open(path, encoding="utf-8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            item = json.loads(line)
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                raise ValueError(f"knowledge.jsonl:{line_no}: se esperaba un objeto con campo text")
            src = str(item.get("src", "knowledge.jsonl"))
            docs.append({"id": _doc_id(src, line_no, item["text"]), "src": src, "text": item["text"]})
    return docs


def _docs_from_uploads(cfg):
    folder = os.path.join(ROOT, "docs", "uploads")
    if not os.path.isdir(folder):
        return []
    docs = []
    chunk = int(cfg["rag"]["chunk_chars"])
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if not os.path.isfile(path) or not name.lower().endswith(UPLOAD_SUFFIXES):
            continue
        lower = name.lower()
        try:
            # La extracción debe ser la misma que la validada al subir el
            # archivo. En particular, un PDF nunca se indexa como bytes/texto
            # crudo; pypdf es opcional y se importa sólo cuando se necesita.
            from ingest import extract_text
            with open(path, "rb") as stream:
                raw = extract_text(name, stream.read())
        except (OSError, ValueError, ImportError) as exc:
            LOG.warning("upload_skipped name=%s reason=%s", name, type(exc).__name__)
            continue
        if lower.endswith(".jsonl"):
            for line_no, line in enumerate(raw.splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    docs.append({"id": _doc_id(name, line_no, item["text"]),
                                 "src": f"uploads/{name}", "text": item["text"]})
            continue
        text = re.sub(r"\s+", " ", raw).strip()
        for i in range(0, len(text), chunk):
            content = text[i:i + chunk].strip()
            if len(content) > 40:
                docs.append({"id": _doc_id(name, i, content), "src": f"uploads/{name}", "text": content})
    return docs


def hashed_vectors_from_counts(counts_list, dims=HASH_DIMS):
    """Vector disperso determinista por hashing de tokens (TF con signo)."""
    matrix = np.zeros((len(counts_list), dims), dtype=np.float32)
    for row, counts in enumerate(counts_list):
        if not counts:
            continue
        for token, count in counts.items():
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % dims
            sign = 1.0 if digest[4] & 1 else -1.0
            matrix[row, bucket] += sign * (1.0 + math.log(max(1, count)))
        norm = float(np.linalg.norm(matrix[row]))
        if norm:
            matrix[row] /= norm
    return matrix


def hashed_vectors(token_lists, dims=HASH_DIMS):
    return hashed_vectors_from_counts([Counter(tokens) for tokens in token_lists], dims)


class BM25:
    def __init__(self, docs, k1=1.4, b=0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.df = Counter()
        self.tokens = []
        for doc in docs:
            counts = Counter(tokenize(doc["text"]))
            self.tokens.append(counts)
            self.df.update(counts.keys())
        self.N = max(1, len(docs))
        self.lens = np.array([sum(counts.values()) for counts in self.tokens], dtype=np.float64)
        self.avgdl = float(self.lens.mean()) if len(self.lens) else 1.0
        self.idf = {word: math.log(1 + (self.N - n + 0.5) / (n + 0.5))
                    for word, n in self.df.items()}
        self.vectors = hashed_vectors_from_counts(self.tokens)
        self._bm25_cache = None

    def to_payload(self):
        return {"docs": self.docs, "k1": self.k1, "b": self.b,
                "tokens": [dict(c) for c in self.tokens], "df": dict(self.df),
                "N": self.N, "lens": self.lens.tolist(), "avgdl": self.avgdl,
                "idf": self.idf}

    @classmethod
    def from_payload(cls, payload):
        obj = cls.__new__(cls)
        obj.docs = payload["docs"]
        obj.k1, obj.b = payload["k1"], payload["b"]
        obj.tokens = [Counter(c) for c in payload["tokens"]]
        obj.df = Counter(payload["df"])
        obj.N = int(payload["N"])
        obj.lens = np.asarray(payload["lens"], dtype=np.float64)
        obj.avgdl = float(payload["avgdl"])
        obj.idf = {str(k): float(v) for k, v in payload["idf"].items()}
        obj.vectors = hashed_vectors_from_counts(obj.tokens)
        obj._bm25_cache = None
        return obj

    def bm25_scores(self, query):
        words = set(tokenize(query))
        scores = np.zeros(self.N, dtype=np.float64)
        if not words or not self.docs:
            return scores
        for word in words:
            idf = self.idf.get(word)
            if idf is None:
                continue
            for i, counts in enumerate(self.tokens):
                freq = counts.get(word, 0)
                if freq:
                    denom = freq + self.k1 * (1 - self.b + self.b * self.lens[i] / self.avgdl)
                    scores[i] += idf * freq * (self.k1 + 1) / denom
        return scores

    def vector_scores(self, query):
        words = [w for w in tokenize(query)]
        if not words or not self.docs:
            return np.zeros(self.N, dtype=np.float64)
        vector = hashed_vectors([words])[0]
        return self.vectors @ vector

    def search(self, query, k=4, mode="hybrid"):
        """Busqueda lexical, vectorial o hibrida con fusion por rango y reordenamiento."""
        k = max(0, int(k))
        if not self.docs or k == 0:
            return []
        bm25 = self.bm25_scores(query)
        if mode == "bm25":
            top = np.argsort(-bm25)[:k]
            return [{"score": float(bm25[i]), "id": self.docs[i].get("id", str(i)),
                     "src": self.docs[i].get("src", "?"), "text": self.docs[i]["text"]}
                    for i in top if bm25[i] > 0]
        cosine = self.vector_scores(query)
        fused = {}
        for rank, i in enumerate(np.argsort(-bm25)):
            if bm25[i] <= 0 and rank > 50:
                break
            if bm25[i] > 0:
                fused[int(i)] = fused.get(int(i), 0.0) + 1.0 / (60 + rank)
        for rank, i in enumerate(np.argsort(-cosine)):
            if cosine[i] <= 0:
                break
            fused[int(i)] = fused.get(int(i), 0.0) + 1.0 / (60 + rank)
        if not fused:
            return []
        words = set(tokenize(query))
        def coverage(i):
            doc_words = set(self.tokens[i])
            return len(words & doc_words) / max(1, len(words))
        ranked = sorted(fused.items(), key=lambda item: (coverage(item[0]), item[1]), reverse=True)
        return [{"score": round(float(score) * 100, 4), "id": self.docs[i].get("id", str(i)),
                 "src": self.docs[i].get("src", "?"), "text": self.docs[i]["text"],
                 "coverage": round(coverage(i), 3)}
                for i, score in ranked[:k]]


class Index:
    def __init__(self, cfg, rebuild=False):
        self.cfg = cfg
        self.path = os.path.join(ROOT, cfg["rag"]["index"])
        self.mode = cfg["rag"].get("mode", "hybrid")
        self.fingerprint = _source_fingerprint(cfg)
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
        except OSError:
            # El índice en memoria sigue siendo útil aunque no exista cache
            # persistente en esa ubicación (por ejemplo, un volumen read-only).
            LOG.warning("rag_index_directory_unavailable")
        if not rebuild:
            try:
                with gzip.open(self.path, "rt", encoding="utf-8") as f:
                    cached = json.load(f)
                if cached.get("fingerprint") == self.fingerprint:
                    self.bm = BM25.from_payload(cached["index"])
                    self.docs = self.bm.docs
                    return
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                pass
        docs = _docs_from_books(cfg) + _docs_from_extra() + _docs_from_uploads(cfg)
        self.bm = BM25(docs)
        self.docs = docs
        self.save()

    def save(self):
        """Guarda la cache atómicamente; devuelve ``False`` si no es escribible.

        La indexación en memoria no debe tumbar el servidor por un volumen con
        permisos incorrectos. El error queda registrado y se puede reintentar al
        reconstruir el índice.
        """
        payload = {"fingerprint": self.fingerprint, "index": self.bm.to_payload()}
        tmp = None
        try:
            fd, tmp = tempfile.mkstemp(prefix="rag-", suffix=".tmp", dir=os.path.dirname(self.path))
            with os.fdopen(fd, "wb") as raw:
                with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
                    gz.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode())
                raw.flush()
                os.fsync(raw.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
            tmp = None
            return True
        except OSError:
            LOG.warning("rag_index_save_failed")
            return False
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

    def search(self, query, k=None):
        return self.bm.search(query, k if k is not None else self.cfg["rag"]["top_k"], self.mode)

    def __len__(self):
        return len(self.docs)


def get_index(cfg):
    key = (cfg["rag"]["index"], _source_fingerprint(cfg), cfg["rag"].get("top_k", 4),
           cfg["rag"].get("mode", "hybrid"))
    with _CACHE_LOCK:
        if key not in _CACHE:
            # Evita retener todas las generaciones obsoletas tras actualizar el corpus.
            for old in list(_CACHE):
                if old[0] == key[0]:
                    del _CACHE[old]
            _CACHE[key] = Index(cfg)
            while len(_CACHE) > 8:
                del _CACHE[next(iter(_CACHE))]
        return _CACHE[key]


def invalidate(cfg):
    """Fuerza la reconstrucción del índice tras subir o borrar documentos."""
    with _CACHE_LOCK:
        _CACHE.clear()
    return Index(cfg, rebuild=True)
