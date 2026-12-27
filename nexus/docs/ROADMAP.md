# Hoja de ruta

Estado de la implementación a 2026-12-26. Las pruebas de este repositorio son
simuladas y no sustituyen la validación real en Termux/Android o con servicios
externos; lo pendiente **no** se presenta como terminado.

## Validación local de esta pasada

- **273 pruebas unittest** en `.venv`, todas correctas; incluye los dobles de motor
  local, streaming y fallback del arnés.
- `checklist_local/server.py --run`: **27 correctos, 0 fallos, 1 bloqueado**
  (`nexus_runtime`); no se marca como resuelto.
- `nexus_single.py selftest`: **84/84**; `ruff check .` y `mypy` sin hallazgos.
- `bash nexus/run.sh serve` arrancó sin PyTorch en `127.0.0.1:18080` y
  `/api/health` respondió 200; el proceso de prueba se detuvo.
- La v3 sigue sin commit, push ni PR. Termux, KRONOS real, modelos reales, claves y
  archivos personales siguen pendientes de validación externa.

## Hecho

### Código y arquitectura
- Servidor NEXUS con una sola configuración validada (`nexus/src/config.py`) y
  anulaciones por entorno (`PORT`, `NEXUS_HOST`, `NEXUS_MEMORY_DB`).
- Separación motor / agente / herramientas / RAG / memoria / ingestión / MCP.
- Cierre ordenado de hilos, procesos hijos y clientes MCP.

### Seguridad
- Autenticación por archivo con roles y vigencia; rutas administrativas protegidas.
- Token de API obligatorio para proveedores de pago; límites por IP y ruta.
- CSP estricta, sin inline, `frame-ancestors 'none'`, HSTS opcional.
- Errores saneados en HTTP y en SSE; auditoría con rotación.

### API
- OpenAPI 3.1 servido en `/api/openapi.yaml` y verificado contra las rutas reales.
- `/v1` con modelo canónico `sabado`, alias `nexus` y generación local directa `k: 1`.
- Tareas con estado persistente, cancelación y código de salida.
- Historial de conversaciones opcional por identidad con exportación Markdown.

### Modelo y entrenamiento
- Tokenizador con prefijo de roles, decodificación incremental y checkpoint atómico.
- Huella del dataset para impedir continuar sobre datos incompatibles.
- Evaluación con memoria aislada y tamaño configurable.
- Hash publicado del modelo clásico (`modelo.npz.sha256`).

### Datos y RAG
- Búsqueda híbrida BM25 + hash con RRF, caché invalidada por huella de fuentes.
- Subidas con nombre saneado, tamaño máximo y extracción de texto/HTML/PDF.
- Corpus sintético reproducible con semilla.

### Agente
- Herramientas con lista blanca, calculadora `ast`, memoria por identidad con TTL.
- Guardas y verificación explícita (`PASS`), autoconsistencia acotada.
- Enrutado por tarea y preferencia local.

### UI
- Identidad visible como Sábado en la interfaz principal y el avatar.
- SSE con `AbortController`, historial local, exportación, panel de estado,
  benchmark y accesibilidad (foco visible, movimiento reducido, sin inline).

### Termux / KRONOS
- Cliente MCP stdio con límites y salida no confiable.
- Guía de Termux, unidad systemd, arranque con Termux:Boot y ejemplo de KRONOS MCP.

### Pruebas y CI
- 100+ pruebas unittest sin red ni torch obligatorio.
- Workflows de lint (ruff + mypy), sintaxis JS y shell, contratos locales,
  cobertura, `pip-audit`, CodeQL, imagen Docker con healthcheck y ejecución nocturna
  del modelo. La base declara CI verde en PR #4; esta v3 aún no se ha publicado ni
  ejecutado en GitHub.

### Repositorio y despliegue
- Licencia MIT, historial de cambios, guía de contribución, política de seguridad.
- Dependencias fijadas, hash del modelo, Docker/compose, guías de operación.

## Pendiente (requiere entorno o decisión externa)

- **Ejecución real en un teléfono Android** con Termux: la implementación y las
  pruebas simuladas no equivalen a validación en dispositivo. Requiere instalar y
  ejecutar el servidor, comprobar los modelos reales 3B/1.5B y obtener una respuesta
  `ok:true` del backend KRONOS autenticado. No se afirma esa validación en esta pasada.
- **Cifrado de archivos o copias de seguridad**: requiere una decisión del propietario
  sobre la dependencia (por ejemplo `age` o GPG); no está implementado.
- **Validación semántica del split clásico**: `validation_split` es reproducible y
  agrupa las `X` idénticas, pero no detecta duplicados semánticos ni contaminación
  entre fuentes; esa revisión sigue pendiente.
- **Arquitectura y activaciones configurables** de la red clásica: la implementación
  actual usa una capa oculta y sigmoide fija; sigue pendiente.
- **Corpus con licencias verificadas, detección de duplicados y contaminación
  train/test**: el corpus sintético reproducible no sustituye esa revisión.
- **Benchmarks externos comparables**: no implementados.
- **CI y publicación de esta v3**: requiere commit, push y ejecución en GitHub; no se
  hizo en esta fase.
- **Reentrenamiento del modelo grande**: requiere `torch` y GPU; este entorno no los
  tiene. La validación publicada usa la cola de `train.bin` del release, no un
  conjunto independiente (ver `nexus/models/manifest.json` → `val_independent`).
- **Reproducir exactamente el checkpoint `v0.1`** desde cero: solo se verifica su
  hash e interoperabilidad; no se reentrena en CI.
- **Rotación automática de tokens** por calendario: hoy es manual (`auth.py --rotate`).
- **Métricas históricas** (Prometheus persistente): se exponen en texto, sin
  almacenamiento de series.
- **Firma/attestation de la imagen Docker**: se construye en CI, sin firma `cosign`.

## Criterios para cerrar cada pendiente

| Pendiente | Evidencia necesaria |
| --- | --- |
| Termux real | registro de instalación, `/api/health` y una conversación con herramienta |
| KRONOS MCP | lista de herramientas registradas y una llamada real con salida marcada |
| Cifrado | decisión del propietario y prueba de cifrado/restauración del respaldo |
| Split clásico | división reproducible y prueba de ausencia de contaminación |
| Arquitectura clásica | configuración validada y entrenamiento con activaciones elegidas |
| Corpus | licencias, duplicados y separación train/test documentados |
| Benchmarks externos | ejecución comparable con datasets y métrica publicada |
| CI/publicación | commit, push, PR y checks de esta v3 |
| Reentrenamiento | `train.py` con pérdida de validación en un split independiente |
| Rotación de tokens | tarea programada probada con dos rotaciones y revocación |
| Métricas históricas | endpoint con series y prueba de retención |
| Firma de imagen | imagen con attestation verificada por `cosign verify` |
