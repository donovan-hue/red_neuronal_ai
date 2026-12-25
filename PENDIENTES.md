# Lista única de desarrollo

**Objetivo:** NEXUS para uso individual y confidencial en Android/Termux, con KRONOS
MCP local y supervisión del propietario. `checklist_local/` es el panel de
verificación técnica; este archivo es la hoja de ruta.

**Cómo mantenerla:** una casilla solo se marca al implementar, probar y documentar.
Las tareas condicionadas requieren decisión explícita del propietario. No subir
secretos ni datos privados.

**Estado al 2026-12-25:** bloques 1, 3 (cliente), 4, 6, 7, 9 y la parte de
documentación/despliegue están implementados y cubiertos por pruebas locales.

Además se verificó en un **Android real con Termux** (aarch64, Python 3.14.11,
numpy 2.5.5 del sistema, node 26.15.1): 133 pruebas unittest en verde, `ruff`
limpio, hash del modelo OK, `checklist_local` 27 ok / 0 fallos / 1 bloqueado,
servidor arriba con `/api/health` 200, estáticos 200, OpenAPI 200 y errores
400/403/503/404 correctos. El cliente MCP se conectó al **KRONOS MCP real**
(184 herramientas, lista blanca y bloqueo de no autorizadas verificados); una
respuesta `ok:true` de KRONOS necesita su backend autenticado. Sin `torch` el
transformer local no se puede cargar en el teléfono.

Evidencia por bloque: `tests/`, `checklist_local/server.py --run`,
`nexus/docs/ROADMAP.md`.

## 1. Seguridad, privacidad y control local

- [x] Autenticación individual, roles, caducidad, rotación y revocación probadas
      (`tests/test_user_auth.py`); fallo cerrado si falta el archivo o el token.
- [x] Modo privado fuerza `127.0.0.1` y exige al menos un usuario
      (`tests/test_private_mode.py`). El aislamiento frente a otras apps del
      dispositivo depende de Android y no se puede certificar aquí.
- [x] Datos externos marcados como no confiables (RAG, memoria, observaciones, MCP)
      con pruebas de inyección (`tests/test_engine_security.py`).
- [x] Inventario y retención: TTL de hechos, límite por identidad, borrado de
      conversaciones y documentos, rotación de auditoría y `prune` de copias.
- [x] Respaldo y restauración privada con `nexus/scripts/backup.py` y `restore.py`
      (rutas seguras, `--dry-run`, permisos 0600, pruebas en `tests/test_ops.py`).
- [ ] Cifrado de archivos o del respaldo: no implementado; requiere decisión del
      propietario sobre la dependencia (por ejemplo `age` o GPG).
- [x] Claves solo por entorno, permisos 0600, errores saneados y sin secretos en logs
      (`tests/test_no_secrets.py`, `tests/test_server_api.py`).
- [x] Límites de peticiones y concurrencia probados; `loadtest.py` mide latencia y la
      documentación aclara que la cuota cuenta llamadas, no dinero.
- [x] Python arbitrario deshabilitado en la calculadora y en el registro de herramientas.

## 2. Android, Termux y operación individual

- [x] Instalado en el teléfono real: Android aarch64, Termux, Python 3.14.11,
      node 26.15.1, repo en `~/red_neuronal_ai` (rama del PR).
- [x] NumPy 2.5.5 disponible como paquete de Termux; `tokenizers` 0.23.3 requiere
      `LD_PRELOAD=$PREFIX/lib/libpython3.14.so`; `torch` no existe para Android y
      queda documentado como alternativa el arnés determinista o un proveedor API.
- [ ] Descargar el checkpoint, ejecutar el modelo local y medir memoria, latencia,
      batería y temperatura: imposible sin `torch` en el dispositivo.
- [x] Inicio del servidor y API probados en el teléfono: `/api/health` 200,
      estáticos 200, OpenAPI 200, `/api/ready` 503 sin motor, validaciones 400,
      admin 403, historial 503, desconocido 404 y SSE de error saneado. El chat real
      queda pendiente de motor; la autenticación se probó en Linux.
- [x] Sin llamadas a proveedores cuando no hay claves ni motor `api`
      (`checklist_local` → `local_only`, `tests/test_engine_security.py`).
- [x] Errores comprensibles: configuración validada al iniciar, `/api/ready`,
      mensajes de ingestión y de tareas (`tests/test_config.py`, `test_storage_ingest.py`).
- [x] Guía de instalación, operación, actualización y recuperación en
      `nexus/docs/TERMUX.md`.

## 3. Integración NEXUS ↔ KRONOS MCP

- [x] Cliente MCP stdio con ciclo de vida, cierre de procesos y timeout
      (`nexus/src/mcp.py`, `tests/test_mcp.py`). Sin reconexión automática: un
      servidor caído devuelve error y el agente lo informa.
- [x] Descubrimiento y registro con lista blanca `allow_tools`, nombres
      `mcp_<servidor>_<herramienta>` y validación de configuración.
- [x] Llamadas con límite de tiempo, tamaño máximo de mensaje y salida marcada
      `[MCP no confiable]`.
- [x] Entorno mínimo para el proceso hijo (sin claves de API heredadas) y cierre de
      todos los clientes al apagar.
- [x] Pruebas de desconexión, permisos, entradas inválidas y salidas maliciosas con
      un servidor MCP falso (`tests/fixtures/mcp_echo.py`).
- [x] Configuración de proveedor real (`set_provider.sh`, `nexus/.env` con
      permisos 600) y token solo cuando hay exposición.
- [x] Motor de lenguaje real en el teléfono (llama.cpp + `local_llm`) y validación de
      claves al guardarlas.
- [x] Apertura tipo app: atajo de Termux:Widget, arranque con Termux:Boot y
      manifiesto instalable con iconos y service worker.
- [x] Instalación de un solo paso en Termux (`install_termux.sh`,
      `serve_termux.sh`, `docs/INSTALL.md`).
- [x] Motor entrenado sin torch: red siamesa NumPy (`./run.sh mini-train`) que
      responde con el pasaje más relevante del corpus.
- [x] Sin motor LLM el servidor responde con el arnés determinista y la UI lo
      muestra como «arnés sin LLM» (`nexus/src/harness.py`, 9 pruebas).
- [x] Interfaz responsive (móvil, tablet, escritorio), temas claro/oscuro,
      panel lateral y controles de administración ocultos salvo admin.
- [x] Blindaje de exposición: loopback por defecto en los tres servidores,
      `NEXUS_ALLOW_PUBLIC` obligatorio, Docker en `127.0.0.1`, pruebas propias.
- [x] API compatible con OpenAI (`/v1/models`, `/v1/chat/completions`, streaming
      SSE `chat.completion.chunk`, autenticación y límites compartidos).
- [x] NEXUS como servidor MCP por stdio (`nexus/src/mcp_server.py`,
      `./run.sh mcp`, pruebas de protocolo y de ida y vuelta por stdio).
- [x] Conexión completa en Termux con el KRONOS MCP real: handshake, 184
      herramientas, `allow_tools` deja solo la autorizada, bloqueo de las demás y
      registro `mcp_kronos_*` con descripción `[MCP no confiable]`. Las llamadas al
      backend devuelven 401/`UPSTREAM_TIMEOUT` porque su backend no está
      autenticado/levantado; falta una respuesta `ok:true`.
- [x] Documentación conjunta y ejemplo de configuración privada
      (`nexus/docs/TERMUX.md` §5, `nexus/config.json` → `mcp`).

## 4. API y arquitectura

- [x] OpenAPI 3.1 en `nexus/docs/openapi.yaml`, servido en `/api/openapi.yaml` y
      verificado contra las rutas reales (`tests/test_web.py`).
- [x] Validación y errores uniformes en las rutas relevantes
      (`tests/test_server_api.py`, `tests/test_tasks.py`).
- [x] Cancelación y seguimiento persistente de tareas, con código de salida y
      limpieza de procesos hijos.
- [x] Un solo worker documentado y operativo para la API clásica (`Procfile`,
      `nexus/docs/DEPLOY.md`), con el motivo: el modelo vive en memoria.
- [x] Configuración por entorno validada al iniciar (`NEXUS_HOST`, `PORT`,
      `NEXUS_MEMORY_DB`, `tests/test_config.py`).
- [x] Duplicación NEXUS ↔ `nexus_single.py` revisada: se mantiene independiente a
      propósito (demostrador sin dependencias); decisión en `nexus/docs/ARCHITECTURE.md`.

## 5. Red neuronal clásica

- [ ] División reproducible de entrenamiento/validación en el flujo clásico: la API
      acepta `validation` explícita, pero no genera el split automáticamente.
- [x] Checkpoint versionado con hash publicado (`modelo.npz.sha256`) y carga sin
      pickle.
- [ ] Arquitectura y activaciones configurables por configuración validada: hoy el
      perceptrón usa una capa oculta y sigmoide fija.
- [x] Pruebas de entrenamiento, persistencia, fallos y entradas inválidas
      (`tests/test_training.py`, `tests/test_hardening.py`, `tests/test_core.py`).

## 6. Agente, conversación e interfaz

- [x] Demostración del avatar conectada al agente real vía SSE
      (`nexus/web/avatar-demo.js`); `nexus_single.py` sigue siendo una simulación
      declarada como tal.
- [x] Historial persistente opcional aislado por identidad, con listado, exportación
      Markdown y borrado (`tests/test_server_api.py`).
- [x] Streaming real de deltas de la respuesta final y corte al cerrar la conexión
      (`tests/test_streaming.py`). La cancelación es por cierre de conexión; no hay
      botón de cancelación del lado del motor en curso.
- [x] Registro de herramientas, lista blanca y administración visible
      (`/api/config` de solo lectura, `tests/test_config.py`).
- [x] Presupuesto de tiempo y de pasos por tarea con recuperación de errores.
- [x] Enrutado por tarea y seguimiento de tokens/coste de proveedores.
- [x] Reintento controlado en la UI y exportación privada de conversaciones a Markdown.

## 7. RAG y memoria

- [x] Carga, listado, eliminación e indexación de documentos
      (`/api/docs`, `/api/docs/delete`, `/api/rag/reindex`).
- [x] PDF y HTML con límites de tamaño y extracción segura (`tests/test_storage_ingest.py`).
- [x] Citas y fragmentos verificables en la respuesta (`sources` en el evento `done`).
- [x] Búsqueda híbrida BM25 + hash con fusión RRF. Sin reordenador neuronal.
- [x] Actualización y borrado selectivo con invalidación por huella de fuentes.
- [x] Memoria persistente opcional por identidad con consulta, olvido, caducidad y
      límites.

## 8. Datos, entrenamiento y evaluación

- [ ] Ampliar y limpiar el corpus con licencias verificadas: el corpus sintético es
      reproducible, pero no sustituye datos revisados.
- [ ] Detección de duplicados y contaminación train/test en el corpus grande.
- [x] Checkpoints reanudables, guardado atómico y conservación del mejor modelo de
      validación (`nexus/src/train.py`); validación del release marcada como no
      independiente en el manifiesto.
- [x] Evaluaciones reproducibles en español con tamaño configurable y memoria aislada
      (`nexus/src/eval.py`, `tests/test_synth_corpus.py`).
- [ ] Benchmarks externos comparables: no implementados.
- [x] Medición de calidad, latencia, memoria y coste por tarea
      (`nexus/scripts/bench.py`, `nexus/scripts/loadtest.py`, `last_usage`/`last_cost`).
- [x] Evaluación de seguridad e inyección antes de cada release
      (`tests/test_engine_security.py`, `tests/test_web.py`, `checklist_local`).

## 9. Calidad, mantenimiento y documentación

- [x] Pruebas unitarias, de integración, de carga y de concurrencia
      (`tests/`, `nexus/scripts/loadtest.py`).
- [x] CI de GitHub en verde (PR #4): lint + mypy, unittest 3.10-3.13, cobertura,
      contratos locales, `pip-audit`, CodeQL, imagen Docker con healthcheck y
      nocturno del modelo (`.github/workflows/`).
- [x] Versiones fijadas (`requirements.txt`, `nexus/requirements.txt`,
      `requirements-dev.txt`, `requirements.lock`) con revisión semanal de Dependabot.
- [x] Análisis de vulnerabilidades y control de secretos
      (`pip-audit` en CI, `tests/test_no_secrets.py`, CodeQL).
- [x] Logs JSON con rotación y métricas en texto Prometheus; sin alertas externas.
- [x] Documentación actualizada (README, `nexus/README.md`, `nexus/docs/*`,
      `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`).

## 10. Antes de fusionar y cerrar

- [x] Casillas aplicables revisadas en este archivo; las condicionadas quedan
      abiertas con su motivo.
- [x] Diff sin secretos ni artefactos grandes (`tests/test_no_secrets.py`,
      `.gitignore`, `.dockerignore`).
- [x] Suite y panel local en verde: `python -m unittest discover -s tests`,
      `python checklist_local/server.py --run`, `nexus_single.py selftest`.
- [ ] Verificar el flujo completo en el teléfono real con NEXUS y KRONOS MCP.
- [x] Cambios subidos a la rama de la sesión y PR abierto sin fusionar.
- [ ] Fusionar el PR solo con autorización explícita del propietario.

## Bloqueos conocidos

| Tema | Motivo | Qué haría falta |
| --- | --- | --- |
| `nexus_runtime` en `checklist_local` | faltan `torch`/`tokenizers` en este entorno | instalar `nexus/requirements.txt` en una máquina con ruedas |
| Termux real | no hay dispositivo Android accesible | ejecutar `nexus/docs/TERMUX.md` en el teléfono |
| KRONOS MCP real | backend privado no disponible | apuntar `mcp.servers.kronos` al servidor y probar una herramienta |
| Reentrenamiento | sin GPU ni `torch` aquí | `nexus/run.sh train` en máquina con GPU |
