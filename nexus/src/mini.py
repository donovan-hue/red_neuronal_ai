"""Modelo neuronal pequeño entrenado con NumPy: buscador de pasajes.

No es un LLM. Es una red siamesa de dos capas (bag-of-words con hashing →
tanh → similitud) entrenada en el corpus local con descenso de gradiente. Sirve
para responder preguntas de tipo «¿quién es…?» devolviendo el pasaje más
relevante del corpus. Funciona sin `torch`, así que corre en Android.

Artefactos:
    nexus/models/mini.npz   (matriz W)
    nexus/models/mini.json  (pasajes y metadatos)
"""
from __future__ import annotations

import hashlib
import json
import os
import re

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_NPZ = os.path.join(ROOT, "models", "mini.npz")
DEFAULT_META = os.path.join(ROOT, "models", "mini.json")
HASH_BITS = 12
HASH_DIM = 1 << HASH_BITS
_CACHE = {"stamp": None, "model": None}
_TOKEN = re.compile(r"[a-záéíóúüñ0-9]{2,}")


def _tokens(text):
    return _TOKEN.findall((text or "").lower())[:400]


def _bucket(token):
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
    return int.from_bytes(digest, "big") % HASH_DIM


def encode(text):
    """Bolsa de palabras normalizada con hashing (vector denso de tamaño fijo)."""
    vector = np.zeros(HASH_DIM, dtype=np.float32)
    words = _tokens(text)
    for word in words:
        vector[_bucket(word)] += 1.0
    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector /= norm
    return vector


class MiniRetriever:
    kind = "mini"
    """Red siamesa: proyecta pregunta y pasajes al mismo espacio y los compara."""

    def __init__(self, docs=None, dim=48, seed=7):
        self.docs = list(docs or [])
        self.dim = dim
        self.W = np.zeros((HASH_DIM, dim), dtype=np.float32)
        self.rng = np.random.default_rng(seed)
        self.W[:] = self.rng.normal(0, 0.05, self.W.shape).astype(np.float32)
        self.doc_matrix = None
        self.trained_steps = 0

    # ------------------------------------------------------------- entrenamiento
    def _doc_features(self):
        return np.stack([encode(doc) for doc in self.docs]) if self.docs else np.zeros((0, HASH_DIM), np.float32)

    def _queries(self):
        pairs = []
        for index, doc in enumerate(self.docs):
            for sentence in re.split(r"(?<=[.!?])\s+", doc):
                sentence = sentence.strip()
                if 12 <= len(sentence) <= 220:
                    pairs.append((sentence, index))
        return pairs

    def train(self, steps=240, lr=0.35, batch=32):
        if not self.docs:
            return {"steps": 0, "loss": None}
        queries = self._queries() or [(doc[:120], i) for i, doc in enumerate(self.docs)]
        docs = self._doc_features()
        loss_value = None
        scale = 1.0 / np.sqrt(self.dim)
        for _step in range(steps):
            picks = self.rng.integers(0, len(queries), size=min(batch, len(queries)))
            Xq = np.stack([encode(queries[i][0]) for i in picks])
            labels = np.array([queries[i][1] for i in picks])
            q = np.tanh(Xq @ self.W)
            d = np.tanh(docs @ self.W)
            logits = (q @ d.T) * scale
            logits -= logits.max(axis=1, keepdims=True)
            probs = np.exp(logits)
            probs /= probs.sum(axis=1, keepdims=True)
            loss_value = float(-np.log(np.clip(probs[np.arange(len(picks)), labels], 1e-9, 1)).mean())
            dlogits = probs
            dlogits[np.arange(len(picks)), labels] -= 1.0
            dlogits /= len(picks)
            grad_q = (dlogits @ d) * scale
            grad_d = (dlogits.T @ q) * scale
            dq_pre = grad_q * (1 - q * q)
            dd_pre = grad_d * (1 - d * d)
            grad_W = Xq.T @ dq_pre + docs.T @ dd_pre
            self.W -= (lr * grad_W).astype(np.float32)
            self.trained_steps += 1
        self.doc_matrix = np.tanh(docs @ self.W)
        return {"steps": self.trained_steps, "loss": round(loss_value or 0.0, 4)}

    # ---------------------------------------------------------------- inferencia
    def scores(self, question):
        if self.doc_matrix is None:
            if not self.docs:
                return np.zeros((0,), dtype=np.float32)
            self.doc_matrix = np.tanh(self._doc_features() @ self.W)
        q = np.tanh(encode(question) @ self.W)
        return (self.doc_matrix @ q) / np.sqrt(self.dim)

    def answer(self, question, min_score=0.28, limit=900):
        scores = self.scores(question)
        if scores.size == 0:
            return None
        best = int(np.argmax(scores))
        if float(scores[best]) < min_score:
            return None
        return {"answer": self.docs[best][:limit], "via": "mini", "score": round(float(scores[best]), 3)}

    # ------------------------------------------------------------ persistencia
    def save(self, npz_path=DEFAULT_NPZ, meta_path=DEFAULT_META):
        os.makedirs(os.path.dirname(npz_path), exist_ok=True)
        np.savez_compressed(npz_path, W=self.W.astype(np.float32),
                            dim=np.array([self.dim], dtype=np.int32),
                            steps=np.array([self.trained_steps], dtype=np.int32))
        with open(meta_path, "w", encoding="utf-8") as handle:
            json.dump({"docs": self.docs, "dim": self.dim, "steps": self.trained_steps},
                      handle, ensure_ascii=False)
        _CACHE["stamp"] = None
        return {"npz": npz_path, "meta": meta_path, "docs": len(self.docs)}

    @classmethod
    def load(cls, npz_path=DEFAULT_NPZ, meta_path=DEFAULT_META):
        if not (os.path.exists(npz_path) and os.path.exists(meta_path)):
            return None
        with open(meta_path, encoding="utf-8") as handle:
            meta = json.load(handle)
        stored = np.load(npz_path, allow_pickle=False)
        model = cls(meta.get("docs") or [], dim=int(stored["dim"][0]))
        model.W = stored["W"].astype(np.float32)
        model.trained_steps = int(stored["steps"][0])
        model.doc_matrix = None
        return model

    def info(self):
        return {"kind": self.kind, "docs": len(self.docs), "dim": self.dim,
                "steps": self.trained_steps}


def load_default():
    """Carga perezosa y con caché del modelo entrenado por defecto."""
    stamp = None
    try:
        stamp = (os.path.getmtime(DEFAULT_NPZ), os.path.getmtime(DEFAULT_META))
    except OSError:
        return None
    if _CACHE["stamp"] != stamp:
        _CACHE["model"] = MiniRetriever.load()
        _CACHE["stamp"] = stamp
    return _CACHE["model"]
