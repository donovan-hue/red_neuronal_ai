# Lista única de desarrollo

**Objetivo:** NEXUS para uso individual y confidencial en Android/Termux, con KRONOS
MCP local y supervisión del propietario. `checklist_local/` es el panel de
verificación técnica; este archivo es la hoja de ruta.

**Cómo mantenerla:** una casilla solo se marca al implementar, probar y documentar.
Las tareas condicionadas requieren decisión explícita del propietario. No subir
secretos ni datos privados.

**Estado al 2026-12-25:** bloques 1, 3 (cliente), 4, 6, 7, 9 y la parte de
documentación/despliegue están implementados y cubiertos por pruebas locales
(`114+` pruebas unittest, `checklist_local` 27 ok / 0 fallos / 1 bloqueado por
`torch`). Sigue sin verificarse en un teléfono Android real ni con el backend
KRONOS real; el modelo grande no se ha reentrenado aquí.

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

- [ ] Instalar en el teléfono real y registrar versión de Android, arquitectura,
      Termux, almacenamiento, memoria y Python.
- [ ] Verificar NumPy, tokenizers y PyTorch en el dispositivo. Documentado que
      `torch` no tiene ruedas oficiales en Termux (`nexus/docs/TERMUX.md`), sin
      verificación física.
- [ ] Descargar el checkpoint, ejecutar el modelo local y medir memoria, latencia,
      batería y temperatura en el teléfono.
- [x] Inicio, autenticación, conversación y cierre probados en Linux
      (`tests/test_server_api.py`, `tests/test_private_mode.py`); falta repetirlo en
      Android.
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
- [ ] Conexión completa en Termux, incluida una herramienta del backend KRONOS real.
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
- [x] CI de GitHub configurada: lint, matriz 3.10-3.13, cobertura, contratos,
      `pip-audit`, Docker, CodeQL y nocturno del modelo (`.github/workflows/`).
      **Pendiente:** verla verde en GitHub tras el push.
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
