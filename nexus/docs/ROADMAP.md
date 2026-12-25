# Hoja de ruta

Estado real a 2026-12-25. Lo marcado como hecho está implementado y cubierto por
pruebas en este repositorio; lo pendiente **no** se presenta como terminado.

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
- SSE con `AbortController`, historial local, exportación, panel de estado,
  benchmark y accesibilidad (foco visible, movimiento reducido, sin inline).

### Termux / KRONOS
- Cliente MCP stdio con límites y salida no confiable.
- Guía de Termux, unidad systemd, arranque con Termux:Boot y ejemplo de KRONOS MCP.

### Pruebas y CI
- 100+ pruebas unittest sin red ni torch obligatorio.
- Lint (ruff + mypy), sintaxis JS y shell, contratos locales, cobertura,
  `pip-audit`, CodeQL, imagen Docker con healthcheck y ejecución nocturna del
  modelo. Todo verde en GitHub (PR #4, Python 3.10 a 3.13).

### Repositorio y despliegue
- Licencia MIT, historial de cambios, guía de contribución, política de seguridad.
- Dependencias fijadas, hash del modelo, Docker/compose, guías de operación.

## Pendiente (requiere entorno o decisión externa)

- **Ejecución real en un teléfono Android** con Termux: instalación, 133 pruebas,
  `ruff`, servidor y KRONOS MCP ya verificados en un dispositivo aarch64 con Python
  3.14.11. Falta el modelo local (no hay `torch` para Android) y una respuesta
  `ok:true` del backend KRONOS autenticado.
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
| Reentrenamiento | `train.py` con pérdida de validación en un split independiente |
| Rotación de tokens | tarea programada probada con dos rotaciones y revocación |
| Métricas históricas | endpoint con series y prueba de retención |
| Firma de imagen | imagen con attestation verificada por `cosign verify` |
