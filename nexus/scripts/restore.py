#!/usr/bin/env python3
"""Restaura una copia de seguridad creada por ``backup.py``.

Valida cada entrada del archivo (rutas relativas, sin enlaces simbólicos, tamaño
máximo) antes de escribir nada. Con `--force` sobrescribe; sin él, se niega.

Uso:
    python3 nexus/scripts/restore.py ARCHIVO [--into DIR] [--dry-run] [--force] [--max-mb 4096]
"""
from __future__ import annotations

import argparse
import json
import sys
import tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[2]


class RestoreError(ValueError):
    """Archivo de copia inválido o inseguro."""


def safe_members(tar: tarfile.TarFile, max_bytes: int):
    total = 0
    for member in tar.getmembers():
        name = PurePosixPath(member.name)
        if name.is_absolute() or ".." in name.parts or not member.isfile():
            raise RestoreError(f"entrada no permitida: {member.name}")
        if member.size > max_bytes:
            raise RestoreError(f"entrada demasiado grande: {member.name}")
        total += member.size
        if total > max_bytes:
            raise RestoreError("la copia excede el tamaño máximo permitido")
        yield member


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Restaura una copia de seguridad de NEXUS")
    parser.add_argument("archive")
    parser.add_argument("--into", default=str(ROOT))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--max-mb", type=int, default=4096)
    args = parser.parse_args(argv)

    archive = Path(args.archive)
    if not archive.is_file():
        print(f"[restore] no existe {archive}", file=sys.stderr)
        return 1
    target_root = Path(args.into).resolve()
    max_bytes = args.max_mb * 1024 * 1024
    try:
        with tarfile.open(archive, "r:gz") as tar:
            members = list(safe_members(tar, max_bytes))
            targets = {m.name: target_root / m.name for m in members}
            existing = [name for name, path in targets.items() if path.exists() and name != "backup.json"]
            if existing and not args.force:
                print("[restore] ya existen archivos; usa --force para sobrescribir:", file=sys.stderr)
                for name in sorted(existing)[:10]:
                    print(f"  {name}", file=sys.stderr)
                return 2
            if args.dry_run:
                for member in members:
                    print(f"{member.size:>12} {member.name}")
                print(f"[restore] {len(members)} entradas (simulación)")
                return 0
            for member in members:
                if member.name == "backup.json":
                    continue
                destination = target_root / member.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                source = tar.extractfile(member)
                if source is None:
                    raise RestoreError(f"no se pudo leer {member.name}")
                destination.write_bytes(source.read())
                destination.chmod(0o600)
            metadata = tar.extractfile("backup.json") if "backup.json" in tar.getnames() else None
            if metadata is not None:
                info = json.loads(metadata.read().decode("utf-8"))
                print(f"[restore] copia del {info.get('created', '?')} restaurada en {target_root}")
    except (tarfile.TarError, RestoreError, json.JSONDecodeError) as exc:
        print(f"[restore] {exc}", file=sys.stderr)
        return 1
    print(f"[restore] {len(members)} entradas restauradas en {target_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
