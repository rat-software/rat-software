# RAT backend: scraper (saves the result pages with Chrome), classifiers and query sampler.
# Built from the repository root:  docker build -f docker/backend.Dockerfile -t rat-backend .
# Google Chrome is only built for amd64 (x86-64) servers.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# Google Chrome (the scraper runs it headless in SeleniumBase's UC mode) and fonts, so screenshots of pages in
# other scripts and with emoji are complete
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl gnupg tini \
    && curl -fsSL https://dl.google.com/linux/linux_signing_key.pub | gpg --dearmor -o /usr/share/keyrings/google-chrome.gpg \
    && echo "deb [arch=amd64 signed-by=/usr/share/keyrings/google-chrome.gpg] https://dl.google.com/linux/chrome/deb/ stable main" \
       > /etc/apt/sources.list.d/google-chrome.list \
    && apt-get update && apt-get install -y --no-install-recommends google-chrome-stable \
       fonts-liberation fonts-noto-core fonts-noto-cjk fonts-noto-color-emoji \
    && rm -rf /var/lib/apt/lists/*

# a virtual environment owned by the app user: SeleniumBase stores its driver there, the GEO classifier
# downloads spaCy models for further languages there when it first needs them
RUN useradd --create-home --uid 1000 rat && python -m venv /opt/venv && chown -R rat:rat /opt/venv
ENV PATH=/opt/venv/bin:$PATH
USER rat
COPY --chown=rat:rat rat-backend/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt \
    && python -m spacy download en_core_web_sm \
    && python -m spacy download de_core_news_sm

USER root
COPY rat-backend/ /app/rat-backend/
COPY docker/backend-entrypoint.sh /usr/local/bin/rat-backend-entrypoint
# writable for the app user (config files are written at the start; files copied from a Windows checkout
# arrive without write permission)
RUN chmod +x /usr/local/bin/rat-backend-entrypoint \
    && mkdir -p /app/rat-backend/logs && chown -R rat:rat /app && chmod -R u+rwX /app
USER rat
WORKDIR /app/rat-backend
ENTRYPOINT ["/usr/bin/tini", "-g", "--", "rat-backend-entrypoint"]
