# RAT storage service (saved pages: screenshots and HTML as ZIP files).
# Built from the repository root:  docker build -f docker/storage.Dockerfile -t rat-storage .
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends tini && rm -rf /var/lib/apt/lists/*
WORKDIR /app/rat-storage
COPY rat-storage/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt gunicorn
COPY rat-storage/ /app/rat-storage/

RUN useradd --create-home --uid 1000 rat && mkdir -p /data/storage && chown -R rat:rat /data /app && chmod -R u+rwX /app
ENV STORAGE_FOLDER=/data/storage
USER rat
EXPOSE 5001
ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["gunicorn", "--workers", "3", "--timeout", "300", "--bind", "0.0.0.0:5001", "storage_service:app"]
