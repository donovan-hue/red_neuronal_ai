"""Construccion del dataset: corpus literario bilingue + sintetica de razonamiento.

Salidas: models/tokenizer.json, data/tokens/{train.bin,val.bin,manifest.json}

Reglas de particion:
- La validacion se reserva por **libro/origen completo** (``data.val_books``),
  no por fragmento, para que un mismo libro no aparezca en train y val.
- Los ejemplos sinteticos solo entran en entrenamiento.
- Los documentos duplicados (hash del texto normalizado) se descartan.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import synth

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPECIALS = ["<|system|>", "<|user|>", "<|assistant|>", "<|end|>", "<|pad|>", "<|eos|>"]


def clean_book(text):
    # recorta cabecera/legal y pie de licencia de Project Gutenberg
    m = re.search(r"Start of (the )?Project Gutenberg.*?[*]{3,}\s*", text, re.S)
    if m:
        text = text[m.end():]
    m = re.search(r"[*]{3,}\s*END (OF|of) THE PROJECT GUTENBERG.*", text, re.S)
    if m:
        text = text[:m.start()]
    text = re.sub(r"\r\n?", "\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = "".join(ch for ch in text if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    return text.strip()


def paragraphs(text, min_chars, target=1600):
    """Agrupa parrafos en documentos de tamano ~target para diversidad de longitud."""
    out, buf = [], []
    n = 0
    for p in re.split(r"\n\s*\n", text):
        p = p.strip()
        if len(p) < 40:
            continue
        buf.append(p)
        n += len(p)
        if n >= target:
            out.append("\n\n".join(buf))
            buf, n = [], 0
    if buf:
        out.append("\n\n".join(buf))
    return [d for d in out if len(d) >= min_chars]


def load_docs(cfg):
    """Devuelve documentos con su origen: ``[{"src": archivo, "text": fragmento}]``."""
    ddir = os.path.join(ROOT, cfg["data"]["dir"])
    docs = []
    if not os.path.isdir(ddir):
        return docs
    for fn in sorted(os.listdir(ddir)):
        if not fn.endswith(".txt"):
            continue
        try:
            with open(os.path.join(ddir, fn), encoding="utf-8", errors="replace") as stream:
                raw = stream.read()
        except OSError:
            continue
        for chunk in paragraphs(clean_book(raw), cfg["data"]["min_doc_chars"]):
            docs.append({"src": fn, "text": chunk})
    return docs


def dedupe_docs(docs):
    """Elimina duplicados exactos tras normalizar espacios y mayusculas."""
    seen = set()
    unique, duplicates = [], 0
    for doc in docs:
        key = hashlib.sha256(re.sub(r"\s+", " ", doc["text"]).strip().lower().encode()).hexdigest()
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        unique.append(doc)
    return unique, duplicates


def split_docs(docs, val_books=1, val_ratio=0.02):
    """Reserva validacion por libro completo; si no hay libros suficientes, por cola.

    Devuelve ``(train, val, info)``. El info documenta el metodo usado para que el
    manifiesto no afirme una independencia que no existe.
    """
    sources = sorted({doc["src"] for doc in docs})
    if len(sources) >= 2 and val_books >= 1:
        held = sources[-min(val_books, len(sources) - 1):]
        train = [doc for doc in docs if doc["src"] not in held]
        val = [doc for doc in docs if doc["src"] in held]
        return train, val, {"method": "held-out-books", "val_sources": held}
    # Un unico libro (o val_books=0): corte por cola y aviso explicito.
    ordered = sorted(docs, key=lambda doc: (doc["src"], doc["text"][:80]))
    cut = max(1, int(len(ordered) * float(val_ratio)))
    val = ordered[-cut:]
    train = ordered[:-cut]
    return train, val, {"method": "tail-split-single-source",
                        "val_sources": sorted({doc["src"] for doc in val}),
                        "warning": "validacion no agrupada por libro: un solo origen"}


def dataset_fingerprint(cfg):
    ddir = os.path.join(ROOT, cfg["data"]["dir"])
    sources = []
    if os.path.isdir(ddir):
        for name in sorted(os.listdir(ddir)):
            path = os.path.join(ddir, name)
            if name.endswith(".txt") and os.path.isfile(path):
                digest = hashlib.sha256()
                with open(path, "rb") as source:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(chunk)
                sources.append((name, digest.hexdigest()))
    relevant = {"pipeline_version": 3, "sources": sources,
                "data": {k: cfg["data"].get(k) for k in
                         ("min_doc_chars", "synth_share", "synth_samples", "seed",
                          "val_books", "val_ratio")},
                "model_vocab_size": cfg["model"]["vocab_size"]}
    encoded = json.dumps(relevant, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def random_seed(seed):
    import random
    return random.Random(seed)


def synth_blocks(cfg, n, seed):
    rng = random_seed(seed)
    blocks, tools = [], []
    for i in range(n):
        it = synth.make_item(rng)
        blocks.append(synth.render_train(it["question"], it["answer"], True,
                                         it.get("why"), i, it.get("expr")))
        if i % 4 == 0:  # ejemplos del formato de herramientas que usara el agente
            a, b = rng.randint(11, 999), rng.randint(3, 99)
            expr = f"{a} * {b}"
            tools.append(synth.render_tool_example(f"Calcula {expr} con precision exacta.", expr, a * b))
    return blocks, tools


def train_tokenizer(texts, vocab, path):
    # Import perezoso: la lógica de partición se puede probar sin `tokenizers`.
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
    tok = Tokenizer(models.BPE(unk_token=None))
    tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    tok.decoder = decoders.ByteLevel()
    tr = trainers.BpeTrainer(vocab_size=vocab, show_progress=False, special_tokens=SPECIALS,
                             initial_alphabet=pre_tokenizers.ByteLevel.alphabet(), min_frequency=2)
    tok.train_from_iterator(texts, tr)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tok.save(path)
    return tok


def select_synth(cfg, docs, blocks, tools):
    """Cantidad de ejemplos sinteticos. ``synth_share == 0`` significa cero."""
    share = float(cfg["data"]["synth_share"])
    if share <= 0:
        return [], {"synth_blocks": 0, "synth_share": 0}
    cap = int(len(docs) * share / (1 - share) * 14)   # los bloques sinteticos son cortos: compensar
    n_synth = min(len(blocks), max(2000, cap))
    use = blocks[:n_synth] + tools[: max(3000, n_synth) if tools else 0]
    return use, {"synth_blocks": len(use)}


def build(cfg, force=False):
    outdir = os.path.join(ROOT, cfg["data"]["out"])
    manifest_path = os.path.join(outdir, "manifest.json")
    tk_path = os.path.join(ROOT, cfg["model"]["params_dir"], "tokenizer.json")
    fingerprint = dataset_fingerprint(cfg)
    required = [manifest_path, os.path.join(outdir, "train.bin"), os.path.join(outdir, "val.bin"),
                os.path.join(outdir, "vocab.json"), tk_path]
    previous = {}
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as stream:
                previous = json.load(stream)
        except (OSError, json.JSONDecodeError):
            previous = {}
    same_dataset = previous.get("fingerprint") == fingerprint
    if not force and same_dataset and all(os.path.isfile(path) for path in required):
        print("dataset ya construido:", previous)
        return
    checkpoint = os.path.join(ROOT, cfg["train"]["ckpt"])
    if os.path.isfile(checkpoint) and not same_dataset:
        raise SystemExit("dataset/tokenizer cambiaría mientras existe un checkpoint; "
                         "mueve el checkpoint antes de reconstruir")
    os.makedirs(outdir, exist_ok=True)

    docs, duplicates = dedupe_docs(load_docs(cfg))
    if not docs:
        raise SystemExit("no hay documentos de entrenamiento; ejecuta ./run.sh data")
    print(f"documentos literarios: {len(docs)} ({duplicates} duplicados descartados, "
          f"{sum(len(d['text']) for d in docs)/1e6:.1f} MB)")

    if not 0 <= float(cfg["data"]["synth_share"]) < 1:
        raise ValueError("data.synth_share debe estar entre 0 (incluido) y 1 (excluido)")
    val_books = int(cfg["data"].get("val_books", 1))
    val_ratio = float(cfg["data"].get("val_ratio", 0.02))
    train_docs, val_docs, split_info = split_docs(docs, val_books, val_ratio)
    if not train_docs or not val_docs:
        raise SystemExit("partición inválida: se necesitan documentos en train y en val")
    train_src = {d["src"] for d in train_docs}
    val_src = {d["src"] for d in val_docs}
    overlap = sorted(train_src & val_src)
    if split_info["method"] == "held-out-books" and overlap:
        raise SystemExit(f"fuga detectada: libros en train y val: {overlap}")
    print(f"validacion: {len(val_docs)} docs de {sorted(val_src)} "
          f"({split_info['method']})")

    sample = [d["text"] for d in train_docs[: max(1, len(train_docs) // 4)]]
    tok = train_tokenizer(sample, cfg["model"]["vocab_size"], tk_path)
    V = tok.get_vocab_size()
    print(f"tokenizer: vocab={V} -> {tk_path}")
    eos = tok.token_to_id("<|eos|>")

    blocks, tools = synth_blocks(cfg, int(cfg["data"]["synth_samples"]), int(cfg["data"]["seed"]))
    synth_use, synth_info = select_synth(cfg, docs, blocks, tools)
    train_texts = [d["text"] for d in train_docs] + synth_use
    rng = random_seed(cfg["data"]["seed"] + 1)
    rng.shuffle(train_texts)
    print(f"documentos de entrenamiento: {len(train_texts)} "
          f"(sinteticos {len(synth_use)})")

    enc_train = [tok.encode(text).ids + [eos] for text in train_texts]
    enc_val = [tok.encode(d["text"]).ids + [eos] for d in val_docs]
    lengths = [len(items) for items in enc_train] + [len(items) for items in enc_val]
    print(f"tokens: train {sum(len(e) for e in enc_train)/1e6:.2f}M "
          f"val {sum(len(e) for e in enc_val)/1e6:.2f}M")

    def dump(arr, path):
        flat = np.concatenate(arr) if arr else np.array([eos], dtype=np.uint16)
        dtype = np.uint16 if V < 65536 else np.uint32
        np.array(flat, dtype=dtype).tofile(path)
        return int(flat.size)

    nt = dump(enc_train, os.path.join(outdir, "train.bin"))
    nv = dump(enc_val, os.path.join(outdir, "val.bin"))
    train_hashes = {hashlib.sha256(t.encode()).hexdigest() for t in train_texts}
    val_overlap = sum(1 for d in val_docs if hashlib.sha256(d["text"].encode()).hexdigest() in train_hashes)
    manifest = {
        "train_tokens": nt, "val_tokens": nv, "vocab": V,
        "docs": len(docs), "docs_duplicates_removed": duplicates,
        "docs_train": len(train_docs), "docs_val": len(val_docs),
        "val_sources": sorted(val_src), "split": split_info,
        "train_val_text_overlap": val_overlap,
        "synth_share": float(cfg["data"]["synth_share"]), **synth_info,
        "docs_total": len(train_texts), "char_len_avg": int(np.mean(lengths)),
        "fingerprint": fingerprint,
    }
    with open(manifest_path, "w", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2, ensure_ascii=False)
    with open(os.path.join(outdir, "vocab.json"), "w", encoding="utf-8") as stream:
        json.dump({"vocab": V}, stream)
    print("listo:", nt, "tokens train /", nv, "val")


if __name__ == "__main__":
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as stream:
        cfg = json.load(stream)
    build(cfg, force="--force" in sys.argv)
