#!/usr/bin/env python3
"""Copia de seguridad del estado de NEXUS.

Incluye configuración, bases SQLite de memoria/conversaciones, auditoría,
documentos subidos y metadatos de modelos. Los pesos (`*.pt`, `*.bin`) solo se
incluyen con `--with-models` porque el release ya los publica.

Uso:
    python3 nexus/scripts/backup.py [--out DIR] [--keep N] [--dry-run] [--with-models]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

DEFAULT_INCLUDE = [
    "nexus/config.json",
    "nexus/docs/uploads",
    "nexus/models/manifest.json",
    ".nexus_memory.sqlite",
    ".nexus_conversations.sqlite",
    ".nexus_audit.log",
]
MODEL_SUFFIXES = {".pt", ".bin", ".safetensors", ".npz"}
EXCLUDE_PARTS = {"__pycache__", ".venv", ".git", "backups", ".ruff_cache", "runs"}


def collect(root: Path, with_models: bool) -> list[Path]:
    files: list[Path] = []
    for entry in DEFAULT_INCLUDE:
        target = root / entry
        if target.is_file():
            files.append(target)
        elif target.is_dir():
            files.extend(sorted(p for p in target.rglob("*") if p.is_file()))
    if with_models:
        for base in (root / "nexus" / "models", root / "nexus" / "data"):
            if base.is_dir():
                files.extend(sorted(p for p in base.rglob("*")
                                    if p.is_file() and p.suffix in MODEL_SUFFIXES))
    unique = {}
    for path in files:
        if EXCLUDE_PARTS & set(path.relative_to(root).parts):
            continue
        unique[str(path.relative_to(root))] = path
    return [unique[key] for key in sorted(unique)]


def prune(out_dir: Path, keep: int) -> list[Path]:
    archives = sorted(out_dir.glob("nexus-backup-*.tar.gz"), key=lambda p: p.stat().st_mtime)
    removed = []
    for old in archives[:-keep] if keep > 0 else []:
        old.unlink()
        removed.append(old)
    return removed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Copia de seguridad de NEXUS")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--out", default="")
    parser.add_argument("--keep", type=int, default=5)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--with-models", action="store_true")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve()
    out_dir = Path(args.out).resolve() if args.out else root / "backups"
    files = collect(root, args.with_models)
    if not files:
        print("[backup] no hay nada que respaldar", file=sys.stderr)
        return 1
    total = sum(p.stat().st_size for p in files)
    if args.dry_run:
        for path in files:
            print(f"{path.stat().st_size:>12} {path.relative_to(root)}")
        print(f"[backup] {len(files)} archivos, {total} bytes (simulación)")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(out_dir, 0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    archive = out_dir / f"nexus-backup-{stamp}.tar.gz"
    metadata = {"created": stamp, "files": [str(p.relative_to(root)) for p in files],
                "bytes": total, "root": str(root)}
    with tarfile.open(archive, "w:gz") as tar:
        for path in files:
            tar.add(path, arcname=str(path.relative_to(root)), recursive=False)
        payload = json.dumps(metadata, indent=2).encode()
        info = tarfile.TarInfo("backup.json")
        info.size = len(payload)
        info.mtime = int(time.time())
        info.mode = 0o600
        import io
        tar.addfile(info, io.BytesIO(payload))
    os.chmod(archive, 0o600)
    removed = prune(out_dir, args.keep)
    print(f"[backup] {archive} ({archive.stat().st_size} bytes, {len(files)} archivos)")
    for old in removed:
        print(f"[backup] rotado: {old.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
