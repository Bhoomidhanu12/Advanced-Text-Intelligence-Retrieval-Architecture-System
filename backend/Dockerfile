# STAIR backend. No model weights are downloaded at build time.
#   PROFILE=real  CPU torch + transformers + sentence-transformers (default)
#   PROFILE=base  no model libraries: models report "unavailable" (BM25 only)
FROM python:3.12-slim

ARG PROFILE=real
ARG TORCH_VERSION=2.16.0

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data HF_HOME=/models

WORKDIR /srv
COPY requirements.txt requirements-storage.txt requirements-gpu.txt ./
RUN pip install -r requirements-storage.txt \
 && if [ "$PROFILE" = "real" ]; then \
      pip install "torch==${TORCH_VERSION}" --index-url https://download.pytorch.org/whl/cpu \
      && pip install -r requirements-gpu.txt; \
    fi

COPY app ./app

RUN useradd --uid 10001 --create-home stair && mkdir -p /data /models && chown stair:stair /data /models
USER stair
VOLUME ["/data", "/models"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=8)"]

# One worker only: run state and index caches live in process memory.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", \
     "--no-access-log", "--timeout-graceful-shutdown", "30"]
