# NEXUS en Termux (Android)

Guía de instalación, operación, actualización y recuperación en un teléfono.
**Estado:** guía de instalación y operación. Las pruebas simuladas del repositorio no
sustituyen una validación real en tu Android/Termux ni contra KRONOS o proveedores
externos. Los resultados de pasadas anteriores no se aplican automáticamente a la v3
actual; registra por separado lo que verifiques en tu dispositivo.

- `tokenizers` instalado por pip en Termux puede necesitar `LD_PRELOAD`:
  `LD_PRELOAD="$PREFIX/lib/libpython3.14.so" python -c "import tokenizers"`.
- `torch` no está disponible para Android: el transformer local no se puede cargar.

En otro dispositivo los pasos pueden variar; anota lo que funcione realmente y no lo
presentes como garantía.

## 1. Requisitos

- Termux instalado desde F-Droid (la versión de Play Store está abandonada).
- Python 3.10 o superior (`pkg install python`), `git`, `nodejs` (opcional, para
  validar JavaScript), `rust` solo si vas a compilar `tokenizers`.
- 2 GB libres para dependencias y modelos. `torch` **no** está disponible como
  rueda en Termux: NEXUS funciona con el arnés determinista y con proveedores API.

## 2. Instalación

```bash
pkg update && pkg upgrade
pkg install python git nodejs
git clone https://github.com/donovan-hue/red_neuronal_ai.git
cd red_neuronal_ai
python3 -m venv .venv
.venv/bin/pip install -r nexus/requirements-termux.txt  # numpy, httpx y Flask; sin torch
.venv/bin/python nexus/src/server.py                     # escucha en 127.0.0.1:8080
```

Comprobaciones sin red, desde la raíz del repositorio y con el mismo entorno:

```bash
.venv/bin/python -m unittest discover -s tests
.venv/bin/python nexus_single.py selftest
.venv/bin/python checklist_local/server.py --run
```

## 3. Usuario y modo privado

```bash
mkdir -p "$HOME/.nexus-private" && chmod 700 "$HOME/.nexus-private"
.venv/bin/python nexus/src/auth.py --file "$HOME/.nexus-private/users.json" \
  --user propietario --role admin
# guarda el token que imprime: no se vuelve a mostrar
export NEXUS_AUTH_FILE="$HOME/.nexus-private/users.json"
bash nexus/run-private.sh   # fuerza 127.0.0.1 y exige usuario
```

Para usar la UI desde el propio teléfono abre `http://127.0.0.1:8080`. No abras el
puerto a la red móvil: si necesitas acceso remoto, usa un túnel cifrado.

## 4. Proveedores y secretos

```bash
export OPENAI_API_KEY=...        # opcional
export ANTHROPIC_API_KEY=...     # opcional
export GEMINI_API_KEY=...        # opcional
export NEXUS_API_TOKEN=$(.venv/bin/python -c "import secrets;print(secrets.token_hex(24))")
```

Con un proveedor activo, `POST /api/chat` exige `X-Nexus-Api-Token` y la UI lo pide
una vez y lo guarda en `sessionStorage`. No escribas claves en `config.json`.

## 5. KRONOS MCP

NEXUS habla MCP por stdio con procesos locales. Ejemplo de configuración en
`nexus/config.json` (deshabilitado por defecto):

```json
"mcp": {
  "enabled": true,
  "servers": {
    "kronos": {
      "command": "python3",
      "args": ["/data/data/com.termux/files/home/KRONOS_MCP/server.py"],
      "allow_tools": ["estado", "listar_notas"],
      "env": {"KRONOS_DATA": "/data/data/com.termux/files/home/.kronos"}
    }
  }
}
```

En este ejemplo `python3` pertenece al entorno de KRONOS; no debe confundirse con
el intérprete `.venv/bin/python` de NEXUS.

Reglas:

- Solo se registran las herramientas listadas en `allow_tools`, con nombre
  `mcp_<servidor>_<herramienta>`.
- Cada llamada tiene tiempo máximo, tamaño máximo de mensaje y la salida se marca
  como `[MCP no confiable]` antes de entrar al contexto del agente.
- El proceso hijo recibe un entorno mínimo (`PATH`, `HOME`, `LANG`, `LC_ALL`,
  `TMPDIR`) más lo declarado en `env`; no hereda tus claves de API.
- Al cerrar NEXUS se terminan los procesos hijos. Si un servidor muere, la
  herramienta devuelve error y el agente lo informa; no se reinicia solo.

## 6. Arranque automático

Con `termux-services`:

```bash
pkg install termux-services
mkdir -p "$PREFIX/var/service/nexus"
cat > "$PREFIX/var/service/nexus/run" <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
exec 2>&1
export NEXUS_AUTH_FILE="$HOME/.nexus-private/users.json"
export NEXUS_PRIVATE_MODE=1
cd "$HOME/red_neuronal_ai" && exec bash nexus/run.sh serve
EOF
chmod +x "$PREFIX/var/service/nexus/run"
sv-enable nexus
```

Alternativa: `nexus/deploy/termux-boot.sh` desde `~/.termux/boot/` si usas
Termux:Boot (requiere desactivar la optimización de batería para Termux).

## 7. Copias de seguridad y recuperación

```bash
.venv/bin/python nexus/scripts/backup.py --out "$HOME/nexus-backups" --keep 5
.venv/bin/python nexus/scripts/restore.py "$HOME/nexus-backups/nexus-backup-FECHA.tar.gz" \
  --into "$HOME/red_neuronal_ai" --dry-run   # revisar antes
```

Incluye configuración, memoria, conversaciones, auditoría y documentos subidos.
Los pesos solo con `--with-models`. El restaurador rechaza rutas absolutas,
`..`, enlaces y archivos enormes. Las rutas de estado configuradas por entorno
deben quedar dentro de `--root`; si una está fuera, `backup.py` se detiene con
un error en lugar de omitir ese archivo silenciosamente.

## 8. Actualización

```bash
cd "$HOME/red_neuronal_ai"
git pull --ff-only
.venv/bin/pip install -r requirements-dev.txt -r nexus/requirements-termux.txt
.venv/bin/python -m unittest discover -s tests
```

Si actualizas los artefactos del modelo, ejecuta `./get_model.sh` y conserva
`nexus/models/manifest.json`: la huella del dataset impide entrenar sobre un
checkpoint incompatible.

## 9. Problemas frecuentes

| Síntoma | Causa probable | Solución |
| --- | --- | --- |
| `ModuleNotFoundError: numpy` | entorno no activado | `. .venv/bin/activate` |
| `torch` no instala | sin ruedas para Android | usa el arnés determinista o un proveedor API |
| 503 en `/api/chat` | motor sin cargar | revisa `nexus/runs/nexus.log` y `/api/ready` |
| 401/403 | token o rol | regenera con `nexus/src/auth.py` y usa la cabecera correcta |
| El proceso muere en segundo plano | ahorro de batería | excluye Termux de la optimización y usa `termux-wake-lock` |
| `no hay documentos de entrenamiento` | corpus vacío | `bash nexus/src/fetch_corpus.sh` o añade `nexus/data/*.txt` |
