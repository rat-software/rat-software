# RAT frontend: the web app (Gunicorn) and, with another command, the export worker.
# Built from the repository root:  docker build -f docker/frontend.Dockerfile -t rat-frontend .
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# pg_isready (wait for the database), fonts for exports
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client tini \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/rat-frontend
COPY rat-frontend/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt gunicorn

COPY rat-frontend/ /app/rat-frontend/
# the frontend reads the classifier manifests (classifier.json) to register classifiers and describe them
COPY rat-backend/classifier/classifiers/ /app/rat-backend/classifier/classifiers/
# the frontend writes its log (file and central log table) with the backend's logging module
COPY rat-backend/rat_logging.py /app/rat-backend/rat_logging.py
COPY docker/frontend-entrypoint.sh /usr/local/bin/rat-frontend-entrypoint

RUN useradd --create-home --uid 1000 rat \
    && mkdir -p /data/storage /data/exports /data/logs \
    && chown -R rat:rat /data /app && chmod -R u+rwX /app \
    && chmod +x /usr/local/bin/rat-frontend-entrypoint

ENV CLASSIFIERS_DIR=/app/rat-backend/classifier/classifiers \
    STORAGE_FOLDER=/data/storage \
    EXPORT_FOLDER=/data/exports \
    RAT_LOG_DIR=/data/logs

USER rat
EXPOSE 5000
ENTRYPOINT ["/usr/bin/tini", "--", "rat-frontend-entrypoint"]
CMD ["web"]
