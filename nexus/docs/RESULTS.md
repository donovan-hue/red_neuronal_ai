# Resultados

Dos clases de cifras: las **verificadas en este repositorio** (reproducibles con
los comandos indicados) y las **históricas** de una revisión anterior, que no deben
presentarse como resultados del código actual.

## Verificado el 2026-12-25

| Comprobación | Comando | Resultado |
| --- | --- | --- |
| Suite completa | `python -m unittest discover -s tests` | 136 pruebas, todas OK |
| Arnés determinista | `python nexus_single.py selftest` | 84/84 (100.0 %) |
| Contratos locales | `python checklist_local/server.py --run` | 27 ok, 0 fallos, 1 bloqueado (sin `torch`) |
| Cobertura (sin torch) | `coverage run --source=nexus/src -m unittest discover -s tests` | 56 % del código de NEXUS (torch excluido de la medición efectiva) |
| Lint | `ruff check .` | sin hallazgos |
| Hash del modelo clásico | `sha256sum -c modelo.npz.sha256` | OK |
| CI de GitHub | Actions del PR #4 | verde: lint+mypy, 3.10-3.13, cobertura, contratos, `pip-audit`, CodeQL, Docker |
| UI web (Chrome Android) | captura real 127.0.0.1:8080 | carga completa; detectó el compositor oculto y el texto `eval:dle`, ambos corregidos en el rediseño |
| Termux/Android aarch64 (Python 3.14.11, numpy 2.5.5) | `unittest`, `ruff`, servidor y cliente MCP | 136 pruebas OK, `ruff` limpio, `/api/health` 200, `/api/ready` 503 sin `torch`, 184 herramientas KRONOS MCP con lista blanca |

Sin `torch`/`tokenizers` no se puede cargar el transformer: la comprobación
`nexus_runtime` queda bloqueada y **no hay cifras de calidad del modelo grande en
este estado**. `nexus/scripts/bench.py` informa `unavailable` y
`nexus/scripts/loadtest.py` mide latencia del servidor sin depender del motor.

## Histórico (revisión anterior, no reproducido aquí)

Con semilla 990001 y 84 preguntas:

| brazo histórico | exactitud histórica |
|---|---:|
| `rawlm` | 27.4 % (23/84) |
| `cot` | 64.3 % (54/84) |
| `tools` | 25.0 % (21/84) |
| `tools+router` | 60.7 % (51/84) |

El código actual acepta `rawlm`, `lm_cot`, `tools` y `tools+router` (`cot` es alias
de `lm_cot`). Para regenerar el informe hace falta un checkpoint y `torch`:

```bash
cd nexus
./get_model.sh
./run.sh eval --arms rawlm,lm_cot,tools,tools+router --n 6
cat runs/eval_report.json
```

El benchmark mide coincidencia tras normalización (espacios, mayúsculas y formato
numérico) en tareas sintéticas generadas por programa. “Exacta” no significa
comparación byte a byte. No mide seguridad, utilidad general, factualidad abierta ni
calidad humana.

## Advertencia sobre la validación

El release publica `train.bin` y no un `val.bin` independiente: la partición de
validación es la cola de ese archivo y el manifiesto la marca
`val_independent: false`. Cualquier pérdida de validación obtenida con esos datos
está optimistamente sesgada.
