# Seguridad

## Versiones soportadas

La rama `main` y la última etiqueta publicada. Las versiones anteriores no
reciben parches.

## Cómo reportar

Abre un aviso privado con *Security → Report a vulnerability* en GitHub. Incluye:
versión o commit, sistema operativo, pasos para reproducir e impacto. No publiques
detalles explotables en issues. Se responde en lo posible en 7 días.

## Modelo de despliegue esperado

- NEXUS escucha en `127.0.0.1` por defecto (`nexus/config.json` → `server.host`).
  Exponerlo en red solo detrás de un proxy con TLS y autenticación.
- `NEXUS_PRIVATE_MODE=1` obliga a usar `NEXUS_AUTH_FILE` con al menos un usuario y
  fuerza el bind local.
- Con `NEXUS_AUTH_FILE`, cada petición `/api/*` exige `Authorization: Bearer <token>`
  y las rutas administrativas exigen rol `admin`.
- Con `NEXUS_ADMIN_TOKEN`, las acciones de administración exigen además
  `X-Nexus-Admin-Token` (comparación en tiempo constante).
- Con un proveedor de pago (`engine.kind == "api"`), `/api/chat` exige
  `X-Nexus-Api-Token` = `NEXUS_API_TOKEN`; sin él el servidor responde 503 y no
  reenvía peticiones.
- Sin usuario con contraseña: no hay sesiones ni cookies, por lo que no hay CSRF
  con estado. Las claves se pasan en cabeceras, nunca en la URL.

## Límites implementados

| Riesgo | Medida |
| --- | --- |
| Fuerza bruta de tokens | límite de peticiones por IP y ruta (`nexus/src/limits.py`), 429 con `Retry-After` |
| Saturación del agente | 4 chats simultáneos; el resto recibe 503 + `Retry-After` |
| Prompt injection en datos | RAG, memoria, observaciones y MCP se etiquetan como datos no confiables |
| Cálculo arbitrario | calculadora con `ast` restringido, sin `eval`; Python deshabilitado |
| Fuga de rutas | estáticos servidos solo desde `nexus/web`, `..` rechazado |
| XSS en la UI | CSP `script-src 'self'`, sin estilos ni scripts inline, `textContent` |
| Clickjacking | `X-Frame-Options: DENY` y `frame-ancestors 'none'` |
| Errores internos | mensajes saneados, sin trazas ni rutas del sistema |
| Herramientas MCP | lista blanca `allow_tools`, tiempo máximo, tamaño máximo, salida marcada |
| Subidas de documentos | nombre saneado, tamaño máximo, sin rutas absolutas, permisos 0600 |
| Fugas entre usuarios | memoria y conversaciones por identidad; chat con memoria en `:memory:` |

## Secretos

Los tokens son de 32 bytes (`secrets.token_hex`), se guardan como SHA-256 en
`NEXUS_AUTH_FILE` (`nexus/src/auth.py`) con vigencia (`expires_at`) y los archivos
se crean con permisos `0600`; el token en claro solo se muestra una vez. No se registran claves en logs ni en
respuestas de error. `NEXUS_ADMIN_TOKEN`, `NEXUS_API_TOKEN`, `OPENAI_API_KEY`,
`ANTHROPIC_API_KEY` y `GEMINI_API_KEY` se leen del entorno y nunca se escriben.

## Dependencias

`requirements.lock` fija el entorno probado; `pip-audit` se ejecuta en CI sobre los
requisitos. Las dependencias pesadas de NEXUS (`torch`, `tokenizers`) están en
`nexus/requirements.txt` y son opcionales para el arnés determinista.

## Fuera de alcance

- Aislamiento a nivel de kernel: NEXUS ejecuta herramientas locales con los
  permisos del usuario que lo arranca.
- Servidores MCP de terceros: se les considera no confiables, pero su
  comportamiento no está garantizado por este proyecto.
- Verificación física en un teléfono concreto (Termux): documentada, no certificada.
