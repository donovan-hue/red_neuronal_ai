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
  `.venv` con `--system-site-packages` (usa el numpy de Termux), instala Flask y
  httpx, comprueba el hash de `modelo.npz`, ejecuta las pruebas y entrena el modelo
  pequeño del corpus.
- `serve_termux.sh` cierra instancias anteriores, arranca el servidor y espera a que
  `/api/health` responda. `--stop` lo detiene.
- No hay `torch` en Android: el motor disponible es el arnés determinista más el
  modelo `mini` entrenado en tu corpus.

## 2. Linux

```bash
git clone https://github.com/donovan-hue/red_neuronal_ai.git
cd red_neuronal_ai
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/pip install flask httpx ruff
./run.sh serve
```

Con GPU y `torch` instalado, `./run.sh data && ./run.sh train` prepara el modelo
grande; sin él, el servidor usa arnés y `mini`.

## 3. Docker

```bash
cp .env.example .env      # define tokens si los necesitas; no lo publiques
docker compose up --build -d
```

El puerto se publica solo en `127.0.0.1:8080`.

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

## 4. Modelo de lenguaje (opcional, recomendado)

Sin `torch`, Sábado responde cálculo, fecha y corpus con el arnés y el modelo `mini`.
Para conversación abierta, conecta un proveedor:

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
