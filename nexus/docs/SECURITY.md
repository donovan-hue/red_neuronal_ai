# Seguridad y datos

NEXUS es un prototipo y no debe exponerse públicamente sin una revisión del
entorno, HTTPS, controles de acceso y límites de gasto compartidos.

## Ejecución segura por defecto

- Los tres servidores (`nexus/src/server.py`, `nexus_single.py`, `api.py`) escuchan
  en `127.0.0.1`. Para exponerlos hay que definir `NEXUS_HOST` **y**
  `NEXUS_ALLOW_PUBLIC=1`; sin esa variable el arranque se detiene con un error.
- Con `NEXUS_PRIVATE_MODE=1` la dirección se fuerza a `127.0.0.1` y se exige
  `NEXUS_AUTH_FILE` con al menos un usuario.
- `docker-compose.yml` publica el puerto solo en `127.0.0.1`; el contenedor escucha
  en `0.0.0.0` porque así funciona dentro de su red aislada.
- Sin claves de proveedor no sale tráfico a internet: el motor local, el RAG y las
  herramientas son locales. Si configuras un proveedor, el prompt viaja a ese
  proveedor.
- El servidor MCP (`nexus/src/mcp_server.py`) usa solo `stdio`: no abre puertos.
- La herramienta `python` está deshabilitada y las herramientas MCP se registran con
  lista blanca y la etiqueta `[MCP no confiable]`.
- El uso indebido (scraping abusivo, ataques, contenido ilegal) no está permitido por
  el proyecto; las herramientas incluidas no lo facilitan y las decisiones son de
  quien lo despliega.

## Datos y retención

- El chat web usa memoria temporal por solicitud (`:memory:`), así que no hay
  fugas entre clientes. El historial del navegador se guarda en `localStorage`
  (`nexus.history.v1`, máximo 20 conversaciones) y se borra desde la propia UI o
  limpiando el almacenamiento del sitio.
- El historial persistente del servidor es **opcional** (`NEXUS_CONVERSATION_DB`),
  está aislado por identidad y se puede listar, exportar y borrar por API.
- Los hechos de memoria tienen TTL opcional, límite por identidad y comando de
  olvido (`/api/memory/forget`). Los documentos subidos viven en
  `nexus/docs/uploads` con permisos 0600 y se eliminan por API.
- Los logs (`runs/nexus.log`, `runs/audit.log`) rotan por tamaño; la auditoría
  registra acciones y rechazos sin tokens ni contenido de mensajes.
- Copias de seguridad: `nexus/scripts/backup.py` genera tar.gz con permisos 0600
  y `restore.py` valida rutas y tamaños. Protégelas: contienen memoria y documentos.
- El archivo de usuarios contiene solo huellas SHA-256 de tokens aleatorios;
  protégelo (0600), no lo subas a Git y rótalo con `auth.py --rotate`.

## Límites conocidos

- Los límites de velocidad son por proceso por defecto; `NEXUS_RATE_DB` permite
  compartirlos entre procesos en un mismo host. La concurrencia es por proceso.
  Un proxy puede hacer que varios clientes compartan dirección.
- La cuota opcional cuenta llamadas, no dinero ni tokens. No hay presupuesto
  monetario ni limitador entre hosts; configura límites en el proveedor.
- Las respuestas RAG, la memoria, las observaciones de herramientas y la salida
  de servidores MCP se tratan como datos no confiables, pero eso reduce el riesgo
  sin eliminarlo: no hay garantía contra prompt injection.
- La ejecución de Python está deshabilitada. No debe habilitarse sin un sandbox
  independiente, con aislamiento de red, CPU, memoria, procesos y archivos.
- El cliente MCP ejecuta procesos locales con el usuario del servidor: solo
  registra herramientas de `allow_tools`, con tiempo y tamaño máximos, entorno
  mínimo y cierre al apagar. Un servidor MCP de terceros sigue siendo código
  ajeno ejecutándose con tus permisos.
- La plantilla Caddy no sustituye auditoría, gestión segura de certificados,
  control de acceso de red ni monitorización del despliegue.
- Las claves sin fecha de caducidad creadas por versiones anteriores deben
  rotarse. Una clave comprometida debe revocarse inmediatamente.

## Modo privado

`run-private.sh` exige autenticación, fuerza loopback y rechaza llamadas de los
motores API; no proporciona sandbox de procesos, cifrado de almacenamiento ni
bloqueo de tráfico saliente a nivel del sistema. Instalar dependencias o
actualizar artefactos puede requerir red. Proteger la sesión y el dispositivo
sigue siendo responsabilidad del propietario.
