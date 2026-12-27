# red_neuronal_ai

[![CI](https://github.com/donovan-hue/red_neuronal_ai/actions/workflows/ci.yml/badge.svg)](https://github.com/donovan-hue/red_neuronal_ai/actions/workflows/ci.yml)
[![CodeQL](https://github.com/donovan-hue/red_neuronal_ai/actions/workflows/codeql.yml/badge.svg)](https://github.com/donovan-hue/red_neuronal_ai/actions/workflows/codeql.yml)
[![Nightly](https://github.com/donovan-hue/red_neuronal_ai/actions/workflows/nightly.yml/badge.svg)](https://github.com/donovan-hue/red_neuronal_ai/actions/workflows/nightly.yml)
[![License: MIT](https://img.shields.io/github/license/donovan-hue/red_neuronal_ai?label=license)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org)

> El asistente se muestra en la interfaz como **Sábado**. El repositorio y las
> variables de entorno conservan el nombre técnico `NEXUS` para no romper el
> despliegue ni el clon de Termux.

Este repositorio contiene **dos demostradores separados**:

- **Red neuronal clásica** en la raíz (`model.py`, `main.py`, `api.py`). `Procfile` despliega este servicio Flask legado.
- **NEXUS** en `nexus/`, un prototipo de agente con motor local/API, RAG, memoria y benchmark.

No comparten checkpoints ni rutas de API.

La lista de desarrollo está en [PENDIENTES.md](PENDIENTES.md), el estado real y lo
no verificado en [nexus/docs/ROADMAP.md](nexus/docs/ROADMAP.md), y los cambios de
esta revisión en [CHANGELOG.md](CHANGELOG.md).

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r nexus/requirements-termux.txt -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests  # suite completa simulada
.venv/bin/python -m ruff check .                # estilo
.venv/bin/python nexus_single.py selftest       # 84/84
.venv/bin/python checklist_local/server.py --run # panel local
```

## Instalar

- **Teléfono (Termux):** `bash nexus/scripts/install_termux.sh` y luego
  `bash nexus/scripts/serve_termux.sh`.
- **Linux:** crea `.venv`, instala `requirements.txt` y ejecuta `bash nexus/run.sh serve`.
- **Docker:** `docker compose up --build -d` (publica solo en `127.0.0.1`).

Detalle y comprobaciones: [`nexus/docs/INSTALL.md`](nexus/docs/INSTALL.md).

## Demostrador clásico

```bash
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python main.py                 # entrena XOR y escribe modelo.npz
.venv/bin/python predecir.py
.venv/bin/python interactuar.py
```

El checkpoint NPZ se carga con `allow_pickle=False`. No se admiten checkpoints pickle.

API: `POST /predecir` (requiere `x1` y `x2`), `POST /entrenar` y `GET /health`. Los cuerpos JSON se validan y el entrenamiento tiene límites de tamaño. `POST /entrenar` requiere `API_TRAIN_TOKEN` y el header `X-API-Train-Token`.

## Modelo pequeño entrenado (sin torch)

Red siamesa NumPy que se entrena en tu corpus y devuelve el pasaje más relevante.
Corre en Android porque no necesita `torch`:

```bash
bash nexus/run.sh mini-train --steps 240  # crea nexus/models/mini.npz + mini.json
bash nexus/run.sh mini-train --docs 500   # usa hasta 500 pasajes
```

Con el modelo entrenado, el servidor responde preguntas de corpus (`¿quién es…?`)
citando el pasaje. Se identifica como `mini` en `/api/status`.

## Usarlo desde otro proyecto

Sábado expone una API compatible con OpenAI y un servidor MCP. Guía completa en
`nexus/docs/INTEGRACION.md`; ejemplo ejecutable en `nexus/examples/cliente_sabado.py`.

```bash
.venv/bin/python nexus/examples/cliente_sabado.py "escribe un guion de 30 segundos"
```

## Modo desarrollo

```bash
bash nexus/scripts/serve_termux.sh --dev
```

Backend en la terminal con todos los registros a la vista y frontend en el navegador;
lo mismo queda en `nexus/runs/nexus.log`.

## ¿Está respondiendo de verdad?

```bash
bash nexus/scripts/test_engine.sh
```

Muestra el motor activo, si el modelo local responde y la respuesta, con un
veredicto final. Detalle en `nexus/docs/INSTALL.md`.

## Abrirlo en el teléfono como una app

```bash
bash nexus/scripts/install_home.sh
```

Crea el atajo para Termux:Widget (un toque abre Sábado), el arranque automático con
Termux:Boot y deja la interfaz instalable como aplicación desde Chrome. Detalle en
`nexus/docs/INSTALL.md`.

## Si el puerto deja de responder

Android cierra procesos en segundo plano: instala `pkg install termux-api` y usa
`bash nexus/scripts/serve_termux.sh` (activa wakelock). Comprueba con
`--status`; si quieres verlo en vivo usa `--fg`. Detalle en `nexus/docs/INSTALL.md`.

## Motor de lenguaje real

Dos caminos, ambos verificados por el propio script:

```bash
bash nexus/scripts/set_local_model.sh   # modelo dentro del teléfono (llama.cpp), sin claves
bash nexus/scripts/set_provider.sh      # Gemini gratis / OpenAI / Anthropic, con prueba real
```

Con `provider: auto` el motor prefiere el servidor local si responde (`127.0.0.1:8081`),
luego el proveedor con clave; si no hay ninguno, el servidor usa el arnés y el modelo
`mini`. Detalle en `nexus/docs/INSTALL.md`.

## Conectar un modelo de lenguaje real

Sin `torch` en el teléfono, la conversación abierta puede usar un servidor local
`llama.cpp` o un proveedor con clave (Gemini tiene capa gratis). Para un proveedor,
la clave se guarda en `nexus/.env` con permisos `600`, fuera de Git:

```bash
bash nexus/scripts/set_provider.sh      # elige proveedor y pega la clave
bash nexus/scripts/serve_termux.sh      # reinicia con el modelo activo
```

En local no hace falta token adicional: el token de proveedor solo se exige si el
servidor se expone fuera de `127.0.0.1`.

## Sin motor LLM (modo arnés)

Si no hay `torch` (Android) ni claves de proveedor, el servidor **sigue respondiendo**
con reglas exactas: aritmética, porcentajes, mcm/mcd, conversiones, fecha/hora y
búsqueda en el corpus. Se identifica como `arnés sin LLM` y no inventa respuestas
abiertas: las declara fuera de su alcance.

## Seguridad al ejecutar

- Todo escucha en `127.0.0.1` por defecto: no queda visible en la red ni en internet.
- Para exponerlo hace falta `NEXUS_HOST` **y** `NEXUS_ALLOW_PUBLIC=1`; sin eso el
  arranque se detiene con un error claro.
- Sin claves de proveedor no sale tráfico: motor, RAG, herramientas y MCP son locales.
- Despliegue público: Caddy con TLS + autenticación + `NEXUS_PRIVATE_MODE=1`
  (`nexus/docs/SECURITY.md` y `nexus/docs/DEPLOY.md`).

## NEXUS

```bash
bash nexus/run.sh setup                # dependencias, corpus y dataset
bash nexus/run.sh train                # entrenar
bash nexus/run.sh serve                # interfaz y API en :8080
bash nexus/run.sh eval --arms rawlm,lm_cot,tools,tools+router --n 6
bash nexus/run.sh test                 # suite unittest
bash nexus/run.sh lint                 # ruff + node --check
bash nexus/run.sh bench                # tokens/s (o "no disponible" sin torch)
bash nexus/run.sh backup --keep 7      # copia de seguridad del estado
```

Los artefactos se guardan bajo `nexus/models`, `nexus/data` y `nexus/runs`, excluidos de Git. Para descargar el checkpoint publicado:

```bash
bash nexus/get_model.sh
```

NEXUS deshabilita la ejecución de Python porque un subproceso con `-I` no es un sandbox. Para habilitar un proveedor API de pago, configura `NEXUS_API_TOKEN`; para acciones administrativas configura además `NEXUS_ADMIN_TOKEN`. No expongas un servidor sin esos controles en un entorno público.

La UI (`http://127.0.0.1:8080`) usa SSE con botón de detención, historial local,
exportación a Markdown, panel de estado y gráfica del benchmark; todo sin estilos
ni scripts inline (CSP estricta). `nexus/web/avatar-demo.html` conecta el avatar con
el agente real.

Endpoints principales: `/api/chat`, `/api/health`, `/api/ready`, `/api/metrics`,
`/api/status`, `/api/tasks` (y `cancel`), `/api/train`, `/api/eval`, `/api/docs`
(y `delete`), `/api/rag/reindex`, `/api/memory` (y `forget`), `/api/conversations`,
`/api/users` y `/api/openapi.yaml`. La especificación OpenAPI 3.1 está en
`nexus/docs/openapi.yaml`.

Documentación: [nexus/README.md](nexus/README.md) (uso y seguridad),
[nexus/docs/ARCHITECTURE.md](nexus/docs/ARCHITECTURE.md),
[nexus/docs/RESULTS.md](nexus/docs/RESULTS.md),
[nexus/docs/DEPLOY.md](nexus/docs/DEPLOY.md) (Docker, systemd, Caddy),
[nexus/docs/TERMUX.md](nexus/docs/TERMUX.md) y
[SECURITY.md](SECURITY.md).

Despliegue rápido con Docker:

```bash
cp .env.example .env    # define NEXUS_ADMIN_TOKEN y NEXUS_API_TOKEN
docker compose up -d --build
curl -fsS http://127.0.0.1:8080/api/health
```

### API compatible con OpenAI

```bash
curl -s http://127.0.0.1:8080/v1/models
curl -s http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"sabado","messages":[{"role":"user","content":"2+2"}]}'
# streaming
curl -N http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"sabado","stream":true,"messages":[{"role":"user","content":"hola"}]}'
```

`nexus` se acepta como alias de `sabado` por compatibilidad. Con un motor local
activo, `/v1` usa una generación directa de una muestra; el arnés y los proveedores
conservan sus rutas. Si no hay motor ni respuesta del arnés, el error usa el formato
`{"error": {"message", "type", "code"}}`. Comparte autenticación, límite temporal y
los 4 turnos concurrentes de `/api/chat`.

### NEXUS como servidor MCP

```bash
bash nexus/run.sh mcp --allow calc,now  # expone solo esas herramientas
bash nexus/run.sh mcp                   # expone las de `agent.tools` de la config
```

Habla JSON-RPC 2.0 por `stdio`, sin abrir puertos. Ejemplo de cliente (Claude
Desktop u otro agente):

```json
{"mcpServers": {"nexus": {"command": "python3",
  "args": ["/ruta/nexus/src/mcp_server.py", "--allow", "calc,now"]}}}
```

### Simulación local con avatar

Desde la raíz del repositorio:

```bash
.venv/bin/python nexus_single.py serve 8080
```

Abre `http://127.0.0.1:8080`. Esta UI de un solo archivo es una conversación
guionizada de demostración con avatar SVG local; no envía los mensajes a una API.
Para hablar con el agente real usa `bash nexus/run.sh serve` (o la demo del avatar en
`nexus/web/avatar-demo.html`). El servidor se limita a `127.0.0.1` por defecto.

El entrenamiento de la API clásica prepara una copia y solo reemplaza el modelo
activo después de guardar el checkpoint correctamente. Los bloqueos son por
proceso: usa un único worker si habilitas entrenamiento; varios workers no
sincronizan automáticamente sus modelos.

### Entrenamiento y predicción por lotes

`POST /predecir/lote` recibe `{"X": [[0, 1], [1, 0]]}` y devuelve
`predicciones` y `redondeado` para hasta 500 filas. `POST /entrenar` devuelve
`metricas` con la pérdida cuadrática media, precisión binaria y épocas ejecutadas.
Opcionalmente acepta `validation: {"X": [...], "y": [...]}` y `patience` para
detención temprana; cuando se proporcionan datos de validación se restaura el
modelo de la época con menor pérdida de validación. Alternativamente, `validation_split`
recibe una fracción estrictamente entre 0 y 1 y `seed` para crear la división con semilla fija.
El servidor mantiene juntas las filas con la misma `X` para evitar fuga por duplicados;
la respuesta incluye `split` con las cantidades reales de train y validation. No se
deben combinar `validation` y `validation_split`.

Los gradientes se normalizan por el tamaño del lote, por lo que la tasa de
aprendizaje tiene una escala diferente a la de versiones anteriores. El ejemplo
XOR usa `lr=0.4` para conservar la convergencia con 10 000 épocas.
