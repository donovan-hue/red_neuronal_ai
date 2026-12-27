# Usar a Sábado como herramienta en otros proyectos

Sábado puede ser el motor de otro proyecto tuyo (por ejemplo, una red social con
generador de contenido) sin pagar servicios: todo corre en tu teléfono.

Hay tres formas de conectarlo. La primera es la que sirve para tu red social.

## 1. Por su API (compatible con OpenAI)

Con Sábado encendido (`bash nexus/scripts/serve_termux.sh`):

```bash
curl -s http://127.0.0.1:8080/v1/models
```

El identificador canónico es `sabado`; `nexus` se acepta como alias por compatibilidad.

Preguntar (sin streaming: más fácil de integrar):

```bash
curl -s http://127.0.0.1:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"sabado","messages":[{"role":"user","content":"guion de 30 s sobre lluvia"}]}'
```

Con streaming (`"stream": true`) la respuesta llega en SSE, igual que OpenAI. Cuando
el motor activo informa `local: true`, `/v1` y `/api/chat` usan una generación local
directa: `start`, tokens limpios y `done` con `k: 1`, sin agente, votos ni verificador.

Las pruebas de API de este repositorio usan motores simulados. No equivalen a ejecutar
el modelo real en Termux/Android ni a validar KRONOS o servicios externos.

Desde JavaScript de tu red social (WebView o app):

```js
const r = await fetch("http://127.0.0.1:8080/v1/chat/completions", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    model: "sabado",
    messages: [{ role: "user", content: "escribe un guion de 30 segundos" }],
  }),
});
const data = await r.json();
console.log(data.choices[0].message.content);
```

Ejemplo listo en Python: `nexus/examples/cliente_sabado.py`.

```bash
.venv/bin/python nexus/examples/cliente_sabado.py "escribe un guion de 30 segundos"
```

Notas de seguridad:

- En local no hace falta token. Si algún día lo expones fuera del teléfono, define
  `NEXUS_ALLOW_PUBLIC=1`, `NEXUS_HOST` y `NEXUS_API_TOKEN`; entonces cada petición
  debe llevar `X-Nexus-Api-Token`.
- El servidor escucha solo en `127.0.0.1`: ninguna red externa puede entrar.

## 2. Otro agente usa a Sábado por MCP

Sábado trae un servidor MCP por stdio que expone sus herramientas:

```bash
.venv/bin/python nexus/src/mcp_server.py --allow calc,now,search,remember,recall
```

Un cliente MCP (Claude Desktop, Cursor u otro agente) lo lanza por stdio y puede
llamar `tools/list` y `tools/call`. No abre puertos ni escribe en disco.

## 3. Sábado usa tus MCP como herramientas

En `nexus/config.json`, sección `mcp`:

```json
"mcp": {
  "enabled": true,
  "servers": {
    "kronos": {
      "command": "python3",
      "args": ["/ruta/a/KRONOS_MCP/servidor.py"],
      "allow_tools": ["calc", "now"],
      "timeout": 20
    }
  }
}
```

El cliente MCP del repo (`nexus/src/mcp.py`) solo habla **stdio** con JSON-RPC 2.0,
hereda un entorno mínimo (sin claves) y únicamente expone las herramientas de
`allow_tools`. La salida de esos servidores se marca como dato no confiable.

Verificado aquí: el cliente y el servidor MCP (pruebas del repo). No verificado:
la ruta concreta de `KRONOS_MCP`, porque vive en otro repositorio; pon la ruta real
de su entrada en `args` y arranca con `"enabled": true`.

Para administrarlo desde la web, abre el panel **MCP** (visible sólo para un
administrador). **Conectar** y **Desconectar** actúan sobre los servidores ya
definidos en `config.json`; la web no acepta comandos, argumentos ni variables de
entorno. El panel muestra estado y herramientas autorizadas, sin exponer credenciales.
El interruptor de la web es temporal y se pierde al reiniciar: para persistirlo,
edita `mcp.enabled` en `config.json`. Con `servers: {}` el panel lo indica y no
intenta conectar nada.

Con un motor local, el chat conserva la generación directa cuando no hay
herramientas MCP. Al conectar MCP con herramientas autorizadas, el chat usa el
agente para que el modelo pueda solicitarlas; la memoria sigue aislada por solicitud.
