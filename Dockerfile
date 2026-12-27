# syntax=docker/dockerfile:1
# Imagen sin torch: NEXUS funciona con el arnés determinista y proveedores API.
# Para el modelo propio, monta nexus/models con los artefactos de ./nexus/get_model.sh.
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    NEXUS_HOST=0.0.0.0 \
    NEXUS_MEMORY_DB=/app/state/memory.sqlite \
    NEXUS_CONVERSATION_DB=/app/state/conversations.sqlite \
    NEXUS_RAG_INDEX=/app/state/rag_index.json.gz

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
COPY nexus/requirements-termux.txt nexus/requirements-termux.txt
RUN pip install -r requirements.txt -r nexus/requirements-termux.txt

COPY . .

RUN useradd --system --create-home --uid 10001 nexus \
    && mkdir -p /app/state /app/nexus/runs \
    && chown -R nexus:nexus /app/state /app/nexus/runs /app/nexus/docs
USER nexus

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" || exit 1

WORKDIR /app/nexus
CMD ["python", "-u", "src/server.py"]
