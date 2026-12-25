# Despliegue

Tres formas soportadas. Ninguna requiere exponer el servicio a internet para usarlo
desde el propio equipo.

## 1. Local (por defecto)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r nexus/requirements-termux.txt
cd nexus && ../.venv/bin/python -u src/server.py
```

Escucha en `127.0.0.1:8080` (o `PORT`). `NEXUS_HOST=0.0.0.0` solo si está detrás de
un proxy con TLS y autenticación.

## 2. Docker

```bash
cp .env.example .env        # define NEXUS_ADMIN_TOKEN / NEXUS_API_TOKEN
docker compose up -d --build
curl -fsS http://127.0.0.1:8080/api/health
```

La imagen no incluye `torch`: usa el arnés determinista y los proveedores API. Para
el modelo propio, coloca `nexus/models/nexus-1.pt` y `tokenizer.json` en el host
(`nexus/get_model.sh`) y monta el directorio como solo lectura.

Detalles de la imagen:

- Usuario sin privilegios `nexus` (uid 10001), `cap_drop: ALL`, `no-new-privileges`.
- `/app/state` (memoria y conversaciones), `/app/nexus/docs/uploads` y
  `/app/nexus/runs` son volátiles o volúmenes; el resto del árbol es de solo lectura
  en la práctica (no se escribe fuera de esas rutas).
- `HEALTHCHECK` contra `/api/health`.

## 3. systemd (Linux, servidor propio)

```bash
sudo useradd --system --home /opt/red_neuronal_ai nexus
sudo git clone https://github.com/donovan-hue/red_neuronal_ai /opt/red_neuronal_ai
sudo -u nexus python3 -m venv /opt/red_neuronal_ai/.venv
sudo -u nexus /opt/red_neuronal_ai/.venv/bin/pip install -r /opt/red_neuronal_ai/requirements.txt
sudo mkdir -p /etc/nexus && sudo chmod 700 /etc/nexus
sudo -u nexus /opt/red_neuronal_ai/.venv/bin/python /opt/red_neuronal_ai/nexus/src/auth.py \
  --file /etc/nexus/users.json --user propietario --role admin
sudo cp nexus/deploy/nexus.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now nexus
journalctl -u nexus -f
```

La unidad aplica `ProtectSystem=strict`, `ProtectHome`, `NoNewPrivileges`,
`MemoryDenyWriteExecute` y un `SystemCallFilter` de servicios.

## 4. TLS con Caddy

`nexus/deploy/Caddyfile`:

```
{$NEXUS_DOMAIN} {
    encode gzip
    reverse_proxy 127.0.0.1:8080
}
```

NEXUS ya envía `Strict-Transport-Security` si `NEXUS_HTTPS=1`; activa esa variable
cuando el proxy termine TLS. Mantén el bind en `127.0.0.1`.

## 5. API clásica (Flask)

```bash
gunicorn --workers 1 --threads 4 --bind 127.0.0.1:8000 api:app
```

Un solo worker: el modelo clásico vive en memoria del proceso
(`modelo.npz`) y varios workers no comparten actualizaciones. El `Procfile` usa
`web: gunicorn api:app` para plataformas tipo Heroku.

## 6. Operación

| Necesidad | Comando |
| --- | --- |
| Estado | `curl -s localhost:8080/api/health`, `/api/ready`, `/api/metrics` |
| Copia de seguridad | `python3 nexus/scripts/backup.py --keep 7` |
| Restauración | `python3 nexus/scripts/restore.py ARCHIVO --dry-run` |
| Latencia | `python3 nexus/scripts/loadtest.py --requests 50 --concurrency 5` |
| Tokens/s | `python3 nexus/scripts/bench.py --json` |
| Rotar token | `python3 nexus/src/auth.py --file ... --rotate --user propietario` |
| Auditoría | `nexus/runs/audit.log` (rotación 5 MB) y `nexus/runs/nexus.log` |

Cron sugerido:

```cron
15 3 * * * cd /opt/red_neuronal_ai && .venv/bin/python nexus/scripts/backup.py --keep 7
```

## 7. Checklist de puesta en marcha

1. `sha256sum -c modelo.npz.sha256`.
2. `python -m unittest discover -s tests` en verde.
3. `python checklist_local/server.py --run` sin fallos (el bloqueo por `torch` es
   esperado si no se instaló).
4. `/api/ready` responde 200.
5. `NEXUS_ADMIN_TOKEN` y `NEXUS_API_TOKEN` definidos con valores aleatorios.
6. Copia de seguridad programada y restauración probada en un directorio temporal.

## Exposición

Mantén NEXUS en `127.0.0.1` y publica solo el proxy (Caddy) con TLS. Si necesitas que
el propio proceso escuche en una interfaz de red, define `NEXUS_HOST` junto a
`NEXUS_ALLOW_PUBLIC=1` y añade autenticación (`NEXUS_AUTH_FILE`, `NEXUS_PRIVATE_MODE=1`).
