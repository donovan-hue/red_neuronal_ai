# Instalar Sábado

Tres caminos. Todos escuchan solo en `127.0.0.1` por defecto.

## 1. Android / Termux (el teléfono)

```bash
git clone https://github.com/donovan-hue/red_neuronal_ai.git ~/red_neuronal_ai
cd ~/red_neuronal_ai
bash nexus/scripts/install_termux.sh
bash nexus/scripts/serve_termux.sh
```

Luego abre `http://127.0.0.1:8080` en el navegador del teléfono.

- `install_termux.sh` instala `python`, `nodejs`, `curl` y `ruff` con `pkg`, crea
  `.venv` con `--system-site-packages`, instala NumPy, HTTPX y Flask desde
  `nexus/requirements-termux.txt`, comprueba el hash de `modelo.npz`, ejecuta las
  pruebas y entrena el modelo pequeño del corpus.
- `serve_termux.sh` cierra instancias anteriores, arranca el servidor y espera a que
  `/api/health` responda. `--stop` lo detiene.
- Para ejecutar las pruebas manualmente, usa `.venv/bin/python -m unittest discover -s tests`
  desde la raíz; el `python3` del sistema puede no tener Flask instalado.
- No hay `torch` en Android: puedes usar el arnés determinista, el modelo `mini`
  entrenado en tu corpus o un servidor local `llama.cpp`; un proveedor con clave es
  opcional.

## 2. Linux

```bash
git clone https://github.com/donovan-hue/red_neuronal_ai.git
cd red_neuronal_ai
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r nexus/requirements-termux.txt
.venv/bin/python -m pip install ruff
bash nexus/run.sh serve
```

Con GPU y `torch` instalado, instala `nexus/requirements.txt` y ejecuta
`bash nexus/run.sh data && bash nexus/run.sh train` para preparar el modelo grande;
sin él, el servidor usa el arnés y `mini`.

## 3. Docker

```bash
cp .env.example .env      # define tokens si los necesitas; no lo publiques
docker compose up --build -d
```

El puerto se publica solo en `127.0.0.1:8080`.

## Modo desarrollo: ver los errores en pantalla

```bash
bash nexus/scripts/serve_termux.sh --dev
```

Deja el **backend en esta terminal** mostrando cada petición, aviso y error con hora, y
abre el **frontend en el navegador**. Los mismos registros se guardan en
`nexus/runs/nexus.log` (rotativo). Si algo falla, el mensaje aparece aquí tal cual.

## Comprobar que responde de verdad

```bash
bash nexus/scripts/test_engine.sh                 # pregunta de prueba
bash nexus/scripts/test_engine.sh "escribe un verso"
```

Imprime el motor activo, si el modelo local responde, la respuesta y un
**VEREDICTO**. Que el comando devuelva el prompt `$` es normal: significa que
terminó, no que falló.

## Abrirlo como una app (un toque, sin Termux)

```bash
bash nexus/scripts/install_home.sh
```

Crea dos lanzadores y te dice cómo activarlos:

- `~/.shortcuts/Sabado.sh` → widget de **Termux:Widget**: un toque abre Sábado (si ya
  está arriba, solo abre el navegador).
- `~/.termux/boot/sabado.sh` → **Termux:Boot**: arranca el servidor al encender el
  teléfono, con wakelock.
- `manifest.webmanifest` + service worker permiten **Instalar aplicación** desde
  Chrome: icono propio, pantalla completa y apertura instantánea.

Con eso ya no abres Termux: tocas el icono de Sábado.

## Que el servidor no se cierre solo

Android mata los procesos en segundo plano de Termux (phantom process killer) cuando
la app deja de estar en primer plano. `serve_termux.sh` ya pide un *wakelock*:

```bash
pkg install termux-api        # comando termux-wake-lock (+ app Termux:API)
bash nexus/scripts/serve_termux.sh          # segundo plano con wakelock
bash nexus/scripts/serve_termux.sh --status  # puerto, motor, mini y pid
bash nexus/scripts/serve_termux.sh --fg      # primer plano (Ctrl+C para parar)
```

Para que arranque al encender el teléfono, instala la app **Termux:Boot** y copia
`nexus/deploy/termux-boot.sh` a `~/.termux/boot/`.

## 4. Modelo de lenguaje: dos caminos reales

**A. Dentro del teléfono, sin claves ni nube** (recomendado para privacidad):

```bash
bash nexus/scripts/set_local_model.sh          # Qwen2.5 1.5B (~1 GB, RAM ~1.5 GB)
bash nexus/scripts/set_local_model.sh --small  # 0.5B (~0.4 GB, RAM ~0.8 GB)
bash nexus/scripts/set_local_model.sh --large  # Qwen2.5 3B (~1.9 GB, RAM ~2.6 GB)
bash nexus/scripts/set_local_model.sh --status # ¿está arriba?
bash nexus/scripts/set_local_model.sh --stop   # apagarlo
bash nexus/scripts/serve_termux.sh             # reiniciar Sábado
```

Instala `llama.cpp`, descarga el modelo, lo deja escuchando en `127.0.0.1:8081`
y escribe `NEXUS_LOCAL_URL` en `nexus/.env`. El motor lo detecta solo y funciona
también con `NEXUS_PRIVATE_MODE=1`.

**B. Clave de API** (más capaz, requiere internet):

```bash
bash nexus/scripts/set_provider.sh   # 1 Gemini gratis · 2 OpenAI · 3 Anthropic
```

El script **prueba la clave con una petición real** antes de darla por buena.

**Orden de preferencia del motor** (`provider: auto`): servidor local si responde →
proveedor con clave → arnés determinista y modelo `mini` si no hay ningún motor.

## 4b. Detalle del modelo entrenado aquí

Sin `torch`, Sábado responde cálculo, fecha y corpus con el arnés y el modelo `mini`.
Para conversación abierta, conecta un servidor local `llama.cpp` o un proveedor:

```bash
bash nexus/scripts/set_provider.sh
```

Guarda la clave en `nexus/.env` (`chmod 600`, ignorado por Git). En local no se pide
token adicional; solo si expones el servidor fuera de `127.0.0.1`.

## Comprobar que quedó bien

```bash
bash nexus/scripts/verify_termux.sh     # 9 comprobaciones, exit 0 si todo pasa
```

## Exponerlo (opcional)

Solo si sabes lo que haces: `NEXUS_HOST` + `NEXUS_ALLOW_PUBLIC=1`, TLS y
autenticación por delante (`nexus/docs/SECURITY.md`).
