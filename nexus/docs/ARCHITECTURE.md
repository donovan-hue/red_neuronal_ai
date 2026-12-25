# NEXUS — arquitectura y límites actuales

Estado: prototipo funcional con pruebas locales. Los artefactos entrenados no están
en Git: descarga el release (`nexus/get_model.sh`) o prepara el corpus y entrena.
Lo pendiente y lo no verificado está en `docs/ROADMAP.md`.

## Componentes

- `src/model.py`: transformer causal PyTorch con RMSNorm, RoPE, SwiGLU, GQA y
  embeddings atados.
- `src/corpus.py` / `src/train.py`: tokenizer `tokenizers`, dataset, prefijo de
  roles, entrenamiento con guardado atómico y conservación del mejor modelo de
  validación.
- `src/engine.py`: contrato común para motor local y proveedores HTTP; expone
  `complete()` y `stream()`.
- `src/agent.py`: plan, recuperación, bucle de herramientas, guardas, verificación,
  autoconsistencia, memoria y enrutado.
- `src/tools.py`: calculadora AST restringida, reloj, memoria SQLite y registro de
  herramientas. La ejecución de Python está deshabilitada.
- `src/rag.py`: índice híbrido BM25 + hash (512 dimensiones) fusionado con RRF
  (k=60), caché gzip validada por huella de fuentes.
- `src/ingest.py`: subidas con nombre saneado, límite de tamaño y extracción de
  texto, HTML y PDF (si `pypdf` está instalado).
- `src/store.py`: auditoría con rotación, conversaciones opcionales y métricas.
- `src/mini.py`: red siamesa NumPy entrenada en el corpus (buscador de pasajes),
  entrenamiento en `scripts/mini_train.py` (`./run.sh mini-train`).
- `src/harness.py`: arnés determinista que responde sin LLM (cálculo, fecha,
  corpus) cuando no hay motor disponible.
- `src/mcp.py`: cliente MCP por stdio con lista blanca de herramientas.
- `src/mcp_server.py`: servidor MCP por stdio que expone las herramientas de
  NEXUS (`initialize`, `tools/list`, `tools/call`) con lista blanca opcional.
- `src/config.py`: validación estricta al arrancar y anulaciones por entorno.
- `src/server.py`: API basada en `http.server`, SSE, tareas, límites y seguridad.
- `web/`: UI sin inline (`index.html`, `app.js`, `style.css`) y demo del avatar
  (`avatar-demo.html`, `avatar-demo.js`).

## Streaming

`Agent.solve(..., on_token=...)` pide al motor que emita fragmentos durante la
generación y reenvía solo el sufijo nuevo de la respuesta final. Los pasos
intermedios (herramientas, borradores) no se envían al cliente: se publican como
eventos `tool`/`candidate`. El cliente puede cortar con `AbortController`; el
servidor detecta el cierre y deja de escribir. No hay todavía un botón que cancele
la generación del motor una vez iniciada.

## Verificación y herramientas

La calculadora acepta solo operaciones aritméticas y aplica límites de longitud,
complejidad y magnitud. Un guard determinista corrige operaciones que puede extraer
del enunciado. No es un parser general de lenguaje natural.

El verificador crítico exige un `PASS` explícito como respuesta completa; un error
del verificador se trata como fallo, no como éxito. Su alcance se limita a las
tareas críticas configuradas.

El registro de herramientas incluye una entrada de Python deshabilitada. El modo
`-I` no restringe archivos, red, procesos ni secretos y no se considera aislamiento.

El texto recuperado, la memoria, las observaciones de herramientas y la salida MCP
se presentan como datos no confiables, nunca como instrucciones.

## Memoria

La memoria SQLite distingue hechos y trayectorias y está **aislada por identidad**:
cada consulta, olvido y límite de hechos filtra por `identity`. Los hechos caducan
con TTL opcional y se recortan por identidad. Las trayectorias solo se reutilizan
cuando están verificadas.

El chat web no comparte memoria: cada petición usa `:memory:` y
`trajectory_exemplars=0`. La memoria persistente se consulta por la identidad
autenticada en `/api/memory`.

## Recuperación

BM25 indexa `data/*.txt` y `docs/knowledge.jsonl`, más los documentos subidos en
`docs/uploads` (si el directorio existe). La recuperación léxica se combina
con una codificación hash barata y se fusiona por RRF. La caché gzip se invalida
con una huella de tamaños y fechas de las fuentes; `/api/rag/reindex` fuerza la
reconstrucción.

## Entrenamiento y evaluación

El checkpoint contiene modelo, optimizador y configuración de arquitectura; la
reanudación valida dimensiones y vocabulario. `best.pt` se guarda solo cuando
mejora la pérdida de validación. `--additional-steps` continúa por un número
explícito de pasos.

El benchmark usa generadores deterministas de `src/synth.py`, semillas
configurables, items por tarea configurable y memoria aislada. Los brazos son
`rawlm`, `lm_cot`, `tools` y `tools+router`; las puntuaciones son coincidencias
exactas, no calidad general. Los números de `docs/RESULTS.md` son históricos.

## Verificación del release

`get_model.sh` descarga los artefactos, comprueba SHA-256 y tamaños, reconstruye el
vocabulario y deriva la validación de la cola de `train.bin`. El manifiesto lo
declara con `val_independent: false`: **no hay split independiente** publicado.

## API y controles

- Endpoints y esquemas en `docs/openapi.yaml` (servido en `/api/openapi.yaml`).
- Rutas administrativas: rol `admin` o `X-Nexus-Admin-Token`.
- `/api/chat` con proveedor de pago exige `X-Nexus-Api-Token`.
- Límites: 10 peticiones/minuto por IP y ruta, 4 chats simultáneos, cuerpos y
  historial acotados, `k` entre 1 y 10.
- Errores saneados (sin trazas) en HTTP y SSE; auditoría sin contenido sensible.

Para exposición pública siguen haciendo falta HTTPS (plantilla Caddy incluida),
presupuesto de gasto en el proveedor y supervisión externa.

## Duplicación con `nexus_single.py`

`nexus_single.py` se mantiene como demostrador de un solo archivo, sin
dependencias, con su propio cliente y arnés determinista. Se acepta la duplicación
deliberadamente para que ese archivo siga siendo autocontenido; las correcciones de
seguridad se aplican en ambos y las pruebas cubren los dos.

## Reproducibilidad

```bash
./run.sh setup
./run.sh eval --arms rawlm,lm_cot,tools,tools+router --n 6
python -m unittest discover -s tests      # desde la raíz
```
