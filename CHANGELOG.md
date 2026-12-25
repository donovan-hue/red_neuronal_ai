# Historial de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y
versionado semántico.

## [Unreleased] — 1.1.0

### Añadido

- Motor de lenguaje real dentro del dispositivo: proveedor `local_llm`
  (OpenAI-compatible en loopback, sin clave) y `nexus/scripts/set_local_model.sh`
  para instalar llama.cpp, descargar un GGUF y arrancarlo con wakelock.
- `set_provider.sh` prueba la clave con una petición real y explica el fallo sin
  mostrarla; opción 4 para el modelo local.

- Uso como app: `nexus/scripts/install_home.sh` (atajo de Termux:Widget y arranque
  con Termux:Boot), manifiesto instalable, iconos 192/512 y service worker; el
  servidor sirve `.webmanifest` y `.png` con su tipo correcto.

### Corregido

- El servidor en Android se cerraba al salir de Termux: el arranque pide
  `termux-wake-lock`, se desengancha del shell (`disown`) y ofrece `--status` y `--fg`.

### Añadido

- `nexus/scripts/set_provider.sh` y carga de `nexus/.env`: conecta Gemini, OpenAI o
  Anthropic sin exportar variables a mano.
- El token de proveedor solo se exige cuando el servidor está expuesto; en
  `127.0.0.1` no hace falta.

### Cambiado

- Fuera los botones de ejemplo sobre el compositor: la entrada es solo texto libre.

### Añadido

- Modelo neuronal entrenado sin `torch`: red siamesa NumPy (`nexus/src/mini.py`) con
  `./run.sh mini-train`, artefactos en `nexus/models/mini.npz` y `mini.json`, estado en
  `/api/status` y respuestas de corpus vía `mini`.


- Arnés determinista como respaldo del servidor y de `POST /v1/chat/completions`
  cuando no hay motor LLM: responde cálculo, porcentajes, mcm/mcd, conversiones,
  fecha y corpus, y declara el resto fuera de alcance. Estado `harness_available`.

### Añadido

- Instalación para el teléfono: `nexus/scripts/install_termux.sh` y
  `nexus/scripts/serve_termux.sh` (arranque/detención con espera de `/api/health`),
  más `nexus/docs/INSTALL.md` para Termux, Linux y Docker.
- Los estáticos de la interfaz (`html`, `css`, `js`, `svg`) se sirven con
  `Cache-Control: no-cache`, así una actualización se ve sin borrar caché.

### Cambiado

- Nombre visible del asistente: **Sábado** (interfaz, título y exportación). Los
  identificadores técnicos siguen siendo `NEXUS_*`, `/api/*` y el repo `red_neuronal_ai`.

- Interfaz rediseñada: una columna en móvil, dos en escritorio, compositor fijo,
  panel lateral deslizante, temas claro y oscuro, tipografía y espaciados nuevos.
- Los controles de administración (benchmark, entrenamiento, config) solo aparecen
  con rol admin; «Salir» solo con sesión.

### Añadido

- Seguro por defecto: los servidores solo escuchan en `127.0.0.1` y exponerlos exige
  `NEXUS_ALLOW_PUBLIC=1`; Docker publica únicamente en loopback.
- Servidor MCP por stdio (`nexus/src/mcp_server.py`, `./run.sh mcp`) con lista blanca
  y pruebas de protocolo y de ida y vuelta con el cliente propio.
- API compatible con OpenAI: `GET /v1/models` y `POST /v1/chat/completions` con
  streaming SSE (`chat.completion.chunk` + `data: [DONE]`) y errores con el formato
  `{"error": {"message", "type", "code"}}`.
- Servidor NEXUS: `/api/health`, `/api/ready`, `/api/metrics`, `/api/openapi.yaml`,
  `/api/docs` (listado, subida y borrado), `/api/rag/reindex`, `/api/memory` y
  `/api/memory/forget`, `/api/conversations` con exportación Markdown, `/api/users`
  y cancelación de tareas con seguimiento persistente.
- Cliente MCP por stdio (`nexus/src/mcp.py`): lista blanca `allow_tools`, tiempos
  máximos, tamaño máximo de mensaje, entorno mínimo y salida marcada como no confiable.
- RAG híbrido BM25 + hash con RRF, huella de fuentes y reconstrucción automática al
  cambiar documentos o subidas.
- UI web con SSE, detención con `AbortController`, historial en `localStorage`,
  exportación a Markdown y demo del avatar conectada al agente real.
- Scripts de operación `backup.py`, `restore.py`, `bench.py` y `loadtest.py`.
- Especificación OpenAPI 3.1, `Dockerfile`, `docker-compose.yml`, unidad systemd,
  arranque para Termux:Boot y guías `docs/TERMUX.md`, `docs/DEPLOY.md`, `docs/ROADMAP.md`.
- CI con lint, matriz 3.10-3.13, cobertura, contratos locales, `pip-audit`, imagen
  Docker, CodeQL y ejecución nocturna del modelo.
- Dependencias fijadas (`requirements.txt`, `nexus/requirements.txt`,
  `requirements-dev.txt`, `requirements.lock`) y hash del modelo clásico.

### Cambiado

- El chat no comparte memoria ni trayectorias entre clientes: cada petición usa
  memoria en `:memory:` y la memoria persistente se consulta por identidad.
- La verificación crítica exige un `PASS` explícito del verificador; un error del
  verificador no cuenta como éxito.
- La autoconsistencia valida `1 <= k <= 10` tanto en la API como en el agente.
- `/api/config` es de solo lectura y exige administrador cuando hay token de admin.
- Las tareas de entrenamiento y evaluación se registran, se pueden cancelar y su
  estado sobrevive al reinicio.
- La UI dejó de usar estilos y scripts inline; CSP estricta sin `unsafe-inline`.

### Corregido

- Fugas de errores internos en respuestas HTTP y en eventos SSE.
- Acceso concurrente a la memoria: una sola conexión con lock reentrante y
  escrituras por identidad.
- Cierre de conexiones SSE y de procesos hijos al apagar el servidor.
- Rutas de subida fuera del árbol del repositorio.
- Importación de `model` cuando `nexus/src` está en `sys.path`.
- `/entrenar` autentica antes de leer y validar el cuerpo (401/503 primero).
- `bench.py` usaba `config.load()` sin ruta y una función inexistente del motor.
- El JS embebido de `nexus_single.py` recibía `\\d` y `\\b` mal escapados; el
  regex de MCM/MCD no extraía números en el navegador.
- El checkpoint `modelo.npz` podía quedar reescrito por las pruebas; ahora se aísla
  y una prueba vigila el hash publicado.

## [0.1] — versión publicada anterior

- Modelo clásico NumPy, API Flask, demostrador de un solo archivo y NEXUS inicial.
