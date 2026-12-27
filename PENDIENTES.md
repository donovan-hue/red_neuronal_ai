# Lista única de desarrollo

**Objetivo:** NEXUS para uso individual y confidencial en Android/Termux, con KRONOS
MCP local y supervisión del propietario. `checklist_local/` es el panel de
verificación técnica; este archivo es la hoja de ruta.

**Cómo mantenerla:** una casilla solo se marca al implementar, probar y documentar.
Las tareas condicionadas requieren decisión explícita del propietario. No subir
secretos ni datos privados.

**Estado al 2026-12-26:** el candidato v3 está en cambios locales sin confirmar ni
publicar. La validación de esta pasada usa el `.venv` del workspace y dobles de
prueba; no certifica Android/Termux, KRONOS real, modelos reales, claves ni archivos
personales. Los resultados históricos de otras ejecuciones no se reutilizan como
evidencia de esta v3.

Una casilla `[x]` significa implementación y verificación local/simulada; una tarea
que necesita un dispositivo, credenciales, datos personales o una decisión del
propietario permanece `[ ]`. Evidencia por bloque: `tests/`,
`checklist_local/server.py --run` y `nexus/docs/ROADMAP.md`.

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

- [ ] Validar la instalación en un teléfono real con Termux: Android, Python, Node,
      permisos y ruta `~/red_neuronal_ai`. La copia del workspace no es evidencia del
      dispositivo.
- [ ] Comprobar en Termux las versiones de NumPy y `tokenizers`, incluido el
      `LD_PRELOAD` si lo requiere el paquete. `torch` no está disponible para Android;
      el servidor ligero usa arnés, `mini` o `llama.cpp`, sin instalarlo.
- [ ] Descargar artefactos y ejecutar un modelo local real, midiendo memoria,
      latencia, batería y temperatura. Requiere archivos/modelo y `llama.cpp`; no se
      afirma esa validación. El motor nativo PyTorch sigue sin poder cargarse en
      Android sin `torch`.
- [ ] Probar en el teléfono `/api/health`, estáticos, OpenAPI, `/api/ready`,
      validaciones, admin, historial, 404 y SSE. En el workspace se verificó el
      arranque local y `/api/health` 200; el chat real queda pendiente de motor.
- [x] Sin llamadas a proveedores cuando no hay claves ni motor `api`
      (`checklist_local` → `local_only`, `tests/test_engine_security.py`).
- [x] Errores comprensibles: configuración validada al iniciar, `/api/ready`,
      mensajes de ingestión y de tareas (`tests/test_config.py`, `test_storage_ingest.py`).
- [x] Guía de instalación, operación, actualización y recuperación en
      `nexus/docs/TERMUX.md`, con un único `.venv` y dependencias ligeras; falta
      comprobarla en el dispositivo.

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
- [x] Scripts de configuración de proveedor (`set_provider.sh`) y `nexus/.env` con
      permisos 600; las claves se mantienen fuera de Git. La validación con un
      proveedor real queda pendiente y requiere credenciales del propietario.
- [ ] Motor de lenguaje real en el teléfono (llama.cpp + `local_llm`) y validación de
      claves al guardarlas: requiere artefactos, dispositivo y/o credenciales.
- [ ] Apertura tipo app en el teléfono: atajo de Termux:Widget, arranque con
      Termux:Boot y manifiesto instalable. Los assets existen; falta validarla en
      Android.
- [x] Instalación de un solo paso implementada (`install_termux.sh`,
      `serve_termux.sh`, `docs/INSTALL.md`); su ejecución real en Termux sigue pendiente.
- [ ] Entrenamiento real del modelo sin torch: la red siamesa NumPy
      (`bash nexus/run.sh mini-train`) está implementada, pero requiere corpus y
      ejecución con tus datos; no se certifica con un corpus personal aquí.
- [x] Sin motor LLM el servidor responde con el arnés determinista y la UI lo
      muestra como «arnés sin LLM» (`nexus/src/harness.py`, pruebas locales).
- [x] Interfaz responsive (móvil, tablet, escritorio), temas claro/oscuro,
      panel lateral y controles de administración ocultos salvo admin.
- [x] Blindaje de exposición: loopback por defecto en los tres servidores,
      `NEXUS_ALLOW_PUBLIC` obligatorio, Docker en `127.0.0.1`, pruebas propias.
- [x] API compatible con OpenAI (`/v1/models`, `/v1/chat/completions`, streaming
      SSE `chat.completion.chunk`, autenticación y límites compartidos).
- [x] NEXUS como servidor MCP por stdio (`nexus/src/mcp_server.py`,
      `bash nexus/run.sh mcp`, pruebas de protocolo y de ida y vuelta por stdio).
- [ ] Conexión completa en Termux con KRONOS MCP real: handshake, lista blanca,
      bloqueo de herramientas no autorizadas y registro `mcp_kronos_*`. Requiere el
      servidor y backend reales; una respuesta `ok:true` todavía no está validada.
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
- [x] Workflows de CI implementados (lint + mypy, unittest 3.10-3.13, cobertura,
      contratos locales, `pip-audit`, CodeQL, imagen Docker con healthcheck y
      nocturno del modelo). La ejecución de CI de esta v3 queda pendiente de publicar.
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
- [x] Suite y panel local en verde con `.venv/bin/python`: **273 pruebas unittest**,
      `checklist_local/server.py --run` (**27 ok, 0 fallos, 1 bloqueado: `nexus_runtime`**)
      y `nexus_single.py selftest` (**84/84**). El bloqueo no se certifica como resuelto.
- [ ] Verificar el flujo completo en el teléfono real con NEXUS y KRONOS MCP.
- [ ] Confirmar, subir la rama y abrir un PR: no se hizo commit, push ni PR en esta
      fase; requiere la siguiente autorización del propietario.
- [ ] Fusionar el PR solo con autorización explícita del propietario.

## Bloqueos conocidos

| Tema | Motivo | Qué haría falta |
| --- | --- | --- |
| `nexus_runtime` en `checklist_local` | faltan `torch`/`tokenizers` en este entorno | instalar `nexus/requirements.txt` en una máquina con ruedas |
| Termux real | el workspace no es un dispositivo Android | ejecutar `nexus/docs/TERMUX.md` en el teléfono y registrar evidencia |
| KRONOS MCP real | backend privado no disponible | apuntar `mcp.servers.kronos` al servidor y probar una herramienta |
| Reentrenamiento | sin GPU ni `torch` aquí | `bash nexus/run.sh train` en una máquina con GPU |
