# Contribuir

Gracias por el interés. Este repositorio tiene dos piezas: el demostrador
clásico (red NumPy + API Flask) y NEXUS (agente local). Antes de abrir un cambio:

## Entorno

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
pip install -r nexus/requirements-termux.txt   # NEXUS sin torch
# opcional, solo si vas a tocar tokenizer/modelo:
pip install -r nexus/requirements.txt
```

## Comprobaciones obligatorias

```bash
python -m unittest discover -s tests -v      # debe quedar todo en verde
python -m ruff check .                       # estilo
python -m mypy                               # tipos en módulos seleccionados
for f in nexus/web/*.js; do node --check "$f"; done
bash -n nexus/run.sh nexus/get_model.sh nexus/run-private.sh
python nexus_single.py selftest              # 84/84
python checklist_local/server.py --run       # 27 ok, 0 fallos, 1 bloqueado sin torch
sha256sum -c modelo.npz.sha256
```

En CI se ejecuta lo mismo con Python 3.10 a 3.13 (ver `.github/workflows/ci.yml`).

## Reglas de código

- Python 3.10+ sin dependencias nuevas en el servidor: solo biblioteca estándar,
  Flask para el demostrador y numpy/httpx para NEXUS.
- Nada de `eval`/`exec` sobre texto del usuario; la calculadora usa `ast` y está
  cubierta por pruebas.
- Los datos recuperados (RAG, memoria, MCP, herramientas) se tratan como no
  confiables y se marcan como tales en los mensajes.
- Nada de HTML generado con `innerHTML` en la UI; usa `textContent` y `createElement`.
- Las claves y tokens nunca se escriben en logs, respuestas ni en el repositorio.
- Los tests no deben depender de red ni de `torch`; si una prueba lo necesita,
  se omite (skip) con un motivo explícito.

## Commits y pull requests

- Un cambio lógico por commit, mensaje en imperativo (`arregla`, `añade`, `documenta`).
- Incluye pruebas para cualquier corrección de comportamiento.
- Actualiza `CHANGELOG.md` en `Unreleased` y, si aplica, la documentación afectada
  (`README.md`, `nexus/README.md`, `nexus/docs/*`).
- No incluyas artefactos pesados (`nexus/models/*`, `backups/`, `.venv/`).

## Seguridad

No abras un issue público con detalles de una vulnerabilidad explotable. Sigue
`SECURITY.md`.
